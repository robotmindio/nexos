{ self, nixpkgs, system }:
let
  pkgs = nixpkgs.legacyPackages.${system};
  common = { ... }: {
    imports = [ self.nixosModules.server ];
    nexos.initialTimeZone = "Asia/Makassar";
    virtualisation.memorySize = 1024;
    # The test harness disables the switch command for otherwise simple guests.
    system.switch.enable = true;
  };
in
pkgs.testers.runNixOSTest {
  name = "nexos-mutable-timezone";
  # Evaluate the same package overlays as real installations.
  node.pkgsReadOnly = false;
  nodes.mutable = { ... }: {
    imports = [ common ];
    networking.hostName = "mutable";
  };
  nodes.fixed = { lib, ... }: {
    imports = [ common ];
    networking.hostName = "fixed";
    time.timeZone = "Asia/Makassar";
    # Model a deliberate migration from the existing generated declaration.
    specialisation.mutable.configuration.time.timeZone = lib.mkForce null;
  };
  nodes.restored = { ... }: {
    imports = [ self.nixosModules.server ];
    networking.hostName = "restored";
    system.switch.enable = true;
    virtualisation.memorySize = 1024;
    # Exact standard mechanism used by the generated recovery-settings module.
    systemd.tmpfiles.rules = [ "L /etc/localtime - - - - /etc/zoneinfo/Asia/Makassar" ];
  };
  testScript = ''
    def check_zone(machine, zone):
        machine.succeed(f"test $(timedatectl show --property=Timezone --value) = {zone}")
        machine.succeed(f"test $(readlink /etc/localtime) = /etc/zoneinfo/{zone}")

    mutable.start(allow_reboot=True)
    mutable.wait_for_unit("multi-user.target")
    check_zone(mutable, "Asia/Makassar")
    mutable.succeed("timedatectl set-timezone Asia/Jakarta")
    check_zone(mutable, "Asia/Jakarta")
    mutable.succeed("/run/current-system/bin/switch-to-configuration test")
    check_zone(mutable, "Asia/Jakarta")
    boot_id = mutable.succeed("cat /proc/sys/kernel/random/boot_id").strip()
    mutable.reboot()
    assert mutable.succeed("cat /proc/sys/kernel/random/boot_id").strip() != boot_id
    mutable.wait_for_unit("multi-user.target")
    check_zone(mutable, "Asia/Jakarta")

    fixed.start()
    fixed.wait_for_unit("multi-user.target")
    fixed.succeed("test $(timedatectl show --property=Timezone --value) = Asia/Makassar")
    fixed.fail("timedatectl set-timezone Asia/Jakarta")
    fixed.succeed("/run/current-system/specialisation/mutable/bin/switch-to-configuration test")
    check_zone(fixed, "Asia/Makassar")
    fixed.succeed("timedatectl set-timezone Asia/Jakarta")
    check_zone(fixed, "Asia/Jakarta")

    restored.start(allow_reboot=True)
    restored.wait_for_unit("multi-user.target")
    check_zone(restored, "Asia/Makassar")
    restored.succeed("timedatectl set-timezone Asia/Jakarta")
    check_zone(restored, "Asia/Jakarta")
    restored.succeed("/run/current-system/bin/switch-to-configuration test")
    boot_id = restored.succeed("cat /proc/sys/kernel/random/boot_id").strip()
    restored.reboot()
    assert restored.succeed("cat /proc/sys/kernel/random/boot_id").strip() != boot_id
    restored.wait_for_unit("multi-user.target")
    check_zone(restored, "Asia/Jakarta")
  '';
}
