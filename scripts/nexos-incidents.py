#!/usr/bin/env python3
"""Opt-in local NexOS incident collection; no report transport or credentials."""

import argparse
import calendar
import copy
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time


SCHEMA = 2
MAX_RECORDS = 128
MAX_SEEN = 1024
MAX_RECENT_CURSORS = 1024
MAX_BATCH = 256
MAX_LINE = 65536
MAX_STATE_BYTES = 262144
MAX_COUNTER = (1 << 63) - 1
JOURNAL_BLOCKERS = frozenset(("cursor-gap", "poison-frame", "source-unavailable"))
DEFAULT_STATE = Path("/var/lib/nexos-incidents")
DEFAULT_UPDATE = Path("/var/lib/nexos-updates/status.json")
DEFAULT_RELEASE = Path("/etc/nexos-recovery-system.json")
CURSOR = re.compile(r"[A-Za-z0-9=;._:+-]{1,1024}")
HEX32 = re.compile(r"[0-9a-f]{32}")
HEX64 = re.compile(r"[0-9a-f]{64}")
REVISION = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
TIMESTAMP = re.compile(r"[0-9]{1,19}")
UTC_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
UNIT_FAILURE_IDS = (
    "be02cf6855d2428ba40df7e9d022f03d",  # failed start job
    "d9b373ed55a64feb8242e02dbe79a49c",  # unit entered failed state
)
UNITS = frozenset((
    "update-nexos.service", "nexos-system-backup.service",
    "systemd-journald.service", "display-manager.service", "systemd-oomd.service",
))
UNIT_RESULTS = frozenset((
    "exit-code", "signal", "timeout", "core-dump", "oom-kill", "watchdog",
    "resources", "start-limit-hit", "protocol", "dependency", "assert",
))
UPDATE_RESULTS = frozenset((
    "check-failed", "apply-failed", "backup-failed", "recovery-required",
    "graphics-check-failed",
))
UPDATE_STAGES = frozenset((
    "waiting-lock", "checking-configuration", "preparing-backup", "building-system",
    "recovering", "recording-result", "checking-recovery", "fetching-release",
    "checking-graphics",
))
UPDATE_OK = frozenset(("current", "updated", "restart-required", "held", "not-enrolled"))
KERNEL_TYPES = {
    "filesystem_io": (frozenset(("ext4",)), frozenset(("critical",))),
    "storage_io": (frozenset(("nvme", "scsi", "mmc", "block")), frozenset(("critical",))),
    "pcie_aer": (frozenset(("pcie",)), frozenset(("critical", "error", "warning"))),
    "kernel_crash": (frozenset(("kernel",)), frozenset(("critical",))),
    "kernel_oom": (frozenset(("kernel",)), frozenset(("error",))),
    "gpu_fault": (frozenset(("nouveau", "nvidia", "amdgpu", "i915")), frozenset(("error",))),
}
RECORD_KEYS = frozenset((
    "id", "source", "kind", "scope", "severity", "boot_id", "observed_release",
    "result", "stage", "exit_code", "first_seen_us", "last_seen_us", "count",
))


class CollectionError(Exception):
    """A fixed, non-sensitive reason; do not log raw input or journal text."""


class JournalBlocked(CollectionError):
    def __init__(self, reason, prefix=()):
        super().__init__(reason)
        self.reason = reason
        self.prefix = prefix


def require(condition, reason):
    if not condition:
        raise CollectionError(reason)


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def integer(value, minimum=0, maximum=MAX_COUNTER):
    return type(value) is int and minimum <= value <= maximum


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def increment(value):
    return min(MAX_COUNTER, value + 1)


def empty_state():
    return {
        "version": SCHEMA, "cursor": None, "recent_cursors": [], "seen": [], "records": [],
        "last_update": None, "evicted_records": 0, "invalid_journal_entries": 0,
        "journal_unavailable": False, "journal_blocker": None, "update_status_unavailable": False,
        "journal_gap_resets": 0, "journal_quarantined": 0, "last_journal_recovery": None,
    }


