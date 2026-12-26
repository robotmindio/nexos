#!/usr/bin/env python3
"""Publish and restore complete, account-scoped NexOS recovery points."""

import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import unquote, urlsplit


def load_personal():
    path = Path(__file__).with_name("nexos-personal-backup.py")
    spec = importlib.util.spec_from_file_location("nexos_personal_backup", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


personal = load_personal()
BackupError = personal.BackupError

POINT_TAG = "nexos-recovery-v1"
POINT_FILE = "nexos-recovery.json"
INDEX_TAG = "nexos-index-v1:"
MAX_INPUT = 64 * 1024
REVISION = re.compile(r"[0-9a-f]{40}")
DEVICE_ID = re.compile(r"[0-9a-f]{32}")
GITHUB_REPOSITORY = re.compile(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}")
FLAVORS = (None, "server", "desktop", "server-nes", "desktop-nes")
SETUP_FIELDS = {
    "timeZone": re.compile(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*"),
    "defaultLocale": re.compile(r"[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)?(?:@[A-Za-z0-9_-]+)?"),
    "keyMap": re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]*"),
}
CONNECTION_FIELDS = {"repository", "password", "accessKey", "secretKey", "sessionToken"}
CONFIG_FIELDS = {"include", "githubRepository", "githubToken", "device"}
DATA_EXCLUSIONS = ["Live service databases", "Unselected files", "Links and nested filesystems"]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def timestamp(value):
    if not personal.line_value(value, 64):
        return False
    try:
        return datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


def identifier(value, pattern=personal.DIGEST):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def read_object():
    if sys.stdin.isatty():
        raise BackupError("Provide the connection JSON on private standard input.")
    raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise BackupError("Recovery connection details exceed 64 KiB.")
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise BackupError("Provide a single JSON object with the recovery connection details.") from error
    if not isinstance(value, dict):
        raise BackupError("Provide a JSON object with the recovery connection details.")
    return value


def read_private(path, max_size=MAX_INPUT):
    with personal.regular_file(path) as stream:
        info = os.fstat(stream.fileno())
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise BackupError("Recovery settings must be private and owned by the current account.")
        contents = stream.read(max_size + 1)
        if len(contents) > max_size:
            raise BackupError("Saved recovery settings exceed their size limit.")
        return json.loads(contents)


def read_saved(path, default=None):
    try:
        return read_private(path)
    except FileNotFoundError:
        return default


def save_private(path, value):
    personal.replace_file(path, lambda output: output.write(personal.json_bytes(value)))


def safe_error(error, config):
    message = str(error)
    for key in ("password", "accessKey", "secretKey", "sessionToken", "githubToken"):
        value = config.get(key)
        if isinstance(value, str) and value:
            message = message.replace(value, "[redacted]")
    return " ".join(message.split())[:1024] or "The backup operation failed."


def repository_location(value, state, history):
    if not personal.line_value(value, 4096) or not value:
        raise BackupError("Enter an absolute local path or an HTTPS S3 repository.")
    if not value.startswith("s3:"):
        if not Path(value).is_absolute():
            raise BackupError("Enter an absolute local path or an HTTPS S3 repository.")
        path = personal.external_path(value, state)
        personal.external_path(value, history)
        return path
    url = urlsplit(value[3:])
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.query or url.fragment or any(character.isspace() for character in value)):
        raise BackupError("Enter an S3 repository like s3:https://s3.example.org/bucket/nexos.")
    try:
        url.port
    except ValueError as error:
        raise BackupError("The S3 endpoint has an invalid port.") from error
    if not url.path.startswith("/") or unquote(url.path).startswith("//"):
        raise BackupError("The S3 repository must include a bucket.")
    personal.safe_relative(unquote(url.path[1:]))
    return value


def selected_paths(values):
    if not isinstance(values, list) or len(values) > 64:
        raise BackupError("Select up to 64 relative home paths.")
    paths = [personal.safe_relative(value) for value in values]
    for index, path in enumerate(paths):
        if any(path.is_relative_to(other) or other.is_relative_to(path) for other in paths[:index]):
            raise BackupError("Selected home paths cannot overlap.")
    return [path.as_posix() for path in paths]


