import base64
import importlib.util
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "github_recovery", Path(__file__).resolve().parents[1] / "nexos_recovery_github.py"
)
github = importlib.util.module_from_spec(spec)
spec.loader.exec_module(github)

REPOSITORY = "test-account/setup-history"
TOKEN = "github_pat_fixture"
DEVICE = "a" * 32
FILE = f"/repos/{REPOSITORY}/contents/nexos/{DEVICE}/setup.json"
GIT_SHA = "b" * 40
COMMIT_SHA = "c" * 40


class GitHubFixture(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def reply(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.reads.append((self.path, self.headers.get("Authorization")))
        if self.path == FILE:
            if self.server.content is None:
                self.reply(404, {})
            else:
                self.reply(200, {"type": "file", "encoding": "base64", "sha": GIT_SHA,
                                 "content": self.server.content})
        elif self.path == f"/repos/{REPOSITORY}":
            if self.server.redirect:
                self.send_response(301)
                self.send_header("Location", "/unexpected")
                self.end_headers()
            else:
                private = self.server.private
                self.reply(200, {"private": private, "visibility": "private" if private else "public"})
        else:
            self.reply(404, {})

    def do_PUT(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.writes.append((self.path, self.headers.get("Authorization"), body))
        if self.server.conflict:
            self.server.conflict = False
            self.server.content = base64.b64encode(b'{"format": 1, "createdAt": "2026-11-15T12:00:00Z"}').decode()
            self.reply(409, {})
        else:
            self.server.content = body["content"]
            self.reply(200, {"commit": {"sha": COMMIT_SHA}})


class GitHubRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), GitHubFixture)
        self.server.reads = []
        self.server.writes = []
        self.server.content = None
        self.server.private = True
        self.server.redirect = False
        self.server.conflict = False
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(patch.stopall)
        patch.object(github, "API", f"http://127.0.0.1:{self.server.server_port}").start()
        self.point = {
            "id": "31" * 32,
            "flavor": "desktop-nes",
            "revision": "41" * 20,
            "createdAt": "2026-12-01T12:00:00+00:00",
            "settingsCount": 4,
            "setup": {"defaultLocale": "en_US.UTF-8", "timeZone": "Asia/Kuala_Lumpur",
                      "keyMap": "/private/keymap", "other": "private"},
            "paths": ["secret.txt"],
            "password": "secret-data",
            "device": "Alice's computer",
        }

    def mirror(self):
        return github.mirror(REPOSITORY, TOKEN, DEVICE, self.point)

    def test_private_allowlisted_profile_and_idempotency(self):
        self.assertEqual(self.mirror(), COMMIT_SHA)
        self.assertIsNone(self.mirror())
        path, auth, upload = self.server.writes[0]
        self.assertEqual(len(self.server.writes), 1)
        self.assertEqual((path, auth), (FILE, f"Bearer {TOKEN}"))
        self.assertNotIn("sha", upload)
        document = json.loads(base64.b64decode(upload["content"]))
        self.assertEqual(document, {"format": 1, "point": self.point["id"],
                                    "flavor": self.point["flavor"], "revision": self.point["revision"],
                                    "createdAt": self.point["createdAt"], "settingsCount": 4,
                                    "setup": {"defaultLocale": "en_US.UTF-8", "timeZone": "Asia/Kuala_Lumpur"}})

    def test_racing_write_is_retried_and_older_points_do_not_overwrite(self):
        self.server.conflict = True
        self.assertEqual(self.mirror(), COMMIT_SHA)
        self.assertEqual(len(self.server.writes), 2)
        self.assertEqual(self.server.writes[-1][2]["sha"], GIT_SHA)
        self.point["id"] = "75" * 32
        self.point["createdAt"] = "2026-11-30T12:00:00Z"
        self.assertIsNone(self.mirror())
        self.assertEqual(len(self.server.writes), 2)

    def test_public_and_redirected_repositories_are_refused(self):
        self.server.private = False
        with self.assertRaisesRegex(ValueError, "private GitHub repository"):
            self.mirror()
        self.server.redirect = True
        with self.assertRaisesRegex(OSError, "redirected"):
            self.mirror()
        self.assertEqual(self.server.reads, [(f"/repos/{REPOSITORY}", f"Bearer {TOKEN}")] * 2)
        self.assertEqual(self.server.writes, [])

    def test_does_not_replace_an_existing_unmanaged_file(self):
        self.server.content = base64.b64encode(b'{"user": "notes"}').decode()
        with self.assertRaisesRegex(OSError, "already exists"):
            self.mirror()
        self.assertEqual(self.server.writes, [])

    def test_portable_preferences_and_nixpkgs_references_are_versioned(self):
        source = "github:NixOS/nixpkgs/" + ("a1" * 20)
        attribute = "legacyPackages.x86_64-linux.hello"
        self.point.update(github.shareable_profile({
            "settings": {"kdeglobals": [["[General]", "ColorScheme", "BreezeDark"],
                                        ["[General]", "font", "personal value"],
                                        ["[Icons]", "Theme", "/some/path"]]},
            "packages": [{"source": source + "?narHash=fixture", "attribute": attribute},
                         {"source": "path:/private", "attribute": attribute}],
        }))
        self.assertEqual(self.mirror(), COMMIT_SHA)
        document = json.loads(base64.b64decode(self.server.content))
        self.assertEqual(document["preferences"], {"colorScheme": "BreezeDark"})
        self.assertEqual(document["nixPackages"], [{"source": source, "attribute": attribute}])
