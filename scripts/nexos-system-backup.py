#!/usr/bin/env python3
"""Local machine configuration history for enrolled NexOS systems."""

import argparse
import base64
import ctypes
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

MIB = 1024 * 1024
MAX_CONFIG = 8 * MIB
MAX_CONFIG_ENTRIES = 4096
MAX_HISTORY = 64 * MIB
MAX_ENTRIES = 12
DISK_RESERVE = 512 * MIB
ENTRY_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{16}")
GENERATION = re.compile(r"/nix/store/[0-9a-z]{32}-nixos-system-[A-Za-z0-9_.+-]+")
REVISION = re.compile(r"[0-9a-f]{40}")
PUBLIC_NAMES = {"configuration.nix", "hardware-configuration.nix", "flake.nix", "flake.lock"}
FLAVORS = {"server", "desktop", "server-nes", "desktop-nes"}
STAGED_CHANGES = {
    "update": {"flake.lock"},
    "flavor": {"flake.nix"},
    "graphics": {"flake.nix", "graphics.nix"},
}
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class BackupError(Exception):
    pass


class Deferred(BackupError):
    pass


class Held(BackupError):
    pass


class RecoveryRequired(BackupError):
    pass


@dataclass(frozen=True)
class Paths:
    config: Path = Path("/etc/nixos")
    root: Path = Path("/var/lib/nexos-system-backup")
    profile: Path = Path("/nix/var/nix/profiles/system")
    current: Path = Path("/run/current-system")
    booted: Path = Path("/run/booted-system")
    gcroots: Path = Path("/nix/var/nix/gcroots/nexos-system-backup")
    lock: Path = Path("/run/lock/update-nexos.lock")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def save_dir(path):
    descriptor = os.open(path, DIR_FLAGS)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def json_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def atomic_json(path, value, mode=0o600):
    descriptor, temporary = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(json_bytes(value) + b"\n")
            os.fchmod(output.fileno(), mode)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        save_dir(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_json(path):
    with path.open("rb") as source:
        return json.load(source)


def owned(stat_result):
    return stat_result.st_uid == os.geteuid() and not stat_result.st_mode & 0o7022


def ensure_directory(path, mode):
    parent = path.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or not owned(parent):
        raise BackupError("System backup storage has an unsafe parent directory.")
    try:
        path.mkdir(mode=mode)
    except FileExistsError:
        pass
    else:
        # The privileged command normally runs with umask 077.
        path.chmod(mode)
        save_dir(path.parent)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or not owned(info) or stat.S_IMODE(info.st_mode) != mode:
        raise BackupError("System backup storage has unsafe ownership or permissions.")


def unchanged(before, after):
    return (before.st_dev, before.st_ino, before.st_ctime_ns, before.st_mtime_ns, before.st_size) == (
        after.st_dev, after.st_ino, after.st_ctime_ns, after.st_mtime_ns, after.st_size
    )


def plain_metadata(descriptor, info):
    if os.listxattr(descriptor):
        raise BackupError("System configuration with access control lists or extended attributes is unsupported.")
    return {"mode": stat.S_IMODE(info.st_mode), "group": info.st_gid}


def valid_component(name):
    """Allow ordinary Linux names without allowing path traversal."""
    if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\0" in name:
        return False
    try:
        return len(os.fsencode(name)) <= 255
    except UnicodeError:
        return False


def read_config(root):
    """Capture an ordinary root-owned tree without following links."""
    entries = {}
    bytes_read = 0

    def walk(descriptor, parent, depth):
        nonlocal bytes_read
        initial = os.fstat(descriptor)
        if not owned(initial) or depth > 8:
            raise BackupError("System configuration contains an unsupported directory.")
        entries[parent] = {"kind": "directory", **plain_metadata(descriptor, initial)}
        for name in sorted(os.listdir(descriptor)):
            relative = f"{parent}/{name}" if parent else name
            if not valid_component(name):
                raise BackupError(f"Unsupported system configuration path: {ascii(relative)}.")
            if len(entries) >= MAX_CONFIG_ENTRIES:
                raise BackupError(f"System configuration exceeds the {MAX_CONFIG_ENTRIES}-entry backup limit (including directories).")
            info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
            if not owned(info):
                raise BackupError("Only root-owned, non-shared system configuration is supported.")
            if stat.S_ISDIR(info.st_mode):
                child = os.open(name, DIR_FLAGS, dir_fd=descriptor)
                try:
                    if not unchanged(info, os.fstat(child)):
                        raise BackupError("System configuration changed while being saved.")
                    walk(child, relative, depth + 1)
                finally:
                    os.close(child)
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise BackupError("System configuration contains links or special files.")
            if bytes_read + info.st_size > MAX_CONFIG:
                raise BackupError("System configuration exceeds the 8 MiB backup limit.")
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
            with os.fdopen(os.open(name, flags, dir_fd=descriptor), "rb") as source:
                if not unchanged(info, os.fstat(source.fileno())):
                    raise BackupError("System configuration changed while being saved.")
                metadata = plain_metadata(source.fileno(), info)
                data = source.read(info.st_size + 1)
                if len(data) != info.st_size or not unchanged(info, os.fstat(source.fileno())):
                    raise BackupError("System configuration changed while being saved.")
            bytes_read += len(data)
            entries[relative] = {
                "kind": "file",
                "data": base64.b64encode(data).decode("ascii"),
                **metadata,
            }
        if not unchanged(initial, os.fstat(descriptor)):
            raise BackupError("System configuration changed while being saved.")

    descriptor = os.open(root, DIR_FLAGS)
    try:
        walk(descriptor, "", 0)
    finally:
        os.close(descriptor)
    return entries


def fingerprint(tree):
    return hashlib.sha256(json_bytes(tree)).hexdigest()


def file_bytes(entry):
    return base64.b64decode(entry["data"], validate=True)


def source_revision(tree):
    lock = tree.get("flake.lock", {})
    if lock.get("kind") == "file":
        try:
            data = json.loads(file_bytes(lock))
            nodes = data["nodes"]
            pin = nodes[nodes[data["root"]]["inputs"]["nexos"]]["locked"]["rev"]
            if isinstance(pin, str) and REVISION.fullmatch(pin):
                return pin
        except (KeyError, TypeError, ValueError):
            pass
    return None


def run_command(*args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=600, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BackupError(f"{args[0]} did not complete.") from error
    if result.returncode != 0:
        raise BackupError(f"{args[0]} failed. Inspect the system journal and configuration before retrying.")
    return result.stdout.strip()


def valid_generation(path):
    return path if isinstance(path, str) and GENERATION.fullmatch(path) else None


def effective_system(link):
    return valid_generation(os.path.realpath(link))


def read_flavor(generation):
    if generation:
        try:
            with (Path(generation) / "etc/nexos-release").open() as source:
                for line in source:
                    key, _, flavor = line.strip().partition("=")
                    if key == "FLAVOR" and flavor in FLAVORS:
                        return flavor
        except OSError:
            pass
    return None


def backup_aware(generation):
    return generation and (Path(generation) / "sw/bin/nexos-system-backup").is_file()


def swap_directories(first, second):
    # RENAME_EXCHANGE is atomic on the ext4 configuration filesystem.
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, "renameat2", None)
    if rename is None:
        raise BackupError("Atomic configuration replacement is unavailable.")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(first), -100, os.fsencode(second), 2):
        raise OSError(ctypes.get_errno(), "Could not atomically exchange system configuration.")
    save_dir(first.parent)


