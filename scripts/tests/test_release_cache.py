"""Exercise the narrow Cachix release gate (simulated network/build calls)."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("updater", Path(__file__).resolve().parents[2] / "actualizar_nexos.py")
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)
KEY = "nexos-test-1:" + "A" * 43 + "="
PATH = "/nix/store/" + "a" * 32 + "-kwin"
SHA = "a" * 40


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / "release-cache.json"
        self.config.write_text(json.dumps({"name": "nexos-test", "publicKey": KEY}))
        self.calls = []
        env = patch.dict(os.environ, {"CACHIX_AUTH_TOKEN": "fixture-token"})
        env.start()
        self.addCleanup(env.stop)

    def fake_run(self, args, root, *, capture=False):
        self.calls.append(args)
        if "build" in args or "eval" in args:
            return PATH

    def fake_git(self, root, *args):
        if args[0] == "rev-parse":
            return SHA
        if args[0] == "remote":
            return updater.REPOSITORY_URL
        return ""

    def test_only_kwin_and_dedup_then_remote_verification_before_push(self):
        with patch.object(updater, "run", side_effect=self.fake_run), \
                patch.object(updater, "git_probe", side_effect=self.fake_git):
            updater.publish_candidate(self.root, SHA)
        self.assertEqual([c[-1] for c in self.calls[:2]],
                         [".#cache-kwin-desktop", ".#cache-kwin-desktop-nes"])
        self.assertEqual(self.calls[2][-4:], ["cachix", "push", "nexos-test", PATH])
        self.assertIn("https://nexos-test.cachix.org", self.calls[3])
        self.assertIn("extra-trusted-public-keys", self.calls[3])
        self.assertIn(KEY, self.calls[3])
        self.assertNotIn("--recursive", self.calls[3])
        self.assertEqual(self.calls[4][1], "push")
        self.assertEqual(len(self.calls), 5)
        self.assertNotIn("fixture-token", str(self.calls))

    def test_verify_failure_stops_release(self):
        def fail(args, root, *, capture=False):
            if "verify" in args:
                raise subprocess.CalledProcessError(2, args)
            return self.fake_run(args, root, capture=capture)
        with patch.object(updater, "run", side_effect=fail), \
                patch.object(updater, "git_probe", side_effect=self.fake_git):
            with self.assertRaises(subprocess.CalledProcessError):
                updater.publish_candidate(self.root, SHA)
        self.assertFalse(any(c[0] == "git" and c[1] == "push" for c in self.calls))

    def test_upload_failure_stops_release(self):
        def fail(args, root, *, capture=False):
            if "cachix" in args:
                raise subprocess.CalledProcessError(1, args)
            return self.fake_run(args, root, capture=capture)
        with patch.object(updater, "run", side_effect=fail), \
                patch.object(updater, "git_probe", side_effect=self.fake_git):
            with self.assertRaises(subprocess.CalledProcessError):
                updater.publish_candidate(self.root, SHA)
        self.assertFalse(any(c[0] == "git" and c[1] == "push" for c in self.calls))

    def test_no_token_uses_verified_remote_without_build(self):
        with patch.dict(os.environ, {"CACHIX_AUTH_TOKEN": ""}), \
                patch.object(updater, "run", side_effect=self.fake_run):
            self.assertTrue(updater.publish_binary_cache(self.root))
        self.assertEqual([c[-1] for c in self.calls[:2]],
                         [".#cache-kwin-desktop.outPath", ".#cache-kwin-desktop-nes.outPath"])
        self.assertIn("verify", self.calls[2])
        self.assertEqual(len(self.calls), 3)

    def test_no_token_uncached_release_fails_before_build_or_push(self):
        def missing(args, root, *, capture=False):
            if "verify" in args:
                raise subprocess.CalledProcessError(1, args)
            return self.fake_run(args, root, capture=capture)
        with patch.dict(os.environ, {"CACHIX_AUTH_TOKEN": ""}), \
                patch.object(updater, "run", side_effect=missing), \
                patch.object(updater, "git_probe", side_effect=self.fake_git):
            with self.assertRaises(updater.UpdateError):
                updater.publish_candidate(self.root, SHA)
        self.assertFalse(any("build" in c or "push" in c for c in self.calls))

    def test_unconfigured_has_no_cache_side_effects(self):
        self.config.write_text("null")
        with patch.object(updater, "run", side_effect=self.fake_run):
            self.assertFalse(updater.publish_binary_cache(self.root))
        self.assertEqual(self.calls, [])

    def test_invalid_cache_name_rejected(self):
        self.config.write_text(json.dumps({"name": "evil.example/path", "publicKey": KEY}))
        with patch.object(updater, "run", side_effect=self.fake_run):
            with self.assertRaises(updater.UpdateError):
                updater.publish_binary_cache(self.root)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
