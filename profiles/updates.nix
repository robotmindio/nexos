{ config, lib, pkgs, nexosReleaseRevision ? null, ... }:

let
  graphical = config.services.desktopManager.plasma6.enable;
  cache = builtins.fromJSON (builtins.readFile ../release-cache.json);
  nexosSystemBackup = pkgs.writeShellApplication {
    name = "nexos-system-backup";
    runtimeInputs = [ pkgs.python3 config.nix.package config.systemd.package ];
    text = ''
      exec python3 ${../scripts/nexos-system-backup.py} "$@"
    '';
  };
  nexosRecovery = pkgs.callPackage ./recovery-package.nix {
    nix = config.nix.package;
  };
  prepareGraphics = pkgs.callPackage ./graphics-package.nix {
    nix = config.nix.package;
  };
  updateNexos = pkgs.writeShellApplication {
    name = "update-nexos";
    runtimeInputs = [ config.nix.package pkgs.nixos-rebuild-ng pkgs.coreutils pkgs.diffutils pkgs.gnused pkgs.jq pkgs.util-linux ];
    runtimeEnv = {
      NEXOS_SYSTEM_BACKUP = lib.getExe nexosSystemBackup;
      NEXOS_PREPARE_GRAPHICS = lib.getExe prepareGraphics;
    };
    text = builtins.readFile ../scripts/update-nexos.sh;
  };
  nexosFlavor = pkgs.writeShellApplication {
    name = "nexos-flavor";
    runtimeInputs = [ config.nix.package pkgs.nixos-rebuild-ng pkgs.coreutils pkgs.diffutils pkgs.gnused pkgs.util-linux ];
    runtimeEnv.NEXOS_SYSTEM_BACKUP = lib.getExe nexosSystemBackup;
    text = builtins.readFile ../scripts/nexos-flavor.sh;
  };
  startUpdate = pkgs.writeShellScriptBin "nexos-check-for-updates" ''
    if [ "$#" -ne 0 ]; then
      exit 1
    fi
    exec ${lib.getExe' config.systemd.package "systemctl"} start update-nexos.service
  '';
  settings = pkgs.kdePackages.callPackage ./flavor-settings {
    inherit nexosFlavor startUpdate nexosSystemBackup nexosRecovery;
  };
  policy = pkgs.writeTextDir "share/polkit-1/actions/io.robotmind.nexos.flavor.policy" ''
    <?xml version="1.0" encoding="UTF-8"?>
    <policyconfig>
      <action id="io.robotmind.nexos.flavor">
        <description>Change the NexOS flavor</description>
        <message>Administrator authentication is required to change the NexOS flavor.</message>
        <icon_name>preferences-system</icon_name>
        <defaults>
          <allow_any>no</allow_any>
          <allow_inactive>no</allow_inactive>
          <allow_active>auth_admin</allow_active>
        </defaults>
        <annotate key="org.freedesktop.policykit.exec.path">${lib.getExe nexosFlavor}</annotate>
      </action>
      <action id="io.robotmind.nexos.update">
        <description>Check for and apply NexOS updates</description>
        <message>Administrator authentication is required to update NexOS.</message>
        <icon_name>system-software-update</icon_name>
        <defaults>
          <allow_any>no</allow_any>
          <allow_inactive>no</allow_inactive>
          <allow_active>auth_admin</allow_active>
        </defaults>
        <annotate key="org.freedesktop.policykit.exec.path">${lib.getExe startUpdate}</annotate>
      </action>
      <action id="io.robotmind.nexos.system-backup">
        <description>Manage NexOS system backups</description>
        <message>Administrator authentication is required to change system backups.</message>
        <defaults>
          <allow_any>no</allow_any>
          <allow_inactive>no</allow_inactive>
          <allow_active>auth_admin</allow_active>
        </defaults>
        <annotate key="org.freedesktop.policykit.exec.path">${lib.getExe nexosSystemBackup}</annotate>
      </action>
    </policyconfig>
  '';
in
{
  # Append to the normal upstream cache / trust configuration, never disable
  # signature verification. Only public release metadata is installed.
  nix.settings = lib.mkIf (cache != null) {
    extra-substituters = [ cache.url ];
    extra-trusted-public-keys = [ cache.publicKey ];
  };

  environment.systemPackages = [
    updateNexos
    nexosFlavor
    nexosSystemBackup
    nexosRecovery
  ] ++ lib.optionals graphical [ settings policy startUpdate ];

  # Installed desktops need the same launcher as the live installer. NixOS
  # makes the setuid pkexec wrapper opt-in independently of the polkit daemon.
  security.polkit = lib.mkIf graphical {
    enable = true;
    enablePkexecWrapper = true;
  };

  environment.etc."nexos-recovery-system.json".text = builtins.toJSON {
    revision = nexosReleaseRevision;
    inherit (config.time) timeZone;
    inherit (config.i18n) defaultLocale;
    keyMap =
      let keyMap = config.console.keyMap;
      in if builtins.isString keyMap && builtins.match "[A-Za-z0-9_.+-]+" keyMap != null
      then keyMap else null;
  };

  systemd.services.nexos-system-backup = {
    description = "Record the NexOS system configuration";
    unitConfig.ConditionPathExists = "/etc/nixos/flake.lock";
    # Activation must not wait for this opportunistic scan to finish. Retain
    # stop/start-on-change to replace even an activating old oneshot unit
    # with the new command on upgrades from releases that block on the lock.
    restartIfChanged = true;
    stopIfChanged = true;
    serviceConfig = {
      Type = "exec";
      ExecStart = "${lib.getExe nexosSystemBackup} scan";
      Nice = 10;
      IOSchedulingClass = "idle";
    };
  };
  systemd.timers.nexos-system-backup = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnBootSec = "2min";
      OnUnitInactiveSec = "15min";
    };
  };

  systemd.user.services.nexos-personal-backup = {
    description = "Record personal NexOS settings";
    unitConfig.ConditionUser = "!root";
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${lib.getExe' nexosRecovery "nexos-personal-backup"} scan";
      Nice = 10;
      IOSchedulingClass = "idle";
    };
  };
  systemd.user.timers.nexos-personal-backup = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnStartupSec = "2min";
      OnUnitInactiveSec = "10min";
    };
  };
  systemd.user.services.nexos-personal-data-backup = {
    description = "Back up selected personal files";
    unitConfig.ConditionUser = "!root";
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${lib.getExe' nexosRecovery "nexos-personal-backup"} backup-data";
      Nice = 10;
      IOSchedulingClass = "idle";
    };
  };
  systemd.user.timers.nexos-personal-data-backup = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = "daily";
      RandomizedDelaySec = "30min";
      Persistent = true;
    };
  };

  systemd.user.services.nexos-recovery = {
    description = "Protect this NexOS account in its recovery repository";
    unitConfig.ConditionUser = "!root";
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${lib.getExe nexosRecovery} backup";
      Nice = 10;
      IOSchedulingClass = "idle";
    };
  };

  systemd.user.timers.nexos-recovery = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = "daily";
      RandomizedDelaySec = "30min";
      Persistent = true;
    };
  };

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
