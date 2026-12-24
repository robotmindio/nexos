from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch
from xml.sax.saxutils import quoteattr

from workspace_runtime.sources import ActivityUnavailable, read_activity


BOOKMARK_NS = "http://www.freedesktop.org/standards/desktop-bookmarks"


def bookmark(uri, when="2026-12-20T03:00:00Z", *, private=False):
    metadata = "<info><metadata><bookmark:private/></metadata></info>" if private else ""
    return f"<bookmark href={quoteattr(uri)} visited={quoteattr(when)}>{metadata}</bookmark>"


class WorkspaceSourcesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.config = self.home / ".config"
        self.data = self.home / ".local/share"
        self.config.mkdir()
        self.data.mkdir(parents=True)
        self.xbel = self.data / "recently-used.xbel"
        env = patch.dict(os.environ, {"XDG_CONFIG_DIRS": str(self.home / "system-config")})
        env.start()
        self.addCleanup(env.stop)

    def write_recents(self, *entries):
        self.xbel.write_text(f'<xbel xmlns:bookmark="{BOOKMARK_NS}" version="1.0">{"".join(entries)}</xbel>')

    def read(self):
        return read_activity(self.home, self.data, self.config)

    def test_collects_only_local_public_nonhidden_files_newest_first(self):
        first = self.home / "first.txt"
        second = self.home / "zürich budget.ods"
        outside = self.home / "outside"
        outside.symlink_to("/etc")
        self.write_recents(
            bookmark(first.as_uri()),
            bookmark(second.as_uri(), "2026-12-20T04:00:00Z"),
            bookmark(first.as_uri(), "2026-12-20T02:00:00Z"),
            bookmark((self.home / "private.txt").as_uri(), private=True),
            bookmark((self.home / ".ssh/config").as_uri()),
            bookmark((outside / "hosts").as_uri()),
            bookmark("file:///etc/hosts"),
            bookmark("file://other-host" + str(first)),
            bookmark("https://example.test/private"),
            bookmark((self.home / "unknown-time.txt").as_uri(), "n/a"),
        )
        observed = self.read()
        self.assertEqual([entry["path"] for entry in observed], [str(second), str(first)])
        self.assertEqual(observed[0]["title"], second.name)
        self.assertEqual(observed[0]["source"], "xdg-recent-documents")

    def test_cleared_source_and_kde_privacy_settings(self):
        self.assertEqual(self.read(), [])
        self.write_recents(bookmark((self.home / "note.txt").as_uri()))
        self.assertEqual(len(self.read()), 1)
        self.xbel.unlink()
        self.assertEqual(self.read(), [])
        self.write_recents(bookmark((self.home / "note.txt").as_uri()))
        kdeglobals = self.config / "kdeglobals"
        for preference in ("UseRecent[$i]=false", "MaxEntries=0"):
            kdeglobals.write_text(f"[RecentDocuments]\n{preference}\n")
            self.assertIsNone(self.read())
        kdeglobals.unlink()
        (self.config / "kactivitymanagerd-pluginsrc").write_text(
            "[Plugin-org.kde.ActivityManager.Resources.Scoring]\nwhat-to-remember=2\n"
        )
        self.assertIsNone(self.read())

    def test_corrupt_or_nonregular_source_is_different_from_empty(self):
        for content in ('<xbel version="1.0">', '<!DOCTYPE xbel [<!ENTITY x "bad">]><xbel version="1.0"/>'):
            self.xbel.write_text(content)
            with self.assertRaises(ActivityUnavailable):
                self.read()
        self.xbel.unlink()
        os.mkfifo(self.xbel)
        with self.assertRaises(ActivityUnavailable):
            self.read()

    def test_saved_okular_page_matches_full_path_and_current_file(self):
        document = self.home / "Fixture file.pdf"
        document.write_bytes(b"fixture")
        self.write_recents(bookmark(document.as_uri()))
        info = self.data / "okular/docdata" / f"{document.stat().st_size}.{document.name}.xml"
        info.parent.mkdir(parents=True)
        view = '<generalInfo><history><oldPage viewport="0"/><current viewport="2;C2:0.5:0.5:1"/></history></generalInfo>'
        info.write_text(f"<!DOCTYPE documentInfo><documentInfo url={quoteattr(str(document))}>{view}</documentInfo>")
        self.assertEqual(self.read()[0]["anchor"], {"kind": "pdf-page", "page": 3})
        preference = self.config / "okularpartrc"
        preference.write_text("[Core General]\nContinueFromLastViewedPage=false\n")
        self.assertNotIn("anchor", self.read()[0])
        preference.unlink()
        wrong = self.home / "unrelated" / document.name
        info.write_text(f"<documentInfo url={quoteattr(str(wrong))}>{view}</documentInfo>")
        self.assertNotIn("anchor", self.read()[0])
        info.write_text(f"<documentInfo url={quoteattr(str(document))}>{view}</documentInfo>")
        document.write_bytes(b"updated")
        stamp = max(info.stat().st_mtime_ns + 1, document.stat().st_mtime_ns)
        os.utime(document, ns=(stamp, stamp))
        self.assertNotIn("anchor", self.read()[0])
