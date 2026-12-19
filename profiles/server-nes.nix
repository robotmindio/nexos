{ lib, pkgs, ... }:

{
  nexos.flavor = lib.mkDefault "server-nes";
  environment.systemPackages = [ pkgs.emacs-nox ];
  services.tailscale.enable = lib.mkDefault true;
}
