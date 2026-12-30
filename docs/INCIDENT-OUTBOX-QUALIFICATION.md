# Incident delivery qualification model (synthetic only)

This is a bounded engineering spike for NEX-034, not an incident sender,
enrollment mechanism, consent authority, production service or approved
destination. It depends on the exact local collector contract in PR #15,
head ae85d736d04f20e054f837be2868a0cc1829d427 at assignment. Its draft is
stacked on that branch so the collector's validator stays canonical; do not
merge it independently without integrating and requalifying that dependency.
No collector, Nix profile, CLI, or network configuration changes are included.

## Run the local model

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s scripts/tests -p test_incident_outbox.py -v
```

Only synthetic incidents, a temporary SQLite database, a fixture approval and
an in-process fake receiver are used. No live journals, credentials, host
identity, external service, or network are accessed. The module intentionally
has no executable entry point.

## Contract and bounded behavior

- A fixture approval must explicitly activate a UUID consent epoch, synthetic
  32-byte key and finite time window. A fresh database is disabled. The fixture
  activation is one-time per database; revoke and observed expiry are durable
  terminal decisions, even when no batch exists. Every observed fixture clock
  advances a persisted high-water mark; restarting with an earlier time cannot
  reopen consent. There is no renewal, onboarding, real principal verification
  or trusted clock source in this model. Use a fresh synthetic database for
  this draft revision; no deployed state format or migration is claimed.
- Validate the existing collector's exact record contract and construct a
  separate allowlisted snapshot: source, type, coarse device/service scope,
  severity, observed release, timestamps, count, typed result/stage/exit code
  and a pseudonym scoped by HMAC to the consent epoch. Do not copy raw journal
  records, boot IDs, local record IDs, cursor metadata, hostnames, hardware
  serials, free text, or credentials. Unknown fields fail closed. Critical and
  error only; both timestamps must be inside the consent epoch and no later
  than the observed fixture time. Out-of-window groups are excluded as a
  whole; the same bounds are checked again before the callback.
- Seal at most 32 reports and 64 KiB into a single SQLite pending row, recording
  the random batch ID and SHA-256. Never regenerate a pending request on retry.
  Verify the digest, canonical encoding, grant and projected field allowlist
  again before passing bytes to the in-process fake receiver.
- Reserve a durable attempt before invoking the receiver. Minimum interval
  300 seconds, maximum 10 attempts per rolling day, bounded exponential
  delay up to an hour and bounded synthetic retry delay up to a day. A
  pending request expires after seven days; retain the unresolved batch
  ID/digest and refuse automatic rekeying. Expiry or revocation removes
  pending payload bytes from the logical database. SQLite secure-delete is
  not a physical-media erasure guarantee. Pruning is an explicit model step,
  not a deployed background lifetime or storage guarantee.
- The fake receiver deduplicates by batch ID and digest in its single fixture
  installation. Same key/body returns its original receipt; conflicting body
  fails. It merges incident snapshots by pseudonym, independently of arrival order:
  preserve the maximum observed cumulative count, earliest first timestamp
  and latest last timestamp, with other fields immutable for that identity.
  A stale or evicted/recreated collector group cannot reduce prior evidence
  or create a second triage item. Counts are never summed and the maximum
  is not a lifetime total; the model does not reconstruct dropped events.
  Distinguish acceptance from resolution.
- Require an exact receipt with batch ID, payload digest, receipt UUID,
  positive receipt timestamp and the accepted count matching the full batch.
  Record the receipt and bounded (128) acknowledged snapshot digests in one
  local transaction before removing the pending row. Unknown, malformed or
  unauthorized results never acknowledge the batch; no alternate batch ID is
  generated to bypass a blocker.
- Local retry survives reopening the real temporary SQLite database. Fake
  receiver durability is only within one test process. At most one sealed
  request, 128 acknowledgement digests, ten recent attempt timestamps and
  one receipt are retained. Old acknowledgement entries may be forgotten;
  the future receiver must independently maintain deduplication and triage
  identity. Collector-side eviction before projection remains possible; no
  lossless or globally exactly-once claim.

## Qualification limits and next gate

The tests exercise explicit approval, allowlisting, immutable-byte retry,
lost response and caller interruption, duplicate receipt, malformed receipt
and tampered envelope rejection, synthetic authentication denial, revoke and
expiry, rate control and bounds. Fake receipt persistence and triage are not
proof of a real service's durable transaction.

Before any external integration, the owner must approve the exact receiver,
tenant/team and retention policy, payload, credential issuer and authority.
Resolve production filesystem custody, atomic consent revocation fencing
across processes (including in-flight sends), bounded retry and receipt
retention agreement, credential and endpoint trust, queue-expiry recovery,
durable server idempotency and separate downstream triage permissions.
The proposed receiver may adapt to existing Fiber/Plane triage, not reuse a
cluster-wide Alertmanager bearer credential or directly trigger automatic
remediation. A local approval fixture does not create user consent. Sending
the payload would require a separate authorized and independently qualified
integration. No endpoint is configured, contacted or implied by this code.
