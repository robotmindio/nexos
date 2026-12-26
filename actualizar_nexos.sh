#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
export NEXOS_UPDATE_ROOT="$script_dir"

exec nix --extra-experimental-features 'nix-command flakes' \
  shell --impure --no-update-lock-file --expr '
    let
      flake = builtins.getFlake (builtins.getEnv "NEXOS_UPDATE_ROOT");
      pkgs = import flake.inputs.nixpkgs { system = builtins.currentSystem; };
    in pkgs.buildEnv {
      name = "nexos-package-update-tools";
      paths = [ pkgs.python3 pkgs.git pkgs.gh ];
    }
  ' --command python3 "$script_dir/actualizar_nexos.py" "$@"
