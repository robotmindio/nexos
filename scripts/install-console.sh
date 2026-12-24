#!/usr/bin/env bash
set -euo pipefail

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

if (( EUID != 0 )); then
    fail 'Run sudo install-nexos to start the installer.'
fi
[[ -t 0 ]] || fail 'Start the installer from an interactive terminal.'
exec 9>/run/lock/nexos-install.lock
flock -n 9 || fail 'Another NexOS installation is running.'

available_disks() {
    lsblk --json --tree --bytes --output PATH,TYPE,SIZE,MODEL,SERIAL,RO,RM,TRAN,DISK-SEQ,MOUNTPOINTS |
        jq -c '[.blockdevices[] |
            select(.type == "disk" and .size >= (16 * 1024 * 1024 * 1024)) |
            select(.tran != "usb" and ."disk-seq" > 0) |
            select(all(recurse(.children[]?);
                (.type == "disk" or .type == "part") and
                (.ro == false and .rm == false) and
                all(.mountpoints[]?; . == null)))]'
}

write_host_configuration() {
    cat > "$1/configuration.nix" <<EOF
{
  imports = [ ./hardware-configuration.nix ./hardware-graphics.nix ];
$boot_config
${filesystem_config:-}
  networking.hostName = "$hostname";
  networking.networkmanager.enable = true;
  boot.kernelParams = [ "console=tty0" "console=ttyS0,115200n8" ];
  users.users."$username" = {
    isNormalUser = true;
    extraGroups = [ "wheel" "networkmanager" ];
  };
  system.stateVersion = "26.05";
}
EOF
}

if [[ ${recovery_selected:-} == yes ]]; then
    printf '\nInstall and restore %s\n\n' "$edition"
else
    printf '\nInstall %s\n\n' "$edition"
