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
supported_release() {
    timeout 45s nix eval --raw "$release_prefix/$1#nixosModules.$edition_module" --apply builtins.typeOf >/dev/null &&
        timeout 45s nix eval --raw "$release_prefix/$1#nixosModules.updates" --apply builtins.typeOf >/dev/null
}

recovery_revision=''
recovery_offline=no
if timeout 45s git -c protocol.allow=never -c protocol.https.allow=always -C "$work/official.git" fetch \
    --quiet --no-tags --filter=blob:none "$official_git" +refs/heads/stable:refs/heads/stable; then
    stable_revision=$(git -C "$work/official.git" rev-parse --verify refs/heads/stable)
    if [[ -n $saved_revision ]] &&
        git -C "$work/official.git" merge-base --is-ancestor "$saved_revision" "$stable_revision" 2>/dev/null &&
        supported_release "$saved_revision"; then
        recovery_revision=$saved_revision
    elif supported_release "$stable_revision"; then
        printf '\nThe saved release is unavailable from verified official stable history.\n'
        printf 'Available release  %s\nFlavor  %s\n' "$stable_revision" "$edition"
        read -r -p 'Type USE STABLE to install this release (Enter to cancel): ' use_stable
        [[ $use_stable == 'USE STABLE' ]] || exit 0
        recovery_revision=$stable_revision
    fi
fi

plan=$work/plan
mkdir "$plan"
write_recovery_flake() {
    local source=$1 package_inputs='  inputs.nixpkgs.follows = "nexos/nixpkgs";'
    if [[ $# == 2 ]]; then
        package_inputs="
  inputs.nixpkgs.url = \"path:$2\";
  inputs.nexos.inputs.nixpkgs.follows = \"nixpkgs\";"
    fi
    cat > "$plan/flake.nix" <<FLAKE
{
  inputs.nexos.url = "$source";
$package_inputs
  outputs = { nexos, nixpkgs, ... }: {
    nixosConfigurations.nexos = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        nexos.nixosModules.$edition_module
        nexos.nixosModules.updates
        { nix.settings.experimental-features = [ "nix-command" "flakes" ]; }
        {
          system.extraDependencies =
            let
              lock = builtins.fromJSON (builtins.readFile ./flake.lock);
              root = builtins.getAttr lock.root lock.nodes;
              source = builtins.getAttr root.inputs.nexos lock.nodes;
              vendor = builtins.getAttr source.inputs.nixpkgs lock.nodes;
              registeredPath = path: builtins.appendContext path (builtins.listToAttrs [ {
                name = path;
                value.path = true;
              } ]);
            in
            [ (registeredPath "$recoveryRetry") ]
            ++ nixpkgs.lib.optionals (source.locked.type == "path") [
              (registeredPath source.locked.path)
              (registeredPath vendor.locked.path)
            ];
        }
        ./configuration.nix
        ./recovery-settings.nix
      ];
    };
  };
}
FLAKE
}

lock_online_release() {
    write_recovery_flake "$release_prefix/$recovery_revision" || return 1
    timeout 120s nix flake lock --log-format raw "path:$plan" || return 1
    jq -e --arg rev "$recovery_revision" '
        .nodes[.nodes[.root].inputs.nexos].locked as $pin |
        select([$pin.type, $pin.owner, $pin.repo, $pin.rev] == ["github", "robotmindio", "nexos", $rev]) |
        .nodes[.nodes[.root].inputs.nexos].original =
            {type: "github", owner: "robotmindio", repo: "nexos", ref: "stable"}
    ' "$plan/flake.lock" > "$plan/stable.lock" || return 1
    mv -- "$plan/stable.lock" "$plan/flake.lock" || return 1
    write_recovery_flake "$release_prefix/stable"
}

