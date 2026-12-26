#!/usr/bin/env python3
"""Trusted base-branch guard: only exact package pin changes may be qualified."""
import hashlib
import json
import re
import subprocess
import sys
from urllib.request import Request, urlopen

PIN_FILES = {"flake.nix", "flake.lock", "profiles/firefox.nix", "profiles/server-nes.nix"}
ALLOWED = PIN_FILES | {"MANIFEST.sha256"}
SRI = r"sha256-[A-Za-z0-9+/]{43}="
SHA = r"[0-9a-f]{40}"


def git(*args):
    return subprocess.check_output(["git", *args])


def blob(rev, path):
    return git("show", f"{rev}:{path}")


def replace(text, pattern, value):
    result, n = re.subn(pattern, lambda _: value, text)
    if n != 1:
        raise ValueError("Unexpected package pin")
    return result


def canonical(path, data):
    text = data.decode()
    if path == "flake.nix":
        return replace(text, r'inputs\.nixpkgs\.url\s*=\s*"github:NixOS/nixpkgs/nixos-(?:unstable|[0-9]{2}\.[0-9]{2})"\s*;', "NIXPKGS_INPUT")
    if path == "flake.lock":
        lock = json.loads(text)
        locked = lock["nodes"]["nixpkgs"]["locked"]
        original = lock["nodes"]["nixpkgs"]["original"]
        if (not re.fullmatch(SHA, locked["rev"]) or not re.fullmatch(SRI, locked["narHash"])
                or type(locked["lastModified"]) is not int
                or not re.fullmatch(r"nixos-(?:unstable|[0-9]{2}\.[0-9]{2})", original["ref"])):
            raise ValueError("Unexpected Nixpkgs lock")
        for field in ("rev", "narHash", "lastModified"):
            locked[field] = None
        original["ref"] = None
        expected = {"nodes": {"nixpkgs": {"locked": {"lastModified": None, "narHash": None,
                    "owner": "NixOS", "repo": "nixpkgs", "rev": None, "type": "github"},
                    "original": {"owner": "NixOS", "repo": "nixpkgs", "ref": None, "type": "github"}},
                    "root": {"inputs": {"nixpkgs": "nixpkgs"}}}, "root": "root", "version": 7}
        if lock != expected:
            raise ValueError("Nixpkgs identity or lock structure changed")
        return lock
    constructor, name, fields = (
        ("pkgs.fetchurl", "ublockOrigin", [
            (r'url\s*=\s*"https://addons\.mozilla\.org/firefox/downloads/file/\d+/[A-Za-z0-9._-]+\.xpi"\s*;', "UBLOCK_URL"),
            (rf'hash\s*=\s*"{SRI}"\s*;', "PIN_HASH")])
        if path == "profiles/firefox.nix" else
        ("pkgs.fetchFromGitHub", "dotfiles", [
            (rf'rev\s*=\s*"{SHA}"\s*;', "DOTFILES_REV"),
            (rf'hash\s*=\s*"{SRI}"\s*;', "PIN_HASH")]))
    block = re.compile(rf'\b{name}\s*=\s*{re.escape(constructor)}\s*\{{[^{{}}]*\}};')
    matches = list(block.finditer(text))
    if len(matches) != 1:
        raise ValueError(f"Unexpected {name} block")
    match = matches[0]
    normalized = match.group()
    for pattern, placeholder in fields:
        normalized = replace(normalized, pattern, placeholder)
    return text[:match.start()] + normalized + text[match.end():]


def verify_candidate(base, head):
    if not all(re.fullmatch(SHA, x) for x in (base, head)) or base == head:
        raise ValueError("Invalid candidate identity")
    subprocess.run(["git", "merge-base", "--is-ancestor", base, head], check=True)
    changes = {}
    diff = git("diff", "--raw", "--no-renames", "-z", base, head).split(b"\0")
    for meta, name in zip(diff[:-1:2], diff[1:-1:2]):
        fields = meta.decode().split()
        path = name.decode()
        if len(fields) != 5 or fields[0] != ":100644" or fields[1] != "100644" or fields[-1] != "M" or path not in ALLOWED:
            raise ValueError(f"Unauthorized file or mode: {path}")
        changes[path] = blob(head, path)
    if not changes or "MANIFEST.sha256" not in changes or not (PIN_FILES & changes.keys()):
        raise ValueError("Candidate must contain package pin changes and updated manifest")
    for path in PIN_FILES & changes.keys():
        if canonical(path, blob(base, path)) != canonical(path, changes[path]):
            raise ValueError(f"Non-pin change in {path}")
    manifest = blob(base, "MANIFEST.sha256").decode()
    for path in PIN_FILES & changes.keys():
        manifest = replace(manifest, rf'(?m)^[0-9a-f]{{64}}(  {re.escape(path)})$',
                           hashlib.sha256(changes[path]).hexdigest() + "  " + path)
    if manifest.encode() != changes["MANIFEST.sha256"]:
        raise ValueError("Manifest does not exactly reflect changed pins")
    # GitHub may resolve a fork's objects inside a repository network. Require
    # the pinned revision to be reachable from the official channel, not just
    # a SHA resolvable at the official repository URL.
    lock = json.loads(blob(head, "flake.lock"))
    locked = lock["nodes"]["nixpkgs"]["locked"]
    if lock["nodes"]["nixpkgs"]["original"]["ref"] != "nixos-unstable":
        raise ValueError("Candidate must use official nixos-unstable")
    request = Request(f"https://api.github.com/repos/NixOS/nixpkgs/compare/{locked['rev']}...nixos-unstable?per_page=1",
                      headers={"User-Agent": "NexOS-release-guard", "Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=60) as response:
        comparison = json.load(response)
    if comparison["status"] not in ("ahead", "identical"):
        raise ValueError("Nixpkgs pin is not an ancestor of the official unstable branch")
    print(f"Allowed package pins only: {base} -> {head}")


if __name__ == "__main__":
    verify_candidate(*sys.argv[1:])
