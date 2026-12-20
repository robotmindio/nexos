#!/usr/bin/env python3
"""Versioned, unprivileged NexOS settings history and portable Restic backups."""

import argparse
import base64
from contextlib import contextmanager, nullcontext
from datetime import datetime
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import unquote, urlsplit


MIB = 1024**2
MAX_METADATA = 2 * MIB
MAX_WALLPAPER = 64 * MIB
MAX_CAPTURE = 2048 * MIB
MAX_REPOSITORY = 8192 * MIB
MAX_HISTORY = 20
SETTINGS_TAG = "nexos-personal-v1"
DATA_TAG = "nexos-selected-data-v1"
DIGEST = re.compile(r"[0-9a-f]{64}")
SNAPSHOT = re.compile(r"[0-9a-f]{8,64}")
GROUP = re.compile(r"\[[^\[\]\x00-\x1f]+\](?:\[[^\[\]\x00-\x1f]+\])*")
WALLPAPER_GROUP = re.compile(r"\[Containments\]\[\d+\]\[Wallpaper\]\[org\.kde\.image\]\[General\]")
LIBINPUT_GROUP = re.compile(r"\[Libinput\]\[\d+\]\[\d+\]\[[^\[\]\x00-\x1f]+\]")
LAUNCHER = re.compile(r"nexos-appimage-([0-9a-f]{64})\.desktop")
PINNED_NIXPKGS = re.compile(r"github:NixOS/nixpkgs/[0-9a-f]{40}")
THEME = re.compile(r"[A-Za-z0-9_.+ -]{1,128}")
TEMPORARY = re.compile(r"(?:capture|restore|import)-[a-z0-9_]{8}")
NIX_ATTR = re.compile(r"(?:legacyPackages|packages)\.x86_64-linux\.[A-Za-z0-9_+.-]+")
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
REGULAR = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC

SETTINGS = {
    "kdeglobals": {
        "[KDE]": {"AnimationDurationFactor", "LookAndFeelPackage", "SingleClick", "widgetStyle"},
        "[General]": {"ColorScheme", "font", "fixed", "menuFont", "smallestReadableFont", "toolBarFont"},
        "[Icons]": {"Theme"},
    },
    "kcminputrc": {
        "[Mouse]": {"cursorSize", "cursorTheme"},
    },
    "kxkbrc": {
        "[Layout]": {"DisplayNames", "LayoutList", "Model", "Options", "ResetOldOptions", "Use", "VariantList"},
    },
    "gtk-3.0/settings.ini": {
        "[Settings]": {"gtk-application-prefer-dark-theme", "gtk-cursor-theme-name", "gtk-cursor-theme-size",
                       "gtk-font-name", "gtk-icon-theme-name", "gtk-theme-name"},
    },
    "gtk-4.0/settings.ini": {
        "[Settings]": {"gtk-application-prefer-dark-theme", "gtk-cursor-theme-name", "gtk-cursor-theme-size",
                       "gtk-font-name", "gtk-icon-theme-name", "gtk-theme-name"},
    },
}
# Configured devices keep their device identities, so restored settings apply to matching devices.
POINTER_KEYS = {
    "ClickMethod", "DisableWhileTyping", "LeftHanded", "MiddleEmulation", "NaturalScroll",
    "PointerAcceleration", "PointerAccelerationProfile", "ScrollFactor", "ScrollMethod",
    "TapAndDrag", "TapDragLock", "TapToClick",
}
PLASMA_WALLPAPER = "plasma-org.kde.plasma.desktop-appletsrc"


class BackupError(Exception):
    pass


def json_bytes(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()


def json_output(value):
    print(json.dumps(value, ensure_ascii=True))


def line_value(value, maximum=2048):
    return isinstance(value, str) and len(value) <= maximum and not any(
        ord(character) < 32 or ord(character) == 127 for character in value
    )


def safe_relative(str_path):
    if not line_value(str_path, 4096):
        raise BackupError("Use a relative path within the home directory.")
    path = PurePosixPath(str_path)
    if path.is_absolute() or not path.parts or path.as_posix() != str_path or ".." in path.parts:
        raise BackupError(f"Unsafe relative path: {str_path!r}.")
    return path


@contextmanager
def directory(path, create=False):
    """Walk an absolute directory through descriptors, never following links."""
    if not path.is_absolute() or ".." in path.parts:
        raise BackupError(f"Use an absolute directory path: {path}.")
    current = os.open(path.anchor, DIRECTORY)
    try:
        for part in path.parts[1:]:
            try:
                child = os.open(part, DIRECTORY, dir_fd=current)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, mode=0o700, dir_fd=current)
                except FileExistsError:
                    pass
                child = os.open(part, DIRECTORY, dir_fd=current)
            os.close(current)
            current = child
        yield current
    finally:
        os.close(current)