def fingerprint(record):
    return digest({key: record[key] for key in sorted(RECORD_KEYS - {
        "id", "first_seen_us", "last_seen_us", "count",
    })})


def validate_record(record):
    require(isinstance(record, dict) and set(record) == RECORD_KEYS, "invalid-state")
    require(matches(HEX64, record["id"]) and record["id"] == fingerprint(record), "invalid-state")
    require(record["boot_id"] is None or matches(HEX32, record["boot_id"]), "invalid-state")
    require(record["observed_release"] is None or matches(REVISION, record["observed_release"]), "invalid-state")
    require(integer(record["first_seen_us"], 1) and integer(record["last_seen_us"], record["first_seen_us"])
            and integer(record["count"], 1), "invalid-state")
    source, kind, scope = record["source"], record["kind"], record["scope"]
    severity, result, stage, exit_code = (record[k] for k in ("severity", "result", "stage", "exit_code"))
    if source == "kernel":
        require(isinstance(kind, str) and kind in KERNEL_TYPES and isinstance(scope, str)
                and scope in KERNEL_TYPES[kind][0] and isinstance(severity, str)
                and severity in KERNEL_TYPES[kind][1] and record["boot_id"] is not None
                and result is None and stage is None and exit_code is None, "invalid-state")
    elif source == "systemd":
        require(kind == "service_failure" and isinstance(scope, str) and scope in UNITS
                and severity == "error" and record["boot_id"] is not None
                and (result is None or isinstance(result, str) and result in UNIT_RESULTS)
                and stage is None and exit_code is None, "invalid-state")
    elif source == "updater":
        require(kind == "update_failure" and scope == "update-nexos.service"
                and isinstance(result, str) and result in UPDATE_RESULTS
                and severity == ("critical" if result == "recovery-required" else "error")
                and record["boot_id"] is None
                and (stage is None or isinstance(stage, str) and stage in UPDATE_STAGES)
                and integer(exit_code, 0, 255), "invalid-state")
    else:
        raise CollectionError("invalid-state")


def validate_state(state):
    require(isinstance(state, dict) and set(state) == set(empty_state()), "invalid-state")
    require(type(state["version"]) is int and state["version"] == SCHEMA, "invalid-state")
    require(state["cursor"] is None or matches(CURSOR, state["cursor"]), "invalid-state")
    require(state["last_update"] is None or matches(HEX64, state["last_update"]), "invalid-state")
    recent = state["recent_cursors"]
    require(isinstance(recent, list) and len(recent) <= MAX_RECENT_CURSORS
            and all(matches(HEX64, key) for key in recent) and len(recent) == len(set(recent)), "invalid-state")
    require(state["cursor"] is None or cursor_key(state["cursor"]) in recent, "invalid-state")
    seen = state["seen"]
    require(isinstance(seen, list) and len(seen) <= MAX_SEEN
            and all(matches(HEX64, key) for key in seen) and len(seen) == len(set(seen)), "invalid-state")
    records = state["records"]
    require(isinstance(records, list) and len(records) <= MAX_RECORDS, "invalid-state")
    for record in records:
        validate_record(record)
    require(len(records) == len({r["id"] for r in records}), "invalid-state")
    require(integer(state["evicted_records"]) and integer(state["invalid_journal_entries"]), "invalid-state")
    require(type(state["journal_unavailable"]) is bool and type(state["update_status_unavailable"]) is bool,
            "invalid-state")
    blocker = state["journal_blocker"]
    require(blocker is None or isinstance(blocker, str) and blocker in JOURNAL_BLOCKERS, "invalid-state")
    require(state["journal_unavailable"] == (blocker is not None), "invalid-state")
    require(integer(state["journal_gap_resets"]) and integer(state["journal_quarantined"]), "invalid-state")
    recovery = state["last_journal_recovery"]
    if recovery is not None:
        require(isinstance(recovery, dict) and set(recovery) == {"kind", "previous", "next", "at_us"}
                and integer(recovery["at_us"], 1), "invalid-state")
        kind, previous, following = recovery["kind"], recovery["previous"], recovery["next"]
        require((previous is None or matches(CURSOR, previous)) and (
            kind == "gap-reset" and previous is not None and following is None and state["journal_gap_resets"] > 0
            or kind == "quarantine" and matches(CURSOR, following) and previous != following
            and state["journal_quarantined"] > 0), "invalid-state")
    return state


