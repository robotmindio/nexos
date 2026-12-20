import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "nexos-personal-backup.py"
PASSWORD = "a test-only recovery phrase"
APPIMAGE = b"\x7fELF\x02\x01\x01\x00AI\x02example app"
WALLPAPER = b"\x89PNG\r\n\x1a\nexample wallpaper"


@unittest.skipUnless(shutil.which("restic") and os.getuid() != 0, "Requires Restic and an ordinary local user")
class PersonalBackupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "first-home"
        self.home.mkdir()
        self.repo = self.root / "usb-repository"

    def run_backup(self, *args, home=None, password=None, success=True):
        environment = {key: value for key, value in os.environ.items() if not key.startswith("XDG_")}
        environment["HOME"] = str(home or self.home)
        process = subprocess.run([sys.executable, str(SCRIPT), *args], env=environment, text=True,
                                 input=password if password is not None else "",
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
        if success:
            self.assertEqual(process.returncode, 0, process.stderr)
            return json.loads(process.stdout)
        self.assertNotEqual(process.returncode, 0, process.stdout)
        return process.stderr

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def register_appimage(self, app):
        source = os.fsencode(app)
        identifier = hashlib.sha256(source).hexdigest()
        encoded = base64.urlsafe_b64encode(source).decode("ascii")
        entry = (
            "[Desktop Entry]\nType=Application\nName=My Editor\n"
            f"Exec=nexos-appimage launch {encoded}\n"
            "TryExec=nexos-appimage\nIcon=application-x-executable\nTerminal=false\nCategories=Utility;\n"
        )
        return self.write(self.home / f".local/share/applications/nexos-appimage-{identifier}.desktop", entry.encode())

    def test_personal_restore_and_migrate_to_another_home(self):
        config = self.write(self.home / ".config/kdeglobals", b"[General]\nColorScheme=BreezeDark\nUnknown=keep\n")
        wallpaper = self.write(self.home / "Pictures/my wallpaper.png", WALLPAPER)
        app = self.write(self.root / "outside-home/editor.AppImage", APPIMAGE)
        old_launcher = self.register_appimage(app)
        plasma_path = self.home / ".config/plasma-org.kde.plasma.desktop-appletsrc"
        self.write(plasma_path, (
            "[Containments][1][Wallpaper][org.kde.image][General]\n"
            f"Image={wallpaper.as_uri()}\n"
        ).encode())
        document = self.write(self.home / "Documents/work.txt", b"current document")
        original = self.run_backup("save")["id"]
        state = self.home / ".local/state/nexos/personal-history"
        orphan = self.write(state / "capture-abcdefgh/payload/partial", b"interrupted")
        (state / "capture-abcdefgh").chmod(0o700)
        unowned_name = self.write(state / "capture-keep/payload/manual", b"keep")
        self.assertFalse(self.run_backup("scan")["changed"])
        self.assertFalse(orphan.exists())
        self.assertTrue(unowned_name.exists())
        state.chmod(0o500)
        try:
            self.assertFalse(self.run_backup("scan")["changed"])
        finally:
            state.chmod(0o700)
        self.assertEqual(self.run_backup("show", original)["paths"][:2], [
            "Configuration: kdeglobals", "Wallpaper: [Containments][1][Wallpaper][org.kde.image][General]",
        ])

        config.write_bytes(b"[General]\nColorScheme=BreezeLight\nUnknown=new value\n")
        previous = self.run_backup("restore", "--yes", original)["previousId"]
        self.assertNotEqual(previous, original)
        preview = self.run_backup("show", previous)
        self.assertFalse(preview["baseline"])
        self.assertEqual(preview["changedPaths"], ["Configuration: kdeglobals"])
        self.assertEqual(config.read_bytes(), b"[General]\nColorScheme=BreezeDark\nUnknown=new value\n")
        self.assertEqual(document.read_bytes(), b"current document")
        self.assertFalse(old_launcher.exists())
        self.assertEqual(app.read_bytes(), APPIMAGE)
        self.assertEqual(len(self.run_backup("list")["entries"]), 2)
        self.assertEqual((self.home / ".local/state/nexos/personal-history/password").stat().st_mode & 0o777, 0o600)

        export = self.run_backup("export", "--repository", str(self.repo), password=PASSWORD + "\n")
        available = self.run_backup("list-external", "--repository", str(self.repo), password=PASSWORD + "\n")
        self.assertEqual([entry["id"] for entry in available["entries"]], [export["id"]])
        fresh = self.root / "other-home"
        fresh.mkdir()
        self.assertIn("failed", self.run_backup("import", "--repository", str(self.repo), home=fresh,
                                                password="wrong\n", success=False))
        target = self.run_backup("import", "--repository", str(self.repo), home=fresh, password=PASSWORD + "\n")["id"]
        self.assertFalse((fresh / ".config").exists())
        self.run_backup("restore", "--yes", target, home=fresh)
        new_app = next((fresh / ".local/share/nexos/appimages").glob("*/*.AppImage"))
        new_launcher = next((fresh / ".local/share/applications").glob("nexos-appimage-*.desktop"))
        self.assertEqual(new_app.read_bytes(), APPIMAGE)
        self.assertIn(base64.urlsafe_b64encode(os.fsencode(new_app)).decode(), new_launcher.read_text())
        self.assertEqual(next((fresh / ".local/share/nexos/wallpapers").glob("*.png")).read_bytes(), WALLPAPER)

    def test_selected_data_is_opt_in_and_restores_without_following_links(self):
        source = self.write(self.home / "Documents/draft.txt", b"version for backup")
        outside = self.write(self.root / "outside.txt", b"outside contents")
        (source.parent / "link").symlink_to(outside)
        self.assertEqual(self.run_backup("backup-data"), {"enabled": False})
        self.run_backup("configure-external", "--repository", str(self.repo), "--include", "Documents",
                        password=PASSWORD + "\n")
        point = self.run_backup("backup-data")
        available = self.run_backup("list-data", "--repository", str(self.repo), password=PASSWORD + "\n")
        self.assertEqual([entry["id"] for entry in available["entries"]], [point["id"]])
        source.write_bytes(b"version on this machine")
        recovered = self.root / "recovered"
        self.run_backup("restore-data", "--yes", "--repository", str(self.repo), "--snapshot", point["id"],
                        "--target", str(recovered), password=PASSWORD + "\n")
        self.assertEqual((recovered / "Documents/draft.txt").read_bytes(), b"version for backup")
        self.assertFalse(os.path.lexists(recovered / "Documents/link"))
        self.assertEqual(source.read_bytes(), b"version on this machine")
        self.assertEqual(outside.read_bytes(), b"outside contents")
        saved_repo = self.root / "unmounted"
        self.repo.rename(saved_repo)
        self.assertIn("unavailable", self.run_backup("backup-data", success=False))
        self.assertFalse(self.repo.exists())

    def test_symlinked_config_never_captures_an_outside_file(self):
        outside = self.write(self.root / "outside", b"[General]\nColorScheme=Private\n")
        (self.home / ".config").mkdir()
        (self.home / ".config/kdeglobals").symlink_to(outside)
        self.run_backup("save", success=False)
        self.assertEqual(self.run_backup("list")["entries"], [])
        self.assertEqual(outside.read_bytes(), b"[General]\nColorScheme=Private\n")


if __name__ == "__main__":
    unittest.main()
