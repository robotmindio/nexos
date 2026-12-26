{ config, lib, pkgs, ... }:

let
  startInstaller = pkgs.writeShellScript "start-nexos-installer" ''
    if ! /run/current-system/sw/bin/nexos-check-release; then
      exec ${pkgs.kdePackages.kdialog}/bin/kdialog --error \
        'Could not find this flavor on NexOS stable. Check your connection and the release.'
    fi
    exec pkexec calamares
  '';
  desktopItem = pkgs.makeDesktopItem {
    name = "install-nexos";
    desktopName = "Install NexOS";
    exec = "${startInstaller}";
    icon = "calamares";
    categories = [ "System" ];
  };
  startRecovery = pkgs.writeShellScript "start-nexos-recovery" ''
    exec ${lib.getExe pkgs.kdePackages.konsole} --hold -e \
      /run/wrappers/bin/sudo /run/current-system/sw/bin/restore-nexos
  '';
  recoveryItem = pkgs.makeDesktopItem {
    name = "restore-nexos";
    desktopName = "Restore NexOS";
    exec = "${startRecovery}";
    icon = "document-revert";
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
          # The installer selects an initial zone, not an administrator-managed pin.
          substituteInPlace modules/nixos/main.py \
            --replace-fail '  time.timeZone = "@@timezone@@";' '  nexos.initialTimeZone = "@@timezone@@";'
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
        '' + lib.optionalString (config.nexos.flavor == "desktop-nes") ''
          cat >> config/modules/keyboard.conf <<'EOF'

          useLocale1: true
          guessLayout: false
          EOF
          substituteInPlace modules/nixos/main.py \
            --replace-fail '  console.keyMap = "@@vconsole@@";' '  # The Nes profile derives the console keymap from XKB.'
        '';
      });
    })
  ];

  environment.systemPackages = [ desktopItem recoveryItem ];
  system.activationScripts.nexosInstallerDesktop.text = ''
    install -d -o nixos -g users /home/nixos/Desktop
    install -m 0755 -o nixos -g users \
      ${desktopItem}/share/applications/install-nexos.desktop \
      /home/nixos/Desktop/install-nexos.desktop
    install -m 0755 -o nixos -g users \
      ${recoveryItem}/share/applications/restore-nexos.desktop \
      /home/nixos/Desktop/restore-nexos.desktop
  '';

  environment.etc."xdg/kwalletrc".text = ''
    [Wallet]
    Enabled=false
  '';

  environment.etc."nexos/install/plasma.nix".source = ./plasma.nix;
  environment.etc."nexos/install/firefox.nix".source = ./firefox.nix;
  environment.etc."nexos/install/kwin-pointer-default.patch".source = ./kwin-pointer-default.patch;
  environment.etc."nexos/install/plasma-appimages.nix".source = ./plasma-appimages.nix;
  environment.etc."nexos/install/nexos-appimage.py".source = ./nexos-appimage.py;
}