def validate_connection(value, state, history, configure=False):
    fields = CONNECTION_FIELDS | CONFIG_FIELDS if configure else CONNECTION_FIELDS
    if set(value) - fields:
        raise BackupError("The recovery connection contains unsupported fields.")
    repo = repository_location(value.get("repository"), state, history)
    result = {"repository": str(repo)}
    for key in ("password", "accessKey", "secretKey", "sessionToken", "githubToken"):
        secret = value.get(key)
        if not secret and key != "password":
            continue
        if not secret or not personal.line_value(secret, 4096):
            raise BackupError("Enter a valid backup password and any required credentials.")
        result[key] = secret
    if ("accessKey" in result) != ("secretKey" in result) or ("sessionToken" in result and "accessKey" not in result):
        raise BackupError("An S3 access key and secret key are required together.")
    if isinstance(repo, Path) and any(key in result for key in ("accessKey", "secretKey", "sessionToken")):
        raise BackupError("S3 credentials apply only to an S3 repository.")
    if configure:
        result["include"] = selected_paths(value.get("include", []))
        result["device"] = value.get("device") or socket.gethostname() or "NexOS"
        if not personal.line_value(result["device"], 100):
            raise BackupError("Enter a single-line device name of up to 100 characters.")
        github = value.get("githubRepository")
        if github or "githubToken" in result:
            if not identifier(github, GITHUB_REPOSITORY) or "githubToken" not in result:
                raise BackupError("Enter the GitHub repository as owner/name and supply its token.")
            result["githubRepository"] = github
    return result


