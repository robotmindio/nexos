"""Package updater integration tests using temporary Git repos and simulated Nix/network."""
import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "actualizar_nexos.py"
spec = importlib.util.spec_from_file_location("updater", SCRIPT)
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)
SCRIPT_HASH = hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
PAYLOAD = b"a simulated XPI file"
XPI_URL = "https://addons.mozilla.org/firefox/downloads/file/2/ublock_origin-2.0.xpi"
PREFETCH_HASH = "sha256-" + base64.b64encode(b"x" * 32).decode()
VERSIONS = {"modern": "595.112.07", "legacy": "580.178.04"}


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], text=True, stderr=subprocess.DEVNULL
    ).strip()


def check_manifest(root):
    for line in (root / "MANIFEST.sha256").read_text().splitlines():
        digest, name = line.split("  ", 1)
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, name


class Fixture:
    def __init__(self, temp, name, placement="cwd", occupied=False, extras=True, partial_nvidia=False):
        self.base = temp / name
        self.home = self.base / "home"
        self.cwd = self.base / "outside"
        self.data = self.base / "data"
        self.state_dir = self.base / "state"
        self.remote = self.base / "origin.git"
        self.extras = extras
        for path in (self.home, self.cwd, self.remote):
            path.mkdir(parents=True)
        self.source = {
            "cwd": self.base / "project",
            "home": self.home / "src/nexos",
            "clone": self.base / "fixture-source",
        }[placement]
        self.source.mkdir(parents=True)
        git(self.remote, "init", "--quiet", "--bare", "--initial-branch=main")
        git(self.source, "init", "--quiet", "--initial-branch=main")
        git(self.source, "config", "user.name", "Updater test")
        git(self.source, "config", "user.email", "updater@example.invalid")
        (self.source / "profiles").mkdir()
        (self.source / "scripts/tests").mkdir(parents=True)
        files = {
            "flake.nix": '{ inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05"; system.stateVersion = "26.05"; }\n',
            "flake.lock": '{"old": true}\n',
            "nexos.nix": '{}\n',
            "profiles/firefox.nix": 'let ublockOrigin = pkgs.fetchurl { url = "https://addons.mozilla.org/firefox/downloads/file/1/ublock_origin-1.0.xpi"; hash = "sha256-old"; }; in {}\n',
            "profiles/server-nes.nix": 'let dotfiles = pkgs.fetchFromGitHub { owner = "robotmindio"; repo = "nes-dotfiles"; rev = "' + 'a' * 40 + '"; hash = "sha256-old"; }; in {}\n',
            "scripts/nexos-nvidia-gpus.json": json.dumps({
                "schema_version": 1,
                "modern": {"version": VERSIONS["modern"], "pci_ids": ["2808"]},
                "legacy": {"version": VERSIONS["legacy"], "pci_ids": ["1b80"]},
            }) + "\n",
        }
        for name, content in files.items():
            (self.source / name).write_text(content)
        (self.source / "MANIFEST.sha256").write_text("".join(
            hashlib.sha256((self.source / name).read_bytes()).hexdigest() + "  " + name + "\n"
            for name in files
        ))
        git(self.source, "add", ".")
        git(self.source, "commit", "--quiet", "-m", "Stable fixture")
        self.main = git(self.source, "rev-parse", "HEAD")
        git(self.source, "checkout", "--quiet", "-b", "stable")
        (self.source / "stable-only.txt").write_text("Target branch differs from the initial checkout.\n")
        if not extras:
            (self.source / "profiles/server-nes.nix").write_text("{}\n")
            (self.source / "scripts/nexos-nvidia-gpus.json").unlink()
            files.pop("scripts/nexos-nvidia-gpus.json")
            if partial_nvidia:
                name = "scripts/nexos-graphics.py"
                (self.source / name).write_text("# Fixture consumer requiring the missing catalog.\n")
                files[name] = ""
            (self.source / "MANIFEST.sha256").write_text("".join(
                hashlib.sha256((self.source / name).read_bytes()).hexdigest() + "  " + name + "\n"
                for name in files
            ))
        git(self.source, "add", "--all")
        git(self.source, "commit", "--quiet", "-m", "Different stable fixture")
        self.stable = git(self.source, "rev-parse", "HEAD")
        assert self.stable != self.main
        git(self.source, "push", "--quiet", str(self.remote), "main", "stable")
        git(self.source, "remote", "add", "origin", updater.REPOSITORY_URL)
        git(self.source, "checkout", "--quiet", "main")
        if placement == "cwd":
            self.cwd = self.source / "profiles"
            (self.source / "nexos.nix").write_text("{} # user's uncommitted edit\n")
            (self.source / "personal.txt").write_text("user's untracked file\n")
        if occupied:
            (self.home / "nexos").mkdir()
            (self.home / "nexos/keep.txt").write_text("Do not touch this unrelated directory.\n")
        self.source_snapshot = self.snapshot_source()
        self.calls, self.downloads = [], []
        self.selected = dict(VERSIONS)
        self.fail_amo = 0
        self.fail_tests = 0
        self.fail_push = 0
        self.fail_cache = 0
        self.advance_before_push = False
        self.tested_commits = set()
        self.metadata = {"current_version": {"version": "2.0", "file": {
            "url": XPI_URL, "hash": "sha256:" + hashlib.sha256(PAYLOAD).hexdigest(),
            "status": "public",
        }}}

    def snapshot_source(self):
        files = git(self.source, "ls-files", "--cached", "--others", "--exclude-standard").splitlines()
        return (git(self.source, "rev-parse", "HEAD"), git(self.source, "branch", "--show-current"),
                git(self.source, "status", "--porcelain"),
                {name: (self.source / name).read_bytes() for name in files})

    @property
    def state(self):
        return json.loads((self.state_dir / "nexos-updater/state.json").read_text())

    def fake_read(self, url, limit):
        self.downloads.append(url)
        if url == updater.AMO:
            if self.fail_amo:
                self.fail_amo -= 1
                raise OSError("Simulated AMO interruption")
            return json.dumps(self.metadata).encode()
        assert url == XPI_URL, url
        return PAYLOAD

    def fake_run(self, args, cwd, *, capture=False):
        args, cwd = list(args), Path(cwd)
        self.calls.append((args, cwd))
        if args[0] == "nix":
            if args[len(updater.NIX):len(updater.NIX) + 2] == ["flake", "update"]:
                (cwd / "flake.lock").write_text('{"new": true}\n')
            elif "eval" in args:
                return json.dumps(self.selected)
            elif "prefetch-file" in args:
                return json.dumps({"hash": PREFETCH_HASH})
            elif "check" in args:
                assert args[len(updater.NIX):] == ["flake", "check", "--no-build", "--no-update-lock-file"]
                assert git(cwd, "status", "--porcelain") == ""
            elif "shell" in args:
                assert args[-8:] == ["--command", "python3", "-m", "unittest", "discover", "-s", "scripts/tests", "-v"]
                assert git(cwd, "status", "--porcelain") == ""
                assert git(cwd, "rev-parse", "HEAD") != self.main
                check_manifest(cwd)
                if self.fail_tests:
                    self.fail_tests -= 1
                    raise subprocess.CalledProcessError(1, args)
                self.tested_commits.add(git(cwd, "rev-parse", "HEAD"))
            else:
                raise AssertionError(f"Unexpected Nix command in the package update: {args}")
            return "" if capture else None
        assert args[0] == "git", args
        if args[:2] == ["git", "ls-remote"]:
            assert args == ["git", "ls-remote", updater.DOTFILES, "HEAD"]
            return "b" * 40 + "\tHEAD"
        if args[:2] == ["git", "clone"]:
            assert args[2:6] == ["--branch", "stable", "--single-branch", updater.REPOSITORY_URL], args
            result = subprocess.run(args[:5] + [str(self.remote), args[6]], cwd=cwd,
                                    text=True, capture_output=True, check=True)
            git(Path(args[6]), "remote", "set-url", "origin", updater.REPOSITORY_URL)
            return result.stdout.strip() if capture else None
        if args[:2] == ["git", "fetch"]:
            assert args == ["git", "fetch", "origin", "refs/heads/stable"]
            args = ["git", "fetch", str(self.remote), "refs/heads/stable"]
        elif args[:2] == ["git", "push"]:
            commit = git(cwd, "rev-parse", "HEAD")
            assert args == ["git", "push", "--no-follow-tags", "origin", commit + ":refs/heads/stable"], args
            assert git(cwd, "status", "--porcelain") == ""
            assert commit in self.tested_commits
            assert self.state["phase"] == "publishing"
            assert self.state["verified_commit"] == commit
            assert self.state["target_branch"] == "stable"
            if self.fail_push:
                self.fail_push -= 1
                raise subprocess.CalledProcessError(1, args)
            if self.advance_before_push:
                self.advance_before_push = False
                racer = self.base / "concurrent-checkout"
                git(self.base, "clone", "--quiet", "--branch", "stable", str(self.remote), str(racer))
                git(racer, "config", "user.name", "Concurrent fixture")
                git(racer, "config", "user.email", "concurrent@example.invalid")
                (racer / "concurrent.txt").write_text("Concurrent remote commit\n")
                git(racer, "add", "concurrent.txt")
                git(racer, "commit", "--quiet", "-m", "Advance stable concurrently")
                git(racer, "push", "--quiet", "origin", "stable")
            args = ["git", "push", "--no-follow-tags", str(self.remote), commit + ":refs/heads/stable"]
        else:
            assert args[1] in {"rev-parse", "worktree", "diff", "add", "commit", "-c", "status"}, args
        result = subprocess.run(args, cwd=cwd, text=True, capture_output=True, check=True)
        return result.stdout.strip() if capture else None

    def wait_for_cache(self, root, head):
        if self.fail_cache:
            self.fail_cache -= 1
            raise updater.UpdateError("Simulated interruption after push")

    def invoke(self, expected):
        previous_cwd = Path.cwd()
        output = io.StringIO()
        expected_base = git(self.remote, "rev-parse", "stable")
        original_which = updater.shutil.which
        env = {
            "PATH": os.environ["PATH"], "HOME": str(self.home),
            "XDG_DATA_HOME": str(self.data), "XDG_STATE_HOME": str(self.state_dir),
            "XDG_CONFIG_HOME": str(self.base / "config"),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C",
        }
        try:
            os.chdir(self.cwd)
            with patch.dict(os.environ, env, clear=True), \
                    patch.object(updater, "__file__", str(self.base / "script/actualizar_nexos.py")), \
                    patch.object(updater, "run", self.fake_run), \
                    patch.object(updater, "wait_for_release_cache", self.wait_for_cache), \
                    patch.object(updater, "read_url", self.fake_read), \
                    patch.object(updater, "urlopen", side_effect=AssertionError("Unexpected real network")), \
                    patch.object(updater.shutil, "which", lambda name: "/simulated/nix" if name == "nix" else original_which(name)), \
                    patch.object(sys, "argv", ["actualizar_nexos.py"]), \
                    contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                result = updater.main()
        finally:
            os.chdir(previous_cwd)
        assert result == expected, output.getvalue()
        assert self.snapshot_source() == self.source_snapshot
        assert git(self.source, "rev-parse", "main") == self.main
        assert git(self.source, "rev-parse", "stable") == self.stable
        assert git(self.remote, "rev-parse", "main") == self.main
        assert git(self.remote, "symbolic-ref", "HEAD") == "refs/heads/main"
        assert self.state["base"] == expected_base or (self.state["phase"] == "published" and self.state["verified_commit"] == expected_base)
        assert self.state["target_branch"] == "stable"
        return Path(self.state["worktree"])

    def check_published(self, candidate):
        assert self.state["phase"] == "published"
        assert "nixos-unstable" in (candidate / "flake.nix").read_text()
        assert 'system.stateVersion = "26.05"' in (candidate / "flake.nix").read_text()
        assert (candidate / "stable-only.txt").exists()
        assert "ublock_origin-2.0.xpi" in (candidate / "profiles/firefox.nix").read_text()
        assert "sha256-" + base64.b64encode(hashlib.sha256(PAYLOAD).digest()).decode() in (candidate / "profiles/firefox.nix").read_text()
        dotfiles = (candidate / "profiles/server-nes.nix").read_text()
        if self.extras:
            assert "b" * 40 in dotfiles and PREFETCH_HASH in dotfiles
        else:
            assert dotfiles == "{}\n"
            assert not any(args[:2] == ["git", "ls-remote"] for args, _ in self.calls)
            assert not any(args[0] == "nix" and "eval" in args for args, _ in self.calls)
        assert git(candidate, "status", "--porcelain") == ""
        assert self.state["verified_commit"] == git(candidate, "rev-parse", "HEAD")
        assert git(self.remote, "rev-parse", "stable") == self.state["verified_commit"]
        check_manifest(candidate)

    def assert_resume_without_downloads(self, start, downloads):
        assert len(self.downloads) == downloads
        for args, _ in self.calls[start:]:
            assert not (args[0] == "nix" and ("update" in args or "prefetch-file" in args)), args
            assert not (args[0] == "git" and args[1] in {"ls-remote", "clone", "worktree"}), args



