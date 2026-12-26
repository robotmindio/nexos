"""Exercise updater progress with real Bash/flock and isolated command fixtures."""

from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]
REQUIRED = ("bash", "jq", "flock")

# This helper never runs Nix, rebuilds a system, or accesses the network. Its
# snapshots observe the production script's atomic files at command boundaries.
COMMAND_FIXTURE = r'''
import json, os, shutil, subprocess, sys, time
from pathlib import Path

root = Path(os.environ["NEXOS_TEST_ROOT"])
name = Path(sys.argv[0]).name
args = sys.argv[1:]
run = os.environ.get("NEXOS_TEST_RUN", "single")

def observe(command):
    records = []
    for path in sorted((root / "runtime").glob("*.json")):
        try:
            records.append(json.loads(path.read_text()))
        except FileNotFoundError:
            pass
    event = {"run": run, "command": command, "args": args, "records": records}
    descriptor = os.open(root / "events.jsonl", os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    try:
        os.write(descriptor, (json.dumps(event) + "\n").encode())
    finally:
        os.close(descriptor)

if name == "jq":
    if "-e" in args and str(root / "config/flake.lock") in args:
        observe("configuration")
    if any(args[index:index + 2] == ["--arg", "result"] for index in range(len(args) - 1)):
        observe("record-result")
    os.execv(os.environ["NEXOS_TEST_REAL_JQ"], [os.environ["NEXOS_TEST_REAL_JQ"], *args])

observe(name)
if name == "nix":
    (root / (run + ".fetch-started")).touch()
    if os.environ.get("NEXOS_TEST_HOLD_FETCH") == "yes":
        while not (root / (run + ".release-fetch")).exists():
            time.sleep(0.025)
    code = int(os.environ.get("NEXOS_TEST_FETCH_EXIT", "0"))
    if code:
        sys.exit(code)
    if os.environ.get("NEXOS_TEST_NEW_RELEASE") == "yes":
        staged = Path(args[args.index("--flake") + 1].removeprefix("path:"))
        lock = json.loads((staged / "flake.lock").read_text())
        lock["nodes"]["nexos"]["locked"]["rev"] = "b" * 40
        (staged / "flake.lock").write_text(json.dumps(lock))
elif name == "backup":
    action = args[0]
    variable = "NEXOS_TEST_BACKUP_" + action.removeprefix("_").upper() + "_EXIT"
    code = int(os.environ.get(variable, "0"))
    if code:
        sys.exit(code)
    if action == "_guard" and os.environ.get("NEXOS_TEST_REAL_GUARD") == "yes":
        # The internal transaction command still requires the *same* inherited
        # fd and verifies backup state under that lock.
        completed = subprocess.run([sys.executable, str(root / "real-backup"), "_guard"],
                                   pass_fds=(9,), timeout=3)
        if completed.returncode:
            sys.exit(completed.returncode)
    if action == "_begin":
        (root / (run + ".staged")).write_text(args[-1])
    elif action == "_commit":
        staged = Path((root / (run + ".staged")).read_text())
        shutil.copyfile(staged / "flake.lock", root / "config/flake.lock")
elif name == "graphics":
    code = int(os.environ.get("NEXOS_TEST_GRAPHICS_EXIT", "0"))
    if code:
        sys.exit(code)
    if os.environ.get("NEXOS_TEST_GRAPHICS_REPLY") == "configured":
        (Path(args[0]) / "graphics.nix").write_text("{}\n")
        print("configured")
elif name == "nixos-rebuild":
    if os.environ.get("NEXOS_TEST_SCAN_DURING_REBUILD") == "yes":
        # Model NixOS activation waiting for an independent systemd service's
        # startup while update-nexos still owns its exclusive transaction lock.
        # The child deliberately does not inherit fd 9.
        completed = subprocess.run([sys.executable, str(root / "real-backup"), "scan"],
                                   capture_output=True, text=True, close_fds=True, timeout=3)
        (root / "scan-output").write_text(completed.stdout + completed.stderr)
        if completed.returncode:
            sys.exit(completed.returncode)
    sys.exit(int(os.environ.get("NEXOS_TEST_REBUILD_EXIT", "0")))
else:
    raise AssertionError("Unexpected fixture command: " + name)
'''


@unittest.skipUnless(all(shutil.which(command) for command in REQUIRED)
                     and Path("/proc/self/stat").exists(),
                     "Linux, Bash, jq and flock are required")
class UpdateProgressTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="nexos-progress-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "config"
        self.runtime = self.root / "runtime"
        self.state = self.root / "state"
        self.bin = self.root / "bin"
        for directory in (self.config, self.runtime, self.state, self.bin):
            directory.mkdir()
        lock = {"root": "root", "nodes": {"root": {"inputs": {"nexos": "nexos"}}, "nexos": {
            "original": {"type": "github", "owner": "robotmindio", "repo": "nexos", "ref": "stable"},
            "locked": {"rev": "a" * 40},
        }}}
        (self.config / "flake.lock").write_text(json.dumps(lock))
        self.initial_lock = (self.config / "flake.lock").read_bytes()
        self.previous_status = json.dumps({
            "result": "current", "checkedAt": "2026-01-01T00:00:00Z",
            "startedAt": "2026-01-01T00:00:00Z", "stage": "recording-result",
            "message": "Previous completed check", "exitCode": 0,
        }).encode()
        (self.state / "status.json").write_bytes(self.previous_status)
        for name in ("jq", "nix", "backup", "graphics", "nixos-rebuild"):
            command = self.bin / name
            command.write_text("#!" + sys.executable + "\n" + COMMAND_FIXTURE)
            command.chmod(0o755)
        self.environment = {
            **os.environ,
            "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
            "NEXOS_TEST_ROOT": str(self.root),
            "NEXOS_TEST_REAL_JQ": shutil.which("jq"),
            "NEXOS_SYSTEM_BACKUP": str(self.bin / "backup"),
            "NEXOS_PREPARE_GRAPHICS": str(self.bin / "graphics"),
        }
        source = (SCRIPTS / "update-nexos.sh").read_text()
        for old, new in {
            "(( EUID != 0 ))": "false",
            "/run/lock/update-nexos.lock": self.root / "update.lock",
            "config=/etc/nixos": f"config={self.config}",
            "/var/lib/nexos-updates": self.state,
            "/run/nexos-updates": self.runtime,
            "/etc/.nexos-update.XXXXXXXX": self.root / ".nexos-update.XXXXXXXX",
            "/nix/var/nix/profiles/system/etc/nexos-release": self.root / "boot-flavor",
            "/etc/nexos-release": self.root / "running-flavor",
        }.items():
            source = source.replace(old, str(new))
        self.update = self.root / "update"
        self.update.write_text(source)
        self.update.chmod(0o755)
        # Run the real system-backup CLI with isolated filesystem paths and
        # only the administrative-user gate removed, as done for the shell
        # updater above. All real ownership, lock and backup checks remain.
        backup_source = (SCRIPTS / "nexos-system-backup.py").read_text()
        for original, fixture in {
            "/etc/nixos": self.config,
            "/var/lib/nexos-system-backup": self.root / "system-backups",
            "/nix/var/nix/profiles/system": self.root / "profile",
            "/run/current-system": self.root / "current-system",
            "/run/booted-system": self.root / "booted-system",
            "/nix/var/nix/gcroots/nexos-system-backup": self.root / "gcroots",
            "/run/lock/update-nexos.lock": self.root / "update.lock",
        }.items():
            target = f'Path("{original}")'
            self.assertIn(target, backup_source)
            backup_source = backup_source.replace(target, f"Path({str(fixture)!r})")
        gate = "if os.geteuid() != 0:"
        self.assertIn(gate, backup_source)
        self.real_backup = self.root / "real-backup"
        self.real_backup.write_text(backup_source.replace(gate, "if False:"))
        self.processes = []
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        for process, output in self.processes:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
            output.close()

    def start(self, name="single", **settings):
        output = (self.root / (name + ".output")).open("w")
        environment = {**self.environment, "NEXOS_TEST_RUN": name}
        environment.update({"NEXOS_TEST_" + key: str(value) for key, value in settings.items()})
        if "EXPECTED_RELEASE" in settings:
            environment["NEXOS_EXPECTED_RELEASE"] = settings["EXPECTED_RELEASE"]
        process = subprocess.Popen([str(self.update)], env=environment, stdout=output,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        self.processes.append((process, output))
        return process

    def wait_for(self, predicate, description, timeout=6):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = predicate()
            if result:
                return result
            time.sleep(0.025)
        outputs = {path.name: path.read_text() for path in self.root.glob("*.output")}
        self.fail(f"Timed out waiting for {description}: {outputs}")

    def progress(self, process):
        try:
            return json.loads((self.runtime / f"{process.pid}.json").read_text())
        except FileNotFoundError:
            return None

    def stage(self, process, expected):
        document = self.progress(process)
        return document if document and document["stage"] == expected else None

    def finish(self, process, expected=0):
        code = process.wait(timeout=6)
        output = "\n".join(path.read_text() for path in self.root.glob("*.output"))
        self.assertEqual(code, expected, output)
        self.assertFalse((self.runtime / f"{process.pid}.json").exists())
        deadline = time.monotonic() + 1
        remaining = self.live_process_group(process.pid)
        while remaining and time.monotonic() < deadline:
            time.sleep(0.025)
            remaining = self.live_process_group(process.pid)
        self.assertEqual(remaining, [], "An observer or child survived the completed updater")
        return json.loads((self.state / "status.json").read_text())

    @staticmethod
    def live_process_group(group):
        members = []
        for path in Path("/proc").iterdir():
            if not path.name.isdecimal():
                continue
            try:
                fields = (path / "stat").read_text().rsplit(")", 1)[1].split()
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
            if int(fields[2]) == group and fields[0] not in {"Z", "X", "x"}:
                members.append(int(path.name))
        return members

    def events(self, process):
        path = self.root / "events.jsonl"
        events = [] if not path.exists() else [json.loads(line) for line in path.read_text().splitlines()]
        return [(event, next((record for record in event["records"] if record["pid"] == process.pid), None))
                for event in events]

    def assert_phase(self, process, command, phase, argument=None):
        matches = [(event, record) for event, record in self.events(process)
                   if event["command"] == command and (argument is None or argument in event["args"])]
        self.assertTrue(matches, f"Missing observed command {command} {argument}")
        self.assertTrue(any(record and record["stage"] == phase and record["lockAcquired"]
                            for _, record in matches), matches)

    def assert_lock_free(self):
        result = subprocess.run([shutil.which("flock"), "-n", str(self.root / "update.lock"), "true"],
                                capture_output=True, text=True, timeout=2)
        self.assertEqual(result.returncode, 0, "A child/heartbeat retained the updater lock")

    def assert_runtime_identity(self, process, document):
        self.assertEqual(document["version"], 1)
        self.assertEqual(document["pid"], process.pid)
        self.assertIsInstance(document["processStartTicks"], str)
        ticks = Path(f"/proc/{process.pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        self.assertEqual(document["processStartTicks"], ticks)
        self.assertIsInstance(document["lockAcquired"], bool)
        for field in ("startedAt", "stageStartedAt", "updatedAt"):
            self.assertIsNotNone(datetime.fromisoformat(document[field].replace("Z", "+00:00")).tzinfo)
        self.assertTrue(document["message"])
        mode = (self.runtime / f"{process.pid}.json").stat().st_mode
        self.assertTrue(stat.S_ISREG(mode))
        self.assertEqual(mode & 0o022, 0)

    def test_cancelled_waiter_cannot_overwrite_owner_or_completed_status(self):
        owner = self.start("owner", HOLD_FETCH="yes")
        owner_progress = self.wait_for(lambda: self.stage(owner, "fetching-release"), "owner fetching")
        self.assert_runtime_identity(owner, owner_progress)
        waiter = self.start("waiter")
        waiting = self.wait_for(lambda: self.stage(waiter, "waiting-lock"), "waiter progress before lock")
        self.assert_runtime_identity(waiter, waiting)
        self.assertFalse(waiting["lockAcquired"])
        # lslocks cannot always name the holder of an inherited flock. The
        # owner/waiter records and the actual lock must still be independent.
        self.assertIn(waiting["blockerPid"], (0, owner.pid))
        if waiting["blockerPid"]:
            self.assertTrue(waiting["blocker"])
        self.wait_for(lambda: waiting["message"] in (self.root / "waiter.output").read_text(),
                      "visible lock contention message")
        self.assertEqual((self.state / "status.json").read_bytes(), self.previous_status)
        self.assertEqual(self.progress(owner)["stage"], "fetching-release")
        os.killpg(waiter.pid, signal.SIGTERM)
        self.finish(waiter, 143)
        self.assertEqual((self.state / "status.json").read_bytes(), self.previous_status)
        self.assertIsNone(owner.poll())
        self.assertEqual(self.progress(owner)["stage"], "fetching-release")
        (self.root / "owner.release-fetch").touch()
        self.assertEqual(self.finish(owner)["result"], "current")
        self.assert_lock_free()

    def test_waiter_acquires_lock_only_after_owner_completes(self):
        owner = self.start("owner", HOLD_FETCH="yes")
        self.wait_for(lambda: self.stage(owner, "fetching-release"), "owner fetching")
        waiter = self.start("waiter", HOLD_FETCH="yes")
        self.wait_for(lambda: self.stage(waiter, "waiting-lock"), "waiter queued")
        self.assertFalse((self.root / "waiter.fetch-started").exists())
        (self.root / "owner.release-fetch").touch()
        owner_status = self.finish(owner)
        active = self.wait_for(lambda: self.stage(waiter, "fetching-release"), "waiter owning lock")
        self.assertTrue(active["lockAcquired"])
        self.assertEqual(json.loads((self.state / "status.json").read_text()), owner_status)
        (self.root / "waiter.release-fetch").touch()
        self.assertEqual(self.finish(waiter)["result"], "current")
        self.assertEqual(list(self.runtime.glob("*.json")), [])
        self.assert_lock_free()

    def test_successful_update_exposes_phases_and_completed_details(self):
        process = self.start(NEW_RELEASE="yes")
        completed = self.finish(process)
        self.assertEqual((completed["result"], completed["exitCode"]), ("updated", 0))
        self.assertTrue(completed["startedAt"] and completed["checkedAt"] and completed["message"])
        for command, phase, argument in (
            ("configuration", "checking-configuration", None),
            ("backup", "checking-recovery", "_guard"),
            ("nix", "fetching-release", None),
            ("backup", "preparing-backup", "_begin"),
            ("nixos-rebuild", "building-system", None),
            ("backup", "recording-result", "_commit"),
        ):
            self.assert_phase(process, command, phase, argument)
        self.assertEqual(json.loads((self.config / "flake.lock").read_text())["nodes"]["nexos"]["locked"]["rev"], "b" * 40)
        self.assert_lock_free()

    def test_dispatcher_refuses_release_changed_during_fetch(self):
        process = self.start(NEW_RELEASE="yes", EXPECTED_RELEASE="a" * 40)
        completed = self.finish(process, 1)
        self.assertIn("Stable changed", completed["message"])
        self.assertEqual((self.config / "flake.lock").read_bytes(), self.initial_lock)
        self.assertFalse(any(event["command"] == "nixos-rebuild" for event, _ in self.events(process)))
        self.assertFalse(any(event["command"] == "backup" and event["args"][0] == "_begin" for event,_ in self.events(process)))
        self.assert_lock_free()

    def test_failed_fetch_preserves_phase_exit_status_and_configuration(self):
        process = self.start(FETCH_EXIT=23)
        completed = self.finish(process, 23)
        self.assertEqual(completed["result"], "check-failed")
        self.assertEqual(completed["stage"], "fetching-release")
        self.assertEqual(completed["exitCode"], 23)
        self.assertTrue(completed["message"])
        self.assertEqual((self.config / "flake.lock").read_bytes(), self.initial_lock)
        self.assertFalse(any(event["command"] == "nixos-rebuild" for event, _ in self.events(process)))
        self.assert_lock_free()

    def test_owner_cancellation_records_failure_and_cleans_runtime(self):
        process = self.start(HOLD_FETCH="yes")
        self.wait_for(lambda: (self.root / "single.fetch-started").exists(), "blocked external fetch")
        os.killpg(process.pid, signal.SIGTERM)
        completed = self.finish(process, 143)
        self.assertEqual((completed["result"], completed["stage"], completed["exitCode"]),
                         ("check-failed", "fetching-release", 143))
        self.assertEqual((self.config / "flake.lock").read_bytes(), self.initial_lock)
        self.assert_lock_free()

    def test_graphics_stdout_stays_machine_readable_and_failures_keep_phase(self):
        for name, settings, code, result in (
            ("configured", {"GRAPHICS_REPLY": "configured"}, 0, "restart-required"),
            ("failed", {"GRAPHICS_EXIT": 17}, 17, "graphics-check-failed"),
        ):
            with self.subTest(name=name):
                process = self.start(name, **settings)
                completed = self.finish(process, code)
                self.assertEqual(completed["result"], result)
                self.assert_phase(process, "graphics", "checking-graphics")
                if code:
                    self.assertEqual((completed["stage"], completed["exitCode"]), ("checking-graphics", 17))
                else:
                    self.assert_phase(process, "nixos-rebuild", "building-system", "boot")
                self.assert_lock_free()

    def test_failed_rebuild_aborts_without_erasing_failure_stage(self):
        process = self.start(NEW_RELEASE="yes", REBUILD_EXIT=9)
        completed = self.finish(process, 9)
        self.assertEqual((completed["result"], completed["stage"], completed["exitCode"]),
                         ("apply-failed", "building-system", 9))
        actions = [event["args"][0] for event, record in self.events(process)
                   if record and event["command"] == "backup"]
        self.assertIn("_abort", actions)
        self.assertNotIn("_commit", actions)
        self.assertEqual((self.config / "flake.lock").read_bytes(), self.initial_lock)
        self.assert_lock_free()

    def test_scheduled_scan_returns_during_activation_and_retries_after_unlock(self):
        process = self.start(NEW_RELEASE="yes", SCAN_DURING_REBUILD="yes")
        completed = self.finish(process)
        self.assertEqual((completed["result"], completed["exitCode"]), ("updated", 0))
        self.assert_phase(process, "backup", "preparing-backup", "_begin")
        self.assert_phase(process, "backup", "recording-result", "_commit")
        self.assertIn("scan deferred", (self.root / "scan-output").read_text())
        self.assertFalse((self.root / "system-backups").exists(),
                         "A contended scan touched backup state")
        self.assert_lock_free()

        # The scheduled scan still performs a real snapshot once it can
        # obtain the lock. This is the same CLI the timer will retry.
        scan = subprocess.run([sys.executable, str(self.real_backup), "scan"],
                              capture_output=True, text=True, timeout=3)
        self.assertEqual(scan.returncode, 0, scan.stderr)
        self.assertNotIn("deferred", scan.stdout)
        status = json.loads((self.root / "system-backups/status.json").read_text())
        self.assertEqual(len(status["entries"]), 1)
        self.assert_lock_free()

    def test_explicit_save_waits_for_lock_and_backup_errors_still_fail(self):
        owner = self.start("owner", HOLD_FETCH="yes")
        self.wait_for(lambda: self.stage(owner, "fetching-release"), "owner fetching")
        output = (self.root / "save.output").open("w")
        save = subprocess.Popen([sys.executable, str(self.real_backup), "save"],
                                stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        self.processes.append((save, output))
        with self.assertRaises(subprocess.TimeoutExpired):
            save.wait(timeout=0.3)
        self.assertFalse((self.root / "system-backups").exists())

        (self.root / "owner.release-fetch").touch()
        self.assertEqual(self.finish(owner)["result"], "current")
        self.assertEqual(save.wait(timeout=3), 0, (self.root / "save.output").read_text())
        self.assertTrue((self.root / "system-backups/status.json").exists())
        self.assert_lock_free()

        # A real backup error is not converted into a successful deferral.
        shared = self.config / "unsafe-config.nix"
        shared.write_text("{}\n")
        shared.chmod(0o666)
        for action in ("save", "scan"):
            with self.subTest(action=action):
                failed = subprocess.run([sys.executable, str(self.real_backup), action],
                                        capture_output=True, text=True, timeout=3)
                self.assertEqual(failed.returncode, 1, failed.stdout + failed.stderr)
                self.assertIn("Only root-owned, non-shared system configuration is supported", failed.stderr)
                self.assertNotIn("deferred", failed.stdout)
        self.assert_lock_free()

    def test_inherited_guard_still_requires_the_updater_lock(self):
        process = self.start(REAL_GUARD="yes")
        completed = self.finish(process)
        self.assertEqual((completed["result"], completed["exitCode"]), ("current", 0))
        self.assert_phase(process, "backup", "checking-recovery", "_guard")
        self.assertTrue((self.root / "system-backups/status.json").exists())
        self.assert_lock_free()

        # The internal transaction cannot be invoked without inherited fd 9.
        failed = subprocess.run([sys.executable, str(self.real_backup), "_guard"],
                                capture_output=True, text=True, timeout=3)
        self.assertNotEqual(failed.returncode, 0, failed.stdout + failed.stderr)
        self.assert_lock_free()

    def test_backup_sentinels_keep_their_results_without_rebuilding(self):
        for action, sentinel, code, result in (
            ("GUARD", 75, 0, "restart-required"),
            ("GUARD", 76, 1, "recovery-required"),
            ("BEGIN", 75, 0, "restart-required"),
            ("BEGIN", 76, 1, "recovery-required"),
            ("BEGIN", 77, 0, "held"),
            ("BEGIN", 91, 91, "backup-failed"),
        ):
            with self.subTest(action=action, sentinel=sentinel):
                process = self.start(action + str(sentinel), NEW_RELEASE="yes",
                                     **{"BACKUP_" + action + "_EXIT": sentinel})
                completed = self.finish(process, code)
                self.assertEqual((completed["result"], completed["exitCode"]), (result, code))
                self.assertFalse(any(event["command"] == "nixos-rebuild" and record
                                     for event, record in self.events(process)))
                self.assert_lock_free()


if __name__ == "__main__":
    unittest.main()
