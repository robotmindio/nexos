{ self, nixpkgs, system }:
let
  pkgs = nixpkgs.legacyPackages.${system};
  disabled = (nixpkgs.lib.nixosSystem {
    inherit system;
    modules = [ self.nixosModules.server self.nixosModules.updates { system.stateVersion = "26.05"; } ];
  }).config;
in
assert !disabled.nexos.incidents.enable;
assert !(builtins.hasAttr "nexos-incident-collector" disabled.systemd.services);
assert !(builtins.hasAttr "nexos-incident-collector" disabled.systemd.timers);
pkgs.testers.runNixOSTest {
  name = "nexos-local-incidents-rotation";
  node.pkgsReadOnly = false;
  nodes.machine = { lib, pkgs, ... }: {
    imports = [ self.nixosModules.server self.nixosModules.updates ];
    networking.hostName = "machine";
    virtualisation.memorySize = 1024;
    nexos.incidents.enable = true;
    services.journald.settings.Journal.Storage = "persistent";
    users.users.incident-reader = { isNormalUser = true; };
    environment.systemPackages = [ pkgs.jq pkgs.util-linux ];
    # The test starts the real service on demand. Keep the true installed
    # timer active but outside the short, deterministic rotation exercise.
    systemd.timers.nexos-incident-collector.timerConfig.OnBootSec = lib.mkForce "2h";
    systemd.timers.nexos-incident-collector.timerConfig.OnUnitInactiveSec = lib.mkForce "2h";
  };
  testScript = ''
    import json
    import shlex

    machine.start()
    machine.wait_for_unit("multi-user.target")
    machine.wait_for_unit("nexos-incident-collector.timer")
    machine.succeed("test $(systemctl show -p PrivateNetwork --value nexos-incident-collector.service) = yes")

    state_path = "/var/lib/nexos-incidents/state.json"
    run = "systemctl reset-failed nexos-incident-collector.service; systemctl start nexos-incident-collector.service"
    def read_state():
        return json.loads(machine.succeed("cat " + state_path))
    def has_scope(scope):
        return any(r["kind"] == "storage_io" and r["scope"] == scope for r in read_state()["records"])

    # Only synthetic kernel messages in this disposable VM. No host/user
    # journal is mounted or sent anywhere.
    machine.succeed("printf '%s\\n' '<3>Buffer I/O error on dev nvme999p9 NEXOS_VM_PRIVATE_A' > /dev/kmsg")
    machine.wait_until_succeeds("journalctl --no-pager -k -o cat | grep -F 'NEXOS_VM_PRIVATE_A'")
    machine.wait_until_succeeds(run + " && jq -e '.records | any(.kind == \"storage_io\" and .scope == \"nvme\")' " + state_path)
    assert has_scope("nvme")
    old = read_state()
    old_cursor = old["cursor"]
    assert old_cursor and old["journal_blocker"] is None
    machine.succeed("test $(stat -c '%u:%a' /var/lib/nexos-incidents) = 0:700")
    machine.succeed("test $(stat -c '%u:%a' " + state_path + ") = 0:600")
    machine.fail("runuser -u incident-reader -- cat " + state_path)
    machine.fail("grep -F 'NEXOS_VM_PRIVATE_A' " + state_path)

    # Actual journald rotation and vacuum in the disposable VM. The original
    # exact cursor must have disappeared before asserting recovery behavior.
    machine.succeed("journalctl --sync && journalctl --rotate && journalctl --vacuum-size=1K")
    machine.fail("journalctl --no-pager --quiet -o json --output-fields=__CURSOR | jq -r .__CURSOR | grep -Fx -- " + shlex.quote(old_cursor))
    machine.succeed("printf '%s\\n' '<3>Buffer I/O error on dev mmcblk999p1 NEXOS_VM_PRIVATE_B' > /dev/kmsg")
    machine.wait_until_succeeds("journalctl --no-pager -k -o cat | grep -F 'NEXOS_VM_PRIVATE_B'")

    machine.fail(run)
    gap = read_state()
    assert gap["cursor"] == old_cursor, gap
    assert gap["journal_blocker"] == "cursor-gap", gap
    assert gap["records"] == old["records"], gap
    machine.succeed("nexos-collect-incidents --reset-journal-gap " + shlex.quote(old_cursor))
    reset = read_state()
    assert reset["cursor"] is None
    assert reset["records"] == old["records"]
    assert reset["journal_gap_resets"] == 1
    machine.wait_until_succeeds(run + " && jq -e '.records | any(.kind == \"storage_io\" and .scope == \"mmc\")' " + state_path)
    resumed = read_state()
    assert resumed["cursor"] != old_cursor and resumed["journal_gap_resets"] == 1
    assert resumed["journal_blocker"] is None
    assert has_scope("nvme") and has_scope("mmc")
    machine.fail("grep -F 'NEXOS_VM_PRIVATE_' " + state_path)
  '';
}
