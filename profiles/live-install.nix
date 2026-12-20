{ config, lib, pkgs, ... }:

let
  edition = {
    server = "base";
    desktop = "plasma";
  }.${config.nexos.flavor} or config.nexos.flavor;
  release = "github:robotmindio/nexos/stable";
  recovery = pkgs.callPackage ./recovery-package.nix { };
  recoveryEngine = lib.getExe' recovery "nexos-recovery";
  connection = builtins.readFile ../scripts/restore-nexos-connection.sh;
  retryRecovery = pkgs.writeShellApplication {
    name = "nexos-retry-recovery";
    runtimeInputs = with pkgs; [ coreutils jq ];
    text = ''
      recoveryEngine=${recoveryEngine}
    '' + connection + builtins.readFile ../scripts/restore-nexos-retry.sh;
  };
  restoreNexos = pkgs.writeShellApplication {
    name = "restore-nexos";
    runtimeInputs = with pkgs; [
      config.nix.package
      coreutils
      dosfstools
      e2fsprogs
      findutils
      gitMinimal
      glibc.bin
      gnugrep
      jq
      openssl
      util-linux
    ];
    text = ''
      recoveryEngine=${recoveryEngine}
      recoveryRetry=${retryRecovery}
      recoveryTimeZones=${pkgs.tzdata}/share/zoneinfo
      recoveryLocales=${pkgs.glibcLocales}/lib/locale/locale-archive
      recoveryKeyMaps=${pkgs.kbd}/share/keymaps
    '' + connection + builtins.readFile ../scripts/restore-nexos.sh + builtins.readFile ../scripts/install-console.sh;
  };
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
    restoreNexos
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

  services.getty.helpLine = lib.mkAfter ''
    Run sudo restore-nexos to install from a recovery point.
  '';
}