def read_json(fd, maximum):
    with os.fdopen(fd, "rb") as stream:
        data = stream.read(maximum + 1)
    require(len(data) <= maximum, "oversize-json")
    try:
        return json.loads(data)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise CollectionError("invalid-json") from exc


def open_state_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(info.st_uid == os.geteuid() and not info.st_mode & 0o077, "unsafe-state-directory")
        return fd
    except BaseException:
        os.close(fd)
        raise


def secure_file(dirfd, name, flags):
    # State files must never be symlinks, shared or writable by other users.
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=dirfd)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                and not info.st_mode & 0o077 and info.st_nlink == 1, "unsafe-state-file")
        return fd
    except BaseException:
        os.close(fd)
        raise


def load_state(dirfd):
    try:
        fd = secure_file(dirfd, "state.json", os.O_RDONLY)
    except FileNotFoundError:
        return empty_state()
    return validate_state(read_json(fd, MAX_STATE_BYTES))


def save_state(dirfd, state):
    validate_state(state)
    encoded = (json.dumps(state, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    require(len(encoded) <= MAX_STATE_BYTES, "oversize-state")
    # The caller holds the collector lock. A fixed pending name bounds space
    # even if repeated crashes occur before replacement of state.json.
    temporary = ".state.pending"
    try:
        stale = secure_file(dirfd, temporary, os.O_RDONLY)
    except FileNotFoundError:
        pass
    else:
        os.close(stale)
        os.unlink(temporary, dir_fd=dirfd)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=dirfd)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        # Persist records and the cursor as one replacement; neither can advance alone.
        os.replace(temporary, "state.json", src_dir_fd=dirfd, dst_dir_fd=dirfd)
        os.fsync(dirfd)
    finally:
        try:
            os.unlink(temporary, dir_fd=dirfd)
        except FileNotFoundError:
            pass


def record_event(state, event, event_key):
    if event_key in state["seen"]:
        return
    state["seen"].append(event_key)
    del state["seen"][:-MAX_SEEN]
    event["id"] = fingerprint(event)
    validate_record(event)
    for record in state["records"]:
        if record["id"] == event["id"]:
            record["first_seen_us"] = min(record["first_seen_us"], event["first_seen_us"])
            record["last_seen_us"] = max(record["last_seen_us"], event["last_seen_us"])
            record["count"] = increment(record["count"])
            return
    if len(state["records"]) == MAX_RECORDS:
        oldest = min(range(len(state["records"])),
                     key=lambda i: (state["records"][i]["last_seen_us"], state["records"][i]["id"]))
        evicted = state["records"][oldest]
        state["evicted_records"] = increment(state["evicted_records"])
        if (event["last_seen_us"], event["id"]) <= (evicted["last_seen_us"], evicted["id"]):
            return
        del state["records"][oldest]
    state["records"].append(event)


def incident(source, kind, scope, severity, time_us, release, *, boot=None, result=None, stage=None, exit_code=None):
    # Values are enums or validated metadata only. Never persist MESSAGE, paths,
    # command lines, identities, device serials, addresses or raw service details.
    return {
        "source": source, "kind": kind, "scope": scope, "severity": severity,
        "boot_id": boot, "observed_release": release, "result": result,
        "stage": stage, "exit_code": exit_code,
        "first_seen_us": time_us, "last_seen_us": time_us, "count": 1,
    }


def journal_metadata(entry):
    boot, timestamp = entry.get("_BOOT_ID"), entry.get("__REALTIME_TIMESTAMP")
    if not matches(HEX32, boot) or not matches(TIMESTAMP, timestamp) or not integer(int(timestamp), 1):
        raise CollectionError("invalid-journal-metadata")
    return boot, int(timestamp)


def storage_scope(message):
    if re.search(r"\bnvme[0-9]|\bnvme\b", message):
        return "nvme"
    if re.search(r"\bmmcblk[0-9]", message):
        return "mmc"
    if re.search(r"\bsd[a-z]+\d*\b|\bscsi\b", message):
        return "scsi"
    return "block"


def classify_kernel(message):
    message = message.lower()
    if "ext4-fs" in message and any(x in message for x in (
        "i/o error", "unable to read superblock", "error writing", "aborting journal", "journal has aborted",
    )):
        return "filesystem_io", "ext4", "critical"
    if any(x in message for x in ("buffer i/o error", "i/o error, dev", "blk_update_request: i/o error",
                                  "lost sync page write")) or (
        re.search(r"\bnvme[0-9]|\bnvme\b", message)
        and any(x in message for x in ("i/o error", "timeout", "controller is down", "reset controller",
                                        "resetting controller"))
    ):
        return "storage_io", storage_scope(message), "critical"
    if "aer:" in message or "pcie bus error:" in message:
        if "uncorrected" in message or "fatal" in message:
            return "pcie_aer", "pcie", "error" if "non-fatal" in message else "critical"
        if "corrected" in message:
            return "pcie_aer", "pcie", "warning"
    if any(x in message for x in ("kernel panic", "oops:", "bug: unable to handle", "general protection fault")):
        return "kernel_crash", "kernel", "critical"
    if any(x in message for x in ("out of memory: killed process", "oom-kill:")):
        return "kernel_oom", "kernel", "error"
    for marker, scope in (("nouveau", "nouveau"), ("nvrm:", "nvidia"),
                          ("amdgpu", "amdgpu"), ("i915", "i915")):
        if marker in message and any(x in message for x in (
            "xid", "fault", "failed", "timeout", "gpu reset", "gpu hang",
        )):
            return "gpu_fault", scope, "error"
    return None


def classify_journal(entry, release):
    transport = entry.get("_TRANSPORT")
    if transport == "kernel":
        message = entry.get("MESSAGE")
        if not isinstance(message, str):
            return None
        classified = classify_kernel(message)
        if classified is None:
            return None
        boot, timestamp = journal_metadata(entry)
        return incident("kernel", *classified, timestamp, release, boot=boot)
    # User-supplied UNIT or MESSAGE_ID alone is not trusted. PID 1 is the
    # journal's trusted metadata and the unit name must be allowlisted.
    unit, message_id = entry.get("UNIT"), entry.get("MESSAGE_ID")
    if entry.get("_PID") == "1" and message_id in UNIT_FAILURE_IDS and isinstance(unit, str) and unit in UNITS:
        boot, timestamp = journal_metadata(entry)
        result = entry.get("JOB_RESULT", entry.get("UNIT_RESULT"))
        return incident("systemd", "service_failure", unit, "error", timestamp, release, boot=boot,
                        result=result if isinstance(result, str) and result in UNIT_RESULTS else None)
    return None


def cursor_key(cursor):
    return digest(["cursor", cursor])


def commit_cursor(state, cursor):
    key = cursor_key(cursor)
    require(key not in state["recent_cursors"], "duplicate-cursor")
    state["recent_cursors"].append(key)
    del state["recent_cursors"][:-MAX_RECENT_CURSORS]
    state["cursor"] = cursor


def journal_arguments(cursor, *, metadata_only=False):
    fields = "__CURSOR,__REALTIME_TIMESTAMP,_BOOT_ID"
    if not metadata_only:
        fields += ",_TRANSPORT,_PID,MESSAGE,MESSAGE_ID,UNIT,JOB_RESULT,UNIT_RESULT"
    args = ["journalctl", "--no-pager", "--quiet", "--output=json", "--output-fields=" + fields]
    if cursor:
        args.append(("--cursor=" if metadata_only else "--after-cursor=") + cursor)
    else:
        args.append("--since=24 hours ago")
    args += ["_TRANSPORT=kernel", "+", "_PID=1"]
    args += ["MESSAGE_ID=" + mid for mid in UNIT_FAILURE_IDS]
    args += ["UNIT=" + unit for unit in sorted(UNITS)]
    return args


def read_journal(args, limit, *, metadata_only=False):
    # Only a malformed full frame has a quarantinable prefix. A failed source
    # or metadata stream does not establish continuity and commits no entries.
    entries = []
    def bad_frame():
        raise JournalBlocked("source-unavailable" if metadata_only else "poison-frame",
                             () if metadata_only else entries)
    try:
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as process:
            try:
                for _ in range(limit):
                    line = process.stdout.readline(MAX_LINE + 1)
                    if not line:
                        if process.wait(timeout=10) != 0:
                            raise JournalBlocked("source-unavailable")
                        break
                    if len(line) > MAX_LINE:
                        # We deliberately stop at the byte limit; already
                        # observed process failure is not a quarantinable frame.
                        if process.poll() not in (None, 0):
                            raise JournalBlocked("source-unavailable")
                        bad_frame()
                    if not line.endswith(b"\n"):
                        # A short non-newline frame means EOF, not the byte
                        # limit. Wait for the actual child exit: a truncated
                        # failed source commits no prefix.
                        if process.wait(timeout=10) != 0:
                            raise JournalBlocked("source-unavailable")
                        bad_frame()
                    try:
                        entry = json.loads(line)
                    except (ValueError, UnicodeError, RecursionError):
                        bad_frame()
                    if not isinstance(entry, dict) or not matches(CURSOR, entry.get("__CURSOR")):
                        bad_frame()
                    entries.append(entry)
                else:
                    if process.poll() not in (None, 0):
                        raise JournalBlocked("source-unavailable")
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        raise JournalBlocked("source-unavailable") from exc
    return entries


def next_metadata(cursor):
    # sd_journal_seek_cursor can seek to the nearest available entry if the
    # requested cursor has rotated away. Verify the inclusive anchor exactly
    # in a metadata-only query before using --after-cursor. Reading no MESSAGE
    # here also permits resuming from an explicitly quarantined oversized frame.
    try:
        entries = read_journal(journal_arguments(cursor, metadata_only=True),
                               2 if cursor else 1, metadata_only=True)
    except JournalBlocked:
        if cursor:
            # A valid committed anchor can be unreadable while the journal
            # source itself is healthy. Confirm the independent bounded
            # metadata query before declaring an unverified-anchor gap.
            readable = read_journal(journal_arguments(None, metadata_only=True), 1, metadata_only=True)
            if readable:
                raise JournalBlocked("cursor-gap")
            raise JournalBlocked("source-unavailable")
        raise
    if cursor:
        if not entries:
            # No anchor and no returned metadata is not proof of a readable
            # retained successor. Defer recovery rather than authorize a
            # reset based only on an empty stream.
            readable = read_journal(journal_arguments(None, metadata_only=True), 1, metadata_only=True)
            if readable:
                raise JournalBlocked("cursor-gap")
            raise JournalBlocked("source-unavailable")
        if entries[0]["__CURSOR"] != cursor:
            raise JournalBlocked("cursor-gap")
        if len(entries) == 2 and entries[1]["__CURSOR"] == cursor:
            raise JournalBlocked("cursor-gap")
        return entries[1] if len(entries) == 2 else None
    return entries[0] if entries else None


def check_sequence(entries, expected, recent):
    if expected is not None and entries and entries[0]["__CURSOR"] != expected:
        raise JournalBlocked("cursor-gap")
    observed = set(recent)
    for entry in entries:
        key = cursor_key(entry["__CURSOR"])
        if key in observed:
            raise JournalBlocked("cursor-gap")
        observed.add(key)


def journal_batch(cursor, limit, recent):
    # Read the immediate next cursor separately and cross-check it against the
    # full stream. A rotated cursor or replay prefix must never move a committed
    # cursor backward. With no retained successor, wait rather than racing a
    # new entry that may appear after the metadata query.
    expected = None
    if cursor:
        successor = next_metadata(cursor)
        if successor is None:
            return []
        expected = successor["__CURSOR"]
        if cursor_key(expected) in recent:
            raise JournalBlocked("cursor-gap")
    try:
        entries = read_journal(journal_arguments(cursor), limit)
    except JournalBlocked as exc:
        if exc.reason == "poison-frame":
            check_sequence(exc.prefix, expected, recent)
        raise
    check_sequence(entries, expected, recent)
    if expected is not None and not entries:
        raise JournalBlocked("cursor-gap")
    return entries


def read_release(path):
    try:
        with path.open("rb") as stream:
            data = stream.read(16385)
        if len(data) <= 16384:
            revision = json.loads(data).get("revision")
            if matches(REVISION, revision):
                return revision
    except (OSError, ValueError, AttributeError, UnicodeError, RecursionError):
        pass
    return None


def read_update(path, release):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                and not info.st_mode & 0o022, "unsafe-update-status")
    except BaseException:
        os.close(fd)
        raise
    value = read_json(fd, 16384)
    require(isinstance(value, dict), "invalid-update-status")
    result = value.get("result")
    require(isinstance(result, str) and result in UPDATE_RESULTS | UPDATE_OK, "invalid-update-status")
    if result in UPDATE_OK:
        return None
    when = value.get("checkedAt")
    code, stage = value.get("exitCode"), value.get("stage")
    require(matches(UTC_TIME, when) and integer(code, 0, 255), "invalid-update-status")
    try:
        timestamp = calendar.timegm(dt.datetime.strptime(when, "%Y-%m-%dT%H:%M:%SZ").timetuple()) * 1000000
    except ValueError as exc:
        raise CollectionError("invalid-update-status") from exc
    require(integer(timestamp, 1), "invalid-update-status")
    stage = stage if isinstance(stage, str) and stage in UPDATE_STAGES else None
    event = incident("updater", "update_failure", "update-nexos.service",
                     "critical" if result == "recovery-required" else "error", timestamp, release,
                     result=result, stage=stage, exit_code=code)
    # The updater currently exposes only the last completed status. Do not
    # manufacture an event from the output text or claim we saw overwritten statuses.
    return digest(["updater", when, result, stage, code]), event


