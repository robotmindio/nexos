import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class RunVmTests(unittest.TestCase):
    def test_install_reuses_the_disk_and_start_omits_the_iso(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = root / "scripts"
            scripts.mkdir()
            launcher = scripts / "run-vm.sh"
            shutil.copy2(Path(__file__).resolve().parents[1] / launcher.name, launcher)
            iso = root / "result-plasma/iso/nexos.iso"
            iso.parent.mkdir(parents=True)
            iso.touch()

            for name, body in {
                "qemu-img": 'printf "empty disk" > "$4"',
                "qemu-system-x86_64": 'printf "%s\\n" "$@"',
            }.items():
                executable = scripts / name
                executable.write_text(f"#!/bin/sh\n{body}\n")
                executable.chmod(0o755)

            vm_home = root / "vm home"
            env = dict(os.environ, HOME=str(vm_home), PATH=f"{scripts}:{os.environ['PATH']}")
            disk = vm_home / "vms/nexos-plasma.qcow2"
            install = subprocess.check_output([launcher, "install"], cwd=scripts, env=env, text=True)
            self.assertIn(str(iso), install.splitlines())
            self.assertEqual(disk.read_text(), "empty disk")

            disk.write_text("saved data")
            subprocess.check_output([launcher, "install"], env=env)
            start = subprocess.check_output([launcher, "start"], env=env, text=True).splitlines()
            self.assertEqual(disk.read_text(), "saved data")
            self.assertIn(f"file={disk},format=qcow2,if=virtio", start)
            self.assertIn("virtio-vga,xres=1920,yres=1080", start)
            self.assertNotIn("-cdrom", start)
