{ config, lib, pkgs, ... }:

let
  collector = pkgs.writeShellApplication {
    name = "nexos-collect-incidents";
    runtimeInputs = [ pkgs.python3 config.systemd.package ];
    text = ''
      exec python3 ${../scripts/nexos-incidents.py} "$@"
    '';
  };
in
{
  options.nexos.incidents.enable = lib.mkEnableOption "bounded local-only NexOS incident collection";

  config = lib.mkIf config.nexos.incidents.enable {
    environment.systemPackages = [ collector ];

    systemd.services.nexos-incident-collector = {
      description = "Collect local NexOS incident summaries";
      serviceConfig = {
        Type = "oneshot";
        User = "root";
        StateDirectory = "nexos-incidents";
        StateDirectoryMode = "0700";
        UMask = "0077";
        ExecStart = lib.getExe collector;
        TimeoutStartSec = "60s";
        Nice = 10;
        IOSchedulingClass = "idle";
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateNetwork = true;
        RestrictAddressFamilies = [ "AF_UNIX" ];
      };
    };

    systemd.timers.nexos-incident-collector = {
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnBootSec = "2min";
        OnUnitInactiveSec = "5min";
        RandomizedDelaySec = "15s";
      };
    };
  };
}
