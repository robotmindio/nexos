{ config, lib, pkgs, ... }:

let
  runtime = pkgs.callPackage ./workspaces-runtime.nix { };
  desktop = pkgs.callPackage ./workspaces-ui { workspacesRuntime = runtime; };
in
{
  environment.systemPackages = [ runtime desktop pkgs.kdePackages.okular ];

  systemd.user.services.nexos-workspaces = {
    description = "Keep track of recent work and scoped NexOS agent tasks";
    wantedBy = [ "default.target" ];
    environment.NEXOS_WORKSPACES_BACKUPS = if config.systemd.user.services ? nexos-recovery then "1" else "0";
    unitConfig.ConditionUser = "!root";
    serviceConfig = {
      ExecStart = lib.getExe' runtime "nexosd";
      RuntimeDirectory = "nexos-workspaces";
      RuntimeDirectoryMode = "0700";
      UMask = "0077";
      NoNewPrivileges = true;
      Restart = "on-failure";
      RestartSec = "3s";
    };
  };
}
