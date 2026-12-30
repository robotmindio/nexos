"""Exercise installer preparation and update routing with isolated command fixtures."""

import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("jq"), "jq is required by the NexOS shell commands")
class GraphicsIntegrationTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "nixos"
        self.config.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.calls = self.root / "calls"
        self.calls.touch()
        self.settings = self.root / "settings"
        self.settings.write_text('{"modern":"595.112.07","legacy":"580.178.04"}\n')
        self.env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "CALLS": str(self.calls),
            "SETTINGS": str(self.settings),
        }

    def command(self, name, body):
        executable = self.bin / name
        executable.write_text("#!/usr/bin/env bash\nset -euo pipefail\n" + body)
        executable.chmod(0o755)
        return executable

    def run_command(self, executable, *args):
        return subprocess.run([executable, *args], env=self.env, capture_output=True, text=True, timeout=15)

    def prepare(self):
        self.command("nix", 'printf "nix %s\n" "$1" >> "$CALLS"\ncat "$SETTINGS"\n')
        return self.command("prepare", """
detect_graphics() {
    if [[ $1 == --probe ]]; then
        printf '%s' "${GPU_PROBE-yes}"
    else
        printf 'detector %s\n' "$*" >> "$CALLS"
        printf '%s\n' '{ }'
    fi
}
""" + (SCRIPTS / "prepare-nexos-graphics.sh").read_text())

    def legacy_hybrid_prepare(self):
        sysfs = self.root / "sys"
        chassis = sysfs / "class/dmi/id/chassis_type"
        chassis.parent.mkdir(parents=True)
        chassis.write_text("10\n", encoding="ascii")
        for address, vendor, device, pci_class, boot in (
            ("0000:00:02.0", "8086", "9b41", "030000", "1"),
            ("0000:01:00.0", "10de", "1d10", "030200", "0"),
        ):
            gpu = sysfs / "bus/pci/devices" / address
            gpu.mkdir(parents=True)
            for attribute, value in (
                ("vendor", f"0x{vendor}"), ("device", f"0x{device}"),
                ("class", f"0x{pci_class}"), ("boot_vga", boot),
            ):
                (gpu / attribute).write_text(value + "\n", encoding="ascii")
        catalog_path = SCRIPTS / "nexos-nvidia-gpus.json"
        catalog = json.loads(catalog_path.read_text())
        self.settings.write_text(json.dumps({
            "modern": catalog["modern"]["version"], "legacy": catalog["legacy"]["version"],
        }))
        arguments = [sys.executable, str(SCRIPTS / "nexos-graphics.py"),
                     "--catalog", str(catalog_path), "--sysfs", str(sysfs)]
        detector = f'detect_graphics() {{ {shlex.join(arguments)} "$@"; }}\n'
        self.command("nix", 'cat "$SETTINGS"\n')
        return self.command("prepare", detector + (SCRIPTS / "prepare-nexos-graphics.sh").read_text())

    def test_prepares_legacy_hybrid_with_real_detector(self):
        prepare = self.legacy_hybrid_prepare()
        flake = self.config / "flake.nix"
        flake.write_text("            ./configuration.nix\n")
        result = self.run_command(prepare, self.config)
        self.assertEqual((result.returncode, result.stdout), (0, "configured\n"), result.stderr)
        self.assertIn("./graphics.nix", flake.read_text())
        graphics = self.config / "graphics.nix"
        generated = graphics.read_text()
        self.assertIn('branch = lib.mkDefault "legacy_580";', generated)
        self.assertIn("open = lib.mkDefault false;", generated)
        self.assertIn('intelBusId = lib.mkDefault "PCI:0@0:2:0";', generated)
        self.assertIn('nvidiaBusId = lib.mkDefault "PCI:1@0:0:0";', generated)
        self.assertIn("offload.enable = lib.mkOverride 900 true;", generated)
        self.assertIn('"nvidia-kernel-modules"', generated)
        repeat = self.run_command(prepare, self.config)
        self.assertEqual((repeat.returncode, repeat.stdout), (0, ""), repeat.stderr)
        self.assertEqual(graphics.read_text(), generated)

    def test_prepares_the_detected_driver_for_both_installer_layouts(self):
        prepare = self.prepare()
        for line in (
            "            ./configuration.nix\n",
            "      modules = [ nexos.nixosModules.plasma nexos.nixosModules.updates ./configuration.nix ];\n",
        ):
            with self.subTest(line=line):
                flake = self.config / "flake.nix"
                flake.write_text(line)
                result = self.run_command(prepare, self.config)
                self.assertEqual((result.returncode, result.stdout), (0, "configured\n"), result.stderr)
                self.assertIn("./graphics.nix", flake.read_text())
                self.assertEqual((self.config / "graphics.nix").read_text(), "{ }\n")
                repeat = self.run_command(prepare, self.config)
                self.assertEqual((repeat.returncode, repeat.stdout), (0, ""), repeat.stderr)
                (self.config / "graphics.nix").unlink()
        self.assertEqual(self.calls.read_text().count("nix eval"), 2)
        self.assertIn("--modern-version 595.112.07 --legacy-version 580.178.04", self.calls.read_text())

    def test_does_not_modify_custom_or_ineligible_hosts(self):
        prepare = self.prepare()
        flake = self.config / "flake.nix"
        original = "            ./configuration.nix\n"
        flake.write_text(original)
        self.env["GPU_PROBE"] = ""
        result = self.run_command(prepare, self.config)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual(self.calls.read_text(), "")
        del self.env["GPU_PROBE"]
        self.settings.write_text("null\n")
        result = self.run_command(prepare, self.config)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual(flake.read_text(), original)
        custom = "modules = modulesFromSomewhere;\n"
        flake.write_text(custom)
        result = self.run_command(prepare, self.config)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual(self.calls.read_text(), "nix eval\n")
        self.assertEqual(flake.read_text(), custom)
        self.assertFalse((self.config / "graphics.nix").exists())

    def updater(self):
        lock = {"root": "root", "nodes": {"root": {"inputs": {"nexos": "nexos"}}, "nexos": {
            "original": {"type": "github", "owner": "robotmindio", "repo": "nexos", "ref": "stable"},
            "locked": {"rev": "a" * 40},
        }}}
        (self.config / "flake.lock").write_text(json.dumps(lock))
        self.command("nix", """
if [[ $1 == eval ]]; then
    cat "$SETTINGS"
    exit 0
fi
if [[ ${NEW_RELEASE:-no} == yes ]]; then
    path=${!#}
    lock=${path#path:}/flake.lock
    jq '.nodes.nexos.locked.rev = "next"' "$lock" > "$lock.new"
    mv -- "$lock.new" "$lock"
fi
""")
        self.env["NEXOS_SYSTEM_BACKUP"] = str(self.command("backup", 'printf "backup %s\n" "$*" >> "$CALLS"\n'))
        self.env["NEXOS_PREPARE_GRAPHICS"] = str(self.command("graphics", """
printf 'prepare\n' >> "$CALLS"
if [[ ${PREPARE_STATUS:-0} != 0 ]]; then
    exit "$PREPARE_STATUS"
fi
: > "$1/graphics.nix"
printf 'configured\n'
"""))
        self.command("nixos-rebuild", 'printf "rebuild %s\n" "$1" >> "$CALLS"\nexit "${REBUILD_STATUS:-0}"\n')
        # Redirect the privileged command's filesystem paths into the fixture.
        source = (SCRIPTS / "update-nexos.sh").read_text().split("\n", 1)[1]
        for old, new in {
            "(( EUID != 0 ))": "false",
            "/run/lock/update-nexos.lock": self.root / "lock",
            "config=/etc/nixos": f"config={self.config}",
            "/var/lib/nexos-updates": self.root / "status",
            "/run/nexos-updates": self.root / "progress",
            "/etc/.nexos-update.XXXXXXXX": self.root / ".nexos-update.XXXXXXXX",
            "/nix/var/nix/profiles/system/etc/nexos-release": self.root / "boot-flavor",
            "/etc/nexos-release": self.root / "flavor",
        }.items():
            source = source.replace(old, str(new))
        return self.command("update", source)

    def test_installed_update_queues_real_legacy_hybrid_detector_for_next_boot(self):
        prepare = self.legacy_hybrid_prepare()
        update = self.updater()
        self.env["NEXOS_PREPARE_GRAPHICS"] = str(prepare)
        (self.config / "flake.nix").write_text("            ./configuration.nix\n")
        capture = self.root / "captured-graphics.nix"
        self.env["CAPTURE"] = str(capture)
        self.command("nixos-rebuild", """
[[ $1 == boot && $2 == --flake ]]
staged=${3#path:}
staged=${staged%#nexos}
grep -F './graphics.nix' "$staged/flake.nix" >/dev/null
cat "$staged/graphics.nix" > "$CAPTURE"
printf 'rebuild %s\\n' "$1" >> "$CALLS"
""")
        result = self.run_command(update)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Restart to use", result.stdout)
        status = json.loads((self.root / "status/status.json").read_text())
        self.assertEqual(status["result"], "restart-required")
        self.assertIn("backup _begin graphics ", self.calls.read_text())
        self.assertIn("rebuild boot\nbackup _commit\n", self.calls.read_text())
        generated = capture.read_text()
        self.assertIn('branch = lib.mkDefault "legacy_580";', generated)
        self.assertIn("open = lib.mkDefault false;", generated)
        self.assertIn("offload.enable = lib.mkOverride 900 true;", generated)
        self.assertIn('"nvidia-kernel-modules"', generated)

    def test_installed_update_queues_graphics_only_at_the_current_release(self):
        update = self.updater()
        result = self.run_command(update)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Restart to use", result.stdout)
        status = json.loads((self.root / "status/status.json").read_text())
        self.assertEqual(status["result"], "restart-required")
        self.assertIn("backup _begin graphics ", self.calls.read_text())
        self.assertIn("rebuild boot\nbackup _commit\n", self.calls.read_text())

        self.calls.write_text("")
        self.env["NEW_RELEASE"] = "yes"
        result = self.run_command(update)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("backup _begin update ", self.calls.read_text())
        self.assertIn("rebuild switch\nbackup _commit\n", self.calls.read_text())
        self.assertNotIn("prepare", self.calls.read_text())

    def test_failed_detection_reports_status_without_rebuilding(self):
        update = self.updater()
        self.env["PREPARE_STATUS"] = "1"
        result = self.run_command(update)
        self.assertNotEqual(result.returncode, 0)
        status = json.loads((self.root / "status/status.json").read_text())
        self.assertEqual(status["result"], "graphics-check-failed")
        self.assertEqual(self.calls.read_text(), "backup _guard\nprepare\n")

    def test_failed_graphics_boot_aborts_the_transaction(self):
        update = self.updater()
        self.env["REBUILD_STATUS"] = "1"
        result = self.run_command(update)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("rebuild boot\nbackup _abort\n", self.calls.read_text())
        self.assertNotIn("_commit", self.calls.read_text())
        self.assertFalse((self.config / "graphics.nix").exists())
