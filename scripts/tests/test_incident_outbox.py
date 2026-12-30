"""Synthetic qualification only; no network, hardware, or real incident records."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import uuid

spec = importlib.util.spec_from_file_location(
    "outbox", Path(__file__).resolve().parents[1] / "nexos-incident-outbox.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
T = 1_800_000_000
KEY = b"x" * 32
EPOCH = str(uuid.UUID(int=1))
SECRET = "DoNotExport-Private-hostname-device-serial"


class Receiver:
    """Synthetic acceptance transaction, scoped to its one fixture installation."""

    def __init__(self):
        self.receipts = {}
        self.triage = {}
        self.requests = []
        self.lose = False
        self.clock = T

    def __call__(self, body, batch, digest):
        self.requests.append((body, batch, digest))
        assert m.sha(body) == digest
        data = json.loads(body)
        if batch in self.receipts:
            old = self.receipts[batch]
            if old["payload_sha256"] != digest:
                raise m.AuthDenied("conflicting batch")
            return old.copy()
        receipt = {"batch_id": batch, "payload_sha256": digest, "receipt_id": str(uuid.uuid4()),
                   "accepted_count": len(data["incidents"]), "accepted_at": self.clock}
        updates = {}
        variable = {"count", "first_seen_us", "last_seen_us"}
        for report in data["incidents"]:
            identity = report["incident_id"]
            old = self.triage.get(identity)
            if old is None:
                updates[identity] = report.copy()
                continue
            # Snapshots can arrive out of order, or a collector may have
            # evicted and recreated the group. Keep monotonic evidence: max
            # observed count, not a lifetime total, plus the observed time span.
            # Other fields are immutable within this pseudonymous identity.
            if ({k:v for k,v in old.items() if k not in variable}
                    != {k:v for k,v in report.items() if k not in variable}):
                raise m.AuthDenied("conflicting incident identity")
            updates[identity] = {
                **old, "count": max(old["count"], report["count"]),
                "first_seen_us": min(old["first_seen_us"], report["first_seen_us"]),
                "last_seen_us": max(old["last_seen_us"], report["last_seen_us"]),
            }
        self.triage.update(updates)
        self.receipts[batch] = receipt
        if self.lose:
            self.lose = False
            raise m.Retry()
        return receipt.copy()


class OutboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "synthetic.sqlite"
        self.box = m.Outbox(self.path)
        self.addCleanup(lambda: self.box.close())

    def grant(self, expires=T + 20 * m.DAY):
        self.box.activate_fixture_consent(epoch=EPOCH, key=KEY, start=T, expires=expires, approved=True)

    def incident(self, i=1, *, count=1, severity="critical", timestamp=T+1):
        kind, scope = ("storage_io", "nvme") if severity == "critical" else ("pcie_aer", "pcie")
        record = m.collector.incident("kernel", kind, scope, severity, timestamp*1_000_000,
                                     "a"*40, boot=f"{i:032x}")
        record["count"] = count
        record["id"] = m.collector.fingerprint(record)
        return record

    def stage(self, records=None, now=T+1, key=KEY):
        return self.box.stage([self.incident()] if records is None else records, key=key, now=now)

    def restart(self):
        self.box.close()
        self.box = m.Outbox(self.path)

    def test_default_disabled_and_explicit_opt_in(self):
        r = Receiver()
        with self.assertRaises(m.Invalid):
            self.stage()
        with self.assertRaises(m.Invalid):
            self.box.attempt(r, now=T+1)
        with self.assertRaises(m.Invalid):
            self.box.activate_fixture_consent(epoch=EPOCH,key=KEY,start=T,expires=T+100)
        self.assertFalse(r.requests)
        self.grant()
        with self.assertRaises(m.Invalid):
            self.stage(key=None)
        with self.assertRaises(m.Invalid):
            self.stage(key=b"z"*32)
        self.assertIsNotNone(self.stage())

    def test_privacy_allowlist_threshold_historical_and_unknown_fields(self):
        self.grant()
        invalid = self.incident()
        invalid["MESSAGE"] = SECRET
        with self.assertRaises(m.Invalid):
            self.stage([invalid])
        record = self.incident()
        historical = self.incident(2, timestamp=T-1)
        warning = self.incident(3, severity="warning")
        body = self.stage([record, historical, warning])
        data = json.loads(body)
        self.assertEqual(len(data["incidents"]), 1)
        sent = data["incidents"][0]
        self.assertEqual(set(sent), {"incident_id","source","kind","scope","severity","observed_release",
                                  "first_seen_us","last_seen_us","count","result","stage","exit_code"})
        self.assertNotIn(record["boot_id"], body.decode())
        self.assertNotIn(record["id"], body.decode())
        self.assertNotIn(SECRET, body.decode())
        self.assertNotIn("cursor", body.decode())
        self.assertNotIn(KEY, body)

    def test_lost_receipt_restart_identical_retry_and_duplicate_triage(self):
        self.grant()
        body = self.stage()
        r = Receiver()
        r.lose = True
        self.assertEqual(self.box.attempt(r, now=T+1), "retry")
        self.assertEqual(len(r.receipts), 1)
        self.assertEqual(len(r.triage), 1)
        self.restart()
        self.assertEqual(self.stage([self.incident(count=2)], now=T+2), body)
        self.assertEqual(self.box.attempt(r, now=T+2), "not-due")
        self.assertEqual(self.box.attempt(r, now=T+301), "accepted")
        self.assertEqual(r.requests[0], r.requests[1])
        self.assertEqual(len(r.receipts), 1)
        self.assertIsNone(self.stage(now=T+302))
        updated = self.stage([self.incident(count=2)], now=T+302)
        self.assertNotEqual(updated, body)
        self.assertEqual(self.box.attempt(r, now=T+601), "accepted")
        self.assertEqual(len(r.triage), 1)
        self.assertEqual(next(iter(r.triage.values()))["count"], 2)
        body, batch, digest = r.requests[-1]
        with self.assertRaises(m.AuthDenied):
            r(b"{}", batch, m.sha(b"{}"))

    def test_crash_after_acceptance_before_receipt_commit(self):
        self.grant()
        body = self.stage()
        r = Receiver()
        def crash(body, batch, digest):
            r(body, batch, digest)
            raise RuntimeError("synthetic abrupt caller interruption")
        with self.assertRaises(RuntimeError):
            self.box.attempt(crash, now=T+1)
        self.restart()
        self.assertEqual(self.stage(now=T+301), body)
        self.assertEqual(self.box.attempt(r, now=T+301), "accepted")
        self.assertEqual(len(r.receipts), 1)
        self.assertEqual(r.requests[0], r.requests[1])

    def test_malformed_receipt_is_never_acknowledged_or_rekeyed(self):
        self.grant()
        self.stage()
        r = Receiver()
        def wrong(body, batch, digest):
            receipt = r(body, batch, digest)
            receipt["payload_sha256"] = "0"*64
            return receipt
        self.assertEqual(self.box.attempt(wrong, now=T+1), "receipt-blocked")
        self.restart()
        self.assertIsNone(self.stage(now=T+301))
        self.assertEqual(self.box.attempt(r, now=T+301), "receipt-blocked")
        self.assertEqual(len(r.requests), 1)
        self.assertEqual(self.box.db.execute("SELECT count(*) FROM acknowledged").fetchone()[0], 0)

    def test_auth_rejection_blocks_without_new_batch(self):
        self.grant()
        self.stage()
        def denied(*args):
            raise m.AuthDenied()
        self.assertEqual(self.box.attempt(denied, now=T+1), "auth-blocked")
        self.restart()
        r = Receiver()
        self.assertEqual(self.box.attempt(r, now=T+301), "auth-blocked")
        self.assertFalse(r.requests)
        self.assertIsNone(self.stage(now=T+301))

    def test_revocation_persists_and_removes_unsent_bytes(self):
        self.grant()
        self.stage()
        self.box.revoke()
        self.restart()
        r = Receiver()
        with self.assertRaises(m.Invalid):
            self.box.attempt(r, now=T+1)
        with self.assertRaises(m.Invalid):
            self.stage()
        with self.assertRaises(m.Invalid):
            self.grant()
        self.assertFalse(r.requests)
        self.assertIsNone(self.box._pending()["body"])
        self.assertEqual(self.box._pending()["status"], "revoked")

    def test_consent_expiry_blocks_and_purges_sealed_body(self):
        self.grant(expires=T+10)
        self.stage()
        r = Receiver()
        with self.assertRaises(m.Invalid):
            self.box.attempt(r, now=T+10)
        self.assertFalse(r.requests)
        self.assertIsNone(self.box._pending()["body"])
        self.assertEqual(self.box._pending()["status"], "consent-expired")

    def test_expiry_without_pending_survives_restart_and_stale_clock(self):
        self.grant(expires=T+10)
        self.box.prune(T+10)
        self.assertIsNone(self.box._pending())
        self.assertTrue(self.box._consent()["expired"])
        self.restart()
        r = Receiver()
        with self.assertRaises(m.Invalid):
            self.stage(now=T+1)
        with self.assertRaises(m.Invalid):
            self.box.attempt(r, now=T+1)
        with self.assertRaises(m.Invalid):
            self.stage(now=T+11)
        self.assertFalse(r.requests)
        self.assertIsNone(self.box._pending())

    def test_clock_high_water_without_pending_survives_restart_before_expiry(self):
        self.grant(expires=T+1000)
        self.box.prune(T+500)
        self.restart()
        r = Receiver()
        with self.assertRaises(m.Invalid):
            self.stage(now=T+499)
        with self.assertRaises(m.Invalid):
            self.box.attempt(r, now=T+499)
        self.assertFalse(r.requests)
        self.assertEqual(self.box._consent()["observed"], T+500)
        self.assertIsNotNone(self.stage(now=T+500))
        self.box.revoke()
        self.restart()
        with self.assertRaises(m.Invalid):
            self.stage(now=T+501)
        with self.assertRaises(m.Invalid):
            self.box.attempt(r, now=T+501)
        self.assertFalse(r.requests)

    def test_projection_excludes_any_timestamp_outside_epoch_or_future(self):
        self.grant(expires=T+10)
        good = self.incident(timestamp=T)
        good["last_seen_us"] = (T+1)*1_000_000
        future = self.incident(2)
        future["last_seen_us"] = (T+1)*1_000_000 + 1
        outside = self.incident(3)
        outside["last_seen_us"] = (T+10)*1_000_000
        historical = self.incident(4, timestamp=T-1)
        historical["last_seen_us"] = (T+1)*1_000_000
        body = self.stage([future, outside, historical, good], now=T+1)
        reports = json.loads(body)["incidents"]
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["first_seen_us"], T*1_000_000)
        self.assertEqual(reports[0]["last_seen_us"], (T+1)*1_000_000)

    def test_sealed_timestamp_bounds_rechecked_before_callback(self):
        self.grant(expires=T+10)
        original = self.stage()
        r = Receiver()
        for field, value in (("first_seen_us", T*1_000_000-1),
                             ("last_seen_us", (T+1)*1_000_000+1),
                             ("last_seen_us", (T+10)*1_000_000)):
            payload = json.loads(original)
            payload["incidents"][0][field] = value
            changed = m.canonical(payload)
            with self.box.db:
                self.box.db.execute("UPDATE pending SET body=?,digest=?", (changed,m.sha(changed)))
            with self.assertRaises(m.Invalid):
                self.box.attempt(r, now=T+1)
        self.assertFalse(r.requests)
        self.assertEqual(self.box.db.execute("SELECT count(*) FROM attempts").fetchone()[0], 0)

    def test_out_of_order_and_recreated_group_preserves_monotonic_triage(self):
        self.grant()
        r = Receiver()
        snapshots = [(self.incident(count=9,timestamp=T+2), T+2),
                     (self.incident(count=1,timestamp=T+1), T+302),
                     (self.incident(count=2,timestamp=T+303), T+602)]
        for record, now in snapshots:
            self.stage([record], now=now)
            self.assertEqual(self.box.attempt(r, now=now), "accepted")
            self.restart()
            self.assertEqual(len(r.triage), 1)
            self.assertEqual(next(iter(r.triage.values()))["count"], 9)
        merged = next(iter(r.triage.values()))
        self.assertEqual(merged["first_seen_us"], (T+1)*1_000_000)
        self.assertEqual(merged["last_seen_us"], (T+303)*1_000_000)
        self.assertEqual(len(r.receipts), 3)
        # Accept the same reports in reverse order into another fixture
        # receiver; merging evidence is deterministic, not arrival order.
        reverse = Receiver()
        for request in reversed(r.requests):
            reverse(*request)
        self.assertEqual(reverse.triage, r.triage)

    def test_window_expiry_retains_unknown_identity_not_payload(self):
        self.grant()
        self.stage()
        original = self.box._pending()
        r = Receiver()
        self.assertEqual(self.box.attempt(r, now=T+1+m.MAX_AGE), "expired-unknown")
        self.assertFalse(r.requests)
        row = self.box._pending()
        self.assertEqual(row["batch"], original["batch"])
        self.assertEqual(row["digest"], original["digest"])
        self.assertIsNone(row["body"])
        self.assertIsNone(self.stage(now=T+1+m.MAX_AGE))

    def test_retry_after_and_rolling_rate_limit(self):
        self.grant()
        self.stage()
        def throttle(*args):
            raise m.Retry(900)
        self.assertEqual(self.box.attempt(throttle, now=T+1), "retry")
        r = Receiver()
        self.assertEqual(self.box.attempt(r, now=T+900), "not-due")
        self.assertEqual(self.box.attempt(r, now=T+901), "accepted")
        for i in range(8):
            now = T+1201+i*300
            self.stage([self.incident(i+2)], now=now)
            self.assertEqual(self.box.attempt(r, now=now), "accepted")
        self.stage([self.incident(50)], now=T+4000)
        self.assertEqual(self.box.attempt(r, now=T+4000), "not-due")
        with self.assertRaises(m.Invalid):
            self.box.attempt(r, now=T+100)
        self.assertEqual(self.box.attempt(r, now=T+1+m.DAY), "accepted")

    def test_batch_bound_and_ack_history_bound(self):
        self.grant()
        records = [self.incident(i+1) for i in range(128)]
        r = Receiver()
        for n in range(4):
            now = T+1+n*300
            body = self.stage(records, now=now)
            self.assertLessEqual(len(body), m.MAX_BYTES)
            self.assertEqual(len(json.loads(body)["incidents"]), m.MAX_RECORDS)
            self.assertEqual(self.box.attempt(r, now=now), "accepted")
        self.assertIsNone(self.stage(records, now=T+1201))
        self.stage([self.incident(129)], now=T+1201)
        self.assertEqual(self.box.attempt(r, now=T+1201), "accepted")
        self.assertEqual(self.box.db.execute("SELECT count(*) FROM acknowledged").fetchone()[0], m.MAX_ACKS)

    def test_self_consistent_but_private_corrupted_payload_refused(self):
        self.grant()
        body = self.stage()
        payload = json.loads(body)
        payload["incidents"][0]["hostname"] = SECRET
        changed = m.canonical(payload)
        with self.box.db:
            self.box.db.execute("UPDATE pending SET body=?,digest=?", (changed, m.sha(changed)))
        r = Receiver()
        with self.assertRaises(m.Invalid):
            self.box.attempt(r, now=T+1)
        self.assertFalse(r.requests)

    def test_revocation_during_fake_dispatch_prevents_future_attempts(self):
        self.grant()
        self.stage()
        r = Receiver()
        def revoke_while_in_flight(body, batch, digest):
            reply = r(body, batch, digest)
            self.box.revoke()
            return reply
        with self.assertRaises(m.Invalid):
            self.box.attempt(revoke_while_in_flight, now=T+1)
        self.assertEqual(len(r.receipts), 1)
        self.restart()
        with self.assertRaises(m.Invalid):
            self.box.attempt(r, now=T+301)
        self.assertEqual(len(r.requests), 1)
        self.assertIsNone(self.box._pending()["body"])

    def test_outbox_corrupt_sealed_bytes_refused(self):
        self.grant()
        self.stage()
        with self.box.db:
            self.box.db.execute("UPDATE pending SET body=?", (b"{}" ,))
        r = Receiver()
        with self.assertRaises(m.Invalid):
            self.box.attempt(r, now=T+1)
        self.assertFalse(r.requests)


if __name__ == "__main__":
    unittest.main()