class History:
    def __init__(self, paths=Paths(), run=run_command):
        self.paths = paths
        self.run = run
        self.private = paths.root / "private"
        self.records = self.private / "history"
        self.state_file = self.private / "state.json"
        for path, mode in ((paths.root, 0o755), (self.private, 0o700), (self.records, 0o700), (paths.gcroots, 0o700)):
            ensure_directory(path, mode)
        self.state = self.load_state()

    def load_state(self):
        try:
            state = read_json(self.state_file)
        except FileNotFoundError:
            return {"version": 1, "pending": None, "heldRelease": None, "sequence": 0}
        if state.get("version") != 1:
            raise BackupError("Unsupported system backup state version.")
        return state

    def write_state(self):
        atomic_json(self.state_file, self.state)

    def next_sequence(self):
        self.state["sequence"] += 1
        self.write_state()
        return self.state["sequence"]

    def ensure_room(self, path):
        stats = os.statvfs(path)
        if stats.f_bavail * stats.f_frsize < DISK_RESERVE:
            raise BackupError("Free at least 512 MiB before saving or changing system configuration.")

    def path_for(self, identifier):
        if not isinstance(identifier, str) or not ENTRY_ID.fullmatch(identifier):
            raise BackupError("Invalid system backup identifier.")
        return self.records / f"{identifier}.json"

    def read_entry(self, identifier):
        try:
            entry = read_json(self.path_for(identifier))
        except FileNotFoundError as error:
            raise BackupError("System backup not found.") from error
        if entry.get("version") != 1 or entry.get("id") != identifier or fingerprint(entry.get("tree")) != entry.get("digest"):
            raise BackupError("System backup contents failed verification.")
        return entry

    def entries(self):
        entries = (self.read_entry(path.stem) for path in self.records.glob("*.json"))
        return sorted(entries, key=lambda entry: entry["order"], reverse=True)

    def write_entry(self, entry):
        atomic_json(self.path_for(entry["id"]), entry)

    def resolve_configuration(self, config):
        if not all((config / name).is_file() for name in ("flake.nix", "flake.lock")):
            raise BackupError("A locked NexOS system configuration is required.")
        system = self.run(
            "nix", "--extra-experimental-features", "nix-command flakes", "eval", "--offline",
            "--raw", "--no-update-lock-file", f"path:{config}#nixosConfigurations.nexos.config.system.build.toplevel.outPath",
        )
        if not valid_generation(system):
            raise BackupError("The configuration does not resolve to a NexOS system closure.")
        return system

    def protected(self, entries):
        systems = {effective_system(p) for p in (self.paths.profile, self.paths.current, self.paths.booted)}
        systems.discard(None)
        pending = self.state["pending"] or {}
        keep = {pending.get(key) for key in ("before", "target", "fallback")}
        keep.discard(None)
        for system in systems:
            match = next((e for e in entries if e["paired"] and e["generation"] == system), None)
            if match:
                keep.add(match["id"])
        known_good = sorted((e for e in entries if e["bootOrder"]), key=lambda e: e["bootOrder"], reverse=True)
        retained = set()
        for entry in known_good:
            generation = entry["generation"]
            if generation not in systems and generation not in retained:
                keep.add(entry["id"])
                retained.add(generation)
                if len(retained) == 2:
                    break
        return keep

    def anchor(self, name, generation):
        if not valid_generation(generation) or not Path(generation).is_dir():
            return
        link = self.paths.gcroots / name
        if link.is_symlink() and os.readlink(link) == generation:
            return
        temporary = link.with_name(f".new-{secrets.token_hex(8)}")
        try:
            temporary.symlink_to(generation)
            os.replace(temporary, link)
            save_dir(link.parent)
        finally:
            temporary.unlink(missing_ok=True)

    def retain(self, reserve=0, extra_entries=0, protect=()):
        entries = self.entries()
        keep = self.protected(entries) | set(protect)
        booted = effective_system(self.paths.booted)
        if booted and not backup_aware(booted):
            self.anchor("pre-feature-boot", booted)
        for entry in entries:
            if entry["id"] in keep and entry["paired"]:
                self.anchor(entry["id"], entry["generation"])
        known_good_count = len({e["generation"] for e in entries if e["bootOrder"] and e["id"] in keep})
        if known_good_count >= 3:
            (self.paths.gcroots / "pre-feature-boot").unlink(missing_ok=True)
        for link in self.paths.gcroots.iterdir():
            if ENTRY_ID.fullmatch(link.name) and link.name not in keep and link.is_symlink():
                link.unlink()
        total = sum(self.path_for(e["id"]).stat().st_size for e in entries)
        count = len(entries)
        for entry in reversed(entries):
            if count + extra_entries <= MAX_ENTRIES and total + reserve <= MAX_HISTORY:
                break
            if entry["id"] not in keep:
                path = self.path_for(entry["id"])
                total -= path.stat().st_size
                path.unlink()
                count -= 1
        save_dir(self.records)
        save_dir(self.paths.gcroots)
        if count + extra_entries > MAX_ENTRIES or total + reserve > MAX_HISTORY:
            raise BackupError("The backup limit is occupied by protected recovery points.")

    def snapshot(self, tree, generation=None, paired=False, booted=False, protect=()):
        digest = fingerprint(tree)
        entries = self.entries()
        if entries:
            entry = entries[0]
            if entry["digest"] == digest and entry["generation"] == generation:
                if (paired and not entry["paired"]) or (booted and not entry["bootOrder"]):
                    self.verify_entry_state(entry, booted)
                return entry
        self.ensure_room(self.paths.root)
        created = now()
        identifier = f"{created.replace('-', '').replace(':', '')}-{secrets.token_hex(8)}"
        sequence = self.next_sequence()
        entry = {
            "version": 1,
            "id": identifier,
            "createdAt": created,
            "digest": digest,
            "tree": tree,
            "revision": source_revision(tree),
            "generation": generation,
            "flavor": read_flavor(generation) if paired else None,
            "paired": paired,
            "order": sequence,
            "bootOrder": sequence if booted else None,
        }
        self.retain(len(json_bytes(entry)) + 1, extra_entries=1, protect=protect)
        self.write_entry(entry)
        return entry

    def verify_entry_state(self, entry, booted=False):
        entry["paired"] = True
        entry["flavor"] = read_flavor(entry["generation"])
        if booted and not entry["bootOrder"]:
            entry["bootOrder"] = self.next_sequence()
        self.write_entry(entry)

    def save(self):
        tree = read_config(self.paths.config)
        current = effective_system(self.paths.current)
        profile = effective_system(self.paths.profile)
        if current and current == profile:
            digest = fingerprint(tree)
            match = next((e for e in self.entries() if e["generation"] == current and e["digest"] == digest and e["paired"]), None)
            if match:
                return self.snapshot(tree, generation=current, paired=True, booted=current == effective_system(self.paths.booted))
            try:
                resolved = self.resolve_configuration(self.paths.config)
            except BackupError:
                resolved = None
            if fingerprint(read_config(self.paths.config)) != digest:
                raise BackupError("System configuration changed while being verified.")
            if resolved == current and current == effective_system(self.paths.current) == effective_system(self.paths.profile):
                return self.snapshot(tree, generation=current, paired=True, booted=current == effective_system(self.paths.booted))
        return self.snapshot(tree)

    def guard(self):
        try:
            self.reconcile()
        except (BackupError, OSError) as error:
            if (self.state["pending"] or {}).get("phase") == "blocked":
                raise RecoveryRequired("A system change needs recovery. Restore a verified entry in System Backups.") from error
            raise
        if (self.state["pending"] or {}).get("phase") == "blocked":
            raise RecoveryRequired("A system change needs recovery. Restore a verified entry in System Backups.")
        if self.state["pending"] or effective_system(self.paths.profile) != effective_system(self.paths.current):
            raise Deferred("A system change is pending. Restart into its selected generation or restore a verified system backup.")

    def begin(self, operation, staged):
        self.guard()
        tree = read_config(staged)
        revision = source_revision(tree)
        if operation in ("update", "graphics") and revision and revision == self.state["heldRelease"]:
            raise Held("This stable release is on hold. Use nexos-system-backup resume to retry it.")
        before = self.save()
        modified = {name for name in set(before["tree"]) | set(tree) if before["tree"].get(name) != tree.get(name)}
        if modified != STAGED_CHANGES.get(operation):
            raise BackupError("The staged change does not match the expected configuration change.")
        if operation == "graphics" and (
            not revision or "graphics.nix" in before["tree"] or tree["graphics.nix"]["kind"] != "file"
        ):
            raise BackupError("A graphics migration requires an unchanged release lock and a new graphics.nix file.")
        generation = effective_system(self.paths.current)
        fallback = next((e for e in self.entries() if e["generation"] == generation and e["paired"]), None)
        if not generation or not fallback:
            raise BackupError("Cannot verify a recovery point for the running system. Apply and boot the intended configuration before retrying.")
        target_path = self.resolve_configuration(staged)
        if tree != read_config(staged) or before["digest"] != fingerprint(read_config(self.paths.config)):
            raise BackupError("System configuration changed during update preparation.")
        target = self.snapshot(tree, generation=target_path, protect=(before["id"], fallback["id"]))
        self.state["pending"] = {
            "kind": operation, "phase": "applying", "before": before["id"], "target": target["id"],
            "fallback": fallback["id"], "sourceCurrent": generation, "sourceProfile": generation,
            "temporary": secrets.token_hex(16),
        }
        self.write_state()
        self.retain()

    def commit(self):
        pending = self.state["pending"]
        if not pending or pending["phase"] != "applying" or pending["kind"] == "restore":
            raise BackupError("There is no system change to commit.")
        target = self.read_entry(pending["target"])
        generation = target["generation"]
        if generation != effective_system(self.paths.profile):
            raise BackupError("The selected boot generation does not match the update.")
        if pending["kind"] == "update" and generation != effective_system(self.paths.current):
            raise BackupError("The running generation does not match the update.")
        pending["phase"] = "committing"
        self.write_state()
        self.reconcile()

    def abort(self):
        pending = self.state["pending"]
        if not pending:
            return
        graphics = pending["kind"] == "graphics"
        if graphics and pending["phase"] == "blocked":
            return
        if pending["kind"] == "update" or graphics:
            target = self.read_entry(pending["target"])
            revision = target["revision"]
            self.state["heldRelease"] = revision or self.state["heldRelease"]
        source = pending["sourceProfile"]
        try:
            before_digest = self.read_entry(pending["before"])["digest"]
            unchanged_config = fingerprint(read_config(self.paths.config)) == before_digest
        except (BackupError, OSError):
            unchanged_config = False
        if (
            graphics and pending["phase"] == "applying" and unchanged_config
            and effective_system(self.paths.current) == pending["sourceCurrent"]
            and effective_system(self.paths.profile) == target["generation"] != source
        ):
            # If interrupted while writing the boot entry, require a verified restore.
            pending["phase"] = "blocked"
            self.write_state()
            try:
                self.plan_boot(source)
                unchanged_config = fingerprint(read_config(self.paths.config)) == before_digest
            except (BackupError, OSError) as error:
                raise RecoveryRequired("Could not restore the previous boot generation. Restore a verified system backup.") from error
        if source == effective_system(self.paths.current) == effective_system(self.paths.profile) and unchanged_config:
            self.state["pending"] = None
        else:
            pending["phase"] = "blocked"
        self.write_state()

    def restore_config(self, before, target, pending):
        old_digest = fingerprint(read_config(self.paths.config))
        temporary = self.paths.config.parent / f".nexos-backup-{pending['temporary']}"
        if old_digest not in (before["digest"], target["digest"]):
            raise BackupError("System configuration changed outside the recorded operation.")
        if not re.fullmatch("[0-9a-f]{32}", pending["temporary"]):
            raise BackupError("Invalid system backup transaction.")
        if temporary.exists() or temporary.is_symlink():
            # This path was reserved in the fsynced transaction with a random name.
            info = temporary.lstat()
            if not stat.S_ISDIR(info.st_mode) or not owned(info):
                raise BackupError("The system backup staging directory is unsafe.")
            shutil.rmtree(temporary)
            save_dir(temporary.parent)
        if old_digest == target["digest"]:
            return
        self.ensure_room(self.paths.config.parent)
        temporary.mkdir(mode=0o700)
        tree = target["tree"]
        directories = []
        for relative, entry in sorted(tree.items(), key=lambda pair: (pair[0].count("/"), pair[0])):
            destination = temporary / relative
            if relative and not all(valid_component(part) for part in relative.split("/")):
                raise BackupError("System backup contains an invalid configuration path.")
            if entry["kind"] == "directory":
                if relative:
                    destination.mkdir(mode=0o700)
                directories.append((destination, entry))
            else:
                with destination.open("xb") as output:
                    output.write(file_bytes(entry))
                    os.fchown(output.fileno(), -1, entry["group"])
                    os.fchmod(output.fileno(), entry["mode"])
                    output.flush()
                    os.fsync(output.fileno())
        for directory, entry in reversed(directories):
            os.chown(directory, -1, entry["group"])
            directory.chmod(entry["mode"])
            save_dir(directory)
        if target["digest"] != fingerprint(read_config(temporary)) or old_digest != fingerprint(read_config(self.paths.config)):
            raise BackupError("The restored configuration changed during staging.")
        swap_directories(self.paths.config, temporary)
        shutil.rmtree(temporary)
        save_dir(temporary.parent)

    def plan_boot(self, generation):
        if not generation or not (Path(generation) / "bin/switch-to-configuration").is_file():
            raise BackupError("The saved system generation is no longer available.")
        self.run("nix-env", "--profile", str(self.paths.profile), "--set", generation)
        self.run(f"{generation}/bin/switch-to-configuration", "boot")

    def restore(self, identifier):
        target = self.read_entry(identifier)
        generation = target["generation"]
        if not self.restorable(target):
            raise BackupError("This entry has no retained backup-aware boot generation.")
        self.ensure_room(self.paths.root)
        closure = self.run("nix-store", "--query", "--requisites", generation).splitlines()
        if generation not in closure:
            raise BackupError("The saved system generation has no complete store closure.")
        for offset in range(0, len(closure), 100):
            self.run("nix-store", "--check-validity", *closure[offset:offset + 100])
        before = self.save()
        profile = effective_system(self.paths.profile)
        current = effective_system(self.paths.current)
        if not current or not profile:
            raise BackupError("No running and selected NexOS system generations were found.")
        if not self.restorable(target):
            raise BackupError("The saved boot generation is no longer retained.")
        self.anchor("restore-fallback", profile)
        pending = self.state["pending"]
        if pending and pending["kind"] in ("update", "graphics"):
            failed = self.read_entry(pending["target"])["revision"]
            graphics = pending["kind"] == "graphics"
        else:
            running = next((entry for entry in self.entries() if entry["paired"] and entry["generation"] == current), {})
            failed = running.get("revision")
            graphics = "graphics.nix" in running.get("tree", {})
        if failed and (failed != target["revision"] or (graphics and "graphics.nix" not in target["tree"])):
            self.state["heldRelease"] = failed
        self.state["pending"] = {
            "kind": "restore", "phase": "arming", "before": before["id"], "target": target["id"],
            "sourceCurrent": current, "sourceProfile": profile, "temporary": secrets.token_hex(16),
        }
        self.write_state()
        self.reconcile()
        if self.state["pending"] and self.state["pending"]["phase"] == "blocked":
            raise BackupError("The restore needs attention. Boot a retained system generation and retry the restore.")

    def reconcile(self):
        pending = self.state["pending"]
        if not pending:
            return
        if pending["phase"] == "applying":
            # Acquiring the lock after its owner disappeared is not proof of activation.
            self.abort()
            return
        if pending["phase"] == "blocked":
            return
        target = self.read_entry(pending["target"])
        before = self.read_entry(pending["before"])
        generation = target["generation"]
        profile = effective_system(self.paths.profile)
        current = effective_system(self.paths.current)
        booted = effective_system(self.paths.booted)
        try:
            if pending["phase"] == "arming":
                if profile not in (pending["sourceProfile"], generation) or current not in (pending["sourceCurrent"], generation):
                    raise BackupError("System generation changed outside the recorded restore.")
                if fingerprint(read_config(self.paths.config)) not in (before["digest"], target["digest"]):
                    raise BackupError("System configuration changed outside the recorded restore.")
                try:
                    self.plan_boot(generation)
                except BackupError:
                    self.plan_boot(pending["sourceProfile"])
                    raise
                pending["phase"] = "committing"
                self.write_state()
            if pending["phase"] == "committing":
                if generation != effective_system(self.paths.profile):
                    raise BackupError("The selected generation no longer matches the recorded system change.")
                if pending["kind"] == "update" and current != generation:
                    raise BackupError("The running generation no longer matches the recorded system change.")
                self.restore_config(before, target, pending)
                self.verify_entry_state(target, booted=booted == generation and current == generation)
                self.anchor(target["id"], generation)
                pending["phase"] = "await-boot"
                self.write_state()
            if pending["phase"] == "await-boot":
                if generation != effective_system(self.paths.profile) or fingerprint(read_config(self.paths.config)) != target["digest"]:
                    raise BackupError("The boot configuration changed while a restart was pending.")
                if pending["kind"] == "update" or (booted == generation and current == generation):
                    if booted == generation and current == generation and not target["bootOrder"]:
                        self.verify_entry_state(target, booted=True)
                    self.state["pending"] = None
                    self.write_state()
                    (self.paths.gcroots / "restore-fallback").unlink(missing_ok=True)
                    save_dir(self.paths.gcroots)
        except (BackupError, OSError):
            pending["phase"] = "blocked"
            self.write_state()
            raise

    def resume(self):
        self.guard()
        self.state["heldRelease"] = None
        self.write_state()

    def restorable(self, entry):
        generation = entry["generation"]
        return bool(
            entry["paired"] and generation and backup_aware(generation)
            and (self.paths.gcroots / entry["id"]).is_symlink()
            and os.readlink(self.paths.gcroots / entry["id"]) == generation
        )

    def export(self, identifier, output):
        snapshot = self.read_entry(identifier)
        members = []
        for name, node in snapshot["tree"].items():
            if name and not all(valid_component(part) for part in name.split("/")):
                raise BackupError("System backup contains an invalid configuration path.")
            member = tarfile.TarInfo(f"nixos/{name}" if name else "nixos")
            member.mode = node["mode"]
            member.gid = node["group"]
            member.mtime = int(datetime.fromisoformat(snapshot["createdAt"]).timestamp())
            if node["kind"] == "directory":
                member.type = tarfile.DIRTYPE
                members.append((member, None))
            else:
                data = file_bytes(node)
                member.size = len(data)
                members.append((member, io.BytesIO(data)))
        with tarfile.open(fileobj=output, mode="w|") as archive:
            for member, data in members:
                archive.addfile(member, data)

    def publish(self):
        entries = []
        size = 0
        pending = self.state["pending"]
        snapshots = self.entries()
        for offset, entry in enumerate(snapshots):
            identifier = entry["id"]
            files = {name for name, node in entry["tree"].items() if node["kind"] == "file"}
            baseline = offset + 1 == len(snapshots)
            changes = set()
            if not baseline:
                previous = snapshots[offset + 1]["tree"]
                changes = {name for name in set(previous) | files if previous.get(name) != entry["tree"].get(name)
                           and (name in files or previous.get(name, {}).get("kind") == "file")}
            restorable = self.restorable(entry)
            if pending and identifier == pending["target"] and pending["phase"] != "blocked":
                summary = "System change pending"
            elif entry["bootOrder"] and restorable:
                summary = "Verified boot generation"
            elif restorable:
                summary = "Paired with a system generation"
            else:
                summary = "Configuration saved"
            size += self.path_for(identifier).stat().st_size
            entries.append({"id": identifier, "createdAt": entry["createdAt"], "summary": summary,
                            "paths": public_labels(files), "changedPaths": public_labels(changes), "baseline": baseline,
                            "restorable": restorable})
        atomic_json(
            self.paths.root / "status.json",
            {"entries": entries, "bytes": size, "heldRelease": self.state["heldRelease"],
             "pending": pending["phase"] if pending else None},
            mode=0o644,
        )


