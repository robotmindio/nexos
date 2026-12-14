#!/usr/bin/env bash
set -euo pipefail

mode=${1-start}
if (( $# > 1 )) || [[ $mode != install && $mode != start ]]; then
    printf 'Usage: %s [install|start]\n' "$0" >&2
    exit 2
fi

disk="$HOME/vms/nexos-plasma.qcow2"
boot_args=()
if [[ $mode == install ]]; then
    repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
    shopt -s nullglob
    isos=("$repo"/result-plasma/iso/*.iso)
    if (( ${#isos[@]} != 1 )) || [[ ! -f ${isos[0]} ]]; then
        printf 'Expected one Plasma ISO under result-plasma/iso/. Build it with ./build-iso.sh plasma.\n' >&2
        exit 1
    fi
    boot_args=(-cdrom "${isos[0]}" -boot once=d)

    if [[ ! -e $disk && ! -L $disk ]]; then
        mkdir -p -- "${disk%/*}"
        (
            new_disk=$(mktemp -- "$disk.XXXXXXXX")
            trap 'unlink -- "$new_disk"' EXIT
            qemu-img create -f qcow2 "$new_disk" 32G
            # Publish the image only after creation and without replacing another launch's disk.
            ln -T -- "$new_disk" "$disk"
        )
    fi
fi

if [[ ! -f $disk ]]; then
    printf 'VM disk is missing or not a regular file: %s\nUse %s install to create a new disk.\n' "$disk" "$0" >&2
    exit 1
fi

# Standard VGA keeps the guest's preferred mode independent of the GTK window size.
exec qemu-system-x86_64 -name 'NexOS Plasma' -enable-kvm -smp 2 -m 4096 -nic none \
    -device VGA,xres=1920,yres=1080 \
    -drive "file=${disk//,/,,},format=qcow2,if=virtio" "${boot_args[@]}"
