{ config, lib, ... }:

let
  graphical = config.services.desktopManager.plasma6.enable;
  nes = lib.hasSuffix "-nes" config.nexos.flavor;
  wallpaper = config.nexos.wallpaper or null;
in
{
  imports = [ ./live-boot.nix ];

  boot.kernelParams = [
    "console=tty0"
    "console=ttyS0,115200n8"
  ];

  isoImage.edition = "nexos-${config.nexos.flavor}";
  isoImage.volumeID = "NEXOS_${lib.toUpper (builtins.replaceStrings [ "-" ] [ "_" ] config.nexos.flavor)}";
  isoImage.squashfsCompression = "zstd -Xcompression-level 6";

  environment.etc."nexos/install/nexos.nix".source = ../nexos.nix;
  environment.etc."nexos/install/edition.nix".text = ''
    {
      imports = [
        ./nexos.nix
        ${lib.optionalString graphical "./plasma.nix"}
        ${lib.optionalString nes "./server-nes.nix"}
        ${lib.optionalString (nes && graphical) "./desktop-nes.nix"}
      ];
      ${lib.optionalString (!nes && graphical) ''nexos.flavor = "desktop";''}
      ${lib.optionalString (wallpaper != null) "nexos.wallpaper = ./wallpaper.png;"}
    }
  '';
  environment.etc."nexos/install/server-nes.nix" = lib.mkIf nes {
    source = ./server-nes.nix;
  };
  environment.etc."nexos/install/desktop-nes.nix" = lib.mkIf (nes && graphical) {
    source = ./desktop-nes.nix;
  };
  environment.etc."nexos/install/wallpaper.png" = lib.mkIf (wallpaper != null) {
    source = wallpaper;
  };
}