def public_labels(files):
    labels = sorted(files & PUBLIC_NAMES)
    extra = len(files - PUBLIC_NAMES)
    if extra:
        labels.append(f"Additional configuration files ({extra})")
    return labels


def acquire_lock(path, inherited, *, skip_if_busy=False):
    """Return the exclusive lock, or None for an opportunistic scan during contention."""
    if inherited:
        descriptor = 9
        info = os.fstat(descriptor)
        expected = path.lstat()
        if not stat.S_ISREG(info.st_mode) or not owned(info) or (info.st_dev, info.st_ino) != (expected.st_dev, expected.st_ino):
            raise BackupError("The update lock must be inherited from the NexOS wrapper.")
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return descriptor
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or not owned(info):
            raise BackupError("The update lock path is unsafe.")
        fcntl.flock(descriptor, fcntl.LOCK_EX | (fcntl.LOCK_NB if skip_if_busy else 0))
    except BlockingIOError:
        os.close(descriptor)
        if skip_if_busy:
            return None
        raise
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def public_status(paths):
    try:
        return read_json(paths.root / "status.json")
    except FileNotFoundError:
        return {"entries": [], "bytes": 0, "heldRelease": None, "pending": None}


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    for name in ("list", "save", "scan", "resume", "_guard", "_commit", "_abort"):
        commands.add_parser(name)
    commands.add_parser("show").add_argument("id")
    commands.add_parser("export", help="Write private system configuration as a tar archive to stdout").add_argument("id")
    restore = commands.add_parser("restore")
    restore.add_argument("--yes", action="store_true", required=True)
    restore.add_argument("id")
    begin = commands.add_parser("_begin")
    begin.add_argument("operation", choices=STAGED_CHANGES)
    begin.add_argument("staged", type=Path)
    return result


