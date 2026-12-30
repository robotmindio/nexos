import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]
DETECTOR = SCRIPTS / "nexos-graphics.py"
CATALOG = SCRIPTS / "nexos-nvidia-gpus.json"
MODERN = "620.85.02"
LEGACY = "580.196.07"


class NvidiaGraphicsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.sysfs = Path(temporary.name)
        self.pci = self.sysfs / "bus/pci/devices"
        self.pci.mkdir(parents=True)

    def gpu(
        self, address="0000:01:00.0", *, vendor="10de", device="2808",
        pci_class="030000", boot=None, subsystem=None, removable=None,
    ):
        directory = self.pci / address
        directory.mkdir()
        for attribute, value in (("vendor", vendor), ("device", device), ("class", pci_class)):
            (directory / attribute).write_text(f"0x{value}\n", encoding="ascii")
        if boot is not None:
            (directory / "boot_vga").write_text(f"{boot}\n", encoding="ascii")
        if subsystem is not None:
            for attribute, value in zip(("subsystem_vendor", "subsystem_device"), subsystem):
                (directory / attribute).write_text(f"0x{value}\n", encoding="ascii")
        if removable is not None:
            (directory / "removable").write_text(f"{removable}\n", encoding="ascii")
        return directory

    def chassis(self, chassis_type):
        dmi = self.sysfs / "class/dmi/id"
        dmi.mkdir(parents=True, exist_ok=True)
        (dmi / "chassis_type").write_text(f"{chassis_type}\n", encoding="ascii")

    def invoke(self, *args, sysfs=None):
        return subprocess.run(
            [sys.executable, str(DETECTOR), "--sysfs", str(sysfs or self.sysfs), *args],
            capture_output=True, text=True, check=False,
        )

    def render(self, *, catalog=CATALOG, modern=MODERN, legacy=LEGACY):
        return self.invoke(
            "--catalog", str(catalog), "--modern-version", modern, "--legacy-version", legacy,
        )

    def output(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_probe_needs_no_catalog_and_ignores_audio_and_other_vendors(self):
        self.assertEqual(self.output(self.invoke("--probe")), "")
        self.gpu(pci_class="040300")
        self.gpu("0000:00:02.0", vendor="8086")
        self.assertEqual(self.output(self.invoke("--probe")), "")
        self.gpu("0000:02:00.0", device="ffff", pci_class="030200")
        self.assertEqual(self.output(self.invoke("--probe")), "yes\n")

    def test_single_modern_card_has_open_modesetting_and_graphical_flavor_gate(self):
        self.gpu(device="2e03")
        output = self.output(self.render())
        self.assertIn('builtins.elem config.nexos.flavor [ "desktop" "desktop-nes" ]', output)
        self.assertIn('services.xserver.videoDrivers = lib.mkIf (builtins.elem config.nexos.flavor [ "desktop" "desktop-nes" ]) [ "nvidia" ];', output)
        self.assertIn('branch = lib.mkDefault "stable";', output)
        self.assertIn("open = lib.mkDefault true;", output)
        self.assertIn("modesetting.enable = lib.mkDefault true;", output)
        self.assertIn('allowUnfreePackages = [ "nvidia-x11" "nvidia-settings" ];', output)
        self.assertNotIn("prime", output)

    def test_supported_card_also_emits_a_headless_server_profile(self):
        self.gpu()
        output = self.output(self.render())
        self.assertIn('builtins.elem config.nexos.flavor [ "desktop" "desktop-nes" "server-nes" ]', output)
        self.assertIn('services.xserver.videoDrivers = lib.mkIf (builtins.elem config.nexos.flavor [ "desktop" "desktop-nes" ])', output)
        self.assertIn('hardware.nvidia = {', output)

    def test_single_legacy_card_has_proprietary_modules(self):
        self.gpu(device="1b80")
        output = self.output(self.render())
        self.assertIn('branch = lib.mkDefault "legacy_580";', output)
        self.assertIn("open = lib.mkDefault false;", output)
        self.assertIn('"nvidia-kernel-modules"', output)

    def test_unsupported_ids_and_versions_leave_output_empty(self):
        old = self.gpu(device="1180")
        self.assertEqual(self.output(self.render()), "")
        (old / "device").write_text("0x2808\n", encoding="ascii")
        self.assertEqual(self.output(self.render(modern="595.112.07")), "")
        self.assertEqual(self.output(self.render(legacy="580.178.04")), "")
        self.assertEqual(self.output(self.render(modern="999.1")), "")

    def test_subsystem_specific_card_requires_both_exact_ids(self):
        gpu = self.gpu(device="1E78")
        self.assertEqual(self.output(self.render()), "")
        (gpu / "subsystem_vendor").write_text("0x1028\n", encoding="ascii")
        (gpu / "subsystem_device").write_text("0x13D8\n", encoding="ascii")
        self.assertEqual(self.output(self.render()), "")
        (gpu / "subsystem_vendor").write_text("0x10DE\n", encoding="ascii")
        self.assertIn('branch = lib.mkDefault "stable";', self.output(self.render()))

    def test_intel_laptop_uses_actual_decimal_bdfs_for_prime(self):
        self.chassis(10)
        self.gpu("0000:00:02.0", vendor="8086", boot=1)
        self.gpu("000a:2f:0b.3", pci_class="030200")
        output = self.output(self.render())
        self.assertIn('videoDrivers = lib.mkIf (builtins.elem config.nexos.flavor [ "desktop" "desktop-nes" ]) [ "modesetting" "nvidia" ];', output)
        self.assertIn('intelBusId = lib.mkDefault "PCI:0@0:2:0";', output)
        self.assertIn('nvidiaBusId = lib.mkDefault "PCI:47@10:11:3";', output)
        self.assertIn("offload.enable = lib.mkOverride 900 true;", output)
        self.assertIn("offload.enableOffloadCmd = lib.mkDefault true;", output)

    def test_amd_laptop_uses_amdgpu_bus_id(self):
        self.chassis(31)
        self.gpu("0001:7f:1d.0", vendor="1002", boot=1)
        self.gpu(boot=0)
        output = self.output(self.render())
        self.assertIn('videoDrivers = lib.mkIf (builtins.elem config.nexos.flavor [ "desktop" "desktop-nes" ]) [ "amdgpu" "nvidia" ];', output)
        self.assertIn('amdgpuBusId = lib.mkDefault "PCI:127@1:29:0";', output)
        self.assertNotIn("intelBusId", output)

    def test_legacy_intel_laptop_with_non_boot_3d_controller_uses_proprietary_prime(self):
        self.chassis(10)
        self.gpu("0000:00:02.0", vendor="8086", boot=1)
        self.gpu("000a:2f:0b.3", device="1d10", pci_class="030200")
        output = self.output(self.render())
        self.assertIn('videoDrivers = lib.mkIf (builtins.elem config.nexos.flavor [ "desktop" "desktop-nes" ]) [ "modesetting" "nvidia" ];', output)
        self.assertIn('branch = lib.mkDefault "legacy_580";', output)
        self.assertIn("open = lib.mkDefault false;", output)
        self.assertIn("modesetting.enable = lib.mkDefault true;", output)
        self.assertIn('intelBusId = lib.mkDefault "PCI:0@0:2:0";', output)
        self.assertIn('nvidiaBusId = lib.mkDefault "PCI:47@10:11:3";', output)
        self.assertIn("offload.enable = lib.mkOverride 900 true;", output)
        self.assertIn("offload.enableOffloadCmd = lib.mkDefault true;", output)
        self.assertIn('allowUnfreePackages = [ "nvidia-x11" "nvidia-settings" "nvidia-kernel-modules" ];', output)

    def test_legacy_amd_laptop_uses_amdgpu_bus_id(self):
        self.chassis(31)
        self.gpu("0001:7f:1d.0", vendor="1002", boot=1)
        self.gpu(device="1c8d", boot=0)
        output = self.output(self.render())
        self.assertIn('videoDrivers = lib.mkIf (builtins.elem config.nexos.flavor [ "desktop" "desktop-nes" ]) [ "amdgpu" "nvidia" ];', output)
        self.assertIn('branch = lib.mkDefault "legacy_580";', output)
        self.assertIn("open = lib.mkDefault false;", output)
        self.assertIn('amdgpuBusId = lib.mkDefault "PCI:127@1:29:0";', output)
        self.assertIn('nvidiaBusId = lib.mkDefault "PCI:1@0:0:0";', output)
        self.assertIn("offload.enable = lib.mkOverride 900 true;", output)
        self.assertNotIn("intelBusId", output)

    def test_hybrid_desktop_or_missing_boot_evidence_is_ignored_by_both_drivers(self):
        integrated = self.gpu("0000:00:02.0", vendor="8086")
        nvidia = self.gpu(boot=0)
        for device in ("2808", "1d10"):
            with self.subTest(device=device):
                (nvidia / "device").write_text(f"0x{device}\n", encoding="ascii")
                # A compatible ID alone never qualifies a hybrid topology.
                (self.sysfs / "class/dmi/id/chassis_type").unlink(missing_ok=True)
                (integrated / "boot_vga").unlink(missing_ok=True)
                (nvidia / "boot_vga").write_text("0\n", encoding="ascii")
                self.assertEqual(self.output(self.render()), "")
                self.chassis(10)
                self.assertEqual(self.output(self.render()), "")
                (integrated / "boot_vga").write_text("1\n", encoding="ascii")
                self.chassis(3)
                self.assertEqual(self.output(self.render()), "")
                self.chassis(10)
                (nvidia / "boot_vga").write_text("1\n", encoding="ascii")
                self.assertEqual(self.output(self.render()), "")
                (nvidia / "boot_vga").unlink()
                # A VGA controller requires explicit non-boot evidence.
                self.assertEqual(self.output(self.render()), "")
                (nvidia / "boot_vga").write_text("0\n", encoding="ascii")
                (nvidia / "removable").write_text("removable\n", encoding="ascii")
                self.assertEqual(self.output(self.render()), "")
                (nvidia / "removable").unlink()
                (integrated / "vendor").write_text("0x1234\n", encoding="ascii")
                self.assertEqual(self.output(self.render()), "")
                (integrated / "vendor").write_text("0x8086\n", encoding="ascii")

    def test_removable_and_ambiguous_multi_gpu_configurations_are_ignored(self):
        nvidia = self.gpu(removable="removable", boot=0)
        self.assertEqual(self.output(self.render()), "")
        (nvidia / "removable").write_text("fixed\n", encoding="ascii")
        self.gpu("0000:02:00.0", pci_class="030200")
        self.assertEqual(self.output(self.render()), "")
        self.chassis(10)
        self.gpu("0000:00:02.0", vendor="8086", boot=1)
        self.assertEqual(self.output(self.render()), "")

    def test_invalid_catalog_and_probe_io_errors_have_no_stdout(self):
        broken = self.sysfs / "broken.json"
        data = json.loads(CATALOG.read_text())
        data["modern"]["pci_ids"] = ["invalid"]
        broken.write_text(json.dumps(data), encoding="utf-8")
        invalid = self.render(catalog=broken)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertEqual(invalid.stdout, "")
        self.assertIn("invalid modern PCI IDs", invalid.stderr)

        missing = self.invoke("--probe", sysfs=self.sysfs / "missing")
        self.assertNotEqual(missing.returncode, 0)
        self.assertEqual(missing.stdout, "")

        gpu = self.gpu()
        (gpu / "class").unlink()
        unreadable = self.invoke("--probe")
        self.assertNotEqual(unreadable.returncode, 0)
        self.assertEqual(unreadable.stdout, "")
        self.assertIn("class", unreadable.stderr)


if __name__ == "__main__":
    unittest.main()
