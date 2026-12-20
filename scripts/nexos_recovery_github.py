"""Publish the portable setup summary to an explicitly selected private repository."""

import base64
import datetime
import http.client
import json
import re
import urllib.error
import urllib.request


API = "https://api.github.com"
REPOSITORY = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9_.-]{1,100}")
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,512}")
GIT_SHA = re.compile(r"[a-f0-9]{40}")
SNAPSHOT = re.compile(r"[a-f0-9]{64}")
DEVICE = re.compile(r"[a-f0-9]{32}")
FLAVORS = ("server", "desktop", "server-nes", "desktop-nes")
SETUP_FIELDS = {
    "timeZone": re.compile(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*"),
    "defaultLocale": re.compile(r"[A-Za-z0-9_.@-]+"),
    "keyMap": re.compile(r"[A-Za-z0-9_.+-]+"),
}
PREFERENCE_NAMES = {
    ("kdeglobals", "[General]", "ColorScheme"): "colorScheme",
    ("kdeglobals", "[Icons]", "Theme"): "iconTheme",
    ("kdeglobals", "[KDE]", "LookAndFeelPackage"): "plasmaTheme",
    ("kcminputrc", "[Mouse]", "cursorTheme"): "cursorTheme",
    ("gtk-3.0/settings.ini", "[Settings]", "gtk-theme-name"): "gtkTheme",
}
THEME_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+ -]{0,79}")
NIX_SOURCE = re.compile(r"github:NixOS/nixpkgs/[a-f0-9]{40}")
NIX_ATTRIBUTE = re.compile(r"(?:legacyPackages|packages)\.x86_64-linux\.[A-Za-z0-9_+.-]{1,120}")
MAX_RESPONSE = 256 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHubError(OSError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def portable_setup(value):
    if not isinstance(value, dict):
        return {}
    return {
        key: value[key]
        for key, pattern in SETUP_FIELDS.items()
        if isinstance(value.get(key), str) and len(value[key]) <= 128
        and pattern.fullmatch(value[key])
    }


def portable_preferences(value):
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in PREFERENCE_NAMES.values()
            if isinstance(value.get(key), str) and THEME_NAME.fullmatch(value[key])}


def portable_packages(value):
    if not isinstance(value, list):
        return []
    packages = []
    for item in value[:128]:
        if not isinstance(item, dict):
            continue
        source, attribute = item.get("source"), item.get("attribute")
        if (isinstance(source, str) and NIX_SOURCE.fullmatch(source)
                and isinstance(attribute, str) and NIX_ATTRIBUTE.fullmatch(attribute)):
            packages.append({"source": source, "attribute": attribute})
    return packages


def shareable_profile(manifest):
    preferences = {}
    for filename, entries in manifest["settings"].items():
        for group, key, value in entries:
            name = PREFERENCE_NAMES.get((filename, group, key))
            if name:
                preferences[name] = value
    packages = [{"attribute": item["attribute"], "source": item["source"].split("?", 1)[0]}
                for item in manifest["packages"] if item.get("source")]
    return {"preferences": portable_preferences(preferences), "nixPackages": portable_packages(packages)}


def request(path, token, *, data=None, absent=False):
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "NexOS Recovery",
    }
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode()
    query = urllib.request.Request(API + path, data=body, headers=headers,
                                   method="PUT" if data is not None else "GET")
    try:
        with urllib.request.build_opener(NoRedirect()).open(query, timeout=15) as response:
            payload = response.read(MAX_RESPONSE + 1)
    except urllib.error.HTTPError as error:
        error.close()
        if absent and error.code == 404:
            return None
        if 300 <= error.code < 400:
            raise GitHubError("GitHub redirected this request. Check the repository name.", error.code) from None
        if error.code in (401, 403, 404):
            raise GitHubError("Check the private GitHub repository and its access token permissions.", error.code) from None
        raise GitHubError(f"GitHub returned HTTP {error.code}.", error.code) from None
    except (OSError, http.client.HTTPException):
        raise GitHubError("GitHub is temporarily unreachable.") from None
    try:
        if len(payload) <= MAX_RESPONSE:
            result = json.loads(payload)
            if isinstance(result, dict):
                return result
    except (UnicodeError, ValueError, RecursionError):
        pass
    raise GitHubError("GitHub returned an invalid response.")


