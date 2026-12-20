#!/usr/bin/env bash
set -euo pipefail

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

if (( EUID != 0 )); then
    fail 'Run sudo nexos-flavor to change flavors.'
fi

if (( $# == 0 )); then
    if [[ ! -t 0 ]]; then
        fail 'Choose server, desktop, server-nes, or desktop-nes.'
    fi
    current_name=$(sed -n "s/^FLAVOR_NAME='\(.*\)'$/\1/p" /etc/nexos-release)
    printf 'Current flavor: %s\n' "${current_name:-$(sed -n 's/^FLAVOR=//p' /etc/nexos-release)}"
    flavors=(server desktop server-nes desktop-nes)
    PS3='Choose a NexOS flavor (Ctrl+C to cancel): '
    select choice in 'NexOS Server' 'NexOS Desktop' 'NexOS Server Nes Flavor' 'NexOS Desktop Nes Flavor'; do
        if [[ -n $choice ]]; then
            set -- "${flavors[10#$REPLY-1]}"
            break
        fi
    done
fi

if (( $# != 1 )); then
    fail 'Choose one flavor.'
fi
case "$1" in
    server|console) flavor=server ;;
    desktop|plasma) flavor=desktop ;;
    server-nes|personal-server) flavor=server-nes ;;
    desktop-nes|personal-workstation) flavor=desktop-nes ;;
    *) fail 'Choose server, desktop, server-nes, or desktop-nes.' ;;
esac

exec 9>>/run/lock/update-nexos.lock
flock 9
config=/etc/nixos
backup=${NEXOS_SYSTEM_BACKUP:-}
boot_profile=/nix/var/nix/profiles/system

if [[ -n $backup ]]; then
    "$backup" _guard
fi

if [[ ! -f $config/flake.lock || ! -f $config/flake.nix || -L $config/flake.nix ]]; then
    fail 'This computer needs an installed NexOS flake in /etc/nixos.'
fi

staged=$(mktemp -d /etc/.nexos-flavor.XXXXXXXX)
next_flake=''
trap 'rm -rf -- "$staged"; if [[ -n $next_flake ]]; then rm -f -- "$next_flake"; fi' EXIT
cp -a -- "$config/." "$staged/"
next_flake=$(mktemp "$staged/.flake.nix.XXXXXXXX")

# Both guided installers and the VM launcher put the flavor first in the modules list.
old='nexos\.nixosModules\.(base|plasma|personal-server|personal-workstation|server|desktop|server-nes|desktop-nes)'
new="nexos.nixosModules.$flavor"
standalone="^([[:blank:]]*)$old([[:blank:]]*(#.*)?)$"
inline="^([[:blank:]]*modules[[:blank:]]*=[[:blank:]]*\[[[:blank:]]*)$old([[:blank:]]+.*)$"
matches=$(sed -En -e "/$standalone/p" -e "/$inline/p" "$config/flake.nix")
if [[ -z $matches || $matches == *$'\n'* ]]; then
    fail 'Expected one NexOS flavor in the installed module list.'
fi
sed -E \
    -e "s~$standalone~\1$new\3~" \
    -e "s~$inline~\1$new\3~" \
    "$config/flake.nix" > "$next_flake"
chmod --reference="$config/flake.nix" "$next_flake"
mv -T -- "$next_flake" "$staged/flake.nix"
next_flake=''

if [[ $(nix eval --raw --no-update-lock-file "path:$staged#nixosConfigurations.nexos.config.nexos.flavor") != "$flavor" ]]; then
    fail 'The selected flavor did not match the computer configuration.'
fi

current=$(sed -n 's/^FLAVOR=//p' "$boot_profile/etc/nexos-release")
if [[ $current == "$flavor" ]] && cmp -s "$config/flake.nix" "$staged/flake.nix"; then
    printf 'This flavor is already selected.\n'
    exit 0
fi

previous_system=$(readlink -f "$boot_profile")
if [[ -n $backup ]]; then
    "$backup" _begin flavor "$staged"
else
    next_flake=$(mktemp "$config/.flake.nix.XXXXXXXX")
    cp --preserve=mode "$staged/flake.nix" "$next_flake"
fi

if nixos-rebuild boot --flake "path:$staged#nexos" --no-update-lock-file; then
    if [[ -n $backup ]]; then
        "$backup" _commit
    else
        mv -T -- "$next_flake" "$config/flake.nix"
    fi
    printf 'Restart to start the selected NexOS flavor.\n'
else
    if [[ -x $previous_system/bin/switch-to-configuration ]]; then
        if ! nix-env --profile "$boot_profile" --set "$previous_system" ||
            ! "$previous_system/bin/switch-to-configuration" boot; then
            printf 'Could not restore the previous boot generation.\n' >&2
        fi
    fi
    if [[ -n $backup ]]; then
        "$backup" _abort || printf 'The system change needs backup recovery.\n' >&2
    fi
    fail 'NexOS could not prepare the selected flavor.'
fi
