import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from install_vm import login_password, require_empty_disk


class RunVmTests(unittest.TestCase):
    def test_start_boots_the_existing_disk_without_an_iso(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = root / "scripts"
            scripts.mkdir()
            launcher = scripts / "run-vm.sh"
            shutil.copy2(Path(__file__).resolve().parents[1] / launcher.name, launcher)
            qemu = scripts / "qemu-system-x86_64"
            qemu.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            qemu.chmod(0o755)

            vm_home = root / "vm home"
            env = dict(os.environ, HOME=str(vm_home), PATH=f"{scripts}:{os.environ['PATH']}")
            disk = vm_home / "vms/nexos-plasma.qcow2"
            disk.parent.mkdir(parents=True)
            disk.write_text("saved data")
            start = subprocess.check_output([launcher, "start"], env=env, text=True).splitlines()
            self.assertEqual(disk.read_text(), "saved data")
            self.assertIn(f"file={disk},format=qcow2,if=virtio", start)
            self.assertIn("VGA,xres=1920,yres=1080", start)
            self.assertNotIn("-cdrom", start)

    def test_installer_refuses_an_allocated_disk(self):
        with tempfile.TemporaryDirectory() as directory:
            disk = Path(directory) / "existing.qcow2"
            disk.write_text("saved data")
            with patch("install_vm.subprocess.check_output", side_effect=[b"{}", b'[{"present":true}]']):
                with self.assertRaisesRegex(ValueError, "contains data"):
                    require_empty_disk(disk)
            self.assertEqual(disk.read_text(), "saved data")

    def test_credential_is_private_and_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            credential = Path(directory) / "vm.password"
            password = login_password(credential)
            self.assertEqual(credential.stat().st_mode & 0o777, 0o600)
            self.assertEqual(login_password(credential), password)
