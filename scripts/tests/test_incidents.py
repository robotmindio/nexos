import fcntl
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
COLLECTOR = SCRIPTS / "nexos-incidents.py"
spec = importlib.util.spec_from_file_location("nexos_incidents", COLLECTOR)
incidents = importlib.util.module_from_spec(spec)
spec.loader.exec_module(incidents)
BOOT = "1" * 32
REVISION = "a" * 40
PRIVATE = "DoNotStore-Secret-User-Serial-192.0.2.1-/home/private"


class CollectorTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.state_dir = self.root / "incident-state"
        self.release = self.root / "release.json"
        self.release.write_text(json.dumps({"revision": REVISION, "hostname": PRIVATE}))
        self.update_status = self.root / "update.json"
        self.fixture = self.root / "journal.jsonl"
        self.fixture.write_text("")
        self.calls = self.root / "calls.jsonl"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        journalctl = self.bin / "journalctl"
        # This is a journalctl command double. The real collector subprocess,
        # cursor argv, parsing, queue transactions and file permissions run.
        journalctl.write_text(f"#!{sys.executable}\n" + r'''
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["TEST_CALLS"], "a") as log:
    log.write(json.dumps(args) + "\n")
mode = os.environ.get("TEST_MODE", "")
lines = Path(os.environ["TEST_JOURNAL"]).read_text().splitlines()
metadata = next((a for a in args if a.startswith("--output-fields=")), "").split("=", 1)[-1]
metadata_only = "MESSAGE" not in metadata.split(",")
inclusive = next((a.split("=", 1)[1] for a in args if a.startswith("--cursor=")), None)
exclusive = next((a.split("=", 1)[1] for a in args if a.startswith("--after-cursor=")), None)
cursor = inclusive or exclusive
if mode == "source-error" or mode == "anchor-error" and inclusive:
    sys.exit(1)
if cursor and mode != "replay-prefix" and not (mode == "replay-full" and not metadata_only):
    found = next((i for i, line in enumerate(lines) if json.loads(line).get("__CURSOR") == cursor), None)
    # Like journal cursor seeking, an absent cursor may yield the nearest
    # retained entry, not an error; the collector must verify exact identity.
    if found is not None:
        lines = lines[found + (1 if exclusive else 0):]
for line in lines:
    if metadata_only:
        entry = json.loads(line)
        print(json.dumps({k: entry[k] for k in ("__CURSOR", "__REALTIME_TIMESTAMP", "_BOOT_ID")
                          if k in entry}), flush=True)
    else:
        print(line, flush=True)
if mode == "malformed" and not metadata_only:
    print("invalid journal line", flush=True)
if mode in ("truncated-error", "truncated-success") and not metadata_only:
    sys.stdout.write("{")
    sys.stdout.flush()
sys.exit(1 if mode in ("fail", "truncated-error") and not metadata_only else 0)
''')
        journalctl.chmod(0o700)
        self.env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}",
                    "TEST_JOURNAL": str(self.fixture), "TEST_CALLS": str(self.calls)}

    def entry(self, i, message, *, boot=BOOT, **extra):
        return {"__CURSOR": f"s=fixture;i={i}", "__REALTIME_TIMESTAMP": str(1700000000000000 + i),
                "_BOOT_ID": boot, "_TRANSPORT": "kernel", "MESSAGE": message, "UID": PRIVATE,
                **extra}

    def feed(self, *entries):
        self.fixture.write_text("".join(json.dumps(entry) + "\n" for entry in entries))

    def run_collector(self, *args, mode="", expected=0):
        proc = subprocess.run(
            [sys.executable, str(COLLECTOR), "--state-dir", str(self.state_dir),
             "--update-status", str(self.update_status), "--release-info", str(self.release), *args],
            capture_output=True, text=True, timeout=25, env={**self.env, "TEST_MODE": mode},
        )
        self.assertEqual(proc.returncode, expected, (proc.stdout, proc.stderr))
        self.assertNotIn(PRIVATE, proc.stdout + proc.stderr)
        return proc

    def state(self):
        return json.loads((self.state_dir / "state.json").read_text())

    def calls_read(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def set_update(self, result, when="2026-12-30T00:00:00Z", **extra):
        self.update_status.write_text(json.dumps({
            "result": result, "checkedAt": when, "startedAt": "ignored", "stage": "building-system",
            "exitCode": 1, "message": PRIVATE, "arbitrary": PRIVATE, **extra,
        }))

    def test_allowlisted_types_redact_every_raw_field_and_group_repeated_incidents(self):
        self.feed(
            self.entry(1, f"EXT4-fs (nvme0n1p5): unable to read superblock {PRIVATE}"),
            self.entry(2, f"Buffer I/O error on dev nvme0n1p3 {PRIVATE}"),
            self.entry(3, f"Buffer I/O error on dev nvme0n1p4 {PRIVATE}"),
            self.entry(4, f"pcieport AER: Uncorrected (Fatal) error {PRIVATE}"),
            self.entry(5, f"pcieport PCIe Bus Error: severity=Corrected {PRIVATE}"),
            self.entry(6, f"nouveau GPU fault {PRIVATE}"),
            self.entry(7, f"Oops: page fault {PRIVATE}"),
            self.entry(8, f"Out of memory: Killed process {PRIVATE}"),
            self.entry(9, f"NVRM: Xid {PRIVATE}"),
            self.entry(10, PRIVATE, _TRANSPORT="journal", _PID="1",
                       MESSAGE_ID=incidents.UNIT_FAILURE_IDS[1], UNIT="nexos-system-backup.service",
                       UNIT_RESULT="timeout"),
            self.entry(11, PRIVATE, _TRANSPORT="journal", _PID="1",
                       MESSAGE_ID=incidents.UNIT_FAILURE_IDS[0], UNIT=PRIVATE),
            self.entry(12, PRIVATE, _TRANSPORT="journal", _PID="123",
                       MESSAGE_ID=incidents.UNIT_FAILURE_IDS[0], UNIT="update-nexos.service"),
            self.entry(13, PRIVATE),
        )
        self.set_update("recovery-required")
        self.run_collector()
        persisted = (self.state_dir / "state.json").read_text()
        self.assertNotIn(PRIVATE, persisted)
        for raw in ("nvme0n1p5", "nvme0n1p3", "hostname", "MESSAGE", "arbitrary", "UID"):
            self.assertNotIn(raw, persisted)
        data = self.state()
        self.assertEqual(data["cursor"], "s=fixture;i=13")
        self.assertEqual(len(data["records"]), 10)
        self.assertEqual({r["kind"] for r in data["records"]}, {
            "filesystem_io", "storage_io", "pcie_aer", "kernel_crash",
            "gpu_fault", "kernel_oom", "service_failure", "update_failure",
        })
        for record in data["records"]:
            self.assertEqual(set(record), incidents.RECORD_KEYS)
            self.assertEqual(record["observed_release"], REVISION)
        storage = next(r for r in data["records"] if r["kind"] == "storage_io")
        self.assertEqual((storage["scope"], storage["count"]), ("nvme", 2))
        self.assertEqual(storage["last_seen_us"], 1700000000000003)
        update = next(r for r in data["records"] if r["source"] == "updater")
        self.assertEqual((update["result"], update["stage"], update["exit_code"], update["boot_id"]),
                         ("recovery-required", "building-system", 1, None))
        self.assertEqual(stat.S_IMODE((self.state_dir / "state.json").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.state_dir.stat().st_mode), 0o700)
        self.assertEqual((self.state_dir / "state.json").stat().st_uid, os.geteuid())
        arguments = self.calls_read()[0]
        self.assertIn("--since=24 hours ago", arguments)
        self.assertIn("_TRANSPORT=kernel", arguments)
        self.assertIn("_PID=1", arguments)
        self.assertNotIn("--all", arguments)

    def test_batches_advance_in_order_and_restart_or_replay_never_double_counts(self):
        self.feed(*(self.entry(i, "Buffer I/O error on dev nvme0n1p1") for i in range(1, 6)))
        self.set_update("apply-failed")
        self.run_collector("--batch-limit", "2")
        first = self.state()
        self.assertEqual(first["cursor"], "s=fixture;i=2")
        self.run_collector("--batch-limit", "2")
        self.assertEqual(self.state()["cursor"], "s=fixture;i=4")
        self.run_collector("--batch-limit", "2")
        completed = self.state()
        self.assertEqual(completed["cursor"], "s=fixture;i=5")
        self.assertEqual([r["count"] for r in completed["records"]], [5, 1])
        calls = self.calls_read()
        for cursor in ("s=fixture;i=2", "s=fixture;i=4"):
            self.assertTrue(any("--cursor=" + cursor in args for args in calls))
            self.assertTrue(any("--after-cursor=" + cursor in args for args in calls))
        self.run_collector()
        self.assertEqual(self.state(), completed)
        # Partial replay prefixes and a full stream disagreeing with metadata
        # must never regress the committed cursor. Verify recovery by retry.
        self.run_collector("--batch-limit", "2", mode="replay-prefix", expected=1)
        failed = self.state()
        self.assertEqual(failed["cursor"], completed["cursor"])
        self.assertEqual(failed["records"], completed["records"])
        self.assertEqual(failed["journal_blocker"], "cursor-gap")
        self.run_collector()
        self.assertEqual(self.state(), completed)
        # A new successor is visible in metadata, but a faulty full stream
        # replaying older events must still be rejected.
        self.feed(*(self.entry(i, "Buffer I/O error on dev nvme0n1p1") for i in range(1, 7)))
        self.run_collector("--batch-limit", "2", mode="replay-full", expected=1)
        failed = self.state()
        self.assertEqual(failed["cursor"], completed["cursor"])
        self.assertEqual(failed["records"], completed["records"])
        self.assertEqual(failed["journal_blocker"], "cursor-gap")
        self.run_collector()
        self.assertEqual(self.state()["cursor"], "s=fixture;i=6")
        self.assertEqual(self.state()["records"][0]["count"], 6)
        self.set_update("apply-failed", when="2026-12-30T00:01:00Z")
        self.run_collector()
        self.assertEqual(next(r for r in self.state()["records"] if r["source"] == "updater")["count"], 2)

    def test_queue_overflow_evicts_oldest_and_records_count(self):
        self.feed(*(self.entry(i, "Buffer I/O error on dev nvme0n1p1", boot=f"{i:032x}")
                    for i in range(1, incidents.MAX_RECORDS + 3)))
        self.run_collector()
        data = self.state()
        self.assertEqual(len(data["records"]), incidents.MAX_RECORDS)
        self.assertEqual(data["evicted_records"], 2)
        self.assertEqual(data["cursor"], f"s=fixture;i={incidents.MAX_RECORDS + 2}")
        self.assertNotIn(f"{1:032x}", {r["boot_id"] for r in data["records"]})
        self.assertNotIn(f"{2:032x}", {r["boot_id"] for r in data["records"]})

    def test_recent_identity_window_stays_bounded(self):
        state = incidents.empty_state()
        for i in range(incidents.MAX_SEEN + 2):
            event = incidents.incident("kernel", "storage_io", "nvme", "critical",
                                       1700000000000000 + i, REVISION, boot=BOOT)
            incidents.record_event(state, event, incidents.digest(["event", i]))
        self.assertEqual(len(state["seen"]), incidents.MAX_SEEN)
        self.assertEqual(len(state["records"]), 1)
        count = state["records"][0]["count"]
        event = incidents.incident("kernel", "storage_io", "nvme", "critical",
                                   1700000000005000, REVISION, boot=BOOT)
        incidents.record_event(state, event, incidents.digest(["event", incidents.MAX_SEEN + 1]))
        self.assertEqual(state["records"][0]["count"], count)
        self.assertNotIn(incidents.digest(["event", 0]), state["seen"])

    def test_oversized_frame_blocks_at_verified_prefix_then_explicit_quarantine_resumes(self):
        one = self.entry(1, "Oops: page fault")
        poison = self.entry(2, PRIVATE * (incidents.MAX_LINE // len(PRIVATE) + 1))
        three = self.entry(3, "Buffer I/O error on dev mmcblk0")
        self.feed(one, poison, three)
        self.run_collector(expected=1)
        state = self.state()
        self.assertEqual(state["cursor"], "s=fixture;i=1")
        self.assertEqual(len(state["records"]), 1)
        self.assertEqual(state["journal_blocker"], "poison-frame")
        self.run_collector(expected=1)
        self.assertEqual(self.state(), state)
        self.assertNotIn(PRIVATE, (self.state_dir / "state.json").read_text())
        inspected = json.loads(self.run_collector("--inspect-journal-blocker").stdout)
        self.assertEqual(inspected["candidate_cursor"], "s=fixture;i=2")
        self.run_collector("--quarantine-next-cursor", "s=fixture;i=3", expected=1)
        self.assertEqual(self.state(), state)
        self.run_collector("--quarantine-next-cursor", inspected["candidate_cursor"])
        blocked = self.state()
        self.assertEqual(blocked["cursor"], "s=fixture;i=2")
        self.assertEqual(blocked["journal_quarantined"], 1)
        self.assertEqual(blocked["last_journal_recovery"]["kind"], "quarantine")
        self.assertEqual(blocked["last_journal_recovery"]["previous"], "s=fixture;i=1")
        self.assertEqual(len(blocked["records"]), 1)
        # The committed poison anchor can be read without MESSAGE in the
        # next metadata scan. The full scan must resume beyond it.
        self.run_collector()
        resumed = self.state()
        self.assertEqual(resumed["cursor"], "s=fixture;i=3")
        self.assertEqual(len(resumed["records"]), 2)
        self.assertEqual(resumed["records"][-1]["scope"], "mmc")
        self.assertFalse(resumed["journal_unavailable"])
        self.assertEqual(resumed["journal_quarantined"], 1)
        self.assertNotIn(PRIVATE, (self.state_dir / "state.json").read_text())

    def test_source_failure_does_not_commit_partial_journal_and_updater_can_progress(self):
        one = self.entry(1, "EXT4-fs: unable to read superblock")
        two = self.entry(2, "Buffer I/O error on dev nvme0n1p1")
        self.feed(one)
        self.run_collector()
        initial = self.state()
        self.feed(one, two)
        self.set_update("graphics-check-failed", stage=PRIVATE)
        self.run_collector(mode="fail", expected=1)
        failed = self.state()
        self.assertEqual(failed["cursor"], initial["cursor"])
        self.assertEqual(failed["records"][0], initial["records"][0])
        self.assertTrue(failed["journal_unavailable"])
        self.assertEqual(len(failed["records"]), 2)
        self.assertIsNone(failed["records"][1]["stage"])
        self.run_collector(mode="malformed", expected=1)
        poison_prefix = self.state()
        self.assertEqual(poison_prefix["cursor"], "s=fixture;i=2")
        self.assertEqual(poison_prefix["journal_blocker"], "poison-frame")
        self.assertEqual(len(poison_prefix["records"]), 3)
        self.run_collector()
        recovered = self.state()
        self.assertFalse(recovered["journal_unavailable"])
        self.assertEqual(recovered["cursor"], "s=fixture;i=2")
        self.assertEqual(len(recovered["records"]), 3)
        self.assertNotIn(PRIVATE, (self.state_dir / "state.json").read_text())

    def test_truncated_failed_source_discards_valid_prefix_but_zero_exit_poison_is_explicit(self):
        one = self.entry(1, "EXT4-fs: unable to read superblock")
        two = self.entry(2, "Buffer I/O error on dev nvme0")
        self.feed(one)
        self.run_collector()
        initial = self.state()
        self.feed(one, two)
        self.run_collector(mode="truncated-error", expected=1)
        failed = self.state()
        self.assertEqual(failed["journal_blocker"], "source-unavailable")
        self.assertEqual(failed["cursor"], initial["cursor"])
        self.assertEqual(failed["records"], initial["records"])
        self.run_collector(mode="truncated-success", expected=1)
        poison = self.state()
        self.assertEqual(poison["journal_blocker"], "poison-frame")
        self.assertEqual(poison["cursor"], "s=fixture;i=2")
        self.assertEqual(len(poison["records"]), 2)

    def test_empty_fallback_has_no_metadata_evidence_and_refuses_gap_reset(self):
        self.feed(self.entry(1, "Buffer I/O error"))
        self.run_collector()
        initial = self.state()
        self.feed()
        # Anchor failure plus successful but empty fallback, and a successful
        # empty inclusive query, must both be unavailable rather than a gap.
        for mode in ("anchor-error", ""):
            with self.subTest(mode=mode):
                self.run_collector(mode=mode, expected=1)
                failed = self.state()
                self.assertEqual(failed["journal_blocker"], "source-unavailable")
                self.assertEqual(failed["cursor"], initial["cursor"])
                self.assertEqual(failed["records"], initial["records"])
                self.run_collector("--reset-journal-gap", failed["cursor"], mode=mode, expected=1)
                self.assertEqual(self.state(), failed)

    def test_bad_optional_status_does_not_block_valid_journal(self):
        self.feed(self.entry(1, "Buffer I/O error on dev nvme0"))
        self.set_update("recovery-required", exitCode=True)
        self.run_collector(expected=1)
        data = self.state()
        self.assertTrue(data["update_status_unavailable"])
        self.assertEqual(data["cursor"], "s=fixture;i=1")
        self.assertEqual(len(data["records"]), 1)
        self.set_update("current")
        self.run_collector()
        self.assertFalse(self.state()["update_status_unavailable"])
        self.assertEqual(len(self.state()["records"]), 1)

    def test_missing_or_invalid_journal_metadata_never_invents_incident(self):
        self.feed(self.entry(1, "Buffer I/O error", _BOOT_ID=PRIVATE),
                  self.entry(2, "Oops: page fault"))
        self.run_collector()
        data = self.state()
        self.assertEqual(data["invalid_journal_entries"], 1)
        self.assertEqual(len(data["records"]), 1)
        self.assertEqual(data["records"][0]["kind"], "kernel_crash")
        self.assertEqual(data["cursor"], "s=fixture;i=2")
        self.assertNotIn(PRIVATE, (self.state_dir / "state.json").read_text())

    def test_nearest_cursor_after_rotation_is_explicit_gap_until_acknowledged(self):
        self.feed(self.entry(1, "Buffer I/O error"))
        self.run_collector()
        self.feed(self.entry(2, "Oops: page fault"))
        self.run_collector(expected=1)
        data = self.state()
        self.assertEqual(data["cursor"], "s=fixture;i=1")
        self.assertTrue(data["journal_unavailable"])
        self.assertEqual(data["journal_blocker"], "cursor-gap")
        self.assertEqual(len(data["records"]), 1)
        self.run_collector("--reset-journal-gap", "s=fixture;i=2", expected=1)
        self.assertEqual(self.state(), data)
        self.run_collector("--reset-journal-gap", "s=fixture;i=1")
        reset = self.state()
        self.assertIsNone(reset["cursor"])
        self.assertEqual(reset["journal_gap_resets"], 1)
        self.assertEqual(reset["last_journal_recovery"]["kind"], "gap-reset")
        self.assertEqual(reset["records"], data["records"])
        self.run_collector()
        resumed = self.state()
        self.assertEqual(resumed["cursor"], "s=fixture;i=2")
        self.assertEqual(len(resumed["records"]), 2)
        self.assertEqual(resumed["journal_gap_resets"], 1)

    def test_failed_anchor_query_with_readable_source_is_explicit_gap(self):
        self.feed(self.entry(1, "Buffer I/O error"))
        self.run_collector()
        self.feed(self.entry(2, "Oops: page fault"))
        self.run_collector(mode="anchor-error", expected=1)
        state = self.state()
        self.assertEqual(state["journal_blocker"], "cursor-gap")
        self.assertEqual(state["cursor"], "s=fixture;i=1")
        self.run_collector("--reset-journal-gap", state["cursor"], mode="anchor-error")
        self.assertEqual(self.state()["journal_gap_resets"], 1)
        self.run_collector()
        self.assertEqual(self.state()["cursor"], "s=fixture;i=2")

    def test_unknown_source_error_does_not_authorize_gap_reset(self):
        self.feed(self.entry(1, "Buffer I/O error"))
        self.run_collector()
        self.run_collector(mode="source-error", expected=1)
        failed = self.state()
        self.assertEqual(failed["journal_blocker"], "source-unavailable")
        self.run_collector("--reset-journal-gap", failed["cursor"], mode="source-error", expected=1)
        self.assertEqual(self.state(), failed)

    def test_corrupt_or_insecure_state_does_not_collect_or_replace(self):
        self.state_dir.mkdir(mode=0o700)
        state = self.state_dir / "state.json"
        state.write_text(PRIVATE)
        state.chmod(0o600)
        self.run_collector(expected=1)
        self.assertEqual(state.read_text(), PRIVATE)
        self.assertFalse(self.calls.exists())
        state.write_text(json.dumps(incidents.empty_state()))
        state.chmod(0o644)
        self.run_collector(expected=1)
        self.assertFalse(self.calls.exists())

    def test_symlink_directory_and_state_file_are_refused(self):
        external = self.root / "external"
        external.mkdir(mode=0o700)
        self.state_dir.symlink_to(external, target_is_directory=True)
        self.run_collector(expected=1)
        self.assertEqual(list(external.iterdir()), [])
        self.state_dir.unlink()
        self.state_dir.mkdir(mode=0o700)
        secret = external / "secret"
        secret.write_text(PRIVATE)
        (self.state_dir / "state.json").symlink_to(secret)
        self.run_collector(expected=1)
        self.assertEqual(secret.read_text(), PRIVATE)
        self.assertFalse(self.calls.exists())

    def test_concurrent_collector_is_a_noop(self):
        self.state_dir.mkdir(mode=0o700)
        lock = self.state_dir / "collector.lock"
        lock.touch(mode=0o600)
        with lock.open("rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.run_collector()
        self.assertFalse(self.calls.exists())

    def test_failed_atomic_replace_or_file_fsync_keeps_old_cursor_and_no_temp(self):
        self.state_dir.mkdir(mode=0o700)
        dirfd = incidents.open_state_directory(self.state_dir)
        self.addCleanup(os.close, dirfd)
        original = incidents.empty_state()
        incidents.commit_cursor(original, "old")
        incidents.save_state(dirfd, original)
        replacement = incidents.empty_state()
        incidents.commit_cursor(replacement, "next")
        for name in ("replace", "fsync"):
            with self.subTest(operation=name), patch.object(incidents.os, name, side_effect=OSError("fixture EIO")):
                with self.assertRaises(OSError):
                    incidents.save_state(dirfd, replacement)
            self.assertEqual(incidents.load_state(dirfd), original)
            self.assertEqual([p.name for p in self.state_dir.iterdir()], ["state.json"])
        # A killed process can leave at most one uncommitted temporary file.
        stale = self.state_dir / ".state.pending"
        stale.write_text("uncommitted")
        stale.chmod(0o600)
        incidents.save_state(dirfd, replacement)
        self.assertEqual(incidents.load_state(dirfd), replacement)
        self.assertEqual([p.name for p in self.state_dir.iterdir()], ["state.json"])
        # A failed directory fsync after rename is durability-uncertain, not
        # proof the previous file survived. The visible snapshot is consistent.
        with patch.object(incidents.os, "fsync", side_effect=[None, OSError("fixture EIO")]):
            with self.assertRaises(OSError):
                incidents.save_state(dirfd, original)
        self.assertEqual(incidents.load_state(dirfd), original)
        self.assertEqual([p.name for p in self.state_dir.iterdir()], ["state.json"])


if __name__ == "__main__":
    unittest.main()