def apply_entries(state, entries, release):
    for entry in entries:
        cursor = entry["__CURSOR"]
        try:
            event = classify_journal(entry, release)
        except CollectionError:
            state["invalid_journal_entries"] = increment(state["invalid_journal_entries"])
        else:
            if event is not None:
                record_event(state, event, digest(["journal", cursor]))
        commit_cursor(state, cursor)


def set_blocker(state, blocker):
    state["journal_blocker"] = blocker
    state["journal_unavailable"] = blocker is not None


def collect(dirfd, update_path, release_path, limit):
    original = load_state(dirfd)
    pending = copy.deepcopy(original)
    release = read_release(release_path)
    try:
        entries = journal_batch(original["cursor"], limit, original["recent_cursors"])
        apply_entries(pending, entries, release)
        set_blocker(pending, None)
    except JournalBlocked as exc:
        # A poison frame stops exactly at the verified prefix. It is never
        # skipped automatically; an operator may inspect and explicitly
        # quarantine the next cursor. Other source failures commit no prefix.
        pending = copy.deepcopy(original)
        if exc.reason == "poison-frame":
            apply_entries(pending, exc.prefix, release)
        set_blocker(pending, exc.reason)
    except (OSError, CollectionError, subprocess.SubprocessError):
        pending = copy.deepcopy(original)
        set_blocker(pending, "source-unavailable")

    try:
        update = read_update(update_path, release)
        if update is not None:
            key, event = update
            if key != pending["last_update"]:
                record_event(pending, event, key)
                pending["last_update"] = key
        pending["update_status_unavailable"] = False
    except (OSError, CollectionError):
        pending["update_status_unavailable"] = True

    if pending != original:
        save_state(dirfd, pending)
    return pending["journal_unavailable"] or pending["update_status_unavailable"]


