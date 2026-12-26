"""Regression tests using a real scratch filesystem and stand-ins for Nix generations."""

import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("nexos_system_backup", Path(__file__).parents[1] / "nexos-system-backup.py")
backup = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = backup
SPEC.loader.exec_module(backup)


class SystemBackupTest(unittest.TestCase):
    def setUp(self):
        previous = os.umask(0o077)
        self.addCleanup(os.umask, previous)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        base = Path(scratch.name)
        self.paths = backup.Paths(**{key: base / key for key in vars(backup.Paths())})
        self.paths.config.mkdir(mode=0o755)
        self.a, self.b, self.c, self.d = [f"/nix/store/{letter * 32}-nixos-system-test" for letter in "abcd"]
        self.generations = [self.a, self.b, self.c, self.d]
        self.calls = []
        self.set_system(self.a)
        self.write_config(self.paths.config, "a")
        self.patch(backup, "DISK_RESERVE", 0)
        self.patch(backup, "backup_aware", lambda generation: generation in self.generations)
        self.patch(backup, "read_flavor", lambda generation: "server" if generation == self.a else "server-nes")
        self.patch(backup.History, "anchor", self.fake_anchor)
        self.patch(backup.History, "plan_boot", self.fake_plan_boot)
        self.history = self.open_history()

    def patch(self, target, attribute, value):
        handle = patch.object(target, attribute, value)
        handle.start()
        self.addCleanup(handle.stop)

    def open_history(self):
        return backup.History(self.paths, run=self.run_nix)

    def run_nix(self, command, *args):
        self.calls.append((command, *args))
        if command == "nix":
            root = Path(args[-1].split("#")[0].removeprefix("path:"))
            if (root / "flake.nix").read_text() == "server-nes":
                return self.b
            revision = backup.source_revision(backup.read_config(root))
            if revision == "a" * 40 and (root / "graphics.nix").is_file():
                return self.b
            return self.generations[ord(revision[0]) - ord("a")]
        if args[0] == "--query":
            return args[-1]
        if args[0] == "--check-validity":
            return ""
        self.fail(f"Unexpected command {command} {args}")

    @staticmethod
    def fake_anchor(history, name, generation):
        link = history.paths.gcroots / name
        link.unlink(missing_ok=True)
        link.symlink_to(generation)

    @staticmethod
    def fake_plan_boot(history, generation):
        history.paths.profile.unlink()
        history.paths.profile.symlink_to(generation)

    def set_system(self, generation, *places):
        for place in places or ("profile", "current", "booted"):
            link = getattr(self.paths, place)
            link.unlink(missing_ok=True)
            link.symlink_to(generation)

    def write_config(self, directory, release, flavor="server"):
        (directory / "flake.nix").write_text(flavor)
        (directory / "flake.lock").write_text(json.dumps({
            "root": "root", "nodes": {"root": {"inputs": {"nexos": "nexos"}},
                                     "nexos": {"locked": {"rev": release * 40}}},
        }))

    def stage(self, release, flavor="server"):
        directory = Path(tempfile.mkdtemp(dir=self.paths.config.parent))
        shutil.copytree(self.paths.config, directory, dirs_exist_ok=True)
        self.write_config(directory, release, flavor)
        return directory

    def stage_graphics(self):
        directory = self.stage("a", flavor="server with graphics")
        (directory / "graphics.nix").write_text("managed graphics")
        return directory

    def queue_graphics(self):
        self.history.begin("graphics", self.stage_graphics())
        self.set_system(self.b, "profile")
        self.history.commit()

    def finish_update(self, revision, generation, boot=True):
        self.history.begin("update", self.stage(revision))
        self.set_system(generation, "current", "profile")
        self.history.commit()
        if boot:
            self.set_system(generation, "booted")
            self.history.save()
        self.history.retain()

    def test_fresh_initialization_and_public_redaction(self):
        for directory, permissions in ((self.paths.root, 0o755), (self.paths.root / "private", 0o700),
                                       (self.paths.gcroots, 0o700)):
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), permissions)
        private = self.paths.config / "private-name.nix"
        private.write_text("secret-value")
        self.history.save()
        self.history.retain()
        self.history.publish()
        public = self.paths.root / "status.json"
        self.assertEqual(stat.S_IMODE(public.stat().st_mode), 0o644)
        self.assertNotIn("private-name.nix", public.read_text())
        self.assertNotIn("secret-value", public.read_text())
        self.assertIn("Additional configuration files (1)", public.read_text())
        self.paths.root.chmod(0o700)
        with self.assertRaisesRegex(backup.BackupError, "unsafe ownership or permissions"):
            self.open_history()
        self.assertEqual(stat.S_IMODE(self.paths.root.stat().st_mode), 0o700)

    def test_observed_reversion_in_one_second_and_changed_paths(self):
        (self.paths.config / "configuration.nix").write_text("A")
        with patch.object(backup, "now", return_value="2026-12-20T12:00:00Z"):
            original = self.history.save()
            (self.paths.config / "configuration.nix").write_text("B")
            edit = self.history.save()
            (self.paths.config / "configuration.nix").write_text("A")
            reverted = self.history.save()
            self.assertEqual(self.history.save()["id"], reverted["id"])
        self.assertEqual([entry["id"] for entry in self.open_history().entries()],
                         [reverted["id"], edit["id"], original["id"]])
        self.history.publish()
        public_entries = backup.public_status(self.paths)["entries"]
        self.assertEqual(public_entries[0]["changedPaths"], ["configuration.nix"])
        self.assertFalse(public_entries[0]["baseline"])
        self.assertTrue(public_entries[-1]["baseline"])
        self.assertEqual(public_entries[-1]["changedPaths"], [])

    def test_config_only_export_and_corruption(self):
        self.set_system(self.b)
        custom = self.paths.config / "local.nix"
        custom.write_text("personal config")
        custom.chmod(0o640)
        snapshot = self.history.save()
        self.assertFalse(snapshot["paired"])
        artifact = io.BytesIO()
        self.history.export(snapshot["id"], artifact)
        artifact.seek(0)
        with tarfile.open(fileobj=artifact) as archive:
            member = archive.getmember("nixos/local.nix")
            self.assertEqual(member.mode, 0o640)
            self.assertEqual(member.gid, custom.stat().st_gid)
            with archive.extractfile(member) as contents:
                self.assertEqual(contents.read(), b"personal config")
        with self.assertRaisesRegex(backup.BackupError, "no retained"):
            self.history.restore(snapshot["id"])
        snapshot["tree"]["local.nix"]["data"] = "YmFk"
        self.history.write_entry(snapshot)
        with self.assertRaisesRegex(backup.BackupError, "failed verification"):
            self.history.export(snapshot["id"], io.BytesIO())

    def test_failed_update_hold_then_different_update(self):
        original = self.history.save()
        candidate = self.stage("b")
        self.history.begin("update", candidate)
        # Lock acquired by a new process after the previous owner stopped before activation.
        self.history = self.open_history()
        self.history.guard()
        self.assertEqual(self.history.state["heldRelease"], "b" * 40)
        self.assertEqual(backup.fingerprint(backup.read_config(self.paths.config)), original["digest"])
        with self.assertRaises(backup.Held):
            self.history.begin("update", candidate)
        self.finish_update("c", self.c, boot=False)
        self.assertEqual(self.history.state["heldRelease"], "b" * 40)
        self.history.resume()
        self.assertIsNone(self.history.state["heldRelease"])

    def test_interrupted_partial_activation_requires_explicit_restore(self):
        original = self.history.save()
        self.history.begin("update", self.stage("b"))
        self.set_system(self.b, "profile")
        self.history = self.open_history()
        with self.assertRaises(backup.RecoveryRequired):
            self.history.guard()
        self.assertEqual(self.history.state["pending"]["phase"], "blocked")
        with self.assertRaises(backup.RecoveryRequired):
            self.history.resume()
        self.history.restore(original["id"])
        self.assertEqual(backup.effective_system(self.paths.profile), self.a)
        self.assertEqual(self.history.state["heldRelease"], "b" * 40)
        self.assertIsNone(self.history.state["pending"])

    def test_interrupted_restore_replays_configuration_after_boot_planning(self):
        original = self.history.save()
        home = self.paths.config.parent / "home-data"
        home.write_text("user files")
        self.finish_update("b", self.b)
        with patch.object(backup.History, "restore_config", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.history.restore(original["id"])
        self.assertEqual(backup.effective_system(self.paths.profile), self.a)
        self.assertEqual(backup.effective_system(self.paths.current), self.b)
        self.history = self.open_history()
        self.history.reconcile()
        self.assertEqual(backup.source_revision(backup.read_config(self.paths.config)), "a" * 40)
        self.assertEqual(home.read_text(), "user files")
        self.assertEqual(self.history.state["pending"]["phase"], "await-boot")
        with self.assertRaises(backup.Deferred):
            self.history.guard()
        self.set_system(self.a)
        self.history.guard()
        self.assertIsNone(self.history.state["pending"])
        self.assertEqual(self.history.state["heldRelease"], "b" * 40)
        self.assertIn(("nix-store", "--check-validity", self.a), self.calls)

    def test_flavor_pairs_only_for_expected_generation_and_waits_for_boot(self):
        self.history.begin("flavor", self.stage("a", flavor="server-nes"))
        entry = self.history.read_entry(self.history.state["pending"]["target"])
        self.assertFalse(entry["paired"])
        self.set_system(self.b, "profile")
        self.history.commit()
        self.assertEqual((self.paths.config / "flake.nix").read_text(), "server-nes")
        self.assertEqual(self.history.state["pending"]["phase"], "await-boot")
        self.assertFalse(self.history.read_entry(entry["id"])["bootOrder"])
        self.set_system(self.b)
        self.history.guard()
        self.assertTrue(self.history.read_entry(entry["id"])["bootOrder"])
        self.assertIsNone(self.history.state["pending"])

    def test_graphics_commit_is_boot_only_and_keeps_the_stable_lock(self):
        lock = (self.paths.config / "flake.lock").read_bytes()
        staged = self.stage_graphics()
        self.history.begin("graphics", staged)
        selected = self.history.state["pending"]["target"]
        with self.assertRaisesRegex(backup.BackupError, "selected boot generation"):
            self.history.commit()
        self.assertFalse((self.paths.config / "graphics.nix").exists())
        self.set_system(self.b, "profile")
        self.history.commit()
        self.assertEqual(backup.effective_system(self.paths.current), self.a)
        self.assertEqual((self.paths.config / "graphics.nix").read_text(), "managed graphics")
        self.assertEqual((self.paths.config / "flake.lock").read_bytes(), lock)
        self.assertEqual(self.history.state["pending"]["phase"], "await-boot")
        self.assertTrue(self.history.read_entry(selected)["paired"])
        self.assertIsNone(self.history.read_entry(selected)["bootOrder"])
        with self.assertRaises(backup.Deferred):
            self.history.guard()
        self.set_system(self.b)
        self.history.guard()
        self.assertTrue(self.history.read_entry(selected)["bootOrder"])
        self.assertIsNone(self.history.state["pending"])

    def test_graphics_requires_exact_edits_and_a_new_regular_graphics_file(self):
        for name in ("flake.lock", "configuration.nix"):
            with self.subTest(name=name):
                staged = self.stage_graphics()
                path = staged / name
                path.write_bytes(path.read_bytes() + b"\n" if path.exists() else b"unexpected")
                with self.assertRaisesRegex(backup.BackupError, "expected configuration change"):
                    self.history.begin("graphics", staged)
        staged = self.stage_graphics()
        (staged / "graphics.nix").unlink()
        with self.assertRaisesRegex(backup.BackupError, "expected configuration change"):
            self.history.begin("graphics", staged)
        (staged / "graphics.nix").mkdir()
        with self.assertRaisesRegex(backup.BackupError, "new graphics.nix file"):
            self.history.begin("graphics", staged)
        (self.paths.config / "graphics.nix").write_text("user graphics")
        with self.assertRaisesRegex(backup.BackupError, "new graphics.nix file"):
            self.history.begin("graphics", self.stage_graphics())
        self.assertIsNone(self.history.state["pending"])

    def test_interrupted_graphics_boot_uses_the_verified_previous_profile_and_holds_retry(self):
        staged = self.stage_graphics()
        self.history.begin("graphics", staged)
        self.set_system(self.b, "profile")
        self.history = self.open_history()
        with patch.object(backup.History, "plan_boot", autospec=True, side_effect=self.fake_plan_boot) as plan:
            self.history.guard()
        plan.assert_called_once_with(self.history, self.a)
        self.assertEqual(backup.effective_system(self.paths.profile), self.a)
        self.assertFalse((self.paths.config / "graphics.nix").exists())
        self.assertIsNone(self.history.state["pending"])
        self.assertEqual(self.history.state["heldRelease"], "a" * 40)
        with self.assertRaises(backup.Held):
            self.history.begin("graphics", staged)
        self.history.resume()
        self.history.begin("graphics", staged)

    def test_graphics_abort_does_not_repoint_an_unrecorded_selection_or_changed_live_system(self):
        for change in ("profile", "current", "config"):
            with self.subTest(change=change):
                original = self.history.save()
                self.history.begin("graphics", self.stage_graphics())
                self.set_system(self.b, "profile")
                if change == "config":
                    (self.paths.config / "flake.nix").write_text("local edit")
                else:
                    self.set_system(self.c, change)
                with patch.object(backup.History, "plan_boot") as plan:
                    self.history.abort()
                plan.assert_not_called()
                self.assertEqual(self.history.state["pending"]["phase"], "blocked")
                self.set_system(self.a)
                self.history.restore(original["id"])
                self.history.resume()

    def test_graphics_abort_blocks_if_restoring_the_boot_entry_fails_after_setting_the_profile(self):
        self.history.begin("graphics", self.stage_graphics())
        self.set_system(self.b, "profile")

        def fail_boot(history, generation):
            self.fake_plan_boot(history, generation)
            raise backup.BackupError("boot entry update failed")

        with patch.object(backup.History, "plan_boot", autospec=True, side_effect=fail_boot):
            with self.assertRaises(backup.RecoveryRequired):
                self.history.abort()
        self.assertEqual(backup.effective_system(self.paths.profile), self.a)
        self.history = self.open_history()
        self.history.abort()
        self.assertEqual(self.history.state["pending"]["phase"], "blocked")
        self.assertEqual(self.history.state["heldRelease"], "a" * 40)

    def test_same_release_restore_holds_queued_or_booted_graphics_migration(self):
        for boot in (False, True):
            with self.subTest(boot=boot):
                original = self.history.save()
                self.queue_graphics()
                if boot:
                    self.set_system(self.b)
                    self.history.guard()
                self.history.restore(original["id"])
                self.assertEqual(self.history.state["heldRelease"], "a" * 40)
                self.assertFalse((self.paths.config / "graphics.nix").exists())
                if boot:
                    with self.assertRaises(backup.Deferred):
                        self.history.guard()
                    self.set_system(self.a)
                    self.history.guard()
                with self.assertRaises(backup.Held):
                    self.history.begin("graphics", self.stage_graphics())
                if not boot:
                    self.history.resume()
        self.finish_update("c", self.c, boot=False)
        self.assertEqual(self.history.state["heldRelease"], "a" * 40)

    def test_restore_holds_paired_running_release_instead_of_unapplied_pin(self):
        original = self.history.save()
        self.finish_update("b", self.b)
        self.write_config(self.paths.config, "c")
        self.assertFalse(self.history.save()["paired"])
        self.history.state["heldRelease"] = "d" * 40
        self.history.restore(original["id"])
        self.assertEqual(self.history.state["heldRelease"], "b" * 40)
        self.assertEqual(backup.source_revision(backup.read_config(self.paths.config)), "a" * 40)

    def test_retains_current_and_two_booted_generations_and_pre_feature_anchor(self):
        self.patch(backup, "backup_aware", lambda generation: generation != self.a)
        old = self.history.save()
        self.history.retain()
        self.assertTrue((self.paths.gcroots / "pre-feature-boot").is_symlink())
        self.assertFalse(self.history.restorable(old))
        self.finish_update("b", self.b)
        self.finish_update("c", self.c)
        self.finish_update("d", self.d)
        protected = self.history.protected(self.history.entries())
        self.assertEqual({entry["generation"] for entry in self.history.entries() if entry["id"] in protected},
                         {self.d, self.c, self.b})
        self.assertFalse((self.paths.gcroots / "pre-feature-boot").is_symlink())
        self.patch(backup, "MAX_ENTRIES", 3)
        self.history.retain()
        self.assertEqual({entry["id"] for entry in self.history.entries()}, protected)
        self.patch(backup, "MAX_ENTRIES", 2)
        with self.assertRaisesRegex(backup.BackupError, "protected recovery"):
            self.history.retain()
        self.assertEqual({entry["id"] for entry in self.history.entries()}, protected)

    def test_upgrade_and_restore_tree_rejected_by_old_validator(self):
        # A pre-existing v1 restore point remains readable; the running helper
        # must be able to capture valid ordinary names and larger trees.
        prior = self.history.save()
        nested = self.paths.config / ".local settings"
        nested.mkdir()
        special = nested / "configuración + prueba.nix"
        special.write_text("preserve precisely")
        for number in range(300):
            (nested / f"config-{number}.nix").write_text(str(number))
        original = backup.read_config(self.paths.config)
        self.assertGreater(len(original), 256)
        self.assertEqual(self.history.read_entry(prior["id"])["digest"], prior["digest"])
        # Begin the actual transaction, then stand in for Nix activation.
        self.history.begin("update", self.stage("b"))
        pending = self.history.state["pending"]
        before = self.history.read_entry(pending["before"])
        self.assertEqual(before["tree"], original)
        self.assertTrue(self.history.restorable(before))
        self.set_system(self.b, "current", "profile")
        self.history.commit()
        self.assertEqual(backup.source_revision(backup.read_config(self.paths.config)), "b" * 40)
        self.assertEqual(special.read_text(), "preserve precisely")
        self.history.restore(before["id"])
        self.assertEqual(backup.read_config(self.paths.config), original)
        self.set_system(self.a)
        self.history.guard()
        self.assertIsNone(self.history.state["pending"])
        artifact = io.BytesIO()
        self.history.export(before["id"], artifact)
        artifact.seek(0)
        with tarfile.open(fileobj=artifact) as archive:
            with archive.extractfile("nixos/.local settings/configuración + prueba.nix") as contents:
                self.assertEqual(contents.read(), b"preserve precisely")

    def test_new_limits_and_path_traversal_remain_rejected(self):
        for unsafe in ("", ".", "..", "/absolute", "a/b", "a\0b", "x" * 256):
            self.assertFalse(backup.valid_component(unsafe), repr(unsafe))
        for name in (".git", "a b", "configuración.nix", "_temporary", "x" * 255):
            self.assertTrue(backup.valid_component(name), name)
        with patch.object(backup, "MAX_CONFIG_ENTRIES", 3):
            (self.paths.config / "extra").touch()
            with self.assertRaisesRegex(backup.BackupError, "3-entry backup limit"):
                self.history.save()
        self.assertIsNone(self.history.state["pending"])
        snapshot = self.history.save()
        snapshot["tree"]["../escape"] = snapshot["tree"]["flake.nix"]
        snapshot["digest"] = backup.fingerprint(snapshot["tree"])
        self.history.write_entry(snapshot)
        with self.assertRaisesRegex(backup.BackupError, "invalid configuration path"):
            self.history.export(snapshot["id"], io.BytesIO())
        self.assertFalse((self.paths.config.parent / "escape").exists())

    def test_rejects_links_and_out_of_scope_stage_changes(self):
        link = self.paths.config / "parts.nix"
        link.symlink_to("flake.nix")
        with self.assertRaises(backup.BackupError):
            self.history.save()
        link.unlink()
        stage = self.stage("b")
        (stage / "configuration.nix").write_text("unrelated edit")
        with self.assertRaisesRegex(backup.BackupError, "expected configuration change"):
            self.history.begin("update", stage)
        self.assertIsNone(self.history.state["pending"])


if __name__ == "__main__":
    unittest.main()