fi
disks=$(available_disks)
mapfile -t disk_paths < <(jq -r '.[].path' <<< "$disks")
(( ${#disk_paths[@]} > 0 )) ||
    fail 'No available disk. Connect a writable, unmounted internal disk of at least 16 GiB.'

printf 'Choose a disk. Its existing partitions and files will be erased.\n\n'
jq -r 'to_entries[] | .value |
    [.path, (((.size / 1073741824) | floor | tostring) + " GiB"),
     (.model // ""), (.serial // "")] | @tsv' <<< "$disks" | cat -n
while true; do
    read -r -p 'Disk number (Enter to cancel): ' choice
    [[ -n $choice ]] || exit 0
    if [[ $choice =~ ^[1-9][0-9]{0,3}$ ]] && (( choice <= ${#disk_paths[@]} )); then
        disk=${disk_paths[choice-1]}
        disk_id=$(jq -r --argjson index "$((choice - 1))" '.[$index]."disk-seq"' <<< "$disks")
        break
    fi
    printf 'Choose one of the numbers listed above.\n'
done

while true; do
    read -r -p 'Username [nexos]: ' username
    username=${username:-nexos}
    if [[ $username =~ ^[a-z_][a-z0-9_-]{0,30}$ && $username != root ]] &&
        ! getent passwd "$username" >/dev/null; then
        break
    fi
    printf 'Use a new username with lowercase letters, digits, underscores or hyphens.\n'
done

while true; do
    read -r -p 'Computer name [nexos]: ' hostname
    hostname=${hostname:-nexos}
    if [[ $hostname =~ ^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$ &&
        ${hostname,,} != localhost ]]; then
        break
    fi
    printf 'Use up to 63 letters, digits or hyphens and start and finish with a letter or digit.\n'
done

while true; do
    IFS= read -rs -p 'Password (8–64 characters): ' password
    printf '\n'
    IFS= read -rs -p 'Repeat password: ' repeated
    printf '\n'
    if (( ${#password} >= 8 && ${#password} <= 64 )) && [[ $password == "$repeated" ]]; then
        break
    fi
    printf 'Enter matching passwords of 8–64 characters.\n'
done
password_hash=$(printf '%s\n' "$password" | openssl passwd -6 -stdin)
unset password repeated

printf '\n%s will be installed on %s for %s@%s.\n' "$edition" "$disk" "$username" "$hostname"
read -r -p "Type ERASE $disk to erase the disk and install (Enter to cancel): " answer
if [[ $answer != "ERASE $disk" ]]; then
    printf 'Installation cancelled.\n'
    exit 0
fi

if [[ ${recovery_selected:-} != yes ]]; then
    printf '\nChecking access to the NexOS stable release…\n'
    nexos-check-release ||
        fail 'Could not find this flavor on NexOS stable. Check your connection and the release.'
fi

if [[ -d /sys/firmware/efi ]]; then
    uefi=1
    boot_config='
  boot.loader.systemd-boot.enable = true;
  boot.loader.efi.canTouchEfiVariables = true;'
else
    uefi=0
    boot_disk=$disk
    disk_link=$(lsblk --noheadings --nodeps --raw --output ID-LINK "$disk")
    if [[ $disk_link =~ ^[a-zA-Z0-9._:+-]+$ && /dev/disk/by-id/$disk_link -ef $disk ]]; then
        boot_disk=/dev/disk/by-id/$disk_link
    fi
    boot_config="
  boot.loader.grub.enable = true;
  boot.loader.grub.device = \"$boot_disk\";"
fi

system_uuid=''
efi_id=''
filesystem_config=''
if [[ ${recovery_offline:-no} == yes ]]; then
    prepare_offline_recovery
fi

root=$(mktemp -d /mnt/nexos.XXXXXXXX)
cleanup() {
    local result=$?
    trap - EXIT
    if mountpoint -q "$root"; then
        umount -R "$root" || result=1
    fi
    rmdir "$root" || result=1
    if [[ ${recovery_selected:-} == yes ]]; then
        cleanup_recovery || result=1
    fi
    if (( result != 0 )); then
        printf 'Installation failed. Review the command output above.\n' >&2
    fi
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

disks=$(available_disks)
jq -e --arg disk "$disk" --argjson id "$disk_id" \
    'any(.[]; .path == $disk and ."disk-seq" == $id)' <<< "$disks" >/dev/null ||
    fail 'The selected disk changed or is in use. Start the installer again.'

printf '\nPreparing %s…\n' "$disk"
if (( uefi )); then
    sfdisk --lock=yes --wipe always --wipe-partitions always "$disk" <<'EOF'
label: gpt
size=1GiB, type=uefi, name=NEXOS_EFI
type=linux, name=NEXOS_ROOT
EOF
else
    sfdisk --lock=yes --wipe always --wipe-partitions always "$disk" <<'EOF'
label: gpt
size=2MiB, type=21686148-6449-6E6F-744E-656564454649, name=NEXOS_BIOS
type=linux, name=NEXOS_ROOT
EOF
fi
udevadm settle
[[ $(<"/sys/class/block/${disk##*/}/diskseq") == "$disk_id" ]] ||
    fail 'The selected disk changed while it was being prepared.'
parts=$(lsblk --noheadings --paths --raw --output PATH,PARTLABEL "$disk")
system_partition=$(awk '$2 == "NEXOS_ROOT" { print $1 }' <<< "$parts")
[[ -b $system_partition ]] || fail 'Could not find the new system partition.'
system_format=(-q)
if [[ -n $system_uuid ]]; then
    system_format+=(-U "$system_uuid")
fi
mkfs.ext4 "${system_format[@]}" "$system_partition"
mount -t ext4 "$system_partition" "$root"
if (( uefi )); then
    efi_partition=$(awk '$2 == "NEXOS_EFI" { print $1 }' <<< "$parts")
    [[ -b $efi_partition ]] || fail 'Could not find the new EFI partition.'
    efi_format=(-F 32)
    if [[ -n $efi_id ]]; then
        efi_format+=(-i "$efi_id")
    fi
    mkfs.fat "${efi_format[@]}" "$efi_partition"
    mkdir "$root/boot"
    mount -t vfat "$efi_partition" "$root/boot"
fi
udevadm settle

if [[ ${recovery_offline:-no} != yes ]]; then
    nixos-generate-config --root "$root"
    detect-graphics --nix "$root/etc/nixos/hardware-graphics.nix" \
        --json "$root/etc/nixos/hardware-graphics.json"
    write_host_configuration "$root/etc/nixos"
fi

printf '\nInstalling %s…\n' "$edition"
if [[ ${recovery_selected:-} == yes ]]; then
    install_recovery_system "$root"
else
    nexos-install-system "$root"
fi
printf '%s:%s\n' "$username" "$password_hash" |
    nixos-enter --root "$root" --command '/nix/var/nix/profiles/system/sw/bin/chpasswd -e'
unset password_hash

recovery_pending=no
if [[ ${recovery_selected:-} == yes ]]; then
    printf '\nRestoring the selected point for %s…\n' "$username"
    if apply_recovery_account "$root" "$username"; then
        :
    else
        recovery_result=$?
        recovery_pending=yes
        if (( recovery_result == 3 )); then
            printf 'Settings and selected files were restored. Pinned Nix apps still need a connection to finish.\n'
        fi
        if [[ -x $root/etc/nexos-recovery/retry ]]; then
            printf 'NexOS is installed. To retry recovery after boot, sign in as %s and run /etc/nexos-recovery/retry.\n' "$username" >&2
        else
            printf 'NexOS is installed. Recovery did not finish. Save your point ID %s and reconnect the repository after boot.\n' "$recovery_point" >&2
        fi
    fi
fi
umount -R "$root"
rmdir "$root"
if [[ ${recovery_selected:-} == yes ]]; then
    cleanup_recovery
fi
trap - EXIT
if [[ $recovery_pending == yes ]]; then
    exit 2
fi
if [[ ${recovery_selected:-} == yes ]]; then
    printf '\nRecovery complete. Reboot and remove the installation media.\n'
    exit 0
fi
printf '\nInstallation complete. Reboot and remove the installation media.\n'