class RecoveryRepository(personal.Repository):
    def __init__(self, config):
        value = config["repository"]
        self.remote = value.startswith("s3:")
        self.credentials = config
        super().__init__(value if self.remote else Path(value), password=config["password"])
        self.read_only = False
        if not self.remote:
            try:
                with personal.directory(self.path) as fd:
                    self.read_only = bool(os.fstatvfs(fd).f_flag & os.ST_RDONLY)
            except FileNotFoundError:
                pass
        # A custom endpoint must receive only the credentials explicitly enrolled for it.
        if self.remote:
            self.env = {key: value for key, value in self.env.items() if not key.startswith(("AWS_", "MINIO_"))}
            self.env.update({
                "AWS_SHARED_CREDENTIALS_FILE": "/dev/null",
                "AWS_CONFIG_FILE": "/dev/null",
                "AWS_EC2_METADATA_DISABLED": "true",
                "MINIO_SHARED_CREDENTIALS_FILE": "/dev/null",
            })
            if "accessKey" not in config:
                self.command.extend(("-o", "s3.unsafe-anonymous-auth=true"))
            for field, env_key in (("accessKey", "AWS_ACCESS_KEY_ID"), ("secretKey", "AWS_SECRET_ACCESS_KEY"),
                                   ("sessionToken", "AWS_SESSION_TOKEN")):
                if field in config:
                    self.env[env_key] = config[field]

    def command_line(self, *args):
        if self.read_only and args[0] in ("cat", "snapshots", "dump"):
            return super().command_line("--no-lock", *args)
        return super().command_line(*args)

    def error_text(self, message):
        return safe_error(message, self.credentials)

    def repository_id(self, initialize=False):
        if not self.remote:
            if initialize:
                self.init()
            elif self.identity() is None:
                raise BackupError("The enrolled backup repository is unavailable.")
        result = subprocess.run(self.command_line("cat", "config"), env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if self.remote and initialize and result.returncode == 10:
            self.run("init")
            return self.repository_id()
        if result.returncode:
            message = self.error_text(result.stderr.strip() or f"exit status {result.returncode}")
            raise BackupError(f"Could not open the encrypted backup repository: {message}")
        identity = json.loads(result.stdout).get("id")
        if not identifier(identity):
            raise BackupError("The encrypted backup repository has no valid ID.")
        return identity

    def snapshots(self, tag):
        if not self.remote and self.identity() is None:
            raise BackupError("The backup repository is unavailable.")
        values = json.loads(self.run("snapshots", "--json", "--tag", tag)) or []
        return sorted(values, key=lambda entry: (datetime.fromisoformat(entry["time"]), entry["id"]), reverse=True)

    def publish(self, point):
        command = self.command_line("backup", "--json", "--stdin", "--stdin-filename", POINT_FILE,
                                    "--tag", POINT_TAG, "--tag", index_tag(point), "--host", f"nexos-{point['deviceId']}")
        payload = personal.json_bytes(point)
        if len(payload) > personal.MAX_METADATA:
            raise BackupError("The portable recovery point exceeds the metadata limit.")
        result = subprocess.run(command, input=payload, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode:
            message = self.error_text(result.stderr.decode(errors="replace"))
            raise BackupError(f"Could not publish the recovery point: {message}")
        return personal.backup_id(result.stdout.decode())


def portable_setup(value):
    if not isinstance(value, dict):
        raise BackupError("Invalid portable host settings.")
    result = {}
    for field, pattern in SETUP_FIELDS.items():
        item = value.get(field)
        if item is None:
            continue
        if not personal.line_value(item, 128) or not pattern.fullmatch(item):
            raise BackupError(f"Unsupported portable host setting: {field}.")
        result[field] = item
    return result


def effective_setup(value, localtime=Path("/etc/localtime"), zoneinfo=Path("/etc/zoneinfo")):
    """Capture the active zone, not the installer's initial selection."""
    setup = portable_setup(value)
    try:
        target = localtime.readlink()
        absolute = target if target.is_absolute() else localtime.parent / target
        zone = Path(os.path.normpath(absolute)).relative_to(zoneinfo).as_posix()
        if personal.line_value(zone, 128) and SETUP_FIELDS["timeZone"].fullmatch(zone):
            with (zoneinfo / zone).open("rb") as source:
                if source.read(4) == b"TZif":
                    setup["timeZone"] = zone
    except FileNotFoundError:
        if not localtime.is_symlink() and not localtime.exists():
            setup.setdefault("timeZone", "UTC")
    except (OSError, ValueError):
        pass
    return setup


def trusted_json(path):
    try:
        with path.open("rb") as source:
            info = os.fstat(source.fileno())
            if info.st_uid != 0 or info.st_mode & 0o022 or not stat.S_ISREG(info.st_mode):
                return {}
            data = source.read(personal.MAX_METADATA + 1)
            if len(data) <= personal.MAX_METADATA:
                result = json.loads(data)
                return result if isinstance(result, dict) else {}
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def official_revision(system):
    revision = system.get("revision")
    if identifier(revision, REVISION):
        return revision
    lock = trusted_json(Path("/etc/nixos/flake.lock"))
    try:
        nodes = lock["nodes"]
        source = nodes[nodes[lock["root"]]["inputs"]["nexos"]]["locked"]
        revision = source["rev"]
        if (source["type"], source["owner"].lower(), source["repo"].lower()) == ("github", "robotmindio", "nexos"):
            return revision if identifier(revision, REVISION) else None
    except (AttributeError, KeyError, TypeError):
        pass
    return None


def validate_point(value):
    fields = {"version", "scope", "createdAt", "deviceId", "device", "flavor", "revision", "settings", "paths", "data"}
    if (not isinstance(value, dict) or not fields <= value.keys() <= fields | {"setup"}
            or value.get("version") != 1 or value.get("scope") != "user"):
        raise BackupError("Unsupported NexOS recovery point format.")
    if (not timestamp(value.get("createdAt")) or not identifier(value.get("deviceId"), DEVICE_ID)
            or not personal.line_value(value.get("device"), 100) or not value["device"]
            or value.get("flavor") not in FLAVORS
            or (value.get("revision") is not None and not identifier(value["revision"], REVISION))):
        raise BackupError("Invalid NexOS recovery point identity.")
    settings, data, paths = value.get("settings"), value.get("data"), value.get("paths")
    if (not isinstance(settings, dict) or set(settings) != {"snapshot", "digest"}
            or not identifier(settings.get("snapshot"))
            or not identifier(settings.get("digest"))):
        raise BackupError("The recovery point has no valid personal settings reference.")
    if not isinstance(paths, list) or len(paths) > 4096 or not all(personal.line_value(item) for item in paths):
        raise BackupError("Invalid list of contents in recovery point.")
    if not isinstance(data, dict) or set(data) != {"snapshot", "paths", "consistency"}:
        raise BackupError("Invalid selected-data reference in recovery point.")
    selection = selected_paths(data.get("paths"))
    if selection:
        if data.get("consistency") != "file-level" or not identifier(data.get("snapshot")):
            raise BackupError("The recovery point has no valid selected-data reference.")
    elif data.get("snapshot") is not None or data.get("consistency") != "none":
        raise BackupError("The recovery point's data coverage is inconsistent.")
    setup = value.get("setup", {})
    if portable_setup(setup) != setup:
        raise BackupError("Invalid fields in portable host settings.")
    return value


def project(point, point_id):
    data = point["data"]
    result = {"id": point_id, **{key: point[key] for key in ("createdAt", "device", "flavor", "revision", "paths", "scope")},
              "data": {"paths": data["paths"], "consistency": data["consistency"], "exclusions": DATA_EXCLUSIONS}}
    if point.get("setup"):
        result["setup"] = point["setup"]
    return result


def marker(repo, snapshot):
    with repo.dump(snapshot, f"/{POINT_FILE}") as source:
        content = source.read(personal.MAX_METADATA + 1)
        if len(content) > personal.MAX_METADATA:
            raise BackupError("The recovery point exceeds the metadata limit.")
    return validate_point(json.loads(content))


def check_refs(point, refs):
    settings, data = point["settings"], point["data"]
    candidate = refs["settings"].get(settings["snapshot"])
    if not candidate or f"digest:{settings['digest']}" not in candidate.get("tags", ()):
        raise BackupError("The recovery point's personal settings snapshot is missing.")
    if data["snapshot"] and data["snapshot"] not in refs["data"]:
        raise BackupError("The recovery point's selected-data snapshot is missing.")


def index_tag(point):
    index = {key: point[key] for key in ("version", "scope", "createdAt", "deviceId", "device", "flavor",
                                        "revision", "settings")}
    index["data"] = {"snapshot": point["data"]["snapshot"], "consistency": point["data"]["consistency"]}
    index["contentCount"] = len(point["paths"])
    index["dataCount"] = len(point["data"]["paths"])
    return INDEX_TAG + base64.urlsafe_b64encode(personal.json_bytes(index)).decode()


def load_index(entry, refs):
    values = [tag.removeprefix(INDEX_TAG) for tag in entry.get("tags", ()) if tag.startswith(INDEX_TAG)]
    if len(values) != 1 or len(values[0]) > 4096:
        return None
    try:
        index = json.loads(base64.b64decode(values[0], altchars=b"-_", validate=True))
        if not isinstance(index, dict):
            return None
        contents, count = index.pop("contentCount"), index.pop("dataCount")
        if type(contents) is not int or not 0 <= contents <= 4096 or type(count) is not int or not 0 <= count <= 64:
            return None
        # Synthetic paths validate the summary without publishing filenames in a command argument.
        index["paths"] = []
        index["data"]["paths"] = [f"selection-{n}" for n in range(count)]
        validate_point(index)
        check_refs(index, refs)
        result = project(index, entry["id"])
        result["contentCount"] = contents
        result["data"]["pathCount"] = count
        result["data"]["paths"] = []
        return result
    except (BackupError, KeyError, TypeError, ValueError, RecursionError):
        return None


def read_points(repo):
    def index(tag):
        return {entry["id"]: entry for entry in repo.snapshots(tag)}

    entries = repo.snapshots(POINT_TAG)
    return entries, {"settings": index(personal.SETTINGS_TAG), "data": index(personal.DATA_TAG)} if entries else {}


def selected_point(repo, point_id):
    entries, refs = read_points(repo)
    selected = personal.select(entries, point_id)["id"]
    return selected, marker(repo, selected), refs


def record(repo, point_id):
    selected, point, refs = selected_point(repo, point_id)
    check_refs(point, refs)
    manifest = personal.archive_manifest(repo, point["settings"]["snapshot"])
    digest = hashlib.sha256(personal.json_bytes(manifest)).hexdigest()
    if digest != point["settings"]["digest"] or personal.preview(manifest)["paths"] != point["paths"]:
        raise BackupError("The personal settings snapshot does not match its recovery point.")
    if manifest["flavor"] != point["flavor"]:
        raise BackupError("The personal settings snapshot belongs to a different NexOS flavor.")
    return selected, point, manifest


def list_points(repo):
    entries, refs = read_points(repo)
    points, unavailable = [], []
    for entry in entries:
        point_id = entry["id"]
        indexed = load_index(entry, refs)
        if indexed is not None:
            points.append(indexed)
            continue
        try:
            point = marker(repo, point_id)
            check_refs(point, refs)
            points.append(project(point, point_id))
        except (BackupError, OSError, ValueError, RecursionError):
            unavailable.append(point_id)
    return {"entries": points, "unavailable": unavailable}


class Enrollment:
    def __init__(self):
        state = personal.xdg("XDG_STATE_HOME", ".local/state")
        self.root = state / "nexos/recovery"
        self.history = personal.History(state / "nexos/personal-history")
        self.config_path = self.root / "config.json"
        self.progress_path = self.root / "status.json"
        self.device_path = self.root / "device.json"

    @contextmanager
    def locked(self):
        with personal.directory(self.root, create=True) as fd:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise BackupError("The recovery state directory must be private and owned by you.")
            lock = os.open("lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX)
                yield
            finally:
                os.close(lock)

    def configuration(self, required=False):
        config = read_saved(self.config_path)
        if required and config is None:
            raise BackupError("Set up an external recovery backup first.")
        return config

    def progress(self, config):
        if not config:
            return {}
        repository_id = config["repositoryId"]
        github_repo = config.get("githubRepository")
        progress = read_saved(self.progress_path, {})
        if progress.get("repositoryId") != repository_id:
            progress = {}
        if progress.get("githubRepository") != github_repo:
            progress.pop("github", None)
        return {**progress, "repositoryId": repository_id, "githubRepository": github_repo}

    def status(self, config=None, progress=None):
        if config is None:
            config = self.configuration()
        if progress is None:
            progress = self.progress(config)
        saved = config or {}
        github = progress.get("github", {}) if saved.get("githubRepository") else {}
        return {
            "configured": config is not None,
            "destination": saved.get("repository"),
            "lastSuccess": progress.get("lastSuccess") if config else None,
            "lastError": progress.get("lastError") if config else None,
            "lastPoint": (progress.get("published") or {}).get("id") if config else None,
            "coverage": {"settings": True, "apps": True, "data": saved.get("include", []), "serviceData": [],
                         "exclusions": DATA_EXCLUSIONS},
            "github": {"configured": bool(saved.get("githubRepository")), "lastSuccess": github.get("lastSuccess"),
                       "lastError": github.get("lastError")},
        }

    def connect(self, configured):
        if configured:
            config = self.configuration(required=True)
        else:
            config = validate_connection(interactive_input(), self.root, self.history.root)
        return RecoveryRepository(config)

    def selection(self, config):
        paths = config["include"]
        if not paths:
            return []
        location = repository_location(config["repository"], self.root, self.history.root)
        protected = (self.root, Path.home() / "NexOS Recovery")
        for value in paths:
            path = Path.home() / personal.safe_relative(value)
            if any(path.is_relative_to(item) or item.is_relative_to(path) for item in protected):
                raise BackupError("Select original home files outside NexOS backup and recovery folders.")
        return personal.data_roots(paths, self.history.root, location if isinstance(location, Path) else self.root)

    def configure(self, value):
        config = validate_connection(value, self.root, self.history.root, configure=True)
        config["include"] = self.selection(config)
        repo = RecoveryRepository(config)
        config["repositoryId"] = repo.repository_id(initialize=True)
        with self.locked():
            progress = self.progress(config)
            save_private(self.config_path, config)
            if config.get("githubRepository"):
                try:
                    from nexos_recovery_github import validate

                    validate(config["githubRepository"], config["githubToken"])
                except (ImportError, OSError, ValueError) as error:
                    progress.setdefault("github", {})["lastError"] = safe_error(error, config)
            save_private(self.progress_path, progress)
        return self.status(config, progress)

    def disable(self):
        with self.locked():
            personal.replace_file(self.config_path)
            personal.replace_file(self.progress_path)
        return self.status()

    def device_id(self):
        device = read_saved(self.device_path)
        if device is None:
            device = secrets.token_hex(16)
            save_private(self.device_path, device)
        if not identifier(device, DEVICE_ID):
            raise BackupError("The installed recovery device ID is invalid.")
        return device

    def copy_settings(self, repo):
        with self.history.locked():
            saved = self.history.save(only_changed=True)["id"]
            manifest = personal.archive_manifest(self.history.repo, saved)
            digest = hashlib.sha256(personal.json_bytes(manifest)).hexdigest()
            repo.run("copy", "--from-repo", str(self.history.repo.path), "--from-password-file",
                     str(self.history.password), saved)
            candidates = [item for item in repo.snapshots(personal.SETTINGS_TAG)
                          if f"digest:{digest}" in item.get("tags", ())]
            copied = next((item for item in candidates if item.get("original") == saved or item["id"] == saved), None)
            if copied is None and candidates:
                copied = candidates[0]
            if copied is None:
                raise BackupError("The personal settings snapshot was not copied to the recovery repository.")
        return {"snapshot": copied["id"], "digest": digest}, manifest

    def create_point(self, config, repo):
        if repo.repository_id() != config["repositoryId"]:
            raise BackupError("The enrolled backup repository has changed. Reconnect it before backing up.")
        selection = self.selection(config)
        device = self.device_id()
        settings, manifest = self.copy_settings(repo)
        data = None
        if selection:
            data = personal.backup_selected_data(repo, selection, "--host", f"nexos-{device}")
        system = trusted_json(Path("/etc/nexos-recovery-system.json"))
        setup = effective_setup(system)
        point = {
            "version": 1, "scope": "user", "createdAt": now(), "deviceId": device, "device": config["device"],
            "flavor": manifest["flavor"], "revision": official_revision(system), "settings": settings,
            "paths": personal.preview(manifest)["paths"],
            "data": {"snapshot": data, "paths": selection, "consistency": "file-level" if selection else "none"},
        }
        if setup:
            point["setup"] = setup
        point = validate_point(point)
        point_id = repo.publish(point)
        profile = {"id": point_id, **{key: point[key] for key in ("createdAt", "flavor", "revision")},
                   "settingsCount": sum(len(items) for items in manifest["settings"].values()) + len(manifest["wallpapers"]),
                   "packageCount": len(manifest["apps"]) + len(manifest["packages"]),
                   "dataCount": len(selection)}
        profile = {key: value for key, value in profile.items()
                   if key not in ("settingsCount", "packageCount", "dataCount") or value > 0}
        if setup:
            profile["setup"] = setup
        if config.get("githubRepository"):
            from nexos_recovery_github import shareable_profile

            profile.update(shareable_profile(manifest))
        return profile

    def backup(self):
        if self.configuration() is None:
            return self.status()
        with self.locked():
            config = self.configuration()
            if config is None:
                return self.status()
            progress = self.progress(config)
            try:
                profile = self.create_point(config, RecoveryRepository(config))
            except (BackupError, OSError, ValueError, RecursionError) as error:
                progress["lastError"] = safe_error(error, config)
                save_private(self.progress_path, progress)
                raise BackupError(progress["lastError"]) from error
            progress.update({"lastSuccess": profile["createdAt"], "lastError": None, "published": profile})
            save_private(self.progress_path, progress)
            if config.get("githubRepository"):
                self.update_mirror(config, progress)
            return {**self.status(config, progress), "id": profile["id"]}

    def update_mirror(self, config, progress, explicit=False):
        if not config.get("githubRepository"):
            raise BackupError("Set up a GitHub recovery index first.")
        profile = progress.get("published")
        if profile is None:
            raise BackupError("Publish a recovery point before updating the GitHub index.")
        github = progress.setdefault("github", {})
        try:
            from nexos_recovery_github import mirror

            github["commit"] = mirror(config["githubRepository"], config["githubToken"], self.device_id(), profile)
            github["lastSuccess"] = now()
            github["lastError"] = None
        except (ImportError, OSError, ValueError) as error:
            github["lastError"] = safe_error(error, config)
        save_private(self.progress_path, progress)
        if explicit and github["lastError"]:
            raise BackupError(github["lastError"])

    def mirror(self):
        with self.locked():
            config = self.configuration(required=True)
            progress = self.progress(config)
            self.update_mirror(config, progress, explicit=True)
            return self.status(config, progress)


@contextmanager
def data_lock(root, point_id):
    prefix = f".restore-{point_id}-"
    orphan = re.compile(re.escape(prefix) + r"[a-z0-9_]{8}")
    with personal.directory(root, create=True) as fd:
        lock = os.open(f".{point_id}.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with os.scandir(fd) as entries:
                for entry in entries:
                    if not orphan.fullmatch(entry.name):
                        continue
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077:
                        shutil.rmtree(entry.name, dir_fd=fd)
            yield prefix
        finally:
            os.close(lock)


@contextmanager
def stage_data(repo, point_id, data):
    if not data["snapshot"]:
        yield None, None
        return
    root = Path.home() / "NexOS Recovery"
    target = root / point_id
    with data_lock(root, point_id) as prefix:
        if os.path.lexists(target):
            if read_saved(target / "point.json") != point_id:
                raise BackupError(f"The recovery destination already exists: {target}.")
            with personal.directory(target / "Files"):
                pass
            yield target / "Files", None
            return
        with tempfile.TemporaryDirectory(prefix=prefix, dir=root) as temporary:
            stage = Path(temporary) / "point"
            files = stage / "Files"
            files.mkdir(mode=0o700, parents=True)
            stage.chmod(0o700)
            personal.extract_selected_data(repo, data["snapshot"], files, data["paths"])
            save_private(stage / "point.json", point_id)
            yield target / "Files", stage


def restore_files(repo, point_id):
    selected, point, refs = selected_point(repo, point_id)
    if not point["data"]["snapshot"]:
        raise BackupError("This recovery point contains no selected files.")
    if point["data"]["snapshot"] not in refs["data"]:
        raise BackupError("The recovery point's selected-data snapshot is missing.")
    with stage_data(repo, selected, point["data"]) as (data_path, stage):
        if stage is not None:
            personal.publish_data(stage, data_path.parent)
    return {"id": selected, "previousId": None, "installedPackages": [], "dataPath": str(data_path)}


def restore(enrollment, repo, point_id, apps=True):
    identifier, point, manifest = record(repo, point_id)
    with stage_data(repo, identifier, point["data"]) as (data_path, stage):
        with enrollment.history.locked():
            with tempfile.TemporaryDirectory(prefix="restore-", dir=enrollment.history.root) as temporary:
                settings_stage = Path(temporary)
                personal.materialize(repo, point["settings"]["snapshot"], settings_stage, manifest)
                previous = enrollment.history.save(only_changed=True)["id"]
                try:
                    installed = personal.apply_packages(manifest) if apps else []
                    personal.apply_settings(manifest, settings_stage)
                    if stage is not None:
                        personal.publish_data(stage, data_path.parent)
                except (BackupError, OSError, ValueError) as error:
                    raise BackupError(f"Recovery stopped. Previous settings are saved as {previous}. {error}") from error
    return {"id": identifier, "previousId": previous, "installedPackages": installed,
            "dataPath": str(data_path) if data_path else None}


def interactive_input(configure=False):
    if not sys.stdin.isatty():
        return read_object()
    from nexos_recovery_prompt import configuration, connection

    return configuration() if configure else connection()


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Set up and recover a NexOS account from an encrypted backup.")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("configure", "status", "disable", "backup", "mirror"):
        commands.add_parser(command)
    for command in ("list", "show", "verify", "restore"):
        action = commands.add_parser(command)
        action.add_argument("--configured", action="store_true", help="Use this account's enrolled recovery repository.")
        if command != "list":
            action.add_argument("id")
        if command == "restore":
            action.add_argument("--yes", action="store_true", required=True)
            selection = action.add_mutually_exclusive_group()
            selection.add_argument("--without-apps", action="store_true",
                                   help="Recover settings and files without fetching Nix packages.")
            selection.add_argument("--only-files", action="store_true", help="Recover only the files selected for backup.")
    return parser.parse_args(argv)


def main(argv):
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise BackupError("Run recovery as the normal account receiving or preparing the backup.")
    args = parse_args(argv)
    enrollment = Enrollment()
    if args.command == "configure":
        return enrollment.configure(interactive_input(configure=True))
    if args.command in ("status", "disable", "backup", "mirror"):
        return getattr(enrollment, args.command)()
    repo = enrollment.connect(args.configured)
    if args.command == "list":
        return list_points(repo)
    if args.command == "restore":
        if args.only_files:
            return restore_files(repo, args.id)
        return restore(enrollment, repo, args.id, apps=not args.without_apps)
    point_id, point, manifest = record(repo, args.id)
    result = {**project(point, point_id), "packages": manifest["packages"]}
    if args.command == "verify":
        personal.verify_assets(repo, point["settings"]["snapshot"], manifest)
        if point["data"]["snapshot"]:
            personal.extract_selected_data(repo, point["data"]["snapshot"], roots=point["data"]["paths"])
        result["verified"] = True
    return result


if __name__ == "__main__":
    try:
        personal.json_output(main(sys.argv[1:]))
    except (BackupError, ImportError, OSError, ValueError, RecursionError, tarfile.TarError) as error:
        print(f"nexos-recovery: {error}", file=sys.stderr)
        sys.exit(1)
    except EOFError:
        print("nexos-recovery: Recovery input ended before the connection details were supplied.", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
