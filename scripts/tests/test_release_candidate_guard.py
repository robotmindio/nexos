"""Real Git diffs exercise the base-branch gate; upstream API is simulated."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("guard", ROOT / "scripts/release_candidate_guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class GuardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        oldcwd = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, oldcwd)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        for path in guard.PIN_FILES:
            dest = self.root / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes((ROOT / path).read_bytes())
        (self.root / "actualizar_nexos.py").write_text("# trusted\n")
        self.manifest()
        self.base = self.commit()
        self.lock = json.loads((self.root / "flake.lock").read_text())
        self.lock["nodes"]["nixpkgs"]["locked"]["rev"] = "b" * 40
        (self.root / "flake.lock").write_text(json.dumps(self.lock))
        self.manifest()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    def manifest(self):
        (self.root / "MANIFEST.sha256").write_text("".join(
            hashlib.sha256((self.root / path).read_bytes()).hexdigest() + "  " + path + "\n"
            for path in sorted(guard.PIN_FILES | {"actualizar_nexos.py"})))

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def verify(self, status="ahead"):
        with patch.object(guard, "urlopen", return_value=io.BytesIO(json.dumps({"status": status}).encode())):
            guard.verify_candidate(self.base, self.commit())

    def test_package_only_change(self):
        self.verify()

    def test_unreachable_upstream_pin_denied(self):
        with self.assertRaises(ValueError):
            self.verify("diverged")

    def test_code_change_denied(self):
        (self.root / "actualizar_nexos.py").write_text("print('unexpected')\n")
        self.manifest()
        with self.assertRaises(ValueError):
            self.verify()

    def test_arbitrary_nix_code_in_allowed_file_denied(self):
        p = self.root / "profiles/firefox.nix"
        p.write_text(p.read_text() + "# unexpected\n")
        self.manifest()
        with self.assertRaises(ValueError):
            self.verify()

    def test_different_upstream_denied(self):
        self.lock["nodes"]["nixpkgs"]["locked"]["repo"] = "fake"
        (self.root / "flake.lock").write_text(json.dumps(self.lock))
        self.manifest()
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_manifest_denied(self):
        (self.root / "MANIFEST.sha256").write_text("bogus")
        with self.assertRaises(ValueError):
            self.verify()
