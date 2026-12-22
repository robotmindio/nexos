{ config, lib, pkgs, ... }:

let
  inherit (config.services.xserver) xkb;
in
{
  nexos.flavor = lib.mkDefault "server-nes";
  environment.systemPackages = with pkgs; [
    bat
    delta
    direnv
    emacs-nox
    eza
    fd
    fzf
    lazygit
    ripgrep
    starship
    zoxide
  ];
  services.tailscale.enable = lib.mkDefault true;

  services.xserver.xkb = {
    layout = lib.mkDefault "us";
    variant = lib.mkDefault (if xkb.layout == "us" then "dvorak" else "");
    options = lib.mkDefault "ctrl:nocaps";
  };

  # Use the NixOS XKB converter while allowing a host console keymap to override the default.
  console.keyMap = lib.mkDefault (pkgs.runCommand "nexos-nes-console-keymap" { } ''
    ${pkgs.buildPackages.ckbcomp}/bin/ckbcomp \
      -I${lib.escapeShellArg xkb.dir} \
      -model ${lib.escapeShellArg xkb.model} -layout ${lib.escapeShellArg xkb.layout} \
      -variant ${lib.escapeShellArg xkb.variant} -option ${lib.escapeShellArg xkb.options} > "$out"
  '');
}