def main(argv=None):
    options = parser().parse_args(argv)
    paths = Paths()
    command = options.command
    if command in ("list", "show"):
        status = public_status(paths)
        if command == "show":
            entry = next((entry for entry in status["entries"] if entry["id"] == options.id), None)
            if entry is None:
                raise BackupError("System backup not found.")
            status = entry
        print(json.dumps(status))
        return
    if os.geteuid() != 0:
        raise BackupError("Administrator authorization is required for system backups.")
    os.umask(0o077)
    # A scheduled scan is opportunistic, not an update prerequisite. Activation
    # may start its systemd unit while update-nexos holds this very lock.
    # Internal transaction commands and explicit backup operations must still
    # acquire the lock and report every real backup error.
    descriptor = acquire_lock(paths.lock, inherited=command.startswith("_"), skip_if_busy=command == "scan")
    if descriptor is None:
        print("Scheduled system backup scan deferred: another NexOS operation holds the update lock; the timer will retry.")
        return
    try:
        history = History(paths)
        had_pending = history.state["pending"] is not None
        try:
            if command == "_guard":
                history.guard()
            elif command == "_begin":
                history.begin(options.operation, options.staged)
            elif command == "_commit":
                history.commit()
            elif command == "_abort":
                history.abort()
                if (history.state["pending"] or {}).get("phase") == "blocked":
                    raise RecoveryRequired("Restore a verified entry in System Backups before continuing.")
            elif command == "export":
                if sys.stdout.isatty():
                    raise BackupError("Redirect this private system configuration archive to a protected file.")
                history.export(options.id, sys.stdout.buffer)
            elif command == "restore":
                history.restore(options.id)
                print("System configuration restored. Restart to boot the selected generation.")
            elif command == "resume":
                history.resume()
                print("NexOS updates can be retried.")
            else:
                history.reconcile()
                if not history.state["pending"]:
                    entry = history.save()
                    if command == "save":
                        print(f"Saved system configuration {entry['id']}.")
                elif command == "save":
                    raise Deferred("Finish the pending system change before saving a new backup.")
        finally:
            if command != "export" and (command != "_guard" or had_pending or not (paths.root / "status.json").exists()):
                history.retain()
                history.publish()
    finally:
        os.close(descriptor)


if __name__ == "__main__":
    try:
        main()
    except (BackupError, OSError, ValueError) as error:
        print(f"nexos-system-backup: {error}", file=sys.stderr)
        statuses = {Deferred: 75, RecoveryRequired: 76, Held: 77}
        sys.exit(statuses.get(type(error), 1))
