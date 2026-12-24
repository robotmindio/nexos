#!/usr/bin/env bash
set -euo pipefail

if (( EUID != 0 )); then
    printf 'Run sudo update-nexos to apply a stable release.\n' >&2
    exit 1
fi

exec 9>>/run/lock/update-nexos.lock
flock 9
config=/etc/nixos
backup=${NEXOS_SYSTEM_BACKUP:-}
state_dir=/var/lib/nexos-updates
result=check-failed
staged=''
next_lock=''
graphics_probe=''
graphics_migrated=no

record_result() (
    trap - EXIT
    install -d -m 0755 "$state_dir" || exit 1
    entry=$(mktemp "$state_dir/.status.XXXXXXXX") || exit 1
    trap 'rm -f -- "$entry"' EXIT
    jq -n --arg result "$result" --arg checkedAt "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
        '{result: $result, checkedAt: $checkedAt}' > "$entry" &&
        chmod 0644 "$entry" &&
        mv -T -- "$entry" "$state_dir/status.json"
)

finish() {
    local code=$?
    if ! record_result; then
        printf 'Could not save NexOS update status.\n' >&2
    fi
    if [[ -n $staged ]]; then
        rm -rf -- "$staged"
    fi
    if [[ -n $next_lock ]]; then
        rm -f -- "$next_lock"
    fi
    if [[ -n $graphics_probe ]]; then
        rm -f -- "$graphics_probe"
    fi
    exit "$code"
}
trap finish EXIT

is_stable_lock() {
    jq -e '.nodes[.nodes[.root].inputs.nexos].original |
        [.type, .owner, .repo, .ref] == ["github", "robotmindio", "nexos", "stable"]' "$1" >/dev/null
}

if ! is_stable_lock "$config/flake.lock"; then
    result=not-enrolled
    printf 'This system is not enrolled in the NexOS stable channel.\n' >&2
    exit 1
fi

if [[ -n $backup ]]; then
    backup_status=0
    "$backup" _guard || backup_status=$?
    case "$backup_status" in
        0) ;;
        75) result=restart-required; exit 0 ;;
        76) result=recovery-required; exit 1 ;;
        *) result='backup-failed'; exit "$backup_status" ;;
    esac
fi

if [[ -r /etc/nexos-release && -r /nix/var/nix/profiles/system/etc/nexos-release ]]; then
    running_flavor=$(sed -n 's/^FLAVOR=//p' /etc/nexos-release)
    boot_flavor=$(sed -n 's/^FLAVOR=//p' /nix/var/nix/profiles/system/etc/nexos-release)
    if [[ -n $running_flavor && -n $boot_flavor && $running_flavor != "$boot_flavor" ]]; then
        result=restart-required
        printf 'Restart into the selected NexOS flavor before applying updates.\n'
        exit 0
    fi
fi

staged=$(mktemp -d /etc/.nexos-update.XXXXXXXX)
cp -a -- "$config/." "$staged/"
nix flake update --refresh nexos --flake "path:$staged"
if ! is_stable_lock "$staged/flake.lock"; then
    printf 'The updated lock does not point to the NexOS stable channel.\n' >&2
    exit 1
fi
if cmp -s "$config/flake.lock" "$staged/flake.lock"; then
    result=current
    printf 'NexOS is current.\n'
    exit 0
fi

prepare_graphics_candidate() {
    local candidate_json="$staged/hardware-graphics.json"
    graphics_probe=$(mktemp /tmp/nexos-graphics.XXXXXXXX.json)
    detect-graphics --json "$graphics_probe"

    if [[ -r "$config/hardware-graphics.json" && -r "$config/hardware-graphics.nix" ]] &&
        jq -e '(.schema // 0) == 1' "$config/hardware-graphics.json" >/dev/null; then
        if jq -e --slurpfile current "$graphics_probe" '
            . as $saved |
            $current[0] |
            ($saved.integrated == .integrated and
             $saved.nvidiaId == .nvidiaId and
             $saved.nvidiaDriver == .nvidiaDriver and
             $saved.integratedBusId == .integratedBusId and
             $saved.nvidiaBusId == .nvidiaBusId)
        ' "$config/hardware-graphics.json" >/dev/null; then
            return 0
        fi
        printf 'Graphics hardware changed; regenerating the host graphics profile.\n'
    else
        printf 'No managed graphics profile found; generating one for this host.\n'
    fi

    detect-graphics --nix "$staged/hardware-graphics.nix" --json "$candidate_json"
    if ! grep -qF './hardware-graphics.nix' "$staged/configuration.nix"; then
        if grep -qF './hardware-configuration.nix' "$staged/configuration.nix"; then
            sed -i 's|\./hardware-configuration\.nix|./hardware-configuration.nix ./hardware-graphics.nix|' \
                "$staged/configuration.nix"
            graphics_migrated=yes
        else
            result=graphics-profile-install-required
            printf 'Cannot add hardware-graphics.nix to %s safely.\n' "$staged/configuration.nix" >&2
            return 1
        fi
    else
        graphics_migrated=yes
    fi
}

prepare_graphics_candidate || exit 1

result=apply-failed
if [[ -n $backup ]]; then
    backup_status=0
    "$backup" _begin update "$staged" || backup_status=$?
    case "$backup_status" in
        0) ;;
        75) result=restart-required; exit 0 ;;
        76) result=recovery-required; exit 1 ;;
        77) result=held; exit 0 ;;
        *) result='backup-failed'; exit "$backup_status" ;;
    esac
    if ! nixos-rebuild switch --flake "path:$staged#nexos" --no-update-lock-file; then
        if ! "$backup" _abort; then
            result=recovery-required
        fi
        exit 1
    fi
    if ! "$backup" _commit; then
        result=recovery-required
        exit 1
    fi
    if [[ $graphics_migrated == yes ]]; then
        install -m 0644 "$staged/hardware-graphics.nix" "$config/hardware-graphics.nix"
        install -m 0644 "$staged/hardware-graphics.json" "$config/hardware-graphics.json"
        if ! grep -qF './hardware-graphics.nix' "$config/configuration.nix"; then
            sed -i 's|\./hardware-configuration\.nix|./hardware-configuration.nix ./hardware-graphics.nix|' \
                "$config/configuration.nix"
        fi
    fi
else
    # Standalone use retains the installer-compatible lockfile transaction.
    next_lock=$(mktemp "$config/.flake.lock.XXXXXXXX")
    install -m 0644 "$staged/flake.lock" "$next_lock"
    nixos-rebuild switch --flake "path:$staged#nexos" --no-update-lock-file
    mv -T -- "$next_lock" "$config/flake.lock"
    if [[ $graphics_migrated == yes ]]; then
        install -m 0644 "$staged/hardware-graphics.nix" "$config/hardware-graphics.nix"
        install -m 0644 "$staged/hardware-graphics.json" "$config/hardware-graphics.json"
        if ! grep -qF './hardware-graphics.nix' "$config/configuration.nix"; then
            sed -i 's|\./hardware-configuration\.nix|./hardware-configuration.nix ./hardware-graphics.nix|' \
                "$config/configuration.nix"
        fi
    fi
fi
result=updated
jq -r '.nodes[.nodes[.root].inputs.nexos].locked.rev | "NexOS activated " + .' "$config/flake.lock"
