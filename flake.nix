{
  description = "NexOS live images and installable flavors";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      installerModules = "${nixpkgs}/nixos/modules/installer/cd-dvd";
      liveModules = edition: graphical: [
        self.nixosModules.${edition}
        ./profiles/live-iso.nix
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

      packages.${system} = rec {
        nexos-recovery = nixpkgs.legacyPackages.${system}.callPackage ./profiles/recovery-package.nix { };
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
      };
    };
}
