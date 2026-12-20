recovery_fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

if (( EUID != 0 )); then
    recovery_fail 'Run sudo restore-nexos from the live NexOS installer.'
fi
[[ -t 0 ]] || recovery_fail 'Start Restore NexOS in an interactive terminal.'
umask 077
work=$(mktemp -d /run/nexos-restore.XXXXXXXX)
cleanup_recovery() {
    rm -r -- "$work"
}
trap cleanup_recovery EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Open and verify the backup using the live normal account. The file descriptor
# gives the engine only this connection, while the private files remain root-owned.
recovery_query() {
    runuser -u nixos -- "$recoveryEngine" "$@" < "$work/connection.json"
}

printf '\nRestore NexOS on a new disk\n\n'
printf 'Open an encrypted recovery repository. Mount a backup disk before entering its directory.\n'
recovery_connection "$work/connection.json"
recovery_repository=$(jq -r '.repository' "$work/connection.json")
recovery_query list > "$work/points.json" ||
    recovery_fail 'Could not open the repository or read its recovery points. Check the connection and password.'
jq -e '.entries | type == "array" and length > 0' "$work/points.json" >/dev/null ||
    recovery_fail 'There are no recovery points in this repository.'
printf '\n'
jq -r '.entries[] | [.createdAt, .device, .flavor] | map(tostring | gsub("[[:cntrl:]]"; "?")) | @tsv' \
    "$work/points.json" | cat -n
point_count=$(jq -r '.entries | length' "$work/points.json")
while true; do
    read -r -p 'Recovery point number (Enter to cancel): ' point_choice
    [[ -n $point_choice ]] || exit 0
    if [[ $point_choice =~ ^[1-9][0-9]{0,5}$ ]] && (( point_choice <= point_count )); then
        break
    fi
    printf 'Choose one of the recovery points listed above.\n'
done
recovery_point=$(jq -er --argjson index "$((point_choice-1))" '.entries[$index].id' "$work/points.json")
[[ $recovery_point =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ ]] ||
    recovery_fail 'The selected recovery point has an invalid identifier.'
printf '\nVerifying the selected recovery point and its contents…\n'
if ! recovery_query verify "$recovery_point" > "$work/point.json" ||
    ! jq -e --arg point "$recovery_point" '.id == $point and .verified == true' "$work/point.json" >/dev/null; then
    recovery_fail 'This recovery point could not be fully verified. No disk has been changed.'
fi

recovery_flavor=$(jq -er '.flavor' "$work/point.json")
edition_module=$recovery_flavor
case "$recovery_flavor" in
    server) edition='NexOS Server'; edition_module=base ;;
    desktop) edition='NexOS Desktop'; edition_module=plasma ;;
    server-nes) edition='NexOS Server Nes Flavor' ;;
    desktop-nes) edition='NexOS Desktop Nes Flavor' ;;
    *) recovery_fail 'This recovery point names an unsupported NexOS flavor.' ;;
esac
saved_revision=$(jq -er '.revision // ""' "$work/point.json")
if [[ -n $saved_revision && ! $saved_revision =~ ^[0-9a-f]{40}$ ]]; then
    recovery_fail 'This recovery point contains an invalid release identifier.'
fi

printf '\nSelected recovery point\n'
jq -r '[.createdAt, .device] | map(tostring | gsub("[[:cntrl:]]"; "?")) | @tsv' "$work/point.json"
printf 'Flavor  %s\nSaved release  %s\n' "$edition" "${saved_revision:-unknown}"
jq -r '.paths[]? | select(type=="string") | gsub("[[:cntrl:]]"; "?") | "  " + .' "$work/point.json"
jq -r 'if .data.consistency == "file-level" then
    "Selected files and folders", (.data.paths[] | gsub("[[:cntrl:]]"; "?") | "  " + .)
    else "No selected files or folders are included." end' "$work/point.json"
printf 'The installer creates a new account and hardware configuration.\n'