lock_media_release() {
    [[ -f $recoveryMediaSource/flake.lock && -d $recoveryMediaNixpkgs/nixos ]] ||
        recovery_fail 'This installer does not contain a complete source for offline recovery.'
    printf '\nThe verified online release could not be loaded. The USB can try installing its bundled release.\n'
    printf 'Saved release  %s\nMedia release  %s\nFlavor  %s\n' \
        "${saved_revision:-unknown}" "${recoveryMediaRevision:-local USB build}" "$edition"
    printf 'If the media cannot build this exact system offline, the installer will stop before erasing the disk.\n'
    read -r -p 'Type USE MEDIA to try this release (Enter to cancel): ' use_media
    [[ $use_media == 'USE MEDIA' ]] || exit 0
    rm -f -- "$plan/flake.lock" "$plan/stable.lock"
    write_recovery_flake "path:$recoveryMediaSource" "$recoveryMediaNixpkgs"
    nix flake lock --offline --log-format raw "path:$plan" ||
        recovery_fail 'Could not lock the trusted NexOS sources on the USB. No disk has been changed.'
    jq -e --arg source "$recoveryMediaSource" --arg pkgs "$recoveryMediaNixpkgs" \
        --slurpfile media "$recoveryMediaSource/flake.lock" '
        .nodes[.root].inputs as $root |
        .nodes[$root.nexos].locked as $localSystem |
        .nodes[$root.nixpkgs].locked as $localPkgs |
        $media[0].nodes[$media[0].nodes[$media[0].root].inputs.nixpkgs] as $vendor |
        select([$localSystem.type, $localSystem.path, $localPkgs.type, $localPkgs.path] == ["path", $source, "path", $pkgs]) |
        select($localPkgs.narHash == $vendor.locked.narHash) |
        .nodes[$root.nexos].original = {type: "github", owner: "robotmindio", repo: "nexos", ref: "stable"} |
        .nodes[$root.nexos].inputs.nixpkgs = $root.nixpkgs |
        .nodes[$root.nixpkgs].original = $vendor.original |
        .nodes[$root.nixpkgs].locked += ($vendor.locked | {rev, lastModified} | with_entries(select(.value != null))) |
        .nodes[.root].inputs.nixpkgs = ["nexos", "nixpkgs"]
    ' "$plan/flake.lock" > "$plan/stable.lock" ||
        recovery_fail 'The installer could not verify the identity of its bundled sources.'
    mv -- "$plan/stable.lock" "$plan/flake.lock"
    write_recovery_flake "$release_prefix/stable"
    recovery_offline=yes
}

if [[ -n $recovery_revision ]] && lock_online_release; then
    printf 'Installing verified release %s.\n' "$recovery_revision"
else
    lock_media_release
fi

write_recovery_setup() {
    local config=$1
    install -m 0644 "$work/setup.json" "$config/recovery-settings.json"
    cat > "$config/recovery-settings.nix" <<'NIX'
{ config, lib, pkgs, options, ... }:
let
  preferences = builtins.fromJSON (builtins.readFile ./recovery-settings.json);
in
lib.optionalAttrs (preferences ? timeZone) {
  # Recovery can install an older pinned release. Use the standard NixOS
  # mutable mechanism rather than requiring a new NexOS-specific option.
  systemd.tmpfiles.rules = lib.mkIf (config.time.timeZone == null) [
    "L /etc/localtime - - - - /etc/zoneinfo/${preferences.timeZone}"
  ];
  security.polkit.extraConfig = lib.mkIf (config.services.desktopManager.plasma6.enable && config.time.timeZone == null
    && !(lib.hasAttrByPath [ "nexos" "initialTimeZone" ] options)) ''
    polkit.addRule(function(action, subject) {
      if (action.id == "org.freedesktop.timedate1.set-timezone" && subject.active && subject.local) {
        return polkit.Result.YES;
      }
    });
  '';
}
// lib.optionalAttrs (preferences ? defaultLocale) { i18n.defaultLocale = preferences.defaultLocale; }
// lib.optionalAttrs (preferences ? keyMap) { console.keyMap = preferences.keyMap; }
NIX
    if [[ $recovery_offline == yes ]]; then
        printf '%s\n' '// { i18n.glibcLocales = pkgs.glibcLocales; }' >> "$config/recovery-settings.nix"
    fi
}

