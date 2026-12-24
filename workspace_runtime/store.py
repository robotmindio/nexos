import base64
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import tempfile
import time
import uuid

from .protocol import WorkspaceError
from .sources import ActivityUnavailable, read_activity


MAX_INPUTS = 12
MAX_FILE = 8 * 1024 * 1024
MAX_RESULTS = 12
CHUNK = 384 * 1024
MAX_HISTORY = 160
MAX_TASKS = 128
HISTORY_PAGE = 16
RESULT_PAGE = 12
MAX_TASK_RESULTS = 128
OBJECTIVE_PREVIEW = 120
MAX_MANAGED_BYTES = 512 * 1024 * 1024
GRANT_SECONDS = 3600
RESULT_EXTENSIONS = {".csv", ".diff", ".json", ".md", ".pdf", ".png", ".txt"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS observations(
    id TEXT PRIMARY KEY, path TEXT NOT NULL, title TEXT NOT NULL, source TEXT NOT NULL,
    used REAL NOT NULL, signature TEXT, anchor TEXT
);
CREATE TABLE IF NOT EXISTS hidden(id TEXT PRIMARY KEY, used REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tasks(
    id TEXT PRIMARY KEY, workspace TEXT NOT NULL, objective TEXT NOT NULL,
    status TEXT NOT NULL, generation INTEGER NOT NULL, grant_hash TEXT, expires REAL
);
CREATE TABLE IF NOT EXISTS inputs(
    task TEXT NOT NULL REFERENCES tasks(id), generation INTEGER NOT NULL,
    id TEXT NOT NULL, path TEXT NOT NULL, title TEXT NOT NULL,
    revision TEXT NOT NULL, content BLOB NOT NULL,
    PRIMARY KEY(task, generation, id)
);
CREATE TABLE IF NOT EXISTS attempts(
    task TEXT NOT NULL REFERENCES tasks(id), generation INTEGER NOT NULL, objective TEXT NOT NULL,
    PRIMARY KEY(task, generation)
);
CREATE TABLE IF NOT EXISTS results(
    id TEXT PRIMARY KEY, task TEXT NOT NULL REFERENCES tasks(id), generation INTEGER NOT NULL,
    request_key TEXT NOT NULL, name TEXT NOT NULL, revision TEXT NOT NULL,
    content BLOB NOT NULL, recorded REAL NOT NULL,
    UNIQUE(task, generation, request_key)
);
"""


def digest(value):
    return sha256(value).hexdigest()


def compact(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def title_for(path):
    return "".join(char for char in path.name if char.isprintable())[:200] or "Document"


def xdg_directory(key, fallback):
    path = Path(os.environ.get(key, ""))
    return path if path.is_absolute() else Path.home() / fallback


def validate_text(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise WorkspaceError(f"Specify a valid {label}.")
    return value.strip()


class Store:
    def __init__(self, directory):
        self.home = Path.home().resolve()
        self.data_home = xdg_directory("XDG_DATA_HOME", ".local/share")
        self.config_home = xdg_directory("XDG_CONFIG_HOME", ".config")
        self.directory = directory
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise WorkspaceError("The workspace state directory must be private to this account.")
        os.umask(0o077)
        self.db = sqlite3.connect(directory / "workspaces.sqlite3")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        if self.db.execute("PRAGMA journal_mode = WAL").fetchone()[0] != "wal":
            raise WorkspaceError("SQLite WAL could not be enabled for workspace state.")
        self.db.execute("PRAGMA synchronous = FULL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2):
            raise WorkspaceError("This version cannot open the workspace state database.")
        self.db.executescript(SCHEMA)
        with self.db:
            if version < 2:
                self.db.execute("INSERT OR IGNORE INTO attempts SELECT id, generation, objective FROM tasks")
                self.db.execute("PRAGMA user_version = 2")
            self.db.execute("UPDATE tasks SET status = 'paused', grant_hash = NULL, expires = NULL "
                            "WHERE status IN ('starting', 'running')")
        self.last_scan = float("-inf")
        self.source_status = "not-checked"

    @property
    def paused(self):
        item = self.db.execute("SELECT value FROM settings WHERE key = 'paused'").fetchone()
        return bool(item and item[0])

    def set_paused(self, paused):
        was_paused = self.paused
        if paused and not was_paused:
            self.refresh(force=True)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('paused', ?)", (int(paused),))
            if was_paused and not paused:
                self.db.execute("INSERT INTO settings VALUES ('resumed_at', ?) ON CONFLICT(key) DO UPDATE "
                                "SET value = max(value, excluded.value)", (time.time(),))
        if not paused:
            self.refresh(force=True)
        return {"paused": paused}

    @contextmanager
    def file(self, path):
        if not path.is_absolute() or not path.is_relative_to(self.home):
            raise WorkspaceError("This provider handles local documents under the account home.")
        relative = path.relative_to(self.home)
        if not relative.parts or any(part in ("..", ".") or part.startswith(".") for part in relative.parts):
            raise WorkspaceError("Hidden paths are outside the workspace document provider.")
        directories = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        parent = os.open(self.home, directories)
        try:
            for part in relative.parts[:-1]:
                child = os.open(part, directories, dir_fd=parent)
                os.close(parent)
                parent = child
            fd = os.open(relative.parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise WorkspaceError("Only ordinary documents can be opened or used as inputs.")
                yield stream, info
        finally:
            os.close(parent)

    @staticmethod
    def file_signature(info):
        return compact([info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns])

    def signature(self, path):
        try:
            with self.file(path) as (_, info):
                return self.file_signature(info)
        except (OSError, WorkspaceError):
            return None

    def refresh(self, force=False):
        if not force and time.monotonic() - self.last_scan < 10:
            return
        self.last_scan = time.monotonic()
        try:
            activity = read_activity(self.home, self.data_home, self.config_home)
        except (OSError, ActivityUnavailable):
            self.source_status = "unavailable"
            return
        if activity is None:
            if self.source_status != "disabled":
                self.erase_observations(time.time())
            self.source_status = "disabled"
            return
        self.source_status = "available"
        known = {row["id"]: row for row in self.db.execute("SELECT * FROM observations")}
        hidden = dict(self.db.execute("SELECT id, used FROM hidden"))
        boundaries = dict(self.db.execute("SELECT key, value FROM settings WHERE key IN ('cleared_at', 'resumed_at')"))
        cutoff = boundaries.get("cleared_at", -1)
        resumed_at = boundaries.get("resumed_at", -1)
        paused = self.paused
        seen = set()
        with self.db:
            for item in sorted(activity, key=lambda event: event["last_used"], reverse=True)[:MAX_HISTORY]:
                path = Path(item["path"])
                if not path.is_absolute() or not path.is_relative_to(self.home):
                    continue
                if any(part.startswith(".") for part in path.relative_to(self.home).parts):
                    continue
                identifier = digest(os.fsencode(path))[:24]
                used = float(item["last_used"])
                if identifier in seen or used <= max(cutoff, hidden.get(identifier, -1)):
                    continue
                previous = known.get(identifier)
                if paused or used <= resumed_at:
                    if previous:
                        seen.add(identifier)
                        if not item.get("anchor"):
                            self.db.execute("UPDATE observations SET anchor = NULL WHERE id = ?", (identifier,))
                    continue
                seen.add(identifier)
                signature = self.signature(path)
                anchor = item.get("anchor")
                if previous and used <= previous["used"]:
                    stale = signature != previous["signature"]
                    signature = previous["signature"]
                    if stale:
                        anchor = json.loads(previous["anchor"]) if previous["anchor"] else None
                self.db.execute("INSERT OR REPLACE INTO observations VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (identifier, str(path), title_for(path), item["source"], used,
                                 signature, compact(anchor) if anchor else None))
            self.db.executemany("DELETE FROM observations WHERE id = ?", ((key,) for key in known.keys() - seen))

    def require_source(self):
        self.refresh(force=True)
        if self.source_status != "available":
            raise WorkspaceError("Desktop history is disabled or could not be verified.")

    def erase_observations(self, cutoff, activity=()):
        future = ((digest(os.fsencode(event["path"]))[:24], event["last_used"])
                  for event in activity if event["last_used"] > cutoff)
        with self.db:
            self.db.execute("INSERT INTO settings VALUES ('cleared_at', ?) ON CONFLICT(key) DO UPDATE "
                            "SET value = max(value, excluded.value)", (cutoff,))
            self.db.execute("DELETE FROM observations")
            self.db.execute("DELETE FROM hidden WHERE used <= ?", (cutoff,))
            self.db.executemany("INSERT INTO hidden VALUES (?, ?) ON CONFLICT(id) DO UPDATE "
                                "SET used = max(used, excluded.used)", future)

    def group_for(self, row):
        path = Path(row["path"])
        parent = path.parent
        generic = {"desktop", "documents", "downloads", "documentos", "descargas", "escritorio"}
        root = parent if parent != self.home and parent.name.casefold() not in generic else path
        return digest(os.fsencode(root))[:24], title_for(root), str(parent)

    def list(self, offset=0):
        if type(offset) is not int or not 0 <= offset <= MAX_HISTORY:
            raise WorkspaceError("Invalid workspace page.")
        self.refresh(force=offset == 0)
        rows = [] if self.source_status != "available" else self.db.execute(
            "SELECT * FROM observations ORDER BY used DESC, id LIMIT ? OFFSET ?",
            (HISTORY_PAGE + 1, offset)).fetchall()
        groups = {}
        for row in rows[:HISTORY_PAGE]:
            identifier, title, directory = self.group_for(row)
            group = groups.setdefault(identifier, {"id": identifier, "title": title, "directory": directory, "items": []})
            group["items"].append(self.project_item(row))
        self.expire()
        tasks = []
        if offset == 0:
            for row in self.db.execute("SELECT id, workspace, objective, status FROM tasks ORDER BY "
                                       "CASE WHEN status IN ('starting','running') THEN 0 ELSE 1 END, rowid DESC"):
                title = row["objective"]
                if len(title) > OBJECTIVE_PREVIEW:
                    title = title[:OBJECTIVE_PREVIEW - 1] + "…"
                tasks.append({"id": row["id"], "workspace_id": row["workspace"], "objective": title,
                              "status": row["status"]})
        return {"groups": list(groups.values()), "paused": self.paused, "source_status": self.source_status,
                "tasks": tasks, "backups_available": os.environ.get("NEXOS_WORKSPACES_BACKUPS") == "1",
                "next_offset": offset + HISTORY_PAGE if len(rows) > HISTORY_PAGE else None}

    def project_item(self, row):
        signature = self.signature(Path(row["path"]))
        changed = signature is not None and signature != row["signature"]
        item = {"id": row["id"], "title": row["title"], "path": row["path"], "last_used": row["used"],
                "available": signature is not None, "changed": changed, "source": row["source"]}
        if signature and not changed and row["anchor"] and self.source_status != "unavailable":
            item["anchor"] = json.loads(row["anchor"])
        return item

    def observation(self, identifier):
        row = self.db.execute("SELECT * FROM observations WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            raise WorkspaceError("The desktop has no current reference to that document.")
        return row

    def open_item(self, identifier):
        self.require_source()
        item = self.project_item(self.observation(identifier))
        if not item["available"]:
            raise WorkspaceError("The document is missing or outside the supported local file scope. Use Backups for protected files.")
        return item

    def forget(self, identifier):
        row = self.observation(identifier)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO hidden VALUES (?, ?)", (identifier, max(row["used"], time.time())))
            self.db.execute("DELETE FROM observations WHERE id = ?", (identifier,))
        return {"forgotten": identifier}

    def clear(self):
        cutoff = time.time()
        # Also cover existing desktop entries with timestamps ahead of this account's clock.
        try:
            activity = read_activity(self.home, self.data_home, self.config_home) or []
        except (OSError, ActivityUnavailable):
            activity = []
        self.erase_observations(cutoff, activity)
        return {"cleared": True}

    def capture(self, path):
        try:
            with self.file(Path(path)) as (stream, first):
                if first.st_size > MAX_FILE:
                    raise WorkspaceError("The selected document exceeds the managed input size limit.")
                content = stream.read(MAX_FILE + 1)
                after = os.fstat(stream.fileno())
            if len(content) > MAX_FILE or self.file_signature(first) != self.file_signature(after):
                raise WorkspaceError("The selected document changed during capture. Review the current revision and retry.")
            return digest(content), content
        except OSError as error:
            raise WorkspaceError("The selected document is unavailable for a managed copy.") from error

    def inputs_for(self, task, generation):
        return self.db.execute("SELECT id, path, title, revision, length(content) AS size FROM inputs "
                               "WHERE task = ? AND generation = ? ORDER BY id", (task, generation)).fetchall()

    def reserve(self, size):
        used = self.db.execute("SELECT COALESCE((SELECT sum(length(content)) FROM inputs), 0) + "
                               "COALESCE((SELECT sum(length(content)) FROM results), 0)").fetchone()[0]
        review = self.directory / "review"
        if review.is_dir() and not review.is_symlink():
            with os.scandir(review) as directories:
                for directory in directories:
                    if directory.is_dir(follow_symlinks=False):
                        with os.scandir(directory.path) as entries:
                            used += sum(entry.stat(follow_symlinks=False).st_size for entry in entries
                                        if entry.is_file(follow_symlinks=False))
        if used + size > MAX_MANAGED_BYTES:
            raise WorkspaceError("Workspace storage is full. Remove unneeded tasks or move retained review copies out of "
                                 f"{review}.")

    def create_task(self, workspace, identifiers, objective):
        objective = validate_text(objective, "objective", 1500)
        if (not isinstance(identifiers, list) or not 1 <= len(identifiers) <= MAX_INPUTS
                or any(not isinstance(value, str) for value in identifiers) or len(set(identifiers)) != len(identifiers)):
            raise WorkspaceError(f"Select between one and {MAX_INPUTS} distinct documents.")
        self.require_source()
        rows = [self.observation(identifier) for identifier in identifiers]
        if any(self.group_for(row)[0] != workspace for row in rows):
            raise WorkspaceError("Every selected input must belong to this workspace.")
        task = uuid.uuid4().hex
        snapshots = [(task, 1, row["id"], row["path"], row["title"], *self.capture(row["path"])) for row in rows]
        with self.db:
            if self.db.execute("SELECT count(*) FROM tasks").fetchone()[0] >= MAX_TASKS:
                raise WorkspaceError("The task history is full. Remove an unneeded stopped task.")
            self.reserve(sum(len(snapshot[-1]) for snapshot in snapshots))
            self.db.execute("INSERT INTO tasks VALUES (?, ?, ?, 'ready', 1, NULL, NULL)", (task, workspace, objective))
            self.db.execute("INSERT INTO attempts VALUES (?, 1, ?)", (task, objective))
            self.db.executemany("INSERT INTO inputs VALUES (?, ?, ?, ?, ?, ?, ?)", snapshots)
        return self.task(task)

    def expire(self):
        with self.db:
            self.db.execute("UPDATE tasks SET status = 'paused', grant_hash = NULL, expires = NULL "
                            "WHERE status IN ('starting', 'running') AND expires <= ?", (time.time(),))

    def task_row(self, task):
        self.expire()
        row = self.db.execute("SELECT * FROM tasks WHERE id = ?", (task,)).fetchone()
        if row is None:
            raise WorkspaceError("Unknown task.")
        return row

    def review_revision(self, row):
        results = self.db.execute("SELECT id, revision FROM results WHERE task = ? AND generation = ? ORDER BY id",
                                  (row["id"], row["generation"]))
        return digest(compact([row["id"], row["generation"], row["objective"], [list(item) for item in results]]).encode())

    def task(self, task, offset=0):
        if type(offset) is not int or not 0 <= offset <= 2**31 - 1:
            raise WorkspaceError("Invalid result page.")
        row = self.task_row(task)
        inputs = []
        for item in self.inputs_for(task, row["generation"]):
            result = dict(item)
            try:
                result["current"] = self.capture(item["path"])[0] == item["revision"]
            except WorkspaceError:
                result["current"] = False
            inputs.append(result)
        results = []
        entries = self.db.execute("SELECT r.id, r.name, r.revision, r.recorded, r.generation, a.objective "
                                  "FROM results r LEFT JOIN attempts a ON a.task = r.task AND a.generation = r.generation "
                                  "WHERE r.task = ? ORDER BY r.recorded DESC, r.id LIMIT ? OFFSET ?",
                                  (task, RESULT_PAGE + 1, offset)).fetchall()
        for item in entries[:RESULT_PAGE]:
            revisions = [{key: source[key] for key in ("id", "title", "revision")}
                         for source in self.inputs_for(task, item["generation"])]
            results.append({**dict(item), "inputs": revisions})
        return {"id": task, "workspace_id": row["workspace"], "objective": row["objective"],
                "status": row["status"], "generation": row["generation"], "inputs": inputs, "results": results,
                "review_revision": self.review_revision(row) if row["status"] in ("review", "completed") else None,
                "next_offset": offset + RESULT_PAGE if len(entries) > RESULT_PAGE else None}

    def issue(self, task):
        row = self.task_row(task)
        if row["status"] != "ready":
            raise WorkspaceError("The task must be ready before a new agent can start.")
        for item in self.inputs_for(task, row["generation"]):
            if self.capture(item["path"])[0] != item["revision"]:
                raise WorkspaceError("An input has changed. Refresh the task before starting an agent.")
        grant = secrets.token_urlsafe(32)
        with self.db:
            self.db.execute("UPDATE tasks SET status = 'starting', grant_hash = ?, expires = ? WHERE id = ?",
                            (digest(grant.encode()), time.time() + GRANT_SECONDS, task))
        return {"grant": grant, "task": task}

    def stop(self, task, *, revoke=False):
        row = self.task_row(task)
        if row["status"] not in ("ready", "starting", "running", "paused"):
            raise WorkspaceError("This task has already stopped.")
        with self.db:
            self.db.execute("UPDATE tasks SET status = ?, grant_hash = NULL, expires = NULL WHERE id = ?",
                            ("revoked" if revoke else "paused", task))
        return self.task(task)

    def end_session(self, task, grant):
        with self.db:
            self.db.execute("UPDATE tasks SET status = 'paused', grant_hash = NULL, expires = NULL "
                            "WHERE id = ? AND status IN ('starting', 'running') AND grant_hash = ?",
                            (task, digest(grant.encode())))
        return {"task": task}

    def resume(self, task, objective=None):
        row = self.task_row(task)
        if row["status"] not in ("ready", "paused", "review"):
            raise WorkspaceError("Pause the active task before revising its inputs.")
        objective = row["objective"] if objective is None else validate_text(objective, "objective", 1500)
        generation = row["generation"] + 1
        snapshots = [(task, generation, item["id"], item["path"], item["title"], *self.capture(item["path"]))
                     for item in self.inputs_for(task, row["generation"])]
        with self.db:
            self.db.execute("DELETE FROM inputs WHERE task = ? AND generation < ? AND generation NOT IN "
                            "(SELECT generation FROM results WHERE task = ?)", (task, generation, task))
            self.db.execute("DELETE FROM attempts WHERE task = ? AND generation NOT IN "
                            "(SELECT generation FROM results WHERE task = ?)", (task, task))
            self.reserve(sum(len(snapshot[-1]) for snapshot in snapshots))
            self.db.executemany("INSERT INTO inputs VALUES (?, ?, ?, ?, ?, ?, ?)", snapshots)
            self.db.execute("INSERT INTO attempts VALUES (?, ?, ?)", (task, generation, objective))
            self.db.execute("UPDATE tasks SET status = 'ready', generation = ?, objective = ?, "
                            "grant_hash = NULL, expires = NULL WHERE id = ?", (generation, objective, task))
        return self.task(task)

    def forget_task(self, task):
        row = self.task_row(task)
        if row["status"] in ("starting", "running"):
            raise WorkspaceError("Stop the task before removing its history.")
        copies = self.db.execute("SELECT id, name, revision FROM results WHERE task = ?", (task,)).fetchall()
        kept = []
        for copy in copies:
            path = self.result_path(copy)
            if not self.drop_review_copy(path, copy["revision"]):
                kept.append(str(path))
        with self.db:
            self.db.execute("DELETE FROM results WHERE task = ?", (task,))
            self.db.execute("DELETE FROM inputs WHERE task = ?", (task,))
            self.db.execute("DELETE FROM attempts WHERE task = ?", (task,))
            self.db.execute("DELETE FROM tasks WHERE id = ?", (task,))
        return {"forgotten_task": task, "retained_review_copies": kept}

    def accept(self, task, expected_review):
        row = self.task_row(task)
        if row["status"] not in ("review", "completed"):
            raise WorkspaceError("Only a task awaiting review can be accepted.")
        if expected_review != self.review_revision(row):
            raise WorkspaceError("The task or its results changed. Open the current review before accepting.")
        with self.db:
            self.db.execute("UPDATE tasks SET status = 'completed' WHERE id = ?", (task,))
        return self.task(task)

    def agent_task(self, grant):
        self.expire()
        if not isinstance(grant, str) or len(grant) != 43:
            raise WorkspaceError("Invalid or expired agent grant.")
        row = self.db.execute("SELECT * FROM tasks WHERE grant_hash = ? AND status IN ('starting', 'running')",
                              (digest(grant.encode()),)).fetchone()
        if row is None:
            raise WorkspaceError("Invalid or expired agent grant.")
        if row["status"] == "starting":
            with self.db:
                self.db.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (row["id"],))
        return row

    def agent_context(self, row):
        inputs = [{key: item[key] for key in ("id", "title", "revision", "size")}
                  for item in self.inputs_for(row["id"], row["generation"])]
        return {"task": row["id"], "objective": row["objective"], "generation": row["generation"],
                "inputs": inputs, "actions": ["read", "submit", "finish"], "network": False}

    def agent_read(self, row, identifier, offset):
        if type(offset) is not int or not 0 <= offset <= MAX_FILE:
            raise WorkspaceError("Invalid input offset.")
        item = self.db.execute("SELECT revision, length(content), substr(content, ?, ?) FROM inputs "
                               "WHERE task = ? AND generation = ? AND id = ?",
                               (offset + 1, CHUNK, row["id"], row["generation"], identifier)).fetchone()
        if item is None or offset > item[1]:
            raise WorkspaceError("Input is outside this grant or offset is invalid.")
        return {"revision": item[0], "offset": offset, "size": item[1], "data": base64.b64encode(item[2]).decode()}

    def agent_submit(self, row, name, data, key):
        name = validate_text(name, "result name", 120)
        key = validate_text(key, "request key", 96)
        if (not name.isprintable() or Path(name).name != name or name.startswith(".")
                or Path(name).suffix.casefold() not in RESULT_EXTENSIONS):
            raise WorkspaceError("Choose an ordinary result filename with a supported document extension.")
        if not isinstance(data, str) or len(data) > (CHUNK * 4 // 3):
            raise WorkspaceError("The result exceeds the submission size limit.")
        try:
            content = base64.b64decode(data, validate=True)
        except ValueError as error:
            raise WorkspaceError("The result payload is not valid base64.") from error
        revision = digest(content)
        task, generation = row["id"], row["generation"]
        previous = self.db.execute("SELECT id, name, revision, recorded FROM results "
                                   "WHERE task = ? AND generation = ? AND request_key = ?",
                                   (task, generation, key)).fetchone()
        if previous:
            if previous["name"] != name or previous["revision"] != revision:
                raise WorkspaceError("This request key belongs to a different result.")
            return dict(previous)
        count = self.db.execute("SELECT count(*) FROM results WHERE task = ? AND generation = ?", (task, generation)).fetchone()[0]
        if count >= MAX_RESULTS:
            raise WorkspaceError("This attempt has reached its result limit.")
        if self.db.execute("SELECT count(*) FROM results WHERE task = ?", (task,)).fetchone()[0] >= MAX_TASK_RESULTS:
            raise WorkspaceError("This task has reached its recorded result limit.")
        identifier, recorded = uuid.uuid4().hex, time.time()
        with self.db:
            self.reserve(len(content))
            self.db.execute("INSERT INTO results VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (identifier, task, generation, key, name, revision, content, recorded))
        return {"id": identifier, "name": name, "revision": revision, "recorded": recorded}

    def agent_finish(self, row):
        if not self.db.execute("SELECT 1 FROM results WHERE task = ? AND generation = ? LIMIT 1",
                               (row["id"], row["generation"])).fetchone():
            raise WorkspaceError("Submit a result before requesting review.")
        with self.db:
            self.db.execute("UPDATE tasks SET status = 'review', grant_hash = NULL, expires = NULL WHERE id = ?",
                            (row["id"],))
        return {"task": row["id"], "status": "review"}

    def result_path(self, row):
        name = row["name"]
        if len(os.fsencode(name)) > 255:
            name = "result" + Path(name).suffix
        return self.directory / "review" / row["id"] / name

    def result(self, task, result):
        row = self.db.execute("SELECT * FROM results WHERE id = ? AND task = ?", (result, task)).fetchone()
        if row is None:
            raise WorkspaceError("Unknown result for this task.")
        path = self.result_path(row)
        destination = path.parent
        destination.mkdir(mode=0o700, parents=True, exist_ok=True)
        if destination.is_symlink() or destination.parent.is_symlink():
            raise WorkspaceError("The review directory must be local to workspace state.")
        if not path.exists():
            self.reserve(len(row["content"]))
            with tempfile.NamedTemporaryFile(dir=destination) as output:
                output.write(row["content"])
                output.flush()
                os.fsync(output.fileno())
                os.chmod(output.name, 0o400)
                try:
                    os.link(output.name, path, follow_symlinks=False)
                except FileExistsError:
                    pass
        if self.review_copy(path, row["revision"]) is None:
            raise WorkspaceError("The review copy was modified. Move that copy aside to open the recorded result again.")
        return {"path": str(path), "revision": row["revision"], "recorded": row["recorded"],
                "inputs": [dict(item) for item in self.inputs_for(task, row["generation"])]}

    def review_copy(self, path, revision):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as copy:
                info = os.fstat(copy.fileno())
                if (stat.S_ISREG(info.st_mode) and digest(copy.read(CHUNK + 1)) == revision
                        and self.file_signature(info) == self.file_signature(os.fstat(copy.fileno()))):
                    return info
        except OSError:
            pass
        return None

    def drop_review_copy(self, path, revision):
        try:
            before = path.lstat()
        except FileNotFoundError:
            return True
        except OSError:
            return False
        if before.st_mode & 0o222 or path.parent.is_symlink() or path.parent.parent.is_symlink():
            return False
        recorded = self.review_copy(path, revision)
        if recorded is None:
            return False
        try:
            if self.file_signature(before) != self.file_signature(recorded) or self.file_signature(recorded) != self.file_signature(path.lstat()):
                return False
            path.unlink()
        except OSError:
            return False
        try:
            path.parent.rmdir()
        except OSError:
            pass
        return True
