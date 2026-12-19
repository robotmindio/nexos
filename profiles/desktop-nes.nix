{ config, ... }:

let
  inherit (config.services.xserver) xkb;
in
{
  nexos.flavor = "desktop-nes";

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
