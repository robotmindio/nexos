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
discover_targets = updater.cache_targets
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
        targets = patch.object(updater, "cache_targets", return_value=updater.CACHE_TARGETS)
        targets.start()
        self.addCleanup(targets.stop)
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

    def test_dedup_then_remote_verification_before_push(self):
        def missing_once(args, root, *, capture=False):
            if "verify" in args and not any("verify" in c for c in self.calls):
                self.calls.append(args)
                raise subprocess.CalledProcessError(1, args)
            return self.fake_run(args, root, capture=capture)
        with patch.object(updater, "run", side_effect=missing_once), \
                patch.object(updater, "git_probe", side_effect=self.fake_git):
            updater.publish_binary_cache(self.root)
        self.assertEqual([c[-1] for c in self.calls[:2]],
                         [".#cache-kwin-desktop.outPath", ".#cache-kwin-desktop-nes.outPath"])
        self.assertIn("verify", self.calls[2])
        self.assertEqual(self.calls[3][-1], ".#cache-kwin-desktop")
        self.assertIn("extra-substituters", self.calls[3])
        self.assertIn("https://nexos-test.cachix.org", self.calls[3])
        self.assertEqual(self.calls[4][-4:], ["cachix", "push", "nexos-test", PATH])
        self.assertIn("https://nexos-test.cachix.org", self.calls[5])
        self.assertIn("extra-trusted-public-keys", self.calls[5])
        self.assertIn(KEY, self.calls[5])
        self.assertNotIn("--recursive", self.calls[5])
        self.assertEqual(len(self.calls), 6)
        self.assertNotIn("fixture-token", str(self.calls))

    def test_authenticated_cache_hit_skips_build_and_upload(self):
        with patch.object(updater, "run", side_effect=self.fake_run):
            self.assertTrue(updater.publish_binary_cache(self.root))
        self.assertEqual(len(self.calls), 3)
        self.assertIn("verify", self.calls[2])
        self.assertFalse(any("build" in call or "cachix" in call for call in self.calls))

    def test_distinct_outputs_only_missing_is_built(self):
        other = "/nix/store/" + "b" * 32 + "-kwin"
        def one_missing(args, root, *, capture=False):
            self.calls.append(args)
            if "eval" in args:
                return other if "desktop-nes" in args[-1] else PATH
            if "verify" in args and args[-1] == other and "push" not in [a for c in self.calls for a in c]:
                raise subprocess.CalledProcessError(1, args)
            if "build" in args:
                return other
        with patch.object(updater, "run", side_effect=one_missing):
            self.assertTrue(updater.publish_binary_cache(self.root))
        self.assertEqual([c[-1] for c in self.calls if "build" in c], [".#cache-kwin-desktop-nes"])
        publication = next(c for c in self.calls if "cachix" in c and "push" in c)
        self.assertEqual(publication[-1], other)
        self.assertNotIn(PATH, publication)
        self.assertEqual(set(self.calls[-1][-2:]), {PATH, other})

    def test_verify_failure_stops_release(self):
        def fail(args, root, *, capture=False):
            if "verify" in args:
                raise subprocess.CalledProcessError(2, args)
            return self.fake_run(args, root, capture=capture)
        with patch.object(updater, "run", side_effect=fail), \
                patch.object(updater, "git_probe", side_effect=self.fake_git):
            with self.assertRaises(subprocess.CalledProcessError):
                updater.publish_binary_cache(self.root)
        self.assertFalse(any(c[0] == "git" and c[1] == "push" for c in self.calls))

    def test_upload_failure_stops_release(self):
        def fail(args, root, *, capture=False):
            if "verify" in args or "cachix" in args:
                self.calls.append(args)
                raise subprocess.CalledProcessError(1, args)
            return self.fake_run(args, root, capture=capture)
        with patch.object(updater, "run", side_effect=fail), \
                patch.object(updater, "git_probe", side_effect=self.fake_git):
            with self.assertRaises(subprocess.CalledProcessError):
                updater.publish_binary_cache(self.root)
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
                updater.publish_binary_cache(self.root)
        self.assertFalse(any("build" in c or "push" in c for c in self.calls))

    def test_optional_python_doc_is_cached_only_when_declared(self):
        doc = "/nix/store/" + "d" * 32 + "-python3.14-3.14.11-doc"
        def missing_doc(args, root, *, capture=False):
            self.calls.append(args)
            if "eval" in args:
                return doc if "python314-doc" in args[-1] else PATH
            if "verify" in args and args[-1] == doc and not any("push" in call for call in self.calls):
                raise subprocess.CalledProcessError(1, args)
            if "build" in args:
                return doc
        with patch.object(updater, "cache_targets", return_value=(*updater.CACHE_TARGETS, "cache-python314-doc")), \
                patch.object(updater, "run", side_effect=missing_doc):
            self.assertTrue(updater.publish_binary_cache(self.root))
        self.assertEqual([c[-1] for c in self.calls if "build" in c], [".#cache-python314-doc"])
        self.assertIn(doc, next(c for c in self.calls if "cachix" in c and "push" in c))
        self.assertEqual(set(self.calls[-1][-2:]), {PATH, doc})

    def test_discover_real_flake_targets(self):
        # Exercise the dynamic query independently of the publisher fixture.
        for names in (list(updater.CACHE_TARGETS), [*updater.CACHE_TARGETS, "cache-python314-doc"]):
            with patch.object(updater, "run", return_value=json.dumps(names)) as command:
                self.assertEqual(discover_targets(self.root), names)
                self.assertIn(".#packages.x86_64-linux", command.call_args.args[0])
        with patch.object(updater, "run", return_value=json.dumps(["cache-python314-doc"])):
            with self.assertRaises(updater.UpdateError):
                discover_targets(self.root)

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
