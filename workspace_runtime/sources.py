"""Local continuity observations from explicitly published desktop metadata."""

from datetime import datetime
import os
from pathlib import Path
import re
import stat
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET


MAX_RECENTS = 300
MAX_RECENT_BYTES = 2 * 1024 * 1024
MAX_DOC_DATA_BYTES = 512 * 1024
BOOKMARK_NS = "{http://www.freedesktop.org/standards/desktop-bookmarks}"
SCORING = "Plugin-org.kde.ActivityManager.Resources.Scoring"
FALSE = {"false", "no", "off", "0"}


class ActivityUnavailable(Exception):
    """The current desktop history could not be established."""


def _read_regular(path, limit):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("Desktop metadata is not a supported regular file.")
        with os.fdopen(fd, "rb", closefd=False) as source:
            payload = source.read(limit + 1)
        if len(payload) > limit:
            raise ValueError("Desktop metadata exceeds its size limit.")
    finally:
        os.close(fd)
    return payload.decode("utf-8-sig"), info


def _xml(path, size):
    read = _read_regular(path, size)
    if read is None:
        return None
    text, info = read
    if "<!ENTITY" in text:
        raise ValueError("Unexpected entity declaration in desktop metadata.")
    return ET.fromstring(text), info


def _settings(path):
    # NixOS installs shipped KDE defaults under /etc/xdg as symlinks.
    read = _read_regular(path.resolve(), 128 * 1024)
    if read is None:
        return {}
    values = {}
    section = ""
    for line in read[0].splitlines():
        line = line.strip()
        if line.startswith("["):
            section = line[1:].split("]", 1)[0]
        elif line and not line.startswith(("#", ";")) and "=" in line:
            key, value = line.split("=", 1)
            values[section, key.split("[", 1)[0].strip()] = value.strip()
    return values


def _policy(config_home):
    """Respect KDE privacy restrictions without reading the activity database."""
    roots = [Path(directory) for directory in os.environ.get("XDG_CONFIG_DIRS", "/etc/xdg").split(":")
             if directory.startswith("/")][:16]
    roots.insert(0, config_home)
    remember_pages = True
    maximum = MAX_RECENTS
    for directory in roots:
        kde = _settings(directory / "kdeglobals")
        if kde.get(("RecentDocuments", "UseRecent"), "true").lower() in FALSE:
            return None
        setting = kde.get(("RecentDocuments", "MaxEntries"), str(MAX_RECENTS))
        maximum = min(maximum, int(setting))
        scoring = _settings(directory / "kactivitymanagerd-pluginsrc")
        # XBEL does not carry the Activity Manager's application/Activity context.
        if scoring.get((SCORING, "what-to-remember"), "0") != "0" or scoring.get((SCORING, "off-the-record-activities")):
            return None
        try:
            okular = _settings(directory / "okularpartrc")
            if okular.get(("Core General", "ContinueFromLastViewedPage"), "true").lower() in FALSE:
                remember_pages = False
        except (OSError, RuntimeError, ValueError):
            remember_pages = False
    return (maximum, remember_pages) if maximum > 0 else None


def _local_url(value):
    url = urlsplit(value)
    if url.scheme != "file" or url.netloc.lower() not in ("", "localhost") or url.query or url.fragment:
        return None
    decoded = unquote(url.path, errors="strict")
    if not decoded.startswith("/") or len(decoded.encode()) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in decoded):
        return None
    path = Path(decoded)
    return path if ".." not in path.parts else None


def _eligible_path(value, home):
    try:
        path = _local_url(value)
        if path is None or path == home or not path.is_relative_to(home):
            return None
        if any(part.startswith(".") for part in path.relative_to(home).parts):
            return None
        # Preserve missing references, but do not adopt another location through a link.
        return path if path.resolve() == path else None
    except (OSError, RuntimeError, ValueError):
        return None


def _when(bookmark):
    times = []
    for name in ("visited", "modified", "added"):
        value = bookmark.get(name, "")
        try:
            timestamp = datetime.fromisoformat(value)
            if timestamp.tzinfo is not None:
                times.append(timestamp.timestamp())
        except (OverflowError, OSError, ValueError):
            continue
    return max(times) if times else None


def _file_stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def pdf_anchor(path, data_home):
    """Return the most recent saved Okular page for this exact local path."""
    if path.suffix.lower() != ".pdf":
        return None
    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode):
            return None
        read = _xml(data_home / "okular" / "docdata" / f"{before.st_size}.{path.name}.xml", MAX_DOC_DATA_BYTES)
        if read is None:
            return None
        document, info = read
        location = document.get("url", "")
        if document.tag != "documentInfo" or not (location == str(path) or _local_url(location) == path):
            return None
        if info.st_mtime_ns < max(before.st_mtime_ns, before.st_ctime_ns):
            return None
        if _file_stamp(before) != _file_stamp(path.lstat()):
            return None
        page = document.find("./generalInfo/history/current")
        if page is None:
            return None
        # Okular 26.04 stores zero-based page indexes before the viewport details.
        index = page.get("viewport", "").split(";", 1)[0]
        if re.fullmatch(r"[0-9]{1,8}", index):
            return {"kind": "pdf-page", "page": int(index) + 1}
    except (OSError, ValueError, ET.ParseError):
        return None
    return None


def read_activity(home: Path, data_home: Path, config_home: Path) -> list[dict] | None:
    """Return current permitted observations, or None when history is disabled."""
    try:
        policy = _policy(config_home)
        if policy is None:
            return None
        maximum, remember_pages = policy
        read = _xml(data_home / "recently-used.xbel", MAX_RECENT_BYTES)
        if read is None:
            return []
        document, _ = read
        if document.tag != "xbel" or document.get("version") != "1.0":
            raise ValueError("Unsupported desktop bookmark format.")
    except (OSError, RuntimeError, ValueError, ET.ParseError) as error:
        raise ActivityUnavailable("Desktop history is temporarily unavailable.") from error

    entries = []
    for bookmark in document.findall("bookmark"):
        if bookmark.find(f".//{BOOKMARK_NS}private") is not None:
            continue
        path = _eligible_path(bookmark.get("href", ""), home)
        last_used = _when(bookmark)
        if path is not None and last_used is not None:
            entries.append((last_used, path))

    result = {}
    for last_used, path in sorted(entries, reverse=True):
        if path in result:
            continue
        entry = {"path": str(path), "title": path.name, "last_used": last_used, "source": "xdg-recent-documents"}
        if remember_pages and (anchor := pdf_anchor(path, data_home)) is not None:
            entry["anchor"] = anchor
        result[path] = entry
        if len(result) == maximum:
            break
    return list(result.values())
