import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipIf(os.getuid() == 0, "The workspace service runs as the desktop account")
class WorkspaceRuntimeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="nexos-ws-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.data = self.home / ".local/share"
        self.runtime = self.root / "run"
        for directory in (self.data, self.runtime, self.home / "Voyage", self.home / "Research"):
            directory.mkdir(mode=0o700, parents=True)
        self.budget = self.home / "Voyage" / "budget.csv"
        self.budget.write_bytes(b"flight,75\n")
        self.quote = self.home / "Voyage" / "quote.txt"
        self.quote.write_text("Flight quote")
        self.unrelated = self.home / "Research" / "notes.txt"
        self.unrelated.write_text("Private research")
        self.history([self.budget, self.quote, self.unrelated])
        self.env = {**os.environ, "HOME": str(self.home), "XDG_RUNTIME_DIR": str(self.runtime),
                    "XDG_STATE_HOME": str(self.home / ".local/state"), "XDG_DATA_HOME": str(self.data),
                    "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_CONFIG_DIRS": str(self.root / "etc"),
                    "PYTHONPATH": str(ROOT)}
        self.env.pop("NEXOS_WORKSPACES_BACKUPS", None)
        self.agent_cli = [sys.executable, "-m", "workspace_runtime.cli"]
        self.process = None
        self.addCleanup(self.stop)
        self.start()

    def history(self, paths, visited="2026-12-20T08:00:00Z"):
        root = ET.Element("xbel", version="1.0")
        for file in paths:
            ET.SubElement(root, "bookmark", href=file.as_uri(), visited=visited)
        ET.ElementTree(root).write(self.data / "recently-used.xbel", encoding="utf-8")

    def start(self):
        self.process = subprocess.Popen([sys.executable, "-m", "workspace_runtime.daemon"], env=self.env, cwd=ROOT,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        ready = self.runtime / "nexos-workspaces/agent.sock"
        for _ in range(80):
            if ready.is_socket():
                return
            if self.process.poll() is not None:
                break
            time.sleep(0.025)
        self.fail(f"Workspace service did not start: {self.stop()}")

    def stop(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
            try:
                _, stderr = self.process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                _, stderr = self.process.communicate()
            self.process = None
            return stderr
        return ""

    def cli(self, *arguments, success=True):
        result = subprocess.run([*self.agent_cli, *arguments], env=self.env, cwd=ROOT, capture_output=True,
                                text=True, timeout=15)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        return result.stderr

    def voyage(self):
        group = next(group for group in self.cli("list")["groups"] if group["title"] == "Voyage")
        return group, next(item for item in group["items"] if item["title"] == self.budget.name)

    def delegate(self):
        group, item = self.voyage()
        return self.cli("delegate", group["id"], "--input", item["id"], "--objective", "Review the travel budget")

    def materialize(self, task, result):
        script = ("import json, sys\nfrom workspace_runtime.protocol import request\n"
                  "print(json.dumps(request('results.materialize', dict(task=sys.argv[1], result=sys.argv[2]))))")
        output = subprocess.run([sys.executable, "-c", script, task, result], env=self.env, cwd=ROOT,
                                check=True, capture_output=True, text=True, timeout=15)
        return Path(json.loads(output.stdout)["path"])

    def test_restarts_changes_and_forgetting_without_tasks_or_backup(self):
        group, item = self.voyage()
        self.assertEqual(len(group["items"]), 2)
        self.assertFalse(self.cli("list")["tasks"])
        self.budget.write_bytes(b"flight,85\n")
        self.stop()
        self.start()
        refreshed_group, refreshed = self.voyage()
        self.assertEqual(group["id"], refreshed_group["id"])
        self.assertEqual(item["id"], refreshed["id"])
        self.assertTrue(refreshed["changed"])
        self.cli("forget", item["id"])
        self.stop()
        self.start()
        visible = [doc["id"] for bucket in self.cli("list")["groups"] for doc in bucket["items"]]
        self.assertNotIn(item["id"], visible)
        self.assertEqual(self.budget.read_bytes(), b"flight,85\n")
        self.history([])
        self.cli("pause")
        self.assertFalse(self.cli("resume")["paused"])
        self.assertEqual(self.cli("list")["groups"], [])

    def test_paused_history_respects_privacy_and_clear_covers_unobserved_entries(self):
        group, item = self.voyage()
        self.cli("pause")
        settings = Path(self.env["XDG_CONFIG_HOME"]) / "kdeglobals"
        settings.parent.mkdir()
        settings.write_text("[RecentDocuments]\nUseRecent=false\n")
        self.stop()
        self.start()
        listing = self.cli("list")
        self.assertTrue(listing["paused"])
        self.assertEqual(listing["source_status"], "disabled")
        self.assertEqual(listing["groups"], [])
        self.assertIn("disabled", self.cli("delegate", group["id"], "--input", item["id"],
                                          "--objective", "Review", success=False))
        settings.unlink()
        new = self.home / "Voyage" / "new.txt"
        new.write_text("Already visited")
        self.history([self.budget, new], datetime.now(timezone.utc).isoformat())
        self.cli("clear")
        self.cli("resume")
        self.assertEqual(self.cli("list")["groups"], [])
        self.history([self.budget], datetime.now(timezone.utc).isoformat())
        self.voyage()
        self.cli("pause")
        self.history([self.budget, new], datetime.now(timezone.utc).isoformat())
        self.cli("resume")
        self.assertEqual([entry["title"] for entry in self.voyage()[0]["items"]], [self.budget.name])
        self.history([self.budget, new], datetime.now(timezone.utc).isoformat())
        self.assertEqual(len(self.voyage()[0]["items"]), 2)

    def test_large_history_keeps_active_tasks_and_all_resource_pages(self):
        active = self.delegate()
        files = [self.home / "Voyage" / f"bookmark-{i}.txt" for i in range(36)]
        for path in files:
            path.touch()
        self.history(files)
        # Populate stored projections without starting 128 processes or granting 128 sessions.
        state = Path(self.env["XDG_STATE_HOME"]) / "nexos/workspaces/workspaces.sqlite3"
        with sqlite3.connect(state) as fixture:
            fixture.execute("UPDATE tasks SET status = 'starting', expires = ? WHERE id = ?",
                            (time.time() + 60, active["id"]))
            objective = "🗺" * 1500
            fixture.executemany("INSERT INTO tasks VALUES (?, ?, ?, 'ready', 1, NULL, NULL)",
                                ((f"fixture-{i}", active["workspace_id"], objective) for i in range(127)))
        listing = self.cli("list")
        self.assertEqual(listing["tasks"][0]["id"], active["id"])
        self.assertEqual(len(listing["tasks"]), 128)
        self.assertEqual({item["title"] for group in listing["groups"] for item in group["items"]},
                         {path.name for path in files})
        self.assertFalse(listing["backups_available"])
        self.assertIn("installed NexOS desktop", self.cli("backups", success=False))

    def test_concurrent_edits_require_refresh_and_recovery_preserves_revisions(self):
        task = self.delegate()
        self.budget.write_bytes(b"flight,99\n")
        failure = self.cli("run-agent", task["id"], "--", sys.executable, "-c", "pass", success=False)
        if shutil.which("bwrap"):
            self.assertIn("input has changed", failure)
        stale = self.cli("task", task["id"])["inputs"][0]
        self.assertFalse(stale["current"])
        self.assertEqual(stale["revision"], sha256(b"flight,75\n").hexdigest())
        refreshed = self.cli("resume-task", task["id"], "--objective", "Review the revised budget")
        self.assertEqual(refreshed["generation"], 2)
        self.assertEqual(refreshed["objective"], "Review the revised budget")
        self.assertEqual(refreshed["inputs"][0]["revision"], sha256(b"flight,99\n").hexdigest())
        self.cli("revoke-task", task["id"])
        self.stop()
        self.start()
        self.assertEqual(self.cli("task", task["id"])["status"], "revoked")

    @unittest.skipUnless(shutil.which("bwrap"), "Requires Bubblewrap")
    def test_real_sandbox_handoff_and_idempotent_result(self):
        task = self.delegate()
        probe = subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/", "/", "--", "/bin/true"],
                               capture_output=True, timeout=5)
        if probe.returncode != 0:
            self.skipTest("The test environment denies Bubblewrap namespaces.")
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        code = f"""
import base64
from pathlib import Path
import socket
import sys
from workspace_runtime.protocol import WorkspaceError, request
assert sys.stdin.read() == ''
print('worker stdout')
print('worker stderr', file=sys.stderr)
assert not Path({str(self.unrelated)!r}).exists()
assert not Path({str(self.runtime / 'nexos-workspaces/control.sock')!r}).exists()
with socket.socket() as outgoing:
    outgoing.settimeout(1)
    assert outgoing.connect_ex({listener.getsockname()!r}) != 0
context = request('agent.context', agent=True)
assert context['objective'] == 'Review the travel budget'
assert len(context['inputs']) == 1
item = context['inputs'][0]
data = request('agent.read', {{'identifier': item['id'], 'offset': 0}}, agent=True)
assert base64.b64decode(data['data']) == b'flight,75\\n'
try:
    request('agent.read', {{'identifier': 'other-file', 'offset': 0}}, agent=True)
except WorkspaceError:
    pass
else:
    raise AssertionError('ungranted read succeeded')
params = {{'name': 'review.txt', 'data': base64.b64encode(b'Flight checked: 75').decode(), 'key': 'review'}}
assert request('agent.submit', params, agent=True) == request('agent.submit', params, agent=True)
request('agent.finish', agent=True)
try:
    request('agent.context', agent=True)
except WorkspaceError:
    pass
else:
    raise AssertionError('the completed grant remained active')
"""
        run = subprocess.run([*self.agent_cli, "run-agent", task["id"], "--", sys.executable, "-c", code],
                             env=self.env, cwd=ROOT, input="owner stdin", capture_output=True, text=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual((run.stdout, run.stderr), ("", ""))
        self.stop()
        self.start()
        record = self.cli("task", task["id"])
        self.assertEqual(record["status"], "review")
        self.assertEqual(len(record["results"]), 1)
        self.assertEqual(record["results"][0]["revision"], sha256(b"Flight checked: 75").hexdigest())
        self.assertEqual(record["results"][0]["inputs"][0]["revision"], sha256(b"flight,75\n").hexdigest())
        self.assertEqual(record["results"][0]["objective"], "Review the travel budget")
        self.assertIn("already stopped", self.cli("revoke-task", task["id"], success=False))
        stale_revision = record["review_revision"]
        first = self.materialize(task["id"], record["results"][0]["id"])
        self.cli("resume-task", task["id"], "--objective", "Review expenses again")
        code = """
from workspace_runtime.protocol import request
assert request('agent.context', agent=True)['objective'] == 'Review expenses again'
for index in range(12):
    request('agent.submit', dict(name=f'review-{index}.txt', data='b2s=', key=str(index)), agent=True)
request('agent.finish', agent=True)
"""
        self.assertEqual(subprocess.run([*self.agent_cli, "run-agent", task["id"], "--", sys.executable, "-c", code],
                                        env=self.env, cwd=ROOT, capture_output=True, timeout=20).returncode, 0)
        record = self.cli("task", task["id"])
        self.assertEqual(len(record["results"]), 13)
        self.assertEqual(record["results"][-1]["objective"], "Review the travel budget")
        self.assertEqual(record["results"][0]["objective"], "Review expenses again")
        self.assertIn("changed", self.cli("accept-task", task["id"], "--review", stale_revision, success=False))
        second = self.materialize(task["id"], record["results"][0]["id"])
        second.chmod(0o600)
        second.write_text("Human edits")
        self.assertEqual(self.cli("accept-task", task["id"], "--review", record["review_revision"])["status"], "completed")
        self.stop()
        state = Path(self.env["XDG_STATE_HOME"]) / "nexos/workspaces/workspaces.sqlite3"
        with sqlite3.connect(state) as fixture:
            fixture.execute("DROP TABLE attempts")
            fixture.execute("PRAGMA user_version = 1")
        self.start()
        migrated = self.cli("task", task["id"])
        self.assertEqual(migrated["status"], "completed")
        self.assertEqual(migrated["results"][0]["objective"], "Review expenses again")
        self.assertIsNone(migrated["results"][-1]["objective"])
        removed = self.cli("forget-task", task["id"])
        self.assertEqual(removed["retained_review_copies"], [str(second)])
        self.assertFalse(first.exists())
        self.assertEqual(second.read_text(), "Human edits")
        self.assertEqual(self.budget.read_bytes(), b"flight,75\n")


if __name__ == "__main__":
    unittest.main()