validate_recovery_setup() {
    local zone locale keymap
    jq -e '(.setup // {}) | type == "object" and
        (keys - ["timeZone", "defaultLocale", "keyMap"] | length == 0) and
        all(.[]; type == "string" and length > 0 and length <= 128)' "$work/point.json" > /dev/null ||
        recovery_fail 'The backup contains unsupported system preferences.'
    jq '.setup // {}' "$work/point.json" > "$work/setup.json"
    zone=$(jq -r '.timeZone // ""' "$work/setup.json")
    locale=$(jq -r '.defaultLocale // ""' "$work/setup.json")
    keymap=$(jq -r '.keyMap // ""' "$work/setup.json")
    if [[ -n $zone ]] && {
        [[ ! $zone =~ ^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$ ]] || [[ ! -f $recoveryTimeZones/$zone ]];
    }; then
        recovery_fail 'The backup contains a time zone unavailable on this installer.'
    fi
    if [[ -n $locale ]] && {
        [[ ! $locale =~ ^[A-Za-z0-9_@.-]+$ ]] ||
        ! LOCALE_ARCHIVE="$recoveryLocales" locale -a | tr -d '-' | grep -Fxi -- "${locale//-/}" >/dev/null;
    }; then
        recovery_fail 'The backup contains a language locale unavailable on this installer.'
    fi
    if [[ -n $keymap ]] && {
        [[ ! $keymap =~ ^[A-Za-z0-9_.+-]+$ ]] ||
        [[ -z $(find "$recoveryKeyMaps" -type f \( -name "$keymap.map" -o -name "$keymap.map.gz" \) -print -quit) ]];
    }; then
        recovery_fail 'The backup contains a console keymap unavailable on this installer.'
    fi
}
validate_recovery_setup

official_git=https://github.com/robotmindio/nexos.git
release_prefix=github:robotmindio/nexos
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0
git init --quiet --bare "$work/official.git"
git -c protocol.allow=never -c protocol.https.allow=always -C "$work/official.git" fetch \
    --quiet --no-tags --filter=blob:none "$official_git" +refs/heads/stable:refs/heads/stable ||
    recovery_fail 'Could not verify the official stable release. Connect this installer to the internet and retry. No disk has been changed.'
stable_revision=$(git -C "$work/official.git" rev-parse --verify refs/heads/stable)
supported_release() {
    nix eval --raw "$release_prefix/$1#nixosModules.$edition_module" --apply builtins.typeOf >/dev/null &&
        nix eval --raw "$release_prefix/$1#nixosModules.updates" --apply builtins.typeOf >/dev/null
}

if [[ -n $saved_revision ]] &&
    git -C "$work/official.git" merge-base --is-ancestor "$saved_revision" "$stable_revision" 2>/dev/null &&
    supported_release "$saved_revision"; then
    recovery_revision=$saved_revision
else
    supported_release "$stable_revision" ||
        recovery_fail 'Current stable does not provide the saved flavor. No disk has been changed.'
    printf '\nThe saved release is unavailable from verified official stable history.\n'
    printf 'Available release  %s\nFlavor  %s\n' "$stable_revision" "$edition"
    read -r -p 'Type USE STABLE to install this release (Enter to cancel): ' use_stable
    [[ $use_stable == 'USE STABLE' ]] || exit 0
    recovery_revision=$stable_revision
fi
printf 'Installing verified release %s.\n' "$recovery_revision"

plan=$work/plan
mkdir "$plan"
write_recovery_flake() {
    local source=$1
    cat > "$plan/flake.nix" <<FLAKE
{
  inputs.nexos.url = "$source";
  inputs.nixpkgs.follows = "nexos/nixpkgs";
  outputs = { nexos, nixpkgs, ... }: {
    nixosConfigurations.nexos = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        nexos.nixosModules.$edition_module
        nexos.nixosModules.updates
        { nix.settings.experimental-features = [ "nix-command" "flakes" ]; }
        ./configuration.nix
        ./recovery-settings.nix
      ];
    };
  };
}
FLAKE
}
write_recovery_flake "$release_prefix/$recovery_revision"
nix flake lock --log-format raw "path:$plan" ||
    recovery_fail 'Could not load the verified release and its pinned inputs. No disk has been changed.'
jq -e --arg rev "$recovery_revision" '
    .nodes[.nodes[.root].inputs.nexos].locked as $pin |
    select([$pin.type, $pin.owner, $pin.repo, $pin.rev] == ["github", "robotmindio", "nexos", $rev]) |
    .nodes[.nodes[.root].inputs.nexos].original =
        {type: "github", owner: "robotmindio", repo: "nexos", ref: "stable"}
