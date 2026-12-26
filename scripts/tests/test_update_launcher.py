"""Exercise the actual launcher with isolated Nix and local updater entry points."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
A, B = "a" * 40, "b" * 40


class UpdateLauncherTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        config = self.root / "config"
        config.mkdir()
        self.lock = config / "flake.lock"
        self.lock.write_text(json.dumps({"root":"root","nodes":{"root":{"inputs":{"nexos":"nexos"}},"nexos":{"original":{"type":"github","owner":"robotmindio","repo":"nexos","ref":"stable"}}}}))
        self.launcher = self.root / "launcher"
        self.launcher.write_text((SCRIPTS / "update-nexos-launcher.sh").read_text().replace("(( EUID != 0 ))", "false").replace("config=/etc/nixos", f"config={config}"))
        self.local = self.root / "local"
        self.local.write_text('#!/bin/bash\nprintf "local:%s\\n" "${NEXOS_EXPECTED_RELEASE:-}"\n')
        self.local.chmod(0o755)
        nix = self.root / "nix"
        nix.write_text('''#!/bin/bash
if [[ $1 == flake ]]; then
    [[ ${FAIL_METADATA:-} != yes ]] || exit 2
    printf '%s\\n' "$METADATA"
else
    printf 'remote:%s:%s\\n' "${NEXOS_EXPECTED_RELEASE:-}" "$*"
fi
''')
        nix.chmod(0o755)
        self.env = {**os.environ, "PATH": str(self.root) + ':' + os.environ['PATH'], "NEXOS_LOCAL_UPDATER": str(self.local), "NEXOS_INSTALLED_RELEASE": A}

    def run_launcher(self, revision=B, owner="robotmindio", **kwargs):
        env = {**self.env, "METADATA": json.dumps({"locked": {"type":"github","owner":owner,"repo":"nexos","rev":revision}}), **kwargs}
        return subprocess.run(["bash",str(self.launcher)], env=env, capture_output=True,text=True)

    def test_new_release_dispatches_exact_revision_before_transaction(self):
        result = self.run_launcher()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),f"remote:{B}:run --no-update-lock-file github:robotmindio/nexos/{B}#update-nexos")

    def test_current_release_uses_local_transaction(self):
        result = self.run_launcher(A)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),f"local:{A}")

    def test_invalid_metadata_never_dispatches(self):
        for args in ({"revision":"stable"},{"owner":"other"}):
            result=self.run_launcher(**args)
            self.assertNotEqual(result.returncode,0)
            self.assertEqual(result.stdout,"")

    def test_network_failure_falls_back_only_to_installed_revision(self):
        result=self.run_launcher(FAIL_METADATA="yes")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),f"local:{A}")

    def test_unenrolled_machine_does_not_dispatch(self):
        self.lock.write_text('{}')
        result=self.run_launcher()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),"local:")
