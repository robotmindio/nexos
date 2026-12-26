import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "nexos-recovery.py"
PASSWORD = "isolated recovery test passphrase"
SPEC = importlib.util.spec_from_file_location("nexos_recovery", SCRIPT)
RECOVERY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RECOVERY)


@unittest.skipUnless(shutil.which("restic") and os.getuid() != 0, "Requires Restic and an ordinary local account")
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        self.target = self.root / "target"
        self.source.mkdir()
        self.target.mkdir()
        self.repository = self.root / "repo"
        self.connection = {"repository": str(self.repository), "password": PASSWORD}
        self.documents = self.source / "Documents"
        self.documents.mkdir()
        self.document = self.documents / "notes.txt"
        self.document.write_text("Before migration")
        self.source_config = self.source / ".config/kdeglobals"
        self.source_config.parent.mkdir()
        self.source_config.write_text("[General]\nColorScheme=BreezeDark\n")

    def env(self, home):
        return {**{key: value for key, value in os.environ.items() if not key.startswith("XDG_")}, "HOME": str(home)}

    def cli(self, *args, home=None, input=None, success=True):
        result = subprocess.run([sys.executable, str(SCRIPT), *args], env=self.env(home or self.source), text=True,
                                input=json.dumps(input) if input is not None else "", timeout=90, capture_output=True)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(PASSWORD, result.stdout)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn(PASSWORD, result.stderr)
        return result.stderr

    def configure(self):
        return self.cli("configure", input={**self.connection, "device": "Laptop recovery", "include": ["Documents"]})

    def test_complete_recovery_to_a_different_home_and_retry(self):
        self.assertFalse(self.cli("backup")["configured"])
        settings = self.configure()
        self.assertEqual(settings["coverage"]["data"], ["Documents"])
        config = self.source / ".local/state/nexos/recovery/config.json"
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        (self.documents / "outside").symlink_to(self.target)
        saved = self.cli("backup")
        point = saved["id"]
        self.assertEqual(saved["lastPoint"], point)
        self.assertTrue(saved["lastSuccess"])
        indexed = self.cli("list", "--configured")["entries"]
        self.assertEqual([entry["id"] for entry in indexed], [point])
        self.assertEqual(indexed[0]["device"], "Laptop recovery")
        self.assertEqual(indexed[0]["data"]["pathCount"], 1)
        self.assertEqual(indexed[0]["data"]["paths"], [])
        checked = self.cli("verify", point, home=self.target, input=self.connection)
        self.assertTrue(checked["verified"])
        self.assertEqual(checked["paths"], ["Configuration: kdeglobals"])
        self.assertEqual(checked["data"]["paths"], ["Documents"])
        self.assertFalse((self.target / ".local").exists())
        self.assertFalse((self.target / ".config").exists())

        target_documents = self.target / "Documents"
        target_documents.mkdir()
        original = target_documents / "notes.txt"
        original.write_text("Current target data")
        orphan = self.target / "NexOS Recovery" / f".restore-{point}-abcdefgh"
        orphan.mkdir(parents=True, mode=0o700)
        (orphan / "partial").write_text("Interrupted recovery")
        files = self.cli("restore", "--yes", "--only-files", point, home=self.target, input=self.connection)
        self.assertFalse(orphan.exists())
        self.assertIsNone(files["previousId"])
        self.assertEqual(files["installedPackages"], [])
        self.assertFalse((self.target / ".local").exists())
        self.assertFalse((self.target / ".config").exists())
        recovered = Path(files["dataPath"]) / "Documents/notes.txt"
        self.assertEqual(recovered.read_text(), "Before migration")
        self.assertFalse(os.path.lexists(recovered.parent / "outside"))
        self.assertEqual(original.read_text(), "Current target data")
        recovered.write_text("Reviewed after restore")
        retry = self.cli("restore", "--yes", point, home=self.target, input=self.connection)
        self.assertEqual(files["dataPath"], retry["dataPath"])
        self.assertEqual((self.target / ".config/kdeglobals").read_text(), self.source_config.read_text())
        self.assertEqual(recovered.read_text(), "Reviewed after restore")
        self.assertFalse(self.cli("disable")["configured"])
        self.assertEqual(self.cli("list", home=self.target, input=self.connection)["entries"][0]["id"], point)

    def test_failed_final_publication_and_repository_switch(self):
        self.configure()
        first = self.cli("backup")
        self.document.write_text("Changed before interrupted publication")
        with patch.dict(os.environ, self.env(self.source), clear=True), patch.object(
            RECOVERY.RecoveryRepository, "publish", side_effect=RECOVERY.BackupError("Injected publication failure")
        ):
            with self.assertRaisesRegex(RECOVERY.BackupError, "publication failure"):
                RECOVERY.Enrollment().backup()
            repo = RECOVERY.RecoveryRepository(self.connection)
            # The children are real Restic snapshots. Only the final publication was fault-injected.
            self.assertEqual(len(repo.snapshots(RECOVERY.personal.DATA_TAG)), 2)
        progress = self.cli("status")
        self.assertEqual(progress["lastSuccess"], first["lastSuccess"])
        self.assertEqual(progress["lastPoint"], first["id"])
        self.assertIn("publication failure", progress["lastError"])
        self.assertEqual([point["id"] for point in self.cli("list", "--configured")["entries"]], [first["id"]])
        progress_path = self.source / ".local/state/nexos/recovery/status.json"
        old_progress = progress_path.read_bytes()

        switched = self.cli("configure", input={**self.connection, "repository": str(self.root / "other-repo")})
        self.assertIsNone(switched["lastPoint"])
        progress_path.write_bytes(old_progress)  # Simulate a crash before the replacement status was written.
        self.assertIsNone(self.cli("status")["lastSuccess"])


