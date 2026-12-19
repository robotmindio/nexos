#!/usr/bin/env bash
set -euo pipefail

mode=${1-start}
if (( $# > 1 )) || [[ $mode != install && $mode != start ]]; then
    printf 'Usage: %s [install|start]\n' "$0" >&2
    exit 2
fi

disk="$HOME/vms/nexos-plasma.qcow2"
mkdir -p -- "${disk%/*}"
exec 9>>"$disk.lock"
if ! flock -n 9; then
    printf 'This VM disk is already in use: %s\n' "$disk" >&2
    exit 1
fi

if [[ $mode == install ]]; then
    exec python3 "$(dirname -- "${BASH_SOURCE[0]}")/install_vm.py" "$disk"
fi

if [[ ! -f $disk ]]; then
    printf 'VM disk is missing: %s\nRun %s install first.\n' "$disk" "$0" >&2
    exit 1
fi

# Standard VGA keeps the guest's preferred mode independent of the GTK window size.
exec qemu-system-x86_64 -name 'NexOS Desktop' -enable-kvm -smp 2 -m 4096 \
    -nic user,model=virtio -device VGA,xres=1920,yres=1080 \
    -drive "file=${disk//,/,,},format=qcow2,if=virtio"