prepare_offline_recovery() {
    system_uuid=$(uuidgen --random)
    filesystem_config="
  fileSystems.\"/\" = { device = \"/dev/disk/by-uuid/$system_uuid\"; fsType = \"ext4\"; };"
    if (( uefi )); then
        efi_id=$(od -An -N4 -tx4 /dev/urandom | tr -d '[:space:]')
        efi_id=${efi_id^^}
        filesystem_config+="
  fileSystems.\"/boot\" = {
    device = \"/dev/disk/by-uuid/${efi_id:0:4}-${efi_id:4}\";
    fsType = \"vfat\";
    options = [ \"fmask=0077\" \"dmask=0077\" ];
  };"
    fi
    nixos-generate-config --show-hardware-config --no-filesystems > "$plan/hardware-configuration.nix"
    detect-graphics --nix "$plan/hardware-graphics.nix" \
        --json "$plan/hardware-graphics.json"
    write_host_configuration "$plan"
    write_recovery_setup "$plan"
    printf '\nBuilding the exact target system using the installer media…\n'
    nix build --offline --no-update-lock-file --out-link "$work/system" \
        "path:$plan#nixosConfigurations.nexos.config.system.build.toplevel" ||
        recovery_fail 'The media lacks inputs for this offline system build. Connect to the internet and try again. No disk has been changed.'
    recovery_closure=$(readlink -f "$work/system")
    [[ -x $recovery_closure/bin/switch-to-configuration ]] ||
        recovery_fail 'The media did not build an installable system. No disk has been changed.'
}

install_recovery_system() {
    local root=$1 config=$1/etc/nixos
    if [[ $recovery_offline == yes ]]; then
        install -d -m 0755 "$config"
        install -m 0644 "$plan/"{configuration.nix,hardware-configuration.nix,hardware-graphics.nix,hardware-graphics.json,flake.nix,flake.lock,recovery-settings.nix,recovery-settings.json} "$config/"
        nixos-install --root "$root" --system "$recovery_closure" --no-root-passwd --no-channel-copy
    else
        # Hardware, account and bootloader configuration comes from the guided installer.
        install -m 0644 "$plan/flake.nix" "$plan/flake.lock" "$config/"
        write_recovery_setup "$config"
        nixos-install --root "$root" --flake "path:$config#nexos" \
            --no-update-lock-file --no-root-passwd --no-channel-copy
    fi
}

apply_recovery_account() {
    local root=$1 username=$2 mount_target='/mnt/nexos-recovery-source'
    local restore_args=()
    if [[ $recovery_offline == yes ]] &&
        jq -e 'any(.packages[]; .source != null and .attribute != null)' "$work/point.json" > /dev/null; then
        restore_args+=(--without-apps)
    fi
    local connection="$work/connection.json"
    # This trusted helper came through the normal NixOS install closure, even
    # when the selected NexOS release predates recovery points.
    [[ -x $root$recoveryEngine && -x $root$recoveryRetry/bin/nexos-retry-recovery ]] || return 1
    install -d -m 0755 "$root/etc/nexos-recovery" || return 1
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
        shift 4
        NIX_REMOTE=local "$system/nix-daemon" --daemon </dev/null >&2 &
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
            "$engine" restore --yes "$point" "$@"
    ' nexos-apply "$username" "$recoveryEngine" "$recovery_point" "$system" "${restore_args[@]}" < "$connection" || return 1

    if (( ${#restore_args[@]} > 0 )); then
        return 3
    fi

    rm -- "$root/etc/nexos-recovery/retry" "$root/etc/nexos-recovery/pending" || return 1
    rmdir "$root/etc/nexos-recovery" || return 1
}

# The shared guided installer runs below after the source and coverage review.
# Its normal launch never sets recovery_selected.
recovery_selected=yes
