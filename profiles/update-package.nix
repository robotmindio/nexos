# Shared installed and standalone recovery entry points. An installed updater
# cannot replace its own backup executable before an old validation failure.
{ lib, writeShellApplication, callPackage, nix, systemd, python3,
  nixos-rebuild-ng, coreutils, diffutils, gnused, jq, util-linux }:

rec {
  nexosSystemBackup = writeShellApplication {
    name = "nexos-system-backup";
    runtimeInputs = [ python3 nix systemd ];
    text = ''
      exec python3 ${../scripts/nexos-system-backup.py} "$@"
    '';
  };
  prepareGraphics = callPackage ./graphics-package.nix { inherit nix; };
  updateNexos = writeShellApplication {
    name = "update-nexos";
    runtimeInputs = [ nix nixos-rebuild-ng coreutils diffutils gnused jq util-linux ];
    runtimeEnv = {
      NEXOS_SYSTEM_BACKUP = lib.getExe nexosSystemBackup;
      NEXOS_PREPARE_GRAPHICS = lib.getExe prepareGraphics;
    };
    text = builtins.readFile ../scripts/update-nexos.sh;
  };
}
