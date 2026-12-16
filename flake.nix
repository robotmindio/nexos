{
  description = "NexOS console and Plasma live images";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      installer = "${nixpkgs}/nixos/modules/installer/cd-dvd";
      console = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          "${installer}/installation-cd-minimal.nix"
          self.nixosModules.base
          ./profiles/live-iso.nix
          ./profiles/live-install-console.nix
        ];
      };
      plasma = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = [
          "${installer}/installation-cd-graphical-calamares.nix"
          self.nixosModules.plasma
          ./profiles/live-iso.nix
          ./profiles/live-install.nix
          ./profiles/live-plasma.nix
        ];
      };
    in
    {
      nixosModules = {
        base = ./nexos.nix;
        plasma = { imports = [ self.nixosModules.base ./profiles/plasma.nix ]; };
        updates = ./profiles/updates.nix;
      };

      nixosConfigurations = {
        nexos = console;
        nexos-console = console;
        nexos-plasma = plasma;
      };

      packages.${system} = {
        iso = self.packages.${system}.iso-console;
        iso-console = console.config.system.build.isoImage;
        iso-plasma = plasma.config.system.build.isoImage;
      };
    };
}
