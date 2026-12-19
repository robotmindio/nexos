{
  description = "NexOS live images and installable flavors";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      installer = "${nixpkgs}/nixos/modules/installer/cd-dvd";
      live = edition: graphical: nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          self.nixosModules.${edition}
          ./profiles/live-iso.nix
        ] ++ (if graphical then [
          "${installer}/installation-cd-graphical-calamares.nix"
          ./profiles/live-install.nix
          ./profiles/live-plasma.nix
        ] else [
          "${installer}/installation-cd-minimal.nix"
          ./profiles/live-install-console.nix
        ]);
      };
      server = live "server" false;
      desktop = live "desktop" true;
      serverNes = live "server-nes" false;
      desktopNes = live "desktop-nes" true;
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
        updates = ./profiles/updates.nix;

        # Keep module imports in existing installations valid.
        base = self.nixosModules.server;
        plasma = self.nixosModules.desktop;
        personal-server = self.nixosModules.server-nes;
        personal-workstation = self.nixosModules.desktop-nes;
      };

      nixosConfigurations = {
        nexos = server;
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
        local-workspace = nixpkgs.legacyPackages.${system}.rustPlatform.buildRustPackage {
          pname = "nexos-local-runtime";
          version = "0.1.0";
          src = ./runtime;
          cargoLock.lockFile = ./runtime/Cargo.lock;
        };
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
