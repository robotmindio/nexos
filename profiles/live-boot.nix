{ config, lib, pkgs, ... }:

let
  name = config.nexos.flavorName;
  menuTitle = if config.specialisation == { } then name else "NexOS Installer";
  fonts = "${pkgs.dejavu_fonts}/share/fonts/truetype";
in
{
  system.nixos.distroName = "NexOS";

  isoImage = {
    prependToMenuLabel = "Start ";
    appendToMenuLabel = "";
    configurationName = lib.removePrefix "NexOS " name;

    grubTheme = pkgs.runCommand "nexos-grub-theme" {
      nativeBuildInputs = [ pkgs.grub2_efi pkgs.imagemagick ];
    } ''
      install -Dm644 ${./live-boot-theme.txt} "$out/theme.txt"
      grub-mkfont -s 44 -o "$out/title.pf2" ${fonts}/DejaVuSans-Bold.ttf
      grub-mkfont -s 19 -o "$out/menu.pf2" ${fonts}/DejaVuSans.ttf
      magick -size 1x1 xc:'#173747' "PNG24:$out/selection_c.png"
    '';

    splashImage = pkgs.runCommand "nexos-bios-background.png" {
      nativeBuildInputs = [ pkgs.imagemagick ];
    } ''
      magick -size 800x600 gradient:'#17283b-#0b1421' "PNG24:$out"
    '';

    syslinuxTheme = ''
      MENU TITLE ${menuTitle}
      MENU RESOLUTION 800 600
      MENU CLEAR
      MENU WIDTH 64
      MENU MARGIN 2
      MENU HSHIFT 17
      MENU VSHIFT 13
      MENU ROWS 6
      MENU TIMEOUTROW -3
      MENU TABMSGROW -2
      MENU CMDLINEROW -4
      MENU HELPMSGROW -1
      MENU HELPMSGENDROW -1

      MENU COLOR SCREEN      37;40 #ffeaf0f6 #00000000 none
      MENU COLOR BORDER      30;40 #00000000 #00000000 none
      MENU COLOR TITLE       1;37;40 #fff5f8fc #00000000 none
      MENU COLOR UNSEL       37;40 #ffc0cedb #00000000 none
      MENU COLOR SEL         1;37;44 #fff5f8fc #ff234456 none
      MENU COLOR TABMSG      37;40 #ff97adc1 #00000000 none
      MENU COLOR TIMEOUT     1;36;40 #ff96e4dc #00000000 none
      MENU COLOR TIMEOUT_MSG 37;40 #ffb3c3d2 #00000000 none
    '';
  };
}
