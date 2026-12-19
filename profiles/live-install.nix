{ config, pkgs, ... }:

let
  edition = {
    server = "base";
    desktop = "plasma";
  }.${config.nexos.flavor} or config.nexos.flavor;
  release = "github:robotmindio/nexos/stable";
  installedFlake = pkgs.writeText "nexos-install-flake.nix" ''
    {
      inputs.nexos.url = "${release}";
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
      name = "nexos-check-release";
      text = ''
        nix eval --refresh --raw '${release}#nixosModules.${edition}' --apply builtins.typeOf >/dev/null
      '';
    })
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
