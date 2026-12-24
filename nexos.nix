{ config, lib, pkgs, ... }:

{
  options.nexos = {
    flavor = lib.mkOption {
      type = lib.types.enum [ "server" "desktop" "server-nes" "desktop-nes" ];
      default = "server";
      description = "The installed NexOS flavor.";
    };
    flavorName = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      default = {
        server = "NexOS Server";
        desktop = "NexOS Desktop";
        server-nes = "NexOS Server Nes Flavor";
        desktop-nes = "NexOS Desktop Nes Flavor";
      }.${config.nexos.flavor};
      description = "The display name of the installed NexOS flavor.";
    };
  };

  config = {
    networking.hostName = lib.mkDefault "nexos";

    environment.systemPackages = [
      pkgs.git
      pkgs.pciutils
    ];

    boot.zfs.forceImportRoot = false;
    programs.appimage.enable = true;
    programs.zsh.enable = lib.mkDefault true;
    # Prefer Zsh over the NixOS Bash default while allowing machine overrides.
    users.defaultUserShell = lib.mkIf config.programs.zsh.enable (lib.mkOverride 900 pkgs.zsh);

    environment.etc."nexos-release".text = ''
      NAME=NexOS
      HOSTNAME=${config.networking.hostName}
      FLAVOR=${config.nexos.flavor}
      FLAVOR_NAME=${lib.escapeShellArg config.nexos.flavorName}
    '';
  };
}
