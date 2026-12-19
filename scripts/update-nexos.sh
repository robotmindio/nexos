#!/usr/bin/env bash
set -euo pipefail

if (( EUID != 0 )); then
    printf 'Run sudo update-nexos to apply a stable release.\n' >&2
    exit 1
fi

exec 9>>/run/lock/update-nexos.lock
flock 9
config=/etc/nixos
state_dir=/var/lib/nexos-updates
result=check-failed
staged=''
next_lock=''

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

result=apply-failed
# Keep the active lock until the new generation has been activated successfully.
next_lock=$(mktemp "$config/.flake.lock.XXXXXXXX")
install -m 0644 "$staged/flake.lock" "$next_lock"
nixos-rebuild switch --flake "path:$staged#nexos" --no-update-lock-file
mv -T -- "$next_lock" "$config/flake.lock"
result=updated
jq -r '.nodes[.nodes[.root].inputs.nexos].locked.rev | "NexOS activated " + .' "$config/flake.lock"