' "$plan/flake.lock" > "$plan/stable.lock" ||
    recovery_fail 'The resolved release pin did not match the verified point.'
mv -- "$plan/stable.lock" "$plan/flake.lock"
write_recovery_flake "$release_prefix/stable"

install_recovery_system() {
    local root=$1
    # Hardware, account and bootloader configuration comes from the normal installer.
    install -m 0644 "$plan/flake.nix" "$plan/flake.lock" "$root/etc/nixos/"
    install -m 0644 "$work/setup.json" "$root/etc/nixos/recovery-settings.json"
    cat > "$root/etc/nixos/recovery-settings.nix" <<'NIX'
{ lib, ... }:
let
  preferences = builtins.fromJSON (builtins.readFile ./recovery-settings.json);
in
lib.optionalAttrs (preferences ? timeZone) { time.timeZone = preferences.timeZone; }
// lib.optionalAttrs (preferences ? defaultLocale) { i18n.defaultLocale = preferences.defaultLocale; }
// lib.optionalAttrs (preferences ? keyMap) { console.keyMap = preferences.keyMap; }
NIX
    nixos-install --root "$root" --flake "path:$root/etc/nixos#nexos" \
        --no-update-lock-file --no-root-passwd --no-channel-copy
}

apply_recovery_account() {
    local root=$1 username=$2 mount_target='/mnt/nexos-recovery-source'
    local connection="$work/connection.json"
    # The selected official release can predate the recovery engine.
    nix copy --to "local?root=$root" "$recoveryRetry" || return 1
    install -d -m 0755 "$root/etc/nexos-recovery" "$root/nix/var/nix/gcroots" || return 1
    ln -s "$recoveryRetry" "$root/nix/var/nix/gcroots/nexos-recovery-retry" || return 1
    printf '%s\t%s\n' "$username" "$recovery_point" > "$root/etc/nexos-recovery/pending" || return 1
    chmod 0644 "$root/etc/nexos-recovery/pending" || return 1
    ln -s "$recoveryRetry/bin/nexos-retry-recovery" "$root/etc/nexos-recovery/retry" || return 1
    if [[ $recovery_repository == /* ]]; then
        install -d -m 0755 "$root$mount_target" || return 1
        mount --bind "$recovery_repository" "$root$mount_target" || return 1
        mount -o remount,bind,ro,nosuid,nodev,noexec "$root$mount_target" || return 1
        connection="$work/target-connection.json"
        jq --arg target "$mount_target" '.repository = $target' "$work/connection.json" > "$connection" || return 1
    fi

    # Limit backup-controlled writes to the normal destination account. Its Nix
    # daemon uses the destination store while restoring allowlisted applications.
    local system=/nix/var/nix/profiles/system/sw/bin
    # shellcheck disable=SC2016 # The target shell expands its own variables.
    nixos-enter --silent --root "$root" -- "$system/bash" -c '
        set -euo pipefail
        user=$1
        engine=$2
        point=$3
        system=$4
        "$system/nix-daemon" --daemon </dev/null >&2 &
        daemon=$!
        cleanup_daemon() {
            kill "$daemon" 2>/dev/null || true
            wait "$daemon" 2>/dev/null || true
        }
        trap cleanup_daemon EXIT
        trap "exit 130" INT
        trap "exit 143" TERM
        for attempt in {1..50}; do
            [[ -S /nix/var/nix/daemon-socket/socket ]] && break
            kill -0 "$daemon"
            "$system/sleep" 0.1
        done
        [[ -S /nix/var/nix/daemon-socket/socket ]]
        "$system/runuser" -u "$user" -- "$system/env" -i \
            HOME="/home/$user" USER="$user" LOGNAME="$user" PATH="$system" \
            SSL_CERT_FILE=/etc/ssl/certs/ca-bundle.crt NIX_REMOTE=daemon \
            "$engine" restore --yes "$point"
    ' nexos-apply "$username" "$recoveryEngine" "$recovery_point" "$system" < "$connection" || return 1

    rm -- "$root/etc/nexos-recovery/retry" "$root/etc/nexos-recovery/pending" \
        "$root/nix/var/nix/gcroots/nexos-recovery-retry" || return 1
    rmdir "$root/etc/nexos-recovery" || return 1
}

# The shared guided installer runs below after the source and coverage review.
# Its normal launch never sets recovery_selected.
recovery_selected=yes
