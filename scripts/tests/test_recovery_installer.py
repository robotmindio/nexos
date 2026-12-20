import json
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest


CONNECTION = Path(__file__).parents[1] / "restore-nexos-connection.sh"


@unittest.skipUnless(shutil.which("jq"), "connection prompt requires jq")
class RestoreConnectionTest(unittest.TestCase):
    def collect(self, folder, *answers):
        target = folder / "connection.json"
        process = subprocess.run(
            ["bash", "-ec", 'umask 077; source "$1"; recovery_connection "$2"', "test", str(CONNECTION), str(target)],
            input="\n".join(answers) + "\n", capture_output=True, text=True, check=False,
        )
        return process, target

    def test_local_directory_resolves_and_no_secrets_are_printed(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            repo = folder / "local repo"
            repo.mkdir()
            shortcut = folder / "mounted"
            shortcut.symlink_to(repo)
            process, target = self.collect(folder, str(shortcut), "secret with spaces")
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertNotIn("secret with spaces", process.stdout + process.stderr)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertEqual(json.loads(target.read_text()), {
                "repository": str(repo), "password": "secret with spaces",
            })

    def test_cloud_connection_is_sent_as_json_without_shell_interpolation(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            endpoint = "s3:https://storage.example.test/nexos"
            password, secret, token = ("literal $() password", 'literal "secret"', "session-token")
            process, target = self.collect(folder, endpoint, password, "access-key", secret, token)
            self.assertEqual(process.returncode, 0, process.stderr)
            for private in (password, secret, token):
                self.assertNotIn(private, process.stdout + process.stderr)
            self.assertEqual(json.loads(target.read_text()), {
                "repository": endpoint, "password": password, "accessKey": "access-key",
                "secretKey": secret, "sessionToken": token,
            })

    def test_invalid_repository_does_not_write_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            process, target = self.collect(Path(directory), "s3:http://insecure.example.test/bucket", "unused")
            self.assertEqual(process.returncode, 1)
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
