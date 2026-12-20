{ config, lib, pkgs, ... }:

let
  recordsBackups = config.systemd.user.services ? nexos-personal-backup;
  appimageActions = pkgs.writeShellApplication {
    name = "nexos-appimage";
    meta.mainProgram = "nexos-appimage";
    runtimeInputs = [
      config.programs.appimage.package
      pkgs.kdePackages.kdialog
      pkgs.python3
    ] ++ lib.optional recordsBackups config.systemd.package;
    runtimeEnv.NEXOS_APPIMAGE_BACKUPS = if recordsBackups then "1" else "0";
    text = ''
      exec python3 ${./nexos-appimage.py} "$@"
    '';
  };

  dolphinMenu = pkgs.writeTextFile {
    name = "nexos-appimage-menu";
    destination = "/share/kio/servicemenus/nexos-appimage.desktop";
    text = ''
      [Desktop Entry]
      Type=Service
      MimeType=application/vnd.appimage;application/x-iso9660-appimage;
      X-KDE-Protocols=file
      X-KDE-RequiredNumberOfUrls=1
      X-KDE-Priority=TopLevel
      Actions=runAppImage;addAppImage;

      [Desktop Action runAppImage]
      Name=Run AppImage
      Icon=system-run
      Exec=${lib.getExe appimageActions} run %f

      [Desktop Action addAppImage]
      Name=Add AppImage to Launcher
      Icon=application-x-executable
      Exec=${lib.getExe appimageActions} add %f
    '';
  };
in
{
  environment.systemPackages = lib.mkIf config.programs.appimage.enable [
    appimageActions
    dolphinMenu
  ];
}