@contextmanager
def regular_file(path):
    with directory(path.parent) as parent:
        fd = os.open(path.name, REGULAR, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise BackupError(f"Expected an ordinary file: {path}.")
            yield stream


def read_small(path, maximum=MAX_METADATA):
    try:
        with regular_file(path) as stream:
            before = os.fstat(stream.fileno())
            data = stream.read(maximum + 1)
            after = os.fstat(stream.fileno())
            if before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns:
                raise BackupError(f"File changed while it was being read: {path}.")
    except FileNotFoundError:
        return None
    if len(data) > maximum:
        raise BackupError(f"File exceeds the backup limit: {path}.")
    return data


def replace_file(path, copy=None, mode=0o600):
    with directory(path.parent, create=copy is not None) as parent:
        try:
            existing = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISREG(existing.st_mode) or existing.st_uid != os.getuid():
                raise BackupError(f"Refusing to replace a non-owned file or link: {path}.")
        except FileNotFoundError:
            if copy is None:
                return
        if copy is None:
            os.unlink(path.name, dir_fd=parent)
            os.fsync(parent)
            return
        name = f".nexos-backup-{secrets.token_hex(12)}"
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, mode, dir_fd=parent)
        try:
            with os.fdopen(fd, "wb") as output:
                copy(output)
                output.flush()
                os.fsync(output.fileno())
            os.replace(name, path.name, src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
        finally:
            try:
                os.unlink(name, dir_fd=parent)
            except FileNotFoundError:
                pass


def xdg(variable, fallback):
    candidate = Path(os.environ.get(variable, ""))
    return candidate if candidate.is_absolute() else Path.home() / fallback


def stamp(path):
    try:
        with directory(path.parent) as parent:
            info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            return [info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    except FileNotFoundError:
        return None


def require_space(path, size):
    if shutil.disk_usage(path).free < size + 64 * MIB:
        raise BackupError("Not enough disk space to stage the personal recovery point.")


def config_home():
    return xdg("XDG_CONFIG_HOME", ".config")


def data_home():
    return xdg("XDG_DATA_HOME", ".local/share")


def eligible_setting(filename, group, key):
    return key in SETTINGS[filename].get(group, ()) or (
        filename == "kcminputrc" and (
            LIBINPUT_GROUP.fullmatch(group) or group in (
                "[Libinput][Defaults][Pointer]", "[Libinput][Defaults][Touchpad]",
            )
        ) and key in POINTER_KEYS
    )


def supported_value(key, value):
    if not line_value(value):
        return False
    if key in ("LookAndFeelPackage", "widgetStyle", "Theme", "cursorTheme", "ColorScheme",
               "gtk-cursor-theme-name", "gtk-icon-theme-name", "gtk-theme-name"):
        return bool(THEME.fullmatch(value))
    return True


def config_lines(data):
    group = ""
    for line in data.decode("utf-8").splitlines(keepends=True):
        plain = line.rstrip("\r\n")
        if GROUP.fullmatch(plain):
            group = plain
        key, sep, value = plain.partition("=")
        yield line, group, key if sep else None, value


def pick_settings(filename, data):
    return {
        (group, key): value for _, group, key, value in config_lines(data)
        if key is not None and eligible_setting(filename, group, key) and supported_value(key, value)
    }


def merge_settings(data, manages, values):
    lines = []
    pending = dict(values)
    last_group = ""
    written = set()

    def finish_group(group):
        for (expected_group, key), value in list(pending.items()):
            if expected_group == group:
                lines.append(f"{key}={value}\n")
                del pending[(expected_group, key)]

    for line, group, key, _ in config_lines(data):
        plain = line.rstrip("\r\n")
        if GROUP.fullmatch(plain):
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            finish_group(last_group)
            last_group = group
            written.add(group)
        if key is not None and manages(group, key):
            if (group, key) in pending:
                lines.append(f"{key}={pending.pop((group, key))}\n")
            continue
        lines.append(line)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    finish_group(last_group)
    for group in sorted({group for group, _ in pending} - written):
        if lines:
            lines.append("\n")
        lines.append(group + "\n")
        finish_group(group)
    return "".join(lines).encode()


def appimage_matches(header):
    return header.startswith(b"\x7fELF") and header[8:11] in (b"AI\x01", b"AI\x02")


def image_type(header):
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "webp"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if header.startswith(b"BM"):
        return "bmp"
    if header[4:12] == b"ftypavif":
        return "avif"
    return None


def launcher_records():
    apps = data_home() / "applications"
    try:
        with directory(apps) as parent:
            names = sorted(os.listdir(parent))
    except FileNotFoundError:
        return
    for filename in names:
        match = LAUNCHER.fullmatch(filename)
        if not match:
            continue
        path = apps / filename
        raw = read_small(path, 8192)
        if raw is None:
            continue
        lines = raw.decode("utf-8").splitlines()
        if len(lines) != 8 or lines[:2] != ["[Desktop Entry]", "Type=Application"] or lines[4:] != [
            "TryExec=nexos-appimage", "Icon=application-x-executable", "Terminal=false", "Categories=Utility;"
        ]:
            continue
        name = lines[2].removeprefix("Name=")
        command = "Exec=nexos-appimage launch "
        if not lines[2].startswith("Name=") or not name or not line_value(name, 300) or not lines[3].startswith(command):
            continue
        try:
            encoded = base64.b64decode(lines[3][len(command):], altchars=b"-_", validate=True)
        except ValueError:
            continue
        source = Path(os.fsdecode(encoded))
        if source.is_absolute() and hashlib.sha256(encoded).hexdigest() == match[1]:
            yield path, source, name


def profile_paths():
    state = xdg("XDG_STATE_HOME", ".local/state") / "nix"
    return Path.home() / ".nix-profile", state / "profile", state / "profiles/profile"


def watched_paths():
    return [*(config_home() / filename for filename in SETTINGS),
            config_home() / PLASMA_WALLPAPER, data_home() / "applications", *profile_paths()]


def pinned_source(value):
    if not isinstance(value, str):
        return False
    source, separator, query = value.partition("?")
    if not PINNED_NIXPKGS.fullmatch(source):
        return False
    if not separator:
        return True
    if not query.startswith("narHash=sha256-"):
        return False
    try:
        return len(base64.b64decode(unquote(query.removeprefix("narHash=sha256-")), validate=True)) == 32
    except ValueError:
        return False


def package_entries():
    profile = next((path for path in profile_paths() if path.exists()), None)
    if profile is None:
        return []
    path = profile.resolve(strict=True)
    if path.parent != Path("/nix/store"):
        raise BackupError("The user Nix profile does not refer to a Nix store path.")
    raw = read_small(path / "manifest.json")
    if raw is None:
        return []
    elements = json.loads(raw).get("elements", {})
    if not isinstance(elements, dict):
        return []
    packages = []
    for name, item in sorted(elements.items()):
        if not name or not line_value(name, 200) or not isinstance(item, dict) or not item.get("active", True):
            continue
        attr, locked = item.get("attrPath"), item.get("url")
        supported = (isinstance(attr, str) and NIX_ATTR.fullmatch(attr)
                     and pinned_source(locked))
        packages.append({"name": name, "attribute": attr if supported else None, "source": locked if supported else None})
    return packages


def release_flavor():
    try:
        for line in Path("/etc/nexos-release").read_text().splitlines():
            key, _, value = line.partition("=")
            value = value.strip('"')
            if key in ("FLAVOR", "NEXOS_FLAVOR") and value in ("server", "desktop", "server-nes", "desktop-nes"):
                return value
    except FileNotFoundError:
        pass
    return None


class Capture:
    def __init__(self, stage):
        self.payload = stage / "payload"
        self.blobs = self.payload / "blobs"
        self.blobs.mkdir(parents=True)
        self.bytes = 0
        self.observed = {str(path): stamp(path) for path in watched_paths()}

    def asset(self, path, classify, maximum):
        self.observed[str(path)] = stamp(path)
        try:
            with regular_file(path) as stream:
                start = os.fstat(stream.fileno())
                kind = classify(stream.read(16))
                if not kind:
                    return None
                stream.seek(0)
                if start.st_size > min(maximum, MAX_CAPTURE - self.bytes):
                    raise BackupError(f"File exceeds the personal history capacity: {path}.")
                require_space(self.payload, start.st_size)
                digest = hashlib.sha256()
                count = 0
                temporary = self.payload / ".copy"
                try:
                    with temporary.open("wb") as output:
                        while block := stream.read(MIB):
                            count += len(block)
                            if count > start.st_size:
                                raise BackupError(f"File changed during backup: {path}.")
                            digest.update(block)
                            output.write(block)
                    end = os.fstat(stream.fileno())
                    if (count != start.st_size or start.st_mtime_ns != end.st_mtime_ns
                            or start.st_ctime_ns != end.st_ctime_ns):
                        raise BackupError(f"File changed during backup: {path}.")
                    checksum = digest.hexdigest()
                    stored = self.blobs / checksum
                    if not stored.exists():
                        temporary.replace(stored)
                        self.bytes += count
                    return {"sha256": checksum, "size": count}, kind
                finally:
                    temporary.unlink(missing_ok=True)
        except FileNotFoundError:
            return None

    def capture(self):
        settings = {}
        for filename in SETTINGS:
            raw = read_small(config_home() / filename)
            values = pick_settings(filename, raw) if raw is not None else {}
            if values:
                settings[filename] = [[group, key, value] for (group, key), value in sorted(values.items())]
        wallpapers = {}
        raw_wallpaper = read_small(config_home() / PLASMA_WALLPAPER)
        if raw_wallpaper is not None:
            for _, group, key, value in config_lines(raw_wallpaper):
                if key != "Image" or not WALLPAPER_GROUP.fullmatch(group):
                    continue
                url = urlsplit(value)
                if url.netloc or url.scheme not in ("file", ""):
                    continue
                path = Path(unquote(url.path))
                if path.is_absolute() and ".." not in path.parts:
                    asset = self.asset(path, image_type, MAX_WALLPAPER)
                    if asset:
                        location, suffix = asset
                        wallpapers[group] = {**location, "format": suffix}
        apps = []
        for _, source, name in launcher_records():
            if not line_value(source.name, 200) or source.name in ("", ".", "..") or ".." in source.parts:
                continue
            asset = self.asset(source, appimage_matches, MAX_CAPTURE)
            if asset:
                descriptor, _ = asset
                entry = {"name": name, "filename": source.name, **descriptor}
                if entry not in apps:
                    apps.append(entry)
        apps.sort(key=lambda entry: (entry["name"], entry["filename"], entry["sha256"]))
        manifest = {"version": 1, "flavor": release_flavor(), "settings": settings,
                    "wallpapers": wallpapers, "apps": apps, "packages": package_entries()}
        payload = json_bytes(manifest)
        validate_manifest(manifest)
        if len(payload) > MAX_METADATA:
            raise BackupError("Personal settings exceed the history capacity.")
        (self.payload / "manifest.json").write_bytes(payload)
        return manifest


def validate_asset(value):
    if (not isinstance(value, dict) or not isinstance(value.get("sha256"), str)
            or not DIGEST.fullmatch(value["sha256"]) or type(value.get("size")) is not int
            or not 0 < value["size"] <= MAX_CAPTURE):
        raise BackupError("Invalid personal asset metadata.")
    return value["sha256"], value["size"]


def validate_manifest(value):
    if not isinstance(value, dict) or value.get("version") != 1:
        raise BackupError("Unsupported personal backup format.")
    if value.get("flavor") not in (None, "server", "desktop", "server-nes", "desktop-nes"):
        raise BackupError("Unsupported source flavor.")
    if not isinstance(value.get("settings"), dict) or not isinstance(value.get("wallpapers"), dict):
        raise BackupError("Invalid personal preferences.")
    for filename, entries in value["settings"].items():
        if filename not in SETTINGS or not isinstance(entries, list):
            raise BackupError("Unsupported settings file in personal backup.")
        for entry in entries:
            if (not isinstance(entry, list) or len(entry) != 3 or not all(line_value(part) for part in entry)
                    or not eligible_setting(filename, entry[0], entry[1])
                    or not supported_value(entry[1], entry[2])):
                raise BackupError("Unsupported preference in personal backup.")
    assets = {}
    destinations = {}
    for group, asset in value["wallpapers"].items():
        checksum, size = validate_asset(asset)
        if (not WALLPAPER_GROUP.fullmatch(group) or size > MAX_WALLPAPER
                or asset.get("format") not in ("png", "jpg", "webp", "gif", "bmp", "avif")):
            raise BackupError("Unsupported wallpaper in personal backup.")
        assets[checksum] = size
        destinations["wallpaper", checksum, asset["format"]] = size
    if not isinstance(value.get("apps"), list) or len(value["apps"]) > 256:
        raise BackupError("Invalid AppImage list.")
    for app in value["apps"]:
        checksum, size = validate_asset(app)
        filename = app.get("filename")
        if (not line_value(filename, 200) or filename in ("", ".", "..") or "/" in filename
                or not line_value(app.get("name"), 300) or not app["name"]):
            raise BackupError("Invalid AppImage launcher metadata.")
        if checksum in assets and assets[checksum] != size:
            raise BackupError("Conflicting sizes for a personal backup asset.")
        assets[checksum] = size
        destinations["appimage", checksum, filename, app["name"]] = size
    if sum(destinations.values()) > MAX_CAPTURE:
        raise BackupError("Personal assets exceed the history capacity.")
    if not isinstance(value.get("packages"), list) or len(value["packages"]) > 512:
        raise BackupError("Invalid Nix package list.")
    for item in value["packages"]:
        if not isinstance(item, dict) or not line_value(item.get("name"), 200):
            raise BackupError("Invalid Nix package name.")
        attr, source = item.get("attribute"), item.get("source")
        if (attr, source) != (None, None) and not (
            isinstance(attr, str) and NIX_ATTR.fullmatch(attr) and
            pinned_source(source)
        ):
            raise BackupError("Unsupported Nix package source.")
    return assets


def preview(manifest):
    paths = [f"Configuration: {name}" for name in sorted(manifest["settings"])]
    paths.extend(f"Wallpaper: {group}" for group in sorted(manifest["wallpapers"]))
    paths.extend(f"AppImage: {app['name']}" for app in manifest["apps"])
    for item in manifest["packages"]:
        note = "available with --apps" if item["source"] else "recorded only"
        paths.append(f"Nix profile: {item['name']} ({note})")
    return {"paths": paths, "flavor": manifest["flavor"], "packages": manifest["packages"]}


def changed_paths(current, previous):
    changed = []
    for key, label in (("settings", "Configuration"), ("wallpapers", "Wallpaper")):
        for name in sorted(current[key].keys() | previous[key].keys()):
            if current[key].get(name) != previous[key].get(name):
                suffix = "" if name in current[key] else " (removed)"
                changed.append(f"{label}: {name}{suffix}")
    for key, label in (("apps", "AppImage"), ("packages", "Nix profile")):
        new = {item["name"]: item for item in current[key]}
        old = {item["name"]: item for item in previous[key]}
        for name in sorted(new.keys() | old.keys()):
            if new.get(name) != old.get(name):
                suffix = "" if name in new else " (removed)"
                changed.append(f"{label}: {name}{suffix}")
    return changed


class Repository:
    def __init__(self, path, *, password=None, password_file=None):
        self.path = path
        self.env = {name: value for name, value in os.environ.items() if not name.startswith("RESTIC_")}
        self.command = ["restic", "--no-cache", "--repo", str(path)]
        if password is not None:
            self.env["RESTIC_PASSWORD"] = password
        if password_file is not None:
            self.command.extend(("--password-file", str(password_file)))

    def command_line(self, *args):
        return [*self.command, *args]

    def error_text(self, message):
        return message

    def run(self, *args, cwd=None):
        result = subprocess.run(self.command_line(*args), cwd=cwd, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode:
            message = result.stderr.strip() or result.stdout.strip() or f"exit status {result.returncode}"
            raise BackupError(f"Restic {args[0]} failed: {self.error_text(message)}")
        return result.stdout

    def identity(self):
        raw = read_small(self.path / "config")
        return hashlib.sha256(raw).hexdigest() if raw is not None else None

    def init(self):
        with directory(self.path, create=True) as fd:
            if self.identity() is None:
                if os.listdir(fd):
                    raise BackupError(f"Choose an empty directory or an existing Restic repository: {self.path}.")
                self.run("init")
        self.snapshots(SETTINGS_TAG)

    def snapshots(self, tag):
        if self.identity() is None:
            raise BackupError(f"Restic repository is unavailable: {self.path}.")
        return sorted(json.loads(self.run("snapshots", "--json", "--tag", tag)) or [],
                      key=lambda entry: (datetime.fromisoformat(entry["time"]), entry["id"]), reverse=True)

    @contextmanager
    def dump(self, snapshot, filename):
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(self.command_line("dump", snapshot, filename), env=self.env,
                                       stdout=subprocess.PIPE, stderr=errors)
            try:
                yield process.stdout
                if process.wait():
                    errors.seek(0)
                    message = errors.read(8192).decode(errors="replace").strip()
                    raise BackupError(f"Restic could not read the backup: {self.error_text(message)}")
            finally:
                process.stdout.close()
                if process.poll() is None:
                    process.kill()
                    process.wait()

    def backup_settings(self, stage, digest):
        output = self.run("backup", "--json", "--tag", SETTINGS_TAG, "--tag", f"digest:{digest}", "payload", cwd=stage)
        return backup_id(output)


def backup_id(output):
    for line in reversed(output.splitlines()):
        value = json.loads(line)
        identifier = value.get("snapshot_id")
        if value.get("message_type") == "summary" and isinstance(identifier, str) and DIGEST.fullmatch(identifier):
            return identifier
    raise BackupError("Restic completed without a snapshot ID.")


def select(entries, value=None):
    if not entries:
        raise BackupError("No backups are available.")
    if value is None:
        return entries[0]
    if not SNAPSHOT.fullmatch(value):
        raise BackupError("Enter a valid backup ID.")
    candidates = [entry for entry in entries if entry["id"].startswith(value)]
    if len(candidates) != 1:
        raise BackupError("Backup ID is unavailable or ambiguous.")
    return candidates[0]


def describe_snapshots(entries, summary):
    return [{"id": item["id"], "createdAt": item["time"], "summary": summary} for item in entries]


def disk_usage(path):
    total = 0
    if path.exists():
        for root, dirs, files in os.walk(path, followlinks=False):
            total += sum(os.lstat(Path(root) / item).st_blocks * 512 for item in (*dirs, *files))
    return total


def archive_manifest(repo, snapshot):
    with repo.dump(snapshot, "/payload/manifest.json") as stream:
        data = stream.read(MAX_METADATA + 1)
        if len(data) > MAX_METADATA:
            raise BackupError("Personal backup metadata exceeds the history capacity.")
    manifest = json.loads(data)
    validate_manifest(manifest)
    return manifest


def verify_assets(repo, snapshot, manifest, output_dir=None):
    assets = validate_manifest(manifest)
    headers = {}
    for checksum, expected_size in assets.items():
        digest = hashlib.sha256()
        size = 0
        writer = (output_dir / checksum).open("wb") if output_dir is not None else nullcontext()
        with repo.dump(snapshot, f"/payload/blobs/{checksum}") as stream, writer as file:
            while block := stream.read(MIB):
                if size == 0:
                    headers[checksum] = block[:16]
                size += len(block)
                if size > expected_size:
                    raise BackupError("Personal backup asset exceeds its recorded size.")
                digest.update(block)
                if file is not None:
                    file.write(block)
        if size != expected_size or digest.hexdigest() != checksum:
            raise BackupError("Personal backup asset does not match its recorded digest.")
    for group, asset in manifest["wallpapers"].items():
        if image_type(headers[asset["sha256"]]) != asset["format"]:
            raise BackupError(f"Invalid stored wallpaper: {group}.")
    for asset in manifest["apps"]:
        if not appimage_matches(headers[asset["sha256"]]):
            raise BackupError(f"Invalid stored AppImage: {asset['name']}.")
    return sum(assets.values())


def materialize(repo, snapshot, stage, manifest=None):
    if manifest is None:
        manifest = archive_manifest(repo, snapshot)
    assets = validate_manifest(manifest)
    require_space(stage, sum(assets.values()))
    path = stage / "payload"
    (path / "blobs").mkdir(parents=True)
    (path / "manifest.json").write_bytes(json_bytes(manifest))
    return manifest, verify_assets(repo, snapshot, manifest, path / "blobs")


def write_managed_asset(stage, descriptor, target, mode=0o600):
    try:
        with regular_file(target) as existing:
            if (os.fstat(existing.fileno()).st_size == descriptor["size"]
                    and hashlib.file_digest(existing, "sha256").hexdigest() == descriptor["sha256"]):
                return
    except FileNotFoundError:
        pass
    with directory(target.parent, create=True):
        require_space(target.parent, descriptor["size"])

    def copy(output):
        with (stage / "payload/blobs" / descriptor["sha256"]).open("rb") as source:
            shutil.copyfileobj(source, output, MIB)

    replace_file(target, copy, mode)


def apply_settings(manifest, stage):
    for filename in SETTINGS:
        path = config_home() / filename
        current = read_small(path) or b""
        values = {(group, key): value for group, key, value in manifest["settings"].get(filename, [])}
        if pick_settings(filename, current) != values:
            updated = merge_settings(current, lambda group, key: eligible_setting(filename, group, key), values)
            replace_file(path, lambda output: output.write(updated))

    wallpaper_path = config_home() / PLASMA_WALLPAPER
    current = read_small(wallpaper_path) or b""
    current_groups = sorted({group for _, group, _, _ in config_lines(current) if WALLPAPER_GROUP.fullmatch(group)})
    values = {}
    for index, (old_group, asset) in enumerate(sorted(manifest["wallpapers"].items())):
        if old_group in current_groups:
            group = old_group
        elif index < len(current_groups):
            group = current_groups[index]
        else:
            group = old_group
        target = data_home() / "nexos/wallpapers" / (asset["sha256"] + "." + asset["format"])
        write_managed_asset(stage, asset, target)
        values[group, "Image"] = target.as_uri()
    if values or any(key == "Image" for _, group, key, _ in config_lines(current) if WALLPAPER_GROUP.fullmatch(group)):
        updated = merge_settings(current, lambda group, key: key == "Image" and WALLPAPER_GROUP.fullmatch(group), values)
        if updated != current:
            replace_file(wallpaper_path, lambda output: output.write(updated))

    old_launchers = list(launcher_records())
    restored = set()
    for app in manifest["apps"]:
        label = hashlib.sha256(app["name"].encode()).hexdigest()
        target = data_home() / "nexos/appimages" / app["sha256"] / label / app["filename"]
        write_managed_asset(stage, app, target, 0o700)
        target_bytes = os.fsencode(target)
        app_id = hashlib.sha256(target_bytes).hexdigest()
        launcher = data_home() / "applications" / f"nexos-appimage-{app_id}.desktop"
        restored.add(launcher)
        encoded = base64.urlsafe_b64encode(target_bytes).decode("ascii")
        content = (
            "[Desktop Entry]\nType=Application\n"
            f"Name={app['name']}\nExec=nexos-appimage launch {encoded}\n"
            "TryExec=nexos-appimage\nIcon=application-x-executable\nTerminal=false\nCategories=Utility;\n"
        )
        replace_file(launcher, lambda output: output.write(content.encode()))
    for path, source, _ in old_launchers:
        if path not in restored:
            # Leave registrations outside the supported snapshot scope as they were.
            try:
                with regular_file(source) as stream:
                    managed = appimage_matches(stream.read(11))
            except (FileNotFoundError, OSError):
                continue
            if managed:
                replace_file(path)


def apply_packages(manifest):
    installed = package_entries()
    names = {item["name"] for item in installed}
    attributes = {item["attribute"] for item in installed}
    candidates = [item for item in manifest["packages"] if item["source"]
                  and item["name"] not in names and item["attribute"] not in attributes]
    if not candidates:
        return []
    package_refs = [f"{item['source']}#{item['attribute']}" for item in candidates]
    # The default command also creates Nix's shell-visible profile link on a fresh home.
    completed = subprocess.run([
        "nix", "--extra-experimental-features", "nix-command flakes",
        "--option", "accept-flake-config", "false", "--option", "allow-import-from-derivation", "false",
        "profile", "add", "--no-write-lock-file", "--no-update-lock-file", *package_refs,
    ], stdin=subprocess.DEVNULL, stdout=sys.stderr)
    if completed.returncode:
        raise BackupError("Nix could not recreate the supported packages in the current user profile.")
    return [item["name"] for item in candidates]


def external_password(confirm=False):
    if sys.stdin.isatty():
        value = getpass.getpass("Backup password: ")
        if confirm and getpass.getpass("Repeat backup password: ") != value:
            raise BackupError("The backup passwords differ.")
    else:
        value = sys.stdin.buffer.readline(4097).decode("utf-8").rstrip("\r\n")
    if not value or len(value) > 4096 or "\0" in value:
        raise BackupError("Enter the backup password on standard input or at the prompt.")
    return value


def external_path(value, state):
    path = Path(value).expanduser().absolute()
    if ".." in path.parts or path == Path.home() or path.is_relative_to(state) or state.is_relative_to(path):
        raise BackupError("Choose a separate directory for the encrypted backup repository.")
    return path


class History:
    def __init__(self, root):
        self.root = root
        self.password = root / "password"
        self.repo = Repository(root / "repo", password_file=self.password)
        self.external_config = root / "external.json"
        self.last_capture = root / "last-capture.json"

    @contextmanager
    def locked(self):
        with directory(self.root, create=True) as fd:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise BackupError(f"Personal backup directory must be private and owned by you: {self.root}.")
            lock = os.open("lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX)
                with os.scandir(fd) as entries:
                    for entry in entries:
                        if not TEMPORARY.fullmatch(entry.name):
                            continue
                        stage = entry.stat(follow_symlinks=False)
                        if stat.S_ISDIR(stage.st_mode) and stage.st_uid == os.getuid() and not stage.st_mode & 0o077:
                            shutil.rmtree(entry.name, dir_fd=fd)
                yield
            finally:
                os.close(lock)

    def snapshots(self):
        return self.repo.snapshots(SETTINGS_TAG) if self.repo.identity() is not None else []

    def prepare(self):
        if read_small(self.password, 4096) is None:
            if self.repo.identity() is not None:
                raise BackupError("The local personal backup key is missing.")
            replace_file(self.password, lambda output: output.write(secrets.token_urlsafe(48).encode()))
        if self.repo.identity() is None:
            self.repo.init()

    def make_room(self, size, protected=()):
        entries = self.snapshots()
        # Retain the newest previous point even when capacity is exhausted.
        old_ids = [entry["id"] for entry in reversed(entries[1:]) if entry["id"] not in protected]
        required = size + 64 * MIB
        while len(entries) >= MAX_HISTORY or disk_usage(self.repo.path) + required > MAX_REPOSITORY:
            if not old_ids:
                raise BackupError("Personal backup capacity reached. The most recent recovery point was kept.")
            oldest = old_ids.pop(0)
            self.repo.run("forget", "--prune", oldest)
            entries = [entry for entry in entries if entry["id"] != oldest]
        if shutil.disk_usage(self.root).free < required:
            raise BackupError("Not enough disk space for another personal recovery point.")

    def save_stage(self, stage, manifest, size, *, protect=()):
        self.prepare()
        digest = hashlib.sha256(json_bytes(manifest)).hexdigest()
        entries = self.snapshots()
        if entries and f"digest:{digest}" in entries[0].get("tags", ()):
            return {"id": entries[0]["id"], "changed": False}
        self.make_room(size, protect)
        snapshot = self.repo.backup_settings(stage, digest)
        return {"id": snapshot, "changed": True}

    def scan_unchanged(self):
        raw = read_small(self.last_capture)
        if raw is None:
            return None
        latest = json.loads(raw)
        if (not DIGEST.fullmatch(latest.get("id", ""))
                or latest["flavor"] != release_flavor()
                or self.repo.identity() != latest["repository"]
                or stamp(self.repo.path / "snapshots" / latest["id"]) is None
                or any(str(path) not in latest["watched"] for path in watched_paths())):
            return None
        if all(stamp(Path(path)) == before for path, before in latest["watched"].items()):
            return {"id": latest["id"], "changed": False}
        return None

    def save(self, protect=(), *, only_changed=False):
        if only_changed:
            unchanged = self.scan_unchanged()
            if unchanged is not None:
                return unchanged
        with tempfile.TemporaryDirectory(prefix="capture-", dir=self.root) as temporary:
            stage = Path(temporary)
            capture = Capture(stage)
            manifest = capture.capture()
            if any(stamp(Path(path)) != before for path, before in capture.observed.items()):
                raise BackupError("Personal files changed during capture. Retry the backup.")
            result = self.save_stage(stage, manifest, capture.bytes, protect=protect)
            receipt = {"id": result["id"], "flavor": manifest["flavor"], "repository": self.repo.identity(),
                       "watched": capture.observed}
            replace_file(self.last_capture, lambda output: output.write(json_bytes(receipt)))
            return result

    def list(self):
        entries = describe_snapshots(self.snapshots(), "Personal settings and apps")
        return {"entries": entries, "bytes": disk_usage(self.repo.path)}

    def show(self, value):
        entries = self.snapshots()
        snapshot = select(entries, value)
        index = entries.index(snapshot)
        manifest = archive_manifest(self.repo, snapshot["id"])
        result = preview(manifest)
        result["baseline"] = index == len(entries) - 1
        if result["baseline"]:
            result["changedPaths"] = result["paths"]
        else:
            previous = archive_manifest(self.repo, entries[index + 1]["id"])
            result["changedPaths"] = changed_paths(manifest, previous)
        return result

    def restore(self, value, apps=False):
        snapshot = select(self.snapshots(), value)["id"]
        with tempfile.TemporaryDirectory(prefix="restore-", dir=self.root) as temporary:
            stage = Path(temporary)
            manifest, _ = materialize(self.repo, snapshot, stage)
            previous = self.save(protect=(snapshot,))["id"]
            try:
                installed = apply_packages(manifest) if apps else []
                apply_settings(manifest, stage)
            except (BackupError, OSError, ValueError) as error:
                raise BackupError(f"Restore stopped. Your previous settings are saved as {previous}. {error}") from error
        return {"id": snapshot, "previousId": previous, "installedPackages": installed}

    def export(self, destination, value):
        repo_path = external_path(destination, self.root)
        create = read_small(repo_path / "config") is None
        repo = Repository(repo_path, password=external_password(confirm=create))
        if value is None:
            value = self.save()["id"]
        snapshot = select(self.snapshots(), value)
        repo.init()
        tags = set(snapshot.get("tags", ()))
        repo.run("copy", "--from-repo", str(self.repo.path), "--from-password-file", str(self.password), snapshot["id"])
        for entry in repo.snapshots(SETTINGS_TAG):
            if set(entry.get("tags", ())) == tags:
                return {"id": entry["id"]}
        raise BackupError("The exported personal backup could not be found in the repository.")

    def import_backup(self, source, value):
        repo = Repository(external_path(source, self.root), password=external_password())
        snapshot = select(repo.snapshots(SETTINGS_TAG), value)["id"]
        with tempfile.TemporaryDirectory(prefix="import-", dir=self.root) as temporary:
            stage = Path(temporary)
            manifest, size = materialize(repo, snapshot, stage)
            result = self.save_stage(stage, manifest, size)
        return {"id": result["id"]}


def data_roots(values, state, repository):
    if not 1 <= len(values) <= 64:
        raise BackupError("Select between 1 and 64 home-relative paths.")
    result = sorted({safe_relative(value) for value in values})
    for index, relative in enumerate(result):
        source = Path.home() / relative
        if any(source.is_relative_to(path) or path.is_relative_to(source) for path in (state, repository)):
            raise BackupError(f"Selected data overlaps a backup directory: {relative}.")
        if any(relative.is_relative_to(previous) for previous in result[:index]):
            raise BackupError(f"Selected data paths overlap: {relative}.")
        with directory(source.parent) as parent:
            info = os.stat(source.name, dir_fd=parent, follow_symlinks=False)
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise BackupError(f"Selected data is a link or special file: {relative}.")
    return [path.as_posix() for path in result]


def archive_node(archive, parent, filename, relative, device=None):
    info = os.stat(filename, dir_fd=parent, follow_symlinks=False)
    if device is not None and device != info.st_dev:
        return
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        if device is None:
            raise BackupError(f"Selected data became a link or special file: {relative}.")
        return
    flags = DIRECTORY if stat.S_ISDIR(info.st_mode) else REGULAR
    fd = os.open(filename, flags, dir_fd=parent)
    try:
        opened = os.fstat(fd)
        if ((info.st_dev, info.st_ino) != (opened.st_dev, opened.st_ino)
                or stat.S_IFMT(info.st_mode) != stat.S_IFMT(opened.st_mode)):
            raise BackupError(f"Selected data changed during backup: {relative}.")
        item = tarfile.TarInfo(relative)
        if stat.S_ISDIR(opened.st_mode):
            item.type = tarfile.DIRTYPE
            item.mode = 0o700
            archive.addfile(item)
            for child in sorted(os.listdir(fd)):
                child_path = f"{relative}/{child}"
                safe_relative(child_path)
                archive_node(archive, fd, child, child_path, info.st_dev)
        else:
            item.size = opened.st_size
            item.mode = 0o600
            with os.fdopen(os.dup(fd), "rb") as stream:
                archive.addfile(item, stream)
            end = os.fstat(fd)
            if (end.st_size != opened.st_size or end.st_mtime_ns != opened.st_mtime_ns
                    or end.st_ctime_ns != opened.st_ctime_ns):
                raise BackupError(f"Selected data changed during backup: {relative}.")
    finally:
        os.close(fd)


def archive_selected_data(paths):
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|", format=tarfile.PAX_FORMAT) as archive:
        for path in paths:
            relative = safe_relative(path)
            source = Path.home() / relative
            with directory(source.parent) as parent:
                archive_node(archive, parent, source.name, relative.as_posix())


def configure_external(history, args):
    if args.disable:
        replace_file(history.external_config)
        return {"enabled": False}
    repository = external_path(args.repository, history.root)
    selection = data_roots(args.include, history.root, repository)
    create = read_small(repository / "config") is None
    password = external_password(confirm=create)
    repo = Repository(repository, password=password)
    repo.init()
    config = {"repository": str(repository), "identity": repo.identity(), "include": selection, "password": password}
    replace_file(history.external_config, lambda output: output.write(json_bytes(config)))
    return {"enabled": True, "repository": str(repository), "paths": selection}


def backup_data(history):
    raw = read_small(history.external_config)
    if raw is None:
        return {"enabled": False}
    config = json.loads(raw)
    repository = external_path(config["repository"], history.root)
    selection = data_roots(config["include"], history.root, repository)
    repo = Repository(repository, password=config["password"])
    if repo.identity() != config["identity"]:
        raise BackupError("The scheduled backup repository is unavailable or has changed.")
    return {"enabled": True, "id": backup_selected_data(repo, selection)}


def backup_selected_data(repo, selection, *options):
    output = repo.run("backup", "--json", "--tag", DATA_TAG, "--stdin-filename", "nexos-data.tar",
                      *options, "--stdin-from-command", "--", sys.executable, str(Path(__file__).absolute()),
                      "_archive-data", *selection)
    return backup_id(output)


def list_external(history, args, tag, summary):
    repo = Repository(external_path(args.repository, history.root), password=external_password())
    return {"entries": describe_snapshots(repo.snapshots(tag), summary)}


def restore_data(history, args):
    repo = Repository(external_path(args.repository, history.root), password=external_password())
    snapshot = select(repo.snapshots(DATA_TAG), args.snapshot)["id"]
    target = Path(args.target).expanduser().absolute()
    if (not args.yes or os.path.lexists(target) or ".." in target.parts or target.is_relative_to(history.root)
            or target.is_relative_to(repo.path)):
        raise BackupError("Use --yes and a new destination directory outside the backup repository.")
    with directory(target.parent), tempfile.TemporaryDirectory(
        prefix=".nexos-data-restore-", dir=target.parent
    ) as temporary:
        stage = Path(temporary) / "data"
        stage.mkdir(mode=0o700)
        extract_selected_data(repo, snapshot, stage)
        publish_data(stage, target)
    return {"id": snapshot, "path": str(target)}


def extract_selected_data(repo, snapshot, stage=None, roots=None):
    selected = [safe_relative(path) for path in roots] if roots is not None else None
    seen = set()
    with repo.dump(snapshot, "/nexos-data.tar") as stream:
        with tarfile.open(fileobj=stream, mode="r|") as archive:
            for item in archive:
                relative = safe_relative(item.name)
                if (relative in seen or not (item.isfile() or item.isdir())
                        or len(seen) >= 1_000_000):
                    raise BackupError(f"Unsupported path in selected-data backup: {relative}.")
                if selected is not None and not any(relative.is_relative_to(root) for root in selected):
                    raise BackupError(f"Unexpected path in selected-data backup: {relative}.")
                seen.add(relative)
                if item.isdir():
                    if stage is not None:
                        with directory(stage / relative, create=True):
                            pass
                    continue
                with archive.extractfile(item) as source:
                    if stage is None:
                        while source.read(MIB):
                            pass
                    else:
                        replace_file(stage / relative, lambda output: shutil.copyfileobj(source, output, MIB))
        while stream.read(MIB):
            pass
    if selected is not None and not all(path in seen for path in selected):
        raise BackupError("The selected-data backup is missing an expected path.")


def publish_data(stage, target):
    with directory(target.parent) as parent, directory(stage.parent) as stage_parent:
        os.mkdir(target.name, 0o700, dir_fd=parent)
        try:
            os.rename(stage.name, target.name, src_dir_fd=stage_parent, dst_dir_fd=parent)
        except OSError:
            os.rmdir(target.name, dir_fd=parent)
            raise
        os.fsync(parent)


def parse_cli(argv):
    parser = argparse.ArgumentParser(description="NexOS recovery points and encrypted personal backups.")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("list", "save", "scan", "backup-data"):
        commands.add_parser(command)
    show = commands.add_parser("show")
    show.add_argument("id")
    restore = commands.add_parser("restore")
    restore.add_argument("id")
    restore.add_argument("--yes", action="store_true", required=True)
    restore.add_argument("--apps", action="store_true", help="Add missing packages from supported pinned Nixpkgs sources.")
    export = commands.add_parser("export")
    export.add_argument("--repository", required=True)
    export.add_argument("--id", help="Export a saved recovery point instead of taking a current point.")
    import_backup = commands.add_parser("import")
    import_backup.add_argument("--repository", required=True)
    import_backup.add_argument("--snapshot")
    external = commands.add_parser("configure-external")
    destination = external.add_mutually_exclusive_group(required=True)
    destination.add_argument("--repository")
    destination.add_argument("--disable", action="store_true")
    external.add_argument("--include", action="append", default=[], metavar="HOME_RELATIVE_PATH")
    for command in ("list-data", "list-external"):
        listing = commands.add_parser(command)
        listing.add_argument("--repository", required=True)
    data = commands.add_parser("restore-data")
    data.add_argument("--repository", required=True)
    data.add_argument("--snapshot")
    data.add_argument("--target", required=True)
    data.add_argument("--yes", action="store_true", required=True)
    return parser.parse_args(argv)


def main(argv):
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise BackupError("Run personal backups as the local user whose files you want to save.")
    if argv and argv[0] == "_archive-data":
        archive_selected_data(argv[1:])
        return
    args = parse_cli(argv)
    history = History(xdg("XDG_STATE_HOME", ".local/state") / "nexos/personal-history")
    # Large external data jobs use the external Restic repository's own locking.
    if args.command == "backup-data":
        json_output(backup_data(history))
        return
    if args.command == "list-data":
        json_output(list_external(history, args, DATA_TAG, "Selected home data"))
        return
    if args.command == "list-external":
        json_output(list_external(history, args, SETTINGS_TAG, "Personal settings and apps"))
        return
    if args.command == "restore-data":
        json_output(restore_data(history, args))
        return
    with history.locked():
        if args.command == "list":
            result = history.list()
        elif args.command in ("save", "scan"):
            result = history.save(only_changed=args.command == "scan")
        elif args.command == "show":
            result = history.show(args.id)
        elif args.command == "restore":
            result = history.restore(args.id, args.apps)
        elif args.command == "export":
            result = history.export(args.repository, args.id)
        elif args.command == "import":
            result = history.import_backup(args.repository, args.snapshot)
        elif args.command == "configure-external":
            result = configure_external(history, args)
        json_output(result)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (BackupError, OSError, ValueError, tarfile.TarError) as error:
        print(f"nexos-personal-backup: {error}", file=sys.stderr)
        sys.exit(1)
