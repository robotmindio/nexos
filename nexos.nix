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
    # NexOS already supplies system-wide Zsh startup files. Disable only
    # upstream's automatic new-user wizard, not user startup files or the
    # manually invoked zsh-newuser-install function.
    programs.zsh.package = lib.mkDefault (pkgs.zsh.overrideAttrs (old: {
      postInstall = (old.postInstall or "") + ''
        rm "$out/share/zsh/${old.version}/scripts/newuser"
      '';
    }));
    # Use the same package for login shells and the global Zsh configuration.
    users.defaultUserShell = lib.mkIf config.programs.zsh.enable
      (lib.mkOverride 900 config.programs.zsh.package);

    environment.etc."nexos-release".text = ''
      NAME=NexOS
      HOSTNAME=${config.networking.hostName}
      FLAVOR=${config.nexos.flavor}
      FLAVOR_NAME=${lib.escapeShellArg config.nexos.flavorName}
    '';
  };
}
