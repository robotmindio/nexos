{
  description = "NexOS live images and installable flavors";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      installerModules = "${nixpkgs}/nixos/modules/installer/cd-dvd";
      installedSystem = edition: uefi: nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          self.nixosModules.${edition}
          self.nixosModules.updates
          ({ lib, pkgs, ... }: {
            networking.networkmanager.enable = true;
            boot.loader = if uefi then {
              systemd-boot.enable = true;
              efi.canTouchEfiVariables = true;
            } else {
              grub.enable = true;
              grub.device = "/dev/vda";
            };
            fileSystems = {
              "/" = {
                device = "/dev/disk/by-label/NEXOS_ROOT";
                fsType = "ext4";
              };
            } // lib.optionalAttrs uefi {
              "/boot" = {
                device = "/dev/disk/by-label/NEXOS_EFI";
                fsType = "vfat";
              };
            };
            i18n.glibcLocales = pkgs.glibcLocales;
            nix.settings.experimental-features = [ "nix-command" "flakes" ];
            system.stateVersion = "26.05";
          })
        ];
      };
      installedClosures = nixpkgs.lib.genAttrs [ "server" "desktop" "server-nes" "desktop-nes" ]
        (edition: (installedSystem edition false).config.system.build.toplevel);
      nesEmacsFor = edition: nixpkgs.lib.findFirst
        (p: (p.name or "") == "emacs-nox-with-nes-dotfiles")
        (throw "Missing bundled Emacs in ${edition}")
        (installedSystem edition false).config.environment.systemPackages;
      efiInstaller = (installedSystem "server" true).config.system.build.installBootLoader;
      liveModules = edition: graphical: [
        self.nixosModules.${edition}
        ./profiles/live-iso.nix
        { isoImage.storeContents = [ installedClosures.${edition} efiInstaller ]; }
      ] ++ (if graphical then [
        "${installerModules}/installation-cd-graphical-calamares.nix"
        ./profiles/live-install.nix
        ./profiles/live-plasma.nix
      ] else [
        "${installerModules}/installation-cd-minimal.nix"
        ./profiles/live-install-console.nix
      ]);
      live = edition: graphical: nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = {
          nexosRecoveryMediaRevision = self.rev or "";
          nexosRecoveryMediaSource = self.outPath;
          nexosRecoveryMediaNixpkgsSource = nixpkgs.outPath;
        };
        modules = liveModules edition graphical;
      };
      server = live "server" false;
      desktop = live "desktop" true;
      serverNes = live "server-nes" false;
      desktopNes = live "desktop-nes" true;

      sharedInstallerMedia = { lib, ... }: {
        nixpkgs.hostPlatform = system;
        isoImage.volumeID = lib.mkForce "NEXOS_INSTALLER";
        isoImage.storeContents = builtins.attrValues installedClosures;
      };
      installerFlavor = edition: graphical: {
        inheritParentConfig = false;
        configuration.imports = liveModules edition graphical ++ [ sharedInstallerMedia ];
      };
      unifiedInstaller = server.extendModules {
        modules = [
          sharedInstallerMedia
          ({ lib, ... }: {
            isoImage.edition = lib.mkForce "nexos-installer";
            boot.loader.timeout = lib.mkForce null;
            specialisation = {
              "01-desktop" = installerFlavor "desktop" true;
              "02-server-nes" = installerFlavor "server-nes" false;
              "03-desktop-nes" = installerFlavor "desktop-nes" true;
            };
          })
        ];
      };
    in
    {
      nixosModules = {
        server = ./nexos.nix;
        desktop = {
          imports = [ self.nixosModules.server ./profiles/plasma.nix ];
          nexos.flavor = nixpkgs.lib.mkDefault "desktop";
        };
        server-nes = {
          imports = [ self.nixosModules.server ./profiles/server-nes.nix ];
        };
        desktop-nes = {
          imports = [
            self.nixosModules.server-nes
            self.nixosModules.desktop
            ./profiles/desktop-nes.nix
          ];
        };
        updates = {
          imports = [ ./profiles/updates.nix ];
          _module.args.nexosReleaseRevision = self.rev or null;
        };

        # Keep module imports in existing installations valid.
        base = self.nixosModules.server;
        plasma = self.nixosModules.desktop;
        personal-server = self.nixosModules.server-nes;
        personal-workstation = self.nixosModules.desktop-nes;
      };

      nixosConfigurations = {
        nexos = server;
        nexos-installer = unifiedInstaller;
        nexos-server = server;
        nexos-desktop = desktop;
        nexos-server-nes = serverNes;
        nexos-desktop-nes = desktopNes;
        nexos-console = server;
        nexos-plasma = desktop;
        nexos-personal-server = serverNes;
        nexos-personal-workstation = desktopNes;
      };

      # Check installed compositions: Calamares enables pkexec on live media
      # and would otherwise hide a missing desktop authorization dependency.
      checks.${system} = (import ./tests/first-shell.nix { inherit self nixpkgs system; }) // {
        emacs-clipboard = assert (nesEmacsFor "server-nes").outPath == (nesEmacsFor "desktop-nes").outPath;
          import ./tests/emacs-clipboard.nix { pkgs = nixpkgs.legacyPackages.${system}; emacs = nesEmacsFor "desktop-nes"; };
        mutable-timezone = import ./tests/timezone.nix { inherit self nixpkgs system; };
        python-docs = import ./tests/python-docs.nix { inherit nixpkgs system installedSystem; };
        timezone-desktop-policy =
          let
            lib = nixpkgs.lib;
            rule = ''if (action.id == "org.freedesktop.timedate1.set-timezone" && subject.active && subject.local)'';
            verify = edition:
              let
                host = installedSystem edition false;
                mutable = host.config;
                fixed = (host.extendModules { modules = [{ time.timeZone = "Asia/Makassar"; }]; }).config;
              in lib.assertMsg (
                mutable.time.timeZone == null
                && lib.hasInfix rule mutable.security.polkit.extraConfig
                && !lib.hasInfix rule fixed.security.polkit.extraConfig
              ) "Invalid mutable timezone authorization for ${edition}.";
          in
          assert lib.all verify [ "desktop" "desktop-nes" ];
          nixpkgs.legacyPackages.${system}.runCommand "nexos-timezone-desktop-policy" { } ''
            touch "$out"
          '';
        timezone-installer = nixpkgs.legacyPackages.${system}.runCommand "nexos-timezone-installer" { } ''
          for package in ${desktop.pkgs.calamares-nixos-extensions} ${desktopNes.pkgs.calamares-nixos-extensions}; do
            installer="$package/lib/calamares/modules/nixos/main.py"
            grep -F 'nexos.initialTimeZone = "@@timezone@@";' "$installer"
            if grep -F 'time.timeZone = "@@timezone@@";' "$installer"; then exit 1; fi
          done
          touch "$out"
        '';
        installed-flavor-authorization =
          let
            verify = edition:
              let
                config = (installedSystem edition false).config;
                graphical = config.services.desktopManager.plasma6.enable;
                wrapper = config.security.wrappers.pkexec or { };
              in nixpkgs.lib.assertMsg (
                if graphical then
                  config.security.polkit.enable
                  && config.security.polkit.enablePkexecWrapper
                  && (wrapper.enable or false)
                  && (wrapper.setuid or false)
                  && (wrapper.owner or "") == "root"
                  && (wrapper.group or "") == "root"
                  && toString config.security.wrapperDir == "/run/wrappers/bin"
                else !config.security.polkit.enablePkexecWrapper
              ) "Invalid pkexec authorization configuration for installed NexOS ${edition}.";
          in
          assert nixpkgs.lib.all verify [ "server" "desktop" "server-nes" "desktop-nes" ];
          nixpkgs.legacyPackages.${system}.runCommand "nexos-installed-flavor-authorization" { } ''
            touch "$out"
          '';
      };

      packages.${system} = rec {
        # Publish only downstream outputs; reuse official NixOS builds.
        cache-kwin-desktop = desktop.pkgs.kdePackages.kwin;
        cache-kwin-desktop-nes = desktopNes.pkgs.kdePackages.kwin;
        cache-nes-emacs = nesEmacsFor "desktop-nes";
        update-nexos = (nixpkgs.legacyPackages.${system}.callPackage ./profiles/update-package.nix {
          releaseRevision = self.rev or null;
        }).updateNexos;
        update-nexos-launcher = (nixpkgs.legacyPackages.${system}.callPackage ./profiles/update-package.nix {
          releaseRevision = self.rev or null;
        }).updateLauncher;
        nexos-system-backup = (nixpkgs.legacyPackages.${system}.callPackage ./profiles/update-package.nix { }).nexosSystemBackup;
        nexos-recovery = nixpkgs.legacyPackages.${system}.callPackage ./profiles/recovery-package.nix { };
        nexos-workspaces = nixpkgs.legacyPackages.${system}.callPackage ./profiles/workspaces-runtime.nix { };
        nexos-workspaces-ui = nixpkgs.legacyPackages.${system}.callPackage ./profiles/workspaces-ui {
          workspacesRuntime = nexos-workspaces;
        };
        iso-installer = unifiedInstaller.config.system.build.isoImage;
        iso-server = server.config.system.build.isoImage;
        iso-desktop = desktop.config.system.build.isoImage;
        iso-server-nes = serverNes.config.system.build.isoImage;
        iso-desktop-nes = desktopNes.config.system.build.isoImage;
        iso = iso-server;
        iso-console = iso-server;
        iso-plasma = iso-desktop;
        iso-personal-server = iso-server-nes;
        iso-personal-workstation = iso-desktop-nes;
      } // nixpkgs.lib.optionalAttrs
        (desktop.pkgs.python314.doc.drvPath != nixpkgs.legacyPackages.${system}.python314.doc.drvPath) {
        cache-python314-doc = desktop.pkgs.python314.doc;
      };
    };
}