def validate(repository, token):
    if (not isinstance(repository, str) or not REPOSITORY.fullmatch(repository)
            or repository.split("/", 1)[1] in (".", "..") or repository.endswith(".git")):
        raise ValueError("Enter the private GitHub repository as owner/repository.")
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise ValueError("Enter a valid GitHub access token.")
    metadata = request(f"/repos/{repository}", token)
    if metadata.get("private") is not True or metadata.get("visibility") != "private":
        raise ValueError("Choose a private GitHub repository for NexOS setup history.")
    permissions = metadata.get("permissions")
    if isinstance(permissions, dict) and permissions.get("push") is False:
        raise ValueError("The selected GitHub token needs permission to write repository contents.")


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Invalid recovery point date.")
    date = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.tzinfo is None:
        raise ValueError("Invalid recovery point date.")
    return date


def mirror(repository, token, device_id, profile):
    if not isinstance(device_id, str) or not DEVICE.fullmatch(device_id):
        raise ValueError("Invalid recovery device identifier.")
    identifier = profile.get("id")
    if not isinstance(identifier, str) or not SNAPSHOT.fullmatch(identifier):
        raise ValueError("Invalid recovery point identifier.")
    flavor = profile.get("flavor")
    revision = profile.get("revision")
    if flavor not in FLAVORS or (revision is not None and
                                (not isinstance(revision, str) or not GIT_SHA.fullmatch(revision))):
        raise ValueError("Invalid NexOS release in recovery point.")
    date = timestamp(profile.get("createdAt"))
    document = {
        "format": 1,
        "point": identifier,
        "createdAt": profile["createdAt"],
        "flavor": flavor,
        "revision": revision,
        "setup": portable_setup(profile.get("setup")),
    }
    if preferences := portable_preferences(profile.get("preferences")):
        document["preferences"] = preferences
    if packages := portable_packages(profile.get("nixPackages")):
        document["nixPackages"] = packages
    for key in ("settingsCount", "packageCount", "dataCount"):
        count = profile.get(key)
        if type(count) is int and 0 <= count <= 1_000_000:
            document[key] = count
    validate(repository, token)
    path = f"/repos/{repository}/contents/nexos/{device_id}/setup.json"
    content = (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()
    upload = {"message": "Record NexOS recovery point", "content": base64.b64encode(content).decode()}
    for attempt in range(2):
        existing = request(path, token, absent=True)
        if existing is not None:
            sha = existing.get("sha")
            if (existing.get("type") != "file" or existing.get("encoding") != "base64"
                    or not isinstance(sha, str) or not GIT_SHA.fullmatch(sha)):
                raise GitHubError("The GitHub recovery history file could not be read.")
            try:
                previous = json.loads(base64.b64decode(existing["content"]))
                if not isinstance(previous, dict) or previous.get("format") != 1:
                    raise ValueError
                previous_date = timestamp(previous.get("createdAt"))
            except (KeyError, TypeError, ValueError, RecursionError):
                raise GitHubError("The GitHub file already exists outside NexOS recovery history.") from None
            if previous == document or previous_date > date:
                return None
            upload["sha"] = sha
        else:
            upload.pop("sha", None)
        try:
            result = request(path, token, data=upload)
        except GitHubError as error:
            if attempt == 0 and error.status in (409, 422):
                continue
            raise
        commit = result.get("commit")
        sha = commit.get("sha") if isinstance(commit, dict) else None
        if not isinstance(sha, str) or not GIT_SHA.fullmatch(sha):
            raise GitHubError("GitHub did not confirm the recovery history commit.")
        return sha