class RecoveryValidationTests(unittest.TestCase):
    def test_custom_s3_never_inherits_ambient_credentials(self):
        credentials = {"repository": "s3:https://example.test/bucket/nexos", "password": PASSWORD,
                       "accessKey": "explicit-key", "secretKey": "explicit-secret", "sessionToken": "explicit-token"}
        with patch.dict(os.environ, {"AWS_SECRET_ACCESS_KEY": "ambient", "AWS_ROLE_ARN": "ambient",
                                      "MINIO_SECRET_KEY": "ambient", "RESTIC_PASSWORD": "ambient"}):
            repo = RECOVERY.RecoveryRepository(credentials)
        self.assertEqual(repo.env["RESTIC_PASSWORD"], PASSWORD)
        self.assertEqual(repo.env["AWS_SECRET_ACCESS_KEY"], "explicit-secret")
        self.assertEqual(repo.env["AWS_SESSION_TOKEN"], "explicit-token")
        self.assertNotIn("AWS_ROLE_ARN", repo.env)
        self.assertNotIn("MINIO_SECRET_KEY", repo.env)
        self.assertNotIn(PASSWORD, repo.command)
        anonymous = RECOVERY.RecoveryRepository({key: credentials[key] for key in ("repository", "password")})
        self.assertIn("s3.unsafe-anonymous-auth=true", anonymous.command)

    def test_portable_system_fields_are_typed(self):
        self.assertEqual(RECOVERY.portable_setup({"timeZone": "America/Lima", "defaultLocale": "es_PE.UTF-8",
                                                  "keyMap": "dvorak", "revision": "ignored"}),
                         {"timeZone": "America/Lima", "defaultLocale": "es_PE.UTF-8", "keyMap": "dvorak"})
        with self.assertRaisesRegex(RECOVERY.BackupError, "keyMap"):
            RECOVERY.portable_setup({"keyMap": 'dvorak"; imports = [ ./other.nix ];'})

    def test_effective_timezone_overrides_stale_install_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            etc = Path(directory)
            zoneinfo = etc / "zoneinfo"
            (zoneinfo / "Asia").mkdir(parents=True)
            for name in ("Makassar", "Jakarta"):
                (zoneinfo / "Asia" / name).write_bytes(b"TZif")
            localtime = etc / "localtime"
            static = {"timeZone": "America/Lima", "defaultLocale": "en_US.UTF-8"}
            localtime.symlink_to(zoneinfo / "Asia/Makassar")
            self.assertEqual(RECOVERY.effective_setup(static, localtime, zoneinfo),
                             {"timeZone": "Asia/Makassar", "defaultLocale": "en_US.UTF-8"})
            localtime.unlink()
            localtime.symlink_to("zoneinfo/Asia/Jakarta")
            self.assertEqual(RECOVERY.effective_setup({}, localtime, zoneinfo), {"timeZone": "Asia/Jakarta"})
            localtime.unlink()
            bad = zoneinfo / "invalid"
            bad.write_bytes(b"not a zone")
            localtime.symlink_to(bad)
            self.assertEqual(RECOVERY.effective_setup(static, localtime, zoneinfo), static)
            localtime.unlink()
            localtime.symlink_to(etc / "outside")
            self.assertEqual(RECOVERY.effective_setup(static, localtime, zoneinfo), static)
            localtime.unlink()
            self.assertEqual(RECOVERY.effective_setup({}, localtime, zoneinfo), {"timeZone": "UTC"})
            localtime.write_bytes(b"TZif")
            self.assertEqual(RECOVERY.effective_setup({}, localtime, zoneinfo), {})

    def test_locks_are_skipped_only_for_reads_on_a_read_only_mount(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {"repository": directory, "password": PASSWORD}
            writable = RECOVERY.RecoveryRepository(config)
            self.assertNotIn("--no-lock", writable.command_line("dump", "id", "/point"))
            with patch.object(os, "fstatvfs") as statvfs:
                statvfs.return_value.f_flag = os.ST_RDONLY
                readonly = RECOVERY.RecoveryRepository(config)
            self.assertIn("--no-lock", readonly.command_line("snapshots"))
            self.assertIn("--no-lock", readonly.command_line("dump", "id", "/point"))
            self.assertNotIn("--no-lock", readonly.command_line("backup", "file"))


if __name__ == "__main__":
    unittest.main()