@unittest.skipUnless(shutil.which("git"), "Git is required for local updater fixtures")
class PackageUpdaterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="nexos-package-update-tests-")
        self.addCleanup(temporary.cleanup)
        self.temp = Path(temporary.name)
        environment = patch.dict(os.environ, {
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
        })
        environment.start()
        self.addCleanup(environment.stop)

    def tearDown(self):
        self.assertEqual(hashlib.sha256(SCRIPT.read_bytes()).hexdigest(), SCRIPT_HASH)

    @unittest.skipUnless(shutil.which("bash"), "Bash is required for the launcher fixture")
    def test_launcher_passes_resolved_root_arguments_and_exit_status(self):
        checkout = self.temp / "checkout with spaces"
        outside = self.temp / "elsewhere"
        fake_bin = self.temp / "fake-bin"
        for directory in (checkout, outside, fake_bin):
            directory.mkdir()
        shutil.copyfile(SCRIPT.with_suffix(".sh"), checkout / "actualizar_nexos.sh")
        shutil.copyfile(SCRIPT, checkout / "actualizar_nexos.py")
        capture = self.temp / "nix-call.json"
        fake_nix = fake_bin / "nix"
        fake_nix.write_text(
            "#!" + sys.executable + "\n"
            "import json, os, sys\n"
            "with open(os.environ['NEXOS_TEST_CAPTURE'], 'w') as stream:\n"
            "    json.dump({'argv': sys.argv[1:], 'root': os.environ.get('NEXOS_UPDATE_ROOT')}, stream)\n"
            "sys.exit(37)\n"
        )
        fake_nix.chmod(0o755)
        environment = dict(os.environ, PATH=str(fake_bin) + os.pathsep + os.environ["PATH"],
                           NEXOS_TEST_CAPTURE=str(capture))
        arguments = ["--fixture-argument", "value with spaces"]
        result = subprocess.run(
            [shutil.which("bash"), "../checkout with spaces/actualizar_nexos.sh", *arguments],
            cwd=outside, env=environment, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 37, result.stderr)
        invocation = json.loads(capture.read_text())
        self.assertEqual(invocation["root"], str(checkout.resolve()))
        command = invocation["argv"][invocation["argv"].index("--command") + 1:]
        self.assertEqual(command, ["python3", str(checkout / "actualizar_nexos.py"), *arguments])

    def test_canonical_repository_urls(self):
        accepted = (
            "https://github.com/robotmindio/nexos", "https://github.com/robotmindio/nexos.git/",
            "git@github.com:robotmindio/nexos.git", "git@github.com:robotmindio/nexos/",
            "ssh://git@github.com/robotmindio/nexos.git", "git://github.com/robotmindio/nexos.git",
        )
        rejected = (
            "https://github.com/someone/nexos.git", "git@github.com:someone/nexos.git",
            "https://github.com/robotmindio/nexos-fork.git", "https://github.com/robotmindio/nexos/extra",
            "https://github.com.evil.invalid/robotmindio/nexos.git",
            "https://evil.invalid/github.com/robotmindio/nexos.git",
            "https://github.com@evil.invalid/robotmindio/nexos.git",
            "git@github.com.evil.invalid:robotmindio/nexos.git", "/tmp/robotmindio/nexos",
            "http://github.com/robotmindio/nexos.git",
        )
        for expected, urls in ((True, accepted), (False, rejected)):
            for url in urls:
                with self.subTest(url=url):
                    self.assertEqual(updater.is_nexos_url(url), expected)

    def test_publishes_stable_from_main_checkout_and_starts_next_candidate(self):
        fixture = Fixture(self.temp, "publish")
        first = fixture.invoke(0)
        fixture.check_published(first)
        self.assertEqual(Path(fixture.state["repo"]), fixture.source)
        self.assertEqual(git(fixture.source, "branch", "--show-current"), "main")
        self.assertFalse(any(args[:2] == ["git", "clone"] for args, _ in fixture.calls))
        first_branch = fixture.state["branch"]
        second = fixture.invoke(0)
        fixture.check_published(second)
        self.assertNotEqual(second, first)
        self.assertTrue(first.exists())
        self.assertNotEqual(fixture.state["branch"], first_branch)

    def test_discovery_clone_and_occupied_home(self):
        for placement, occupied in (("home", False), ("clone", False), ("clone", True)):
            with self.subTest(placement=placement, occupied=occupied):
                fixture = Fixture(self.temp, placement + str(occupied), placement=placement, occupied=occupied)
                fixture.check_published(fixture.invoke(0))
                if placement == "home":
                    self.assertEqual(Path(fixture.state["repo"]), fixture.source)
                    self.assertFalse(any(args[:2] == ["git", "clone"] for args, _ in fixture.calls))
                    continue
                destination = fixture.data / "nexos-updater/checkout" if occupied else fixture.home / "nexos"
                self.assertEqual(Path(fixture.state["repo"]), destination)
                self.assertEqual(git(destination, "branch", "--show-current"), "stable")
                self.assertEqual(git(destination, "rev-parse", "HEAD"), fixture.stable)
                if occupied:
                    self.assertEqual((fixture.home / "nexos/keep.txt").read_text(), "Do not touch this unrelated directory.\n")
                    self.assertEqual(list((fixture.home / "nexos").iterdir()), [fixture.home / "nexos/keep.txt"])

    def test_preparation_failure_retries_same_candidate_without_publishing(self):
        fixture = Fixture(self.temp, "preparation")
        fixture.fail_amo = 1
        candidate = fixture.invoke(1)
        self.assertEqual(fixture.state["phase"], "preparing")
        self.assertFalse(any(args[:2] == ["git", "push"] for args, _ in fixture.calls))
        self.assertEqual(fixture.invoke(0), candidate)
        fixture.check_published(candidate)
        self.assertEqual(fixture.downloads.count(updater.AMO), 2)
        self.assertEqual(sum(args[0] == "nix" and "update" in args for args, _ in fixture.calls), 2)
        self.assertEqual(sum(args[:2] == ["git", "worktree"] for args, _ in fixture.calls), 1)

    def test_nvidia_mismatch_resumes_without_new_downloads(self):
        fixture = Fixture(self.temp, "nvidia")
        fixture.selected["modern"] = "620.85.02"
        candidate = fixture.invoke(3)
        self.assertEqual(fixture.state["phase"], "checking")
        self.assertFalse(any(args[:2] == ["git", "push"] for args, _ in fixture.calls))
        catalog_path = candidate / "scripts/nexos-nvidia-gpus.json"
        original_catalog = catalog_path.read_bytes()
        start, downloads = len(fixture.calls), len(fixture.downloads)
        self.assertEqual(fixture.invoke(3), candidate)
        self.assertEqual(catalog_path.read_bytes(), original_catalog)
        fixture.assert_resume_without_downloads(start, downloads)
        catalog = json.loads(original_catalog)
        catalog["modern"] = {"version": fixture.selected["modern"], "pci_ids": ["2808", "2809"]}
        catalog_path.write_text(json.dumps(catalog) + "\n")  # Synthetic reviewed replacement.
        start = len(fixture.calls)
        self.assertEqual(fixture.invoke(0), candidate)
        fixture.assert_resume_without_downloads(start, downloads)
        fixture.check_published(candidate)

    def test_optional_integrations_must_be_complete(self):
        absent = Fixture(self.temp, "without-extras", extras=False)
        absent.check_published(absent.invoke(0))
        partial = Fixture(self.temp, "partial-nvidia", extras=False, partial_nvidia=True)
        partial.invoke(1)
        self.assertEqual(partial.state["phase"], "checking")
        self.assertFalse(any(args[:2] == ["git", "push"] for args, _ in partial.calls))
        self.assertEqual(git(partial.remote, "rev-parse", "stable"), partial.stable)

    def test_failed_tests_prevent_publication(self):
        fixture = Fixture(self.temp, "test-failure")
        fixture.fail_tests = 1
        self.assertTrue(fixture.invoke(1).exists())
        self.assertEqual(fixture.state["phase"], "checking")
        self.assertFalse(any(args[:2] == ["git", "push"] for args, _ in fixture.calls))
        self.assertEqual(git(fixture.remote, "rev-parse", "stable"), fixture.stable)

    def test_publication_retry_revalidates_only_if_candidate_changed(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                fixture = Fixture(self.temp, "publish-retry-" + str(changed))
                fixture.fail_push = 1
                candidate = fixture.invoke(1)
                self.assertEqual(fixture.state["phase"], "publishing")
                self.assertEqual(git(fixture.remote, "rev-parse", "stable"), fixture.stable)
                verified = fixture.state["verified_commit"]
                if changed:
                    (candidate / "nexos.nix").write_text("{} # reviewed correction\n")
                start = len(fixture.calls)
                self.assertEqual(fixture.invoke(0), candidate)
                new_calls = fixture.calls[start:]
                if changed:
                    self.assertTrue(any(args[0] == "nix" and "shell" in args for args, _ in new_calls))
                    self.assertNotEqual(fixture.state["verified_commit"], verified)
                else:
                    self.assertFalse(any(args[0] == "nix" for args, _ in new_calls))
                    self.assertEqual(fixture.state["verified_commit"], verified)
                fixture.check_published(candidate)

    def test_cache_wait_resumes_after_stable_push_without_another_push(self):
        fixture = Fixture(self.temp, "cache-wait")
        fixture.fail_cache = 1
        candidate = fixture.invoke(1)
        self.assertEqual(fixture.state["phase"], "waiting-cache")
        head = fixture.state["verified_commit"]
        self.assertEqual(git(fixture.remote, "rev-parse", "stable"), head)
        start, downloads = len(fixture.calls), len(fixture.downloads)
        self.assertEqual(fixture.invoke(0), candidate)
        self.assertEqual(fixture.state["phase"], "published")
        self.assertEqual(git(fixture.remote, "rev-parse", "stable"), head)
        fixture.assert_resume_without_downloads(start, downloads)
        self.assertFalse(any(args[:2] == ["git", "push"] for args, _ in fixture.calls[start:]))

    def test_legacy_states_are_archived_and_never_published(self):
        for target in (None, "main"):
            with self.subTest(target=target):
                fixture = Fixture(self.temp, "legacy-" + str(target))
                old = fixture.base / "old-main-candidate"
                branch = "update/packages-legacy-main"
                git(fixture.source, "worktree", "add", "--quiet", "-b", branch, str(old), fixture.main)
                (old / "legacy-only.txt").write_text("Old main candidate must never be published.\n")
                git(old, "add", "legacy-only.txt")
                git(old, "commit", "--quiet", "-m", "Old main candidate")
                old_commit = git(old, "rev-parse", "HEAD")
                old_state = {"repo": str(fixture.source), "worktree": str(old), "branch": branch,
                             "base": fixture.main, "phase": "publishing", "verified_commit": old_commit}
                if target:
                    old_state["target_branch"] = target
                state_dir = fixture.state_dir / "nexos-updater"
                state_dir.mkdir(parents=True)
                (state_dir / "state.json").write_text(json.dumps(old_state))
                fresh = fixture.invoke(0)
                fixture.check_published(fresh)
                self.assertNotEqual(fresh, old)
                self.assertTrue(old.exists())
                self.assertFalse((fresh / "legacy-only.txt").exists())
                self.assertFalse(any(old_commit + ":" in " ".join(args) for args, _ in fixture.calls))
                archived = state_dir.glob("previous-state-*.json")
                self.assertTrue(any(json.loads(path.read_text()) == old_state for path in archived))

    def test_non_fast_forward_rejection_never_forces_remote(self):
        fixture = Fixture(self.temp, "non-fast-forward")
        fixture.advance_before_push = True
        candidate = fixture.invoke(1)
        self.assertEqual(fixture.state["phase"], "publishing")
        remote_commit = git(fixture.remote, "rev-parse", "stable")
        self.assertNotIn(remote_commit, {fixture.stable, fixture.state["verified_commit"]})
        old_state = fixture.state
        old_head = git(candidate, "rev-parse", "HEAD")
        fresh = fixture.invoke(0)
        self.assertNotEqual(fresh, candidate)
        self.assertEqual(git(candidate, "rev-parse", "HEAD"), old_head)
        self.assertEqual(fixture.state["base"], remote_commit)
        self.assertTrue((fresh / "concurrent.txt").is_file())
        self.assertTrue(any(json.loads(path.read_text()) == old_state
                            for path in (fixture.state_dir / "nexos-updater").glob("previous-state-*.json")))
        fixture.check_published(fresh)
        for args, _ in fixture.calls:
            if args[:2] == ["git", "push"]:
                self.assertFalse(any(arg.startswith("--force") or arg.startswith("+") for arg in args))

    def test_failed_candidate_restarts_from_new_stable_preserving_local_edits(self):
        for phase in ("preparing", "checking"):
            with self.subTest(phase=phase):
                fixture = Fixture(self.temp, "stale-" + phase)
                if phase == "preparing":
                    fixture.fail_amo = 1
                else:
                    fixture.fail_tests = 1
                old = fixture.invoke(1)
                old_state = fixture.state
                self.assertEqual(old_state["phase"], phase)
                old_head = git(old, "rev-parse", "HEAD")
                (old / "local-review.txt").write_text("Keep my work.\n")
                (old / "nexos.nix").write_text("{} # local edit\n")
                old_status = git(old, "status", "--porcelain")
                # Simulate a fix merged into stable while the candidate was failing.
                upstream = fixture.base / "upstream-fix"
                git(fixture.base, "clone", "--quiet", "--branch", "stable", str(fixture.remote), str(upstream))
                git(upstream, "config", "user.name", "Release maintainer")
                git(upstream, "config", "user.email", "release@example.invalid")
                (upstream / "fixed-test.txt").write_text("Updated test fixture.\n")
                git(upstream, "add", "fixed-test.txt")
                git(upstream, "commit", "--quiet", "-m", "Fix regression in stable")
                git(upstream, "push", "--quiet", "origin", "stable")
                fresh = fixture.invoke(0)
                self.assertNotEqual(fresh, old)
                self.assertEqual(git(old, "rev-parse", "HEAD"), old_head)
                self.assertEqual(git(old, "status", "--porcelain"), old_status)
                self.assertEqual((old / "local-review.txt").read_text(), "Keep my work.\n")
                self.assertEqual((old / "nexos.nix").read_text(), "{} # local edit\n")
                self.assertTrue((fresh / "fixed-test.txt").is_file())
                self.assertFalse((fresh / "local-review.txt").exists())
                self.assertTrue(any(json.loads(path.read_text()) == old_state
                                    for path in (fixture.state_dir / "nexos-updater").glob("previous-state-*.json")))
                fixture.check_published(fresh)

    def test_bad_xpi_hash_is_rejected_before_rewriting_pin(self):
        fixture = Fixture(self.temp, "bad-xpi")
        profile = fixture.source / "profiles/firefox.nix"
        before = profile.read_bytes()
        fixture.metadata["current_version"]["file"]["hash"] = "sha256:" + "0" * 64
        with patch.object(updater, "read_url", fixture.fake_read), self.assertRaises(updater.UpdateError):
            updater.update_ublock(fixture.source)
        self.assertEqual(profile.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
