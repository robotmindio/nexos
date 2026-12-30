"""NexOS incident transport qualification model: local SQLite + in-process receiver only.

No endpoint, network client, credential reader, service, or command-line entry point.
Fixture callers provide the synthetic consent and clock; this is not a grant authority.
"""
import hashlib
import hmac
import importlib.util
import json
from pathlib import Path
import sqlite3
import uuid

_spec = importlib.util.spec_from_file_location("nexos_incidents", Path(__file__).with_name("nexos-incidents.py"))
collector = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(collector)

MAX_RECORDS = 32
MAX_BYTES = 65536
MAX_ACKS = 128
MIN_INTERVAL = 300
MAX_ATTEMPTS_DAY = 10
MAX_AGE = 7 * 86400
DAY = 86400


class Invalid(Exception):
    """Fixed diagnostic; never include private input or response bodies."""


class Retry(Exception):
    """Synthetic transient delivery failure (including lost receipt)."""

    def __init__(self, after=0):
        self.after = after


class AuthDenied(Exception):
    """Synthetic permanent receiver authorization rejection."""


def require(condition):
    if not condition:
        raise Invalid("invalid or unauthorized outbox operation")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def uuid_ok(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def valid_clock(now):
    return type(now) is int and 0 < now <= (1 << 53)


def within_epoch(record, grant, now):
    """Both observed timestamps are inside the grant and not in the future."""
    return (grant["start"] * 1_000_000 <= record["first_seen_us"] <= record["last_seen_us"]
            < grant["expires"] * 1_000_000 and record["last_seen_us"] <= now * 1_000_000)


def project(record, key, grant, now):
    """Strictly validate current collector contract, then construct a new allowlist."""
    try:
        collector.validate_record(record)
    except (collector.CollectionError, TypeError, ValueError, RecursionError) as exc:
        raise Invalid("invalid collector record") from exc
    if record["severity"] not in ("critical", "error") or not within_epoch(record, grant, now):
        return None
    incident_id = hmac.new(key, (grant["epoch"] + ":" + record["id"]).encode("ascii"), hashlib.sha256).hexdigest()
    return {
        "incident_id": incident_id,
        "source": record["source"],
        "kind": record["kind"],
        "scope": record["scope"],
        "severity": record["severity"],
        "observed_release": record["observed_release"],
        "first_seen_us": record["first_seen_us"],
        "last_seen_us": record["last_seen_us"],
        "count": record["count"],
        "result": record["result"],
        "stage": record["stage"],
        "exit_code": record["exit_code"],
    }


def validate_batch(body, batch, digest, grant, now):
    """Fail closed before the test callback, even for a corrupted local envelope."""
    require(isinstance(body, bytes) and len(body) <= MAX_BYTES and sha(body) == digest)
    try:
        data = json.loads(body)
        require(isinstance(data, dict) and set(data) == {
            "schema_version", "batch_id", "consent_epoch", "incidents"
        } and type(data["schema_version"]) is int and data["schema_version"] == 1
            and data["batch_id"] == batch and uuid_ok(batch) and data["consent_epoch"] == grant["epoch"]
            and canonical(data) == body)
        reports = data["incidents"]
        require(isinstance(reports, list) and 1 <= len(reports) <= MAX_RECORDS)
        seen = set()
        for report in reports:
            require(isinstance(report, dict) and set(report) == {
                "incident_id", "source", "kind", "scope", "severity", "observed_release",
                "first_seen_us", "last_seen_us", "count", "result", "stage", "exit_code"
            } and collector.matches(collector.HEX64, report["incident_id"])
                and report["incident_id"] not in seen)
            seen.add(report["incident_id"])
            # Reuse the collector's canonical field/type checks. The synthetic
            # placeholder boot ID is never placed in the transport envelope.
            record = {k: v for k, v in report.items() if k != "incident_id"}
            record["boot_id"] = None if report["source"] == "updater" else "0"*32
            record["id"] = collector.fingerprint(record)
            collector.validate_record(record)
            require(record["severity"] in ("critical", "error")
                    and within_epoch(record, grant, now))
        return reports
    except (collector.CollectionError, TypeError, ValueError, KeyError, RecursionError) as exc:
        raise Invalid("invalid sealed envelope") from exc


class Outbox:
    """One isolated fixture owner; SQLite transactions persist attempts before dispatch.

    No production filesystem custody, interprocess revocation fence, or real receiver
    is provided. Never use this model for an actual telemetry send.
    """

    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS consent (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), epoch TEXT NOT NULL,
                key_hash TEXT NOT NULL, start INTEGER NOT NULL, expires INTEGER NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0, expired INTEGER NOT NULL DEFAULT 0,
                observed INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pending (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), batch TEXT NOT NULL,
                body BLOB, digest TEXT NOT NULL, created INTEGER NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0, next_at INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
            );
            CREATE TABLE IF NOT EXISTS attempts (at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS acknowledged (
                incident TEXT PRIMARY KEY, digest TEXT NOT NULL, at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS receipt (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), body BLOB NOT NULL
            );
        """)

    def close(self):
        self.db.close()

    def _consent(self):
        return self.db.execute("SELECT * FROM consent").fetchone()

    def _pending(self):
        return self.db.execute("SELECT * FROM pending").fetchone()

    def activate_fixture_consent(self, *, epoch, key, start, expires, approved=False):
        require(approved is True and uuid_ok(epoch) and isinstance(key, bytes) and len(key) == 32
                and valid_clock(start) and valid_clock(expires) and start < expires)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            require(self._consent() is None)
            self.db.execute("INSERT INTO consent(singleton,epoch,key_hash,start,expires,observed) VALUES(1,?,?,?,?,?)",
                            (epoch, sha(key), start, expires, start))

    def _authorized(self, now, *, key=None):
        require(valid_clock(now))
        grant = self._consent()
        require(grant is not None and not grant["revoked"] and not grant["expired"]
                and grant["start"] <= grant["observed"] <= now < grant["expires"])
        if key is not None:
            require(isinstance(key, bytes) and len(key) == 32 and hmac.compare_digest(sha(key), grant["key_hash"]))
        return grant

    def revoke(self):
        """Explicit durable fixture revocation; old approval cannot reopen this database."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("UPDATE consent SET revoked=1")
            self.db.execute("UPDATE pending SET status='revoked',body=NULL")
            self.db.execute("DELETE FROM acknowledged")
            self.db.execute("DELETE FROM receipt")

    def _expire_pending(self, now):
        row = self._pending()
        if row is not None and row["body"] is not None and now >= row["created"] + MAX_AGE:
            # A lost receipt may have been accepted. Do not silently reuse a new
            # batch key for this unknown result. Preserve only the blocked ID/digest.
            self.db.execute("UPDATE pending SET status='expired-unknown',body=NULL")

    def prune(self, now):
        """Maintenance in a fixture; no automatic timer or production lifecycle."""
        require(valid_clock(now))
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            grant = self._consent()
            if grant is not None:
                # Commit a one-way clock fence even without a pending payload.
                # A restart or rollback of the supplied fixture clock cannot
                # reopen an expired epoch or undo an observed later time.
                require(now >= grant["observed"])
                self.db.execute("UPDATE consent SET observed=?,expired=max(expired,?)",
                                (now, int(now >= grant["expires"])))
                if now >= grant["expires"]:
                    self.db.execute("UPDATE pending SET status='consent-expired',body=NULL WHERE body IS NOT NULL")
            self._expire_pending(now)

    def stage(self, records, *, key, now):
        """Seal exactly one bounded snapshot batch; never reserialize a pending one."""
        require(valid_clock(now) and isinstance(key, bytes) and len(key) == 32
                and isinstance(records, (list, tuple)) and len(records) <= collector.MAX_RECORDS)
        self.prune(now)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            grant = self._authorized(now, key=key)
            self._expire_pending(now)
            row = self._pending()
            if row is not None:
                return row["body"] if row["status"] == "pending" else None
            candidates = {}
            for record in records:
                report = project(record, key, grant, now)
                if report is None:
                    continue
                identity = report["incident_id"]
                require(identity not in candidates)
                digest = sha(canonical(report))
                prior = self.db.execute("SELECT digest FROM acknowledged WHERE incident=?", (identity,)).fetchone()
                if prior is None or prior["digest"] != digest:
                    candidates[identity] = report
            if not candidates:
                return None
            selected = sorted(candidates.values(), key=lambda r: (
                r["severity"] != "critical", r["first_seen_us"], r["incident_id"]))[:MAX_RECORDS]
            batch = str(uuid.uuid4())
            body = canonical({"schema_version": 1, "batch_id": batch, "consent_epoch": grant["epoch"],
                              "incidents": selected})
            require(len(body) <= MAX_BYTES)
            self.db.execute("INSERT INTO pending(singleton,batch,body,digest,created,next_at) VALUES(1,?,?,?,?,?)",
                            (batch, body, sha(body), now, now))
            return body

    def attempt(self, receiver, *, now):
        """Call only an in-process test double after recording a durable attempt."""
        require(valid_clock(now) and callable(receiver))
        self.prune(now)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            grant = self._authorized(now)
            self._expire_pending(now)
            row = self._pending()
            if row is None:
                return "empty"
            if row["status"] != "pending":
                return row["status"]
            latest = self.db.execute("SELECT max(at) FROM attempts").fetchone()[0]
            require(latest is None or now >= latest)
            self.db.execute("DELETE FROM attempts WHERE at<=?", (now - DAY,))
            used = self.db.execute("SELECT count(*) FROM attempts").fetchone()[0]
            if now < row["next_at"] or (latest is not None and now < latest + MIN_INTERVAL) or used >= MAX_ATTEMPTS_DAY:
                return "not-due"
            reports = validate_batch(row["body"], row["batch"], row["digest"], grant, now)
            delay = min(3600, MIN_INTERVAL * (2 ** min(row["attempts"], 4)))
            self.db.execute("INSERT INTO attempts VALUES(?)", (now,))
            self.db.execute("UPDATE pending SET attempts=attempts+1,next_at=? WHERE singleton=1", (now + delay,))
            body, batch, digest = row["body"], row["batch"], row["digest"]

        # Crash/lost response here leaves the exact request intact and due later.
        try:
            response = receiver(body, batch, digest)
        except Retry as exc:
            pause = exc.after if type(exc.after) is int else 0
            with self.db:
                self.db.execute("UPDATE pending SET next_at=max(next_at,?) WHERE batch=? AND status='pending'",
                                (now + min(DAY, max(0, pause)), batch))
            return "retry"
        except AuthDenied:
            with self.db:
                self.db.execute("UPDATE pending SET status='auth-blocked' WHERE batch=? AND status='pending'", (batch,))
            return "auth-blocked"

        valid = (isinstance(response, dict)
                 and set(response) == {"batch_id", "payload_sha256", "receipt_id", "accepted_at", "accepted_count"}
                 and response.get("batch_id") == batch and response.get("payload_sha256") == digest
                 and uuid_ok(response.get("receipt_id")) and valid_clock(response.get("accepted_at"))
                 and type(response.get("accepted_count")) is int and response["accepted_count"] == len(reports))
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._authorized(now)
            current = self._pending()
            require(current is not None and current["batch"] == batch and current["status"] == "pending")
            if not valid:
                self.db.execute("UPDATE pending SET status='receipt-blocked' WHERE singleton=1")
                return "receipt-blocked"
            for report in reports:
                self.db.execute("INSERT OR REPLACE INTO acknowledged VALUES(?,?,?)",
                                (report["incident_id"], sha(canonical(report)), now))
            self.db.execute("DELETE FROM acknowledged WHERE incident NOT IN "
                            "(SELECT incident FROM acknowledged ORDER BY at DESC,incident LIMIT ?)", (MAX_ACKS,))
            self.db.execute("INSERT OR REPLACE INTO receipt VALUES(1,?)", (canonical(response),))
            self.db.execute("DELETE FROM pending")
        return "accepted"