def recovery_action(dirfd, args):
    state = load_state(dirfd)
    blocker, cursor = state["journal_blocker"], state["cursor"]
    if args.inspect_journal_blocker:
        details = {"blocker": blocker, "committed_cursor": cursor, "candidate_cursor": None}
        if blocker == "poison-frame":
            candidate = next_metadata(cursor)
            if candidate is not None:
                details["candidate_cursor"] = candidate["__CURSOR"]
        print(json.dumps(details))
        return 0
    if args.reset_journal_gap is not None:
        expected = args.reset_journal_gap
        require(blocker == "cursor-gap" and cursor is not None and expected == cursor, "gap-reset-refused")
        try:
            journal_batch(cursor, 1, state["recent_cursors"])
        except JournalBlocked as exc:
            require(exc.reason == "cursor-gap", "gap-reset-refused")
        else:
            raise CollectionError("gap-reset-refused")
        # Explicitly abandon the unavailable anchor. Retain summaries and
        # bounded event identities; the next scan resumes from the retained
        # 24-hour window and may replay events older than the identity window.
        state["cursor"] = None
        state["recent_cursors"] = []
        state["journal_gap_resets"] = increment(state["journal_gap_resets"])
        kind, following = "gap-reset", None
    else:
        expected = args.quarantine_next_cursor
        require(blocker == "poison-frame" and matches(CURSOR, expected), "quarantine-refused")
        try:
            journal_batch(cursor, 1, state["recent_cursors"])
        except JournalBlocked as exc:
            require(exc.reason == "poison-frame" and not exc.prefix, "quarantine-refused")
        else:
            raise CollectionError("quarantine-refused")
        # Require the operator's exact candidate from an independently
        # readable metadata-only next entry and refuse a changed destination.
        candidate = next_metadata(cursor)
        require(candidate is not None and candidate["__CURSOR"] == expected
                and cursor_key(expected) not in state["recent_cursors"], "quarantine-refused")
        commit_cursor(state, expected)
        state["journal_quarantined"] = increment(state["journal_quarantined"])
        kind, following = "quarantine", expected

    state["last_journal_recovery"] = {
        "kind": kind, "previous": cursor, "next": following, "at_us": time.time_ns() // 1000,
    }
    set_blocker(state, None)
    save_state(dirfd, state)
    print(f"NexOS journal recovery recorded: {kind}. The next scan will verify the resumed source.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--update-status", type=Path, default=DEFAULT_UPDATE)
    parser.add_argument("--release-info", type=Path, default=DEFAULT_RELEASE)
    parser.add_argument("--batch-limit", type=int, default=MAX_BATCH)
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument("--inspect-journal-blocker", action="store_true")
    recovery.add_argument("--reset-journal-gap", metavar="EXPECTED_CURSOR")
    recovery.add_argument("--quarantine-next-cursor", metavar="EXPECTED_CURSOR")
    args = parser.parse_args(argv)
    recovering = args.inspect_journal_blocker or args.reset_journal_gap is not None or args.quarantine_next_cursor is not None
    if not 1 <= args.batch_limit <= MAX_BATCH:
        parser.error("batch limit out of range")
    if args.state_dir == DEFAULT_STATE and os.geteuid() != 0:
        parser.error("installed incident state is root-owned")
    dirfd = lockfd = None
    try:
        dirfd = open_state_directory(args.state_dir)
        lockfd = secure_file(dirfd, "collector.lock", os.O_WRONLY | os.O_CREAT)
        try:
            fcntl.flock(lockfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 1 if recovering else 0
        if recovering:
            return recovery_action(dirfd, args)
        if collect(dirfd, args.update_status, args.release_info, args.batch_limit):
            print("NexOS incident collection incomplete; inspect the local journal blocker.",
                  file=sys.stderr)
            return 1
    except (OSError, CollectionError, RecursionError):
        # Preserve the last committed state. In particular, do not advance the
        # cursor on a failed write or log raw records to repair storage errors.
        # If directory fsync failed after replace, crash durability is unknown;
        # the next run reads the actual file rather than assuming either outcome.
        print("NexOS incident collection failed; inspect state directory or storage availability.",
              file=sys.stderr)
        return 1
    finally:
        if lockfd is not None:
            os.close(lockfd)
        if dirfd is not None:
            os.close(dirfd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
