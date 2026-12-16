{ config, pkgs, ... }:

let
  edition = if config.services.desktopManager.plasma6.enable then "plasma" else "base";
  installedFlake = pkgs.writeText "nexos-install-flake.nix" ''
    {
      inputs.nexos.url = "github:robotmindio/nexos/stable";
      inputs.nixpkgs.follows = "nexos/nixpkgs";

      outputs = { nexos, nixpkgs, ... }: {
        nixosConfigurations.nexos = nixpkgs.lib.nixosSystem {
          system = "x86_64-linux";
          modules = [
            nexos.nixosModules.${edition}
            nexos.nixosModules.updates
            { nix.settings.experimental-features = [ "nix-command" "flakes" ]; }
            ./configuration.nix
          ];
        };
      };
    }
  '';
in
{
  nix.settings.experimental-features = [ "nix-command" "flakes" ];

  environment.systemPackages = [
    (pkgs.writeShellApplication {
      name = "nexos-install-system";
      text = ''
        root=$1
        shift
        install -m 0644 ${installedFlake} "$root/etc/nixos/flake.nix"
        nix flake lock --log-format raw "path:$root/etc/nixos"
        exec nixos-install --root "$root" --flake "path:$root/etc/nixos#nexos" \
          --no-update-lock-file --no-root-passwd --no-channel-copy "$@"
      '';
    })
  ];
}
