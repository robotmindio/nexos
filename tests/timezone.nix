{ self, nixpkgs, system }:
let
  pkgs = nixpkgs.legacyPackages.${system};
  common = { ... }: {
    imports = [ self.nixosModules.server ];
    nexos.initialTimeZone = "Asia/Makassar";
    virtualisation.memorySize = 1024;
  };
in
pkgs.testers.runNixOSTest {
  name = "nexos-mutable-timezone";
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
  testScript = ''
    def check_zone(machine, zone):
        machine.succeed(f"test $(timedatectl show --property=Timezone --value) = {zone}")
        machine.succeed(f"test $(readlink /etc/localtime) = /etc/zoneinfo/{zone}")

    mutable.start()
    mutable.wait_for_unit("multi-user.target")
    check_zone(mutable, "Asia/Makassar")
    mutable.succeed("timedatectl set-timezone Asia/Jakarta")
    check_zone(mutable, "Asia/Jakarta")
    mutable.succeed("/run/current-system/bin/switch-to-configuration test")
    check_zone(mutable, "Asia/Jakarta")
    mutable.reboot()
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
  '';
}
