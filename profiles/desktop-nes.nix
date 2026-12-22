{ config, pkgs, ... }:

let
  inherit (config.services.xserver) xkb;
in
{
  nexos.flavor = "desktop-nes";
  environment.systemPackages = [ pkgs.keepassxc ];

  environment.etc."xdg/kxkbrc".text = ''
    [Layout]
    Use=true
    Model=${xkb.model}
    LayoutList=${xkb.layout}
    VariantList=${xkb.variant}
    ResetOldOptions=true
    Options=${xkb.options}
  '';
}
