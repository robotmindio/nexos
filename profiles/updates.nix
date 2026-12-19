{ config, lib, pkgs, ... }:

let
  graphical = config.services.desktopManager.plasma6.enable;
  updateNexos = pkgs.writeShellApplication {
    name = "update-nexos";
    runtimeInputs = [ config.nix.package pkgs.nixos-rebuild-ng pkgs.coreutils pkgs.diffutils pkgs.gnused pkgs.jq pkgs.util-linux ];
    text = builtins.readFile ../scripts/update-nexos.sh;
  };
  nexosFlavor = pkgs.writeShellApplication {
    name = "nexos-flavor";
    runtimeInputs = [ config.nix.package pkgs.nixos-rebuild-ng pkgs.coreutils pkgs.diffutils pkgs.gnused pkgs.util-linux ];
    text = builtins.readFile ../scripts/nexos-flavor.sh;
  };
  settings = pkgs.kdePackages.callPackage ./flavor-settings { inherit nexosFlavor; };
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
    </policyconfig>
  '';
in
{
  environment.systemPackages = [ updateNexos nexosFlavor ] ++ lib.optionals graphical [ settings policy ];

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
