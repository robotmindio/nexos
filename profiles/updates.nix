{ config, pkgs, ... }:

let
  updateNexos = pkgs.writeShellApplication {
    name = "update-nexos";
    runtimeInputs = [ config.nix.package pkgs.nixos-rebuild-ng pkgs.coreutils pkgs.diffutils pkgs.jq pkgs.util-linux ];
    text = builtins.readFile ../scripts/update-nexos.sh;
  };
in
{
  environment.systemPackages = [ updateNexos ];

  systemd.services.update-nexos = {
    description = "Apply the current stable NexOS release";
    wants = [ "network-online.target" ];
    after = [ "network-online.target" ];
    restartIfChanged = false;
    unitConfig.ConditionPathExists = "/etc/nixos/flake.lock";
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${updateNexos}/bin/update-nexos";
    };
  };

  systemd.timers.update-nexos = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnBootSec = "5min";
      OnCalendar = "hourly";
      RandomizedDelaySec = "10min";
      Persistent = true;
    };
  };
}
