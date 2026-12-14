#!/usr/bin/env bash
set -euo pipefail

export NIX_CONFIG='experimental-features = nix-command flakes'
seed=/sys/firmware/qemu_fw_cfg/by_name/opt/nexos

if [[ -n $(wipefs --no-act --noheadings /dev/vda) ]]; then
    printf 'The installation disk already has signatures.\n' >&2
    exit 1
fi

parted --script /dev/vda mklabel msdos mkpart primary ext4 1MiB 100%
udevadm settle
mkfs.ext4 -q /dev/vda1
mount /dev/vda1 /mnt
nixos-generate-config --root /mnt
install -m 0644 "$seed/config/raw" /mnt/etc/nixos/configuration.nix

cat > /mnt/etc/nixos/flake.nix <<'EOF'
{
  inputs.nexos.url = "github:robotmindio/nexos/stable";
  inputs.nixpkgs.follows = "nexos/nixpkgs";

  outputs = { nexos, nixpkgs, ... }: {
    nixosConfigurations.nexos = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [ nexos.nixosModules.plasma nexos.nixosModules.updates ./configuration.nix ];
    };
  };
}
EOF

nix flake lock --log-format raw path:/mnt/etc/nixos
nixos-install --root /mnt --flake path:/mnt/etc/nixos#nexos --no-update-lock-file \
    --no-root-passwd --no-channel-copy --log-format raw
{ printf 'nexos:'; cat "$seed/password/raw"; } |
    nixos-enter --root /mnt --command '/nix/var/nix/profiles/system/sw/bin/chpasswd -e'
sync
