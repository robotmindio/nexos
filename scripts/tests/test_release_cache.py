"""Release gate/argument tests; Nix transport is exercised separately."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("updater", Path(__file__).resolve().parents[2] / "actualizar_nexos.py")
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)

KEY = "nexos-cache-1:" + "A" * 43 + "="
URL = "https://cache.example.invalid"
COMMIT = "a" * 40


class ReleaseCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.root = base / "checkout"
        self.root.mkdir()
        self.key = base / "signing-key"
        self.key.write_text("test key fixture")
        self.key.chmod(0o600)
        self.config = self.root / "release-cache.json"
        self.config.write_text(json.dumps({"url": URL, "publicKey": KEY}))
        env = patch.dict(os.environ, {"NEXOS_CACHE_WRITE_URL": "file:///srv/nexos-cache",
                                      "NEXOS_CACHE_SIGNING_KEY_FILE": str(self.key)})
        env.start()
        self.addCleanup(env.stop)
        self.calls = []
        self.mock_key = patch.object(updater.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, KEY))
        self.mock_key.start()
        self.addCleanup(self.mock_key.stop)

    def run_command(self, args, root, *, capture=False):
        self.calls.append(args)
        if "build" in args:
            return "/nix/store/" + "a" * 32 + "-" + args[-1][2:]

    def test_all_flavors_then_copy_then_verify_then_push(self):
        with patch.object(updater, "run", side_effect=self.run_command), \
                patch.object(updater, "git_probe", side_effect=lambda root, *args:
                             COMMIT if args[:1] == ("rev-parse",) else
                             updater.REPOSITORY_URL if args[:1] == ("remote",) else ""):
            updater.publish_candidate(self.root, COMMIT)
        self.assertEqual([c[-1] for c in self.calls[:4]], [".#" + f for f in updater.FLAVORS])
        self.assertEqual(len(self.calls), 7)
        self.assertIn("copy", self.calls[4])
        self.assertIn("secret-key=", self.calls[4][self.calls[4].index("--to") + 1])
        self.assertIn("--recursive", self.calls[5])
        self.assertIn("--sigs-needed", self.calls[5])
        self.assertIn(KEY, self.calls[5])
        self.assertIn(URL, self.calls[5])
        self.assertEqual(self.calls[6][1], "push")
        self.assertEqual(self.calls[4][-4:], self.calls[5][-4:])

    def test_verify_failure_prevents_push(self):
        def fail(args, root, *, capture=False):
            if "verify" in args:
                raise subprocess.CalledProcessError(2, args)
            return self.run_command(args, root, capture=capture)
        with patch.object(updater, "run", side_effect=fail), \
                patch.object(updater, "git_probe", side_effect=lambda root, *args:
                             COMMIT if args[:1] == ("rev-parse",) else
                             updater.REPOSITORY_URL if args[:1] == ("remote",) else ""):
            with self.assertRaises(subprocess.CalledProcessError):
                updater.publish_candidate(self.root, COMMIT)
        self.assertFalse(any("push" in c for c in self.calls))

    def test_wrong_key_rejected_before_build(self):
        with patch.object(updater.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "wrong")), \
                patch.object(updater, "run", side_effect=self.run_command):
            with self.assertRaises(updater.UpdateError):
                updater.publish_binary_cache(self.root)
        self.assertEqual([], self.calls)

    def test_no_secret_rejected(self):
        with patch.dict(os.environ, {"NEXOS_CACHE_SIGNING_KEY_FILE": ""}), \
                patch.object(updater, "run", side_effect=self.run_command):
            with self.assertRaises(updater.UpdateError):
                updater.publish_binary_cache(self.root)
        self.assertEqual([], self.calls)

    def test_unconfigured_is_explicitly_not_cached(self):
        self.config.write_text("null")
        with patch.object(updater, "run", side_effect=self.run_command):
            updater.publish_binary_cache(self.root)
        self.assertEqual([], self.calls)

    def test_cache_only_does_not_push(self):
        with patch.object(sys, "argv", ["actualizar_nexos.py", "--cache-only"]), \
                patch.object(updater, "known_repository", return_value=self.root), \
                patch.object(updater, "git_probe", side_effect=lambda root, *args:
                             COMMIT if args[:1] == ("rev-parse",) else ""), \
                patch.object(updater, "run", return_value=COMMIT) as run, \
                patch.object(updater, "publish_binary_cache", return_value=True) as publish:
            self.assertEqual(updater.main(), 0)
        publish.assert_called_once_with(self.root)
        self.assertFalse(any("push" in call.args[0] for call in run.call_args_list))

    def test_credential_url_rejected(self):
        self.config.write_text(json.dumps({"url": "https://user:pass@cache.example.invalid", "publicKey": KEY}))
        with patch.object(updater, "run", side_effect=self.run_command):
            with self.assertRaises(updater.UpdateError):
                updater.publish_binary_cache(self.root)
        self.assertEqual([], self.calls)


if __name__ == "__main__":
    unittest.main()
