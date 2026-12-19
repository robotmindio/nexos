{ pkgs, ... }:

let
  desktopItem = pkgs.makeDesktopItem {
    name = "install-nexos";
    desktopName = "Install NexOS";
    exec = "pkexec calamares";
    icon = "calamares";
    categories = [ "System" ];
  };
in
{
  services.displayManager.autoLogin = {
    enable = true;
    user = "nixos";
  };

  nixpkgs.overlays = [
    (_: prev: {
      calamares-nixos-extensions = prev.calamares-nixos-extensions.overrideAttrs (old: {
        patches = (old.patches or [ ]) ++ [ ./calamares-nexos.patch ];
        postPatch = (old.postPatch or "") + ''
          substituteInPlace config/settings.conf \
            --replace-fail '  - packagechooser' "" \
            --replace-fail '  - notesqml@unfree' "" \
            --replace-fail 'prompt-install: false' 'prompt-install: true'
          substituteInPlace config/modules/users.conf \
            --replace-fail 'setRootPassword: true' 'setRootPassword: false'
          substituteInPlace config/modules/welcome.conf \
            --replace-fail 'showReleaseNotesUrl: true' 'showReleaseNotesUrl: false' \
            --replace-fail 'https://geoip.kde.org/v1/calamares, https://cache.nixos.org/' 'https://github.com/, https://cache.nixos.org/'
          substituteInPlace branding/nixos/branding.desc \
            --replace-fail NixOS NexOS \
            --replace-fail '"''${NAME}"' NexOS
        '';
      });
    })
  ];

  environment.systemPackages = [ desktopItem ];
  system.activationScripts.nexosInstallerDesktop.text = ''
    install -d -o nixos -g users /home/nixos/Desktop
    install -m 0755 -o nixos -g users \
      ${desktopItem}/share/applications/install-nexos.desktop \
      /home/nixos/Desktop/install-nexos.desktop
  '';

  environment.etc."xdg/kwalletrc".text = ''
    [Wallet]
    Enabled=false
  '';

  environment.etc."nexos/install/plasma.nix".source = ./plasma.nix;
  environment.etc."nexos/install/plasma-appimages.nix".source = ./plasma-appimages.nix;
  environment.etc."nexos/install/nexos-appimage.py".source = ./nexos-appimage.py;
}
