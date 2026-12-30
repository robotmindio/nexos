# Local incident collection (opt-in)

NexOS can collect a bounded, local queue of classified incident summaries.
It is disabled by default. Enabling it does not enable telemetry, register a
device, contact the NexOS team, send data or grant credentials. No transport,
remote endpoint, client authentication or delivery acknowledgement exists in
this stage.

An administrator may opt in on an installed NexOS system by adding this
option to their configuration and applying it through their normal supported
configuration workflow:

```nix
nexos.incidents.enable = true;
```

The installed profile starts a root-owned, low-priority one-shot collector
after boot and approximately every five minutes thereafter. The timer is
independent of updater and recovery transactions: the collector neither
starts nor alters them. It runs with a timeout, read-only system paths,
protected home directories, a private network namespace and only local UNIX
socket address family. It writes only its state directory.

To inspect the recorded local summaries, on an explicitly opted-in, healthy
system:

```sh
sudo systemctl status nexos-incident-collector.timer
sudo cat /var/lib/nexos-incidents/state.json
```

Disable the option and reapply configuration to stop collection. Existing
root-owned evidence is retained; it is not silently erased. Do not activate
the collector by updating a machine with unresolved storage failures. Use
independent recovery media and preserve data first.

## Coverage and privacy

Only the following events are classified by this initial implementation:

- Kernel storage I/O / NVMe errors, ext4 write or superblock failures, PCIe
  AER, kernel Oops/panic, OOM kills and selected GPU-driver errors.
- PID 1 unit failure/start-job records for an explicit list of NexOS/system
  services, not arbitrary process logs or user-unit logs.
- The most recent structured local updater failure result, such as a failed
  backup, graphics check, apply or recovery-required result. The updater's
  existing status JSON is the source; transient results overwritten before
  collection cannot be reconstructed.

Raw journal messages, usernames, hostnames, paths, device serials, addresses,
command lines, coredumps and free-form status text are not stored. Summaries
contain a source/type/severity, allowlisted device class or service/result,
timestamps, count and identifier, boot ID for journal incidents and currently
observed release if valid. The release is the one observed during collection,
not a guarantee of the release that generated a historical journal entry.
Opaque journal cursors and bounded replay digests are local queue metadata.
Even sanitized summaries may be sensitive; this stage never exports them.
No GPU or disk serial inventory is collected.

## Queue, restart and failure behavior

On the first scan the collector reads retained matching journal records from
the previous 24 hours, in journal order, and then resumes from the last
committed cursor. A scan consumes at most 256 new selected entries.
It checks the exact inclusive cursor anchor in a separate metadata-only
query and cross-checks the immediate successor before consuming the full
journal stream: a nearest retained cursor is not the same as the committed
cursor. It groups repeated signatures within a boot and observed release,
deduplicates recent exact event identities and tracks recent cursor identities
(up to 1,024 each), and coalesces repeated updater statuses. At most 128
distinct summaries are retained, with an explicit `evicted_records` count
when records are evicted or an older incoming incident cannot fit. Invalid
matching journal metadata increments `invalid_journal_entries`. There is no
claim of unbounded retention, globally lossless journaling or exactly-once
delivery.

The root-owned 0700 directory stores a 0600 snapshot containing both records
and cursor. The collector uses a single local lock, file fsync, atomic replace
and directory fsync on a healthy filesystem. A failed source read (including a truncated final frame with nonzero child
exit status) commits no partial journal batch. A malformed or oversized frame commits only the
verified prefix and records a `poison-frame` blocker before the bad entry;
it does not skip it or try to parse raw oversized data. A missing/unverified
anchor or replayed prefix records `cursor-gap` and retains the previously
committed cursor. A source that cannot be read at all, or whose unavailable anchor and
fallback query produce no readable matching metadata, records
`source-unavailable` and cannot authorize a gap reset. An independent valid updater status can still be
collected when the journal source is blocked, and the timer retries normal
collection without taking any recovery action automatically.

### Explicit local recovery

A root administrator can inspect the structured blocker and, for a poison
frame, the next selected cursor using only metadata:

```sh
sudo nexos-collect-incidents --inspect-journal-blocker
```

If the bad frame still blocks progress and the administrator explicitly
accepts losing that entry's content, copy the exact `candidate_cursor` from
the inspection output and acknowledge its quarantine:

```sh
sudo nexos-collect-incidents --quarantine-next-cursor '<candidate_cursor>'
```

The command rechecks that the full next frame is still blocked and that the
metadata-only cursor matches the approved candidate. It refuses a changed
candidate or a now-readable frame. It records the quarantine count and
previous/next cursors in the local snapshot, then the normal collector can
resume beyond the acknowledged frame.

For a verified `cursor-gap` (for example, the journal rotated away the
committed anchor), copy the exact `committed_cursor` after investigating
the gap and explicitly acknowledge a reset:

```sh
sudo nexos-collect-incidents --reset-journal-gap '<committed_cursor>'
```

The command rechecks the gap and records it durably; it preserves summaries
and recent event identities, then the next scan starts from the retained
24-hour window. Older replayed events beyond the bounded identity window
may count again. An unknown or completely unavailable source alone cannot
authorize a gap reset. Inspect storage/journal availability first. Both
recovery commands require an explicit exact cursor, not a timer action;
they never resolve missing history as completed delivery.

A storage write error stops the scan instead of logging raw data or assuming
the queue is durable. A failed directory fsync after replace leaves crash
durability unknown. Local evidence cannot be guaranteed when the disk
itself is failing; this stage does not enable pstore, alter journald
retention, automatically repair a filesystem, or promise crash capture during
sudden power loss.

## Verification required before broader use

The local collector can be tested against an isolated synthetic journal and
updater-status fixture with:

```sh
python3 -m unittest discover -s scripts/tests -p test_incidents.py -v
```

Fixtures verify parsing, privacy, replay, exact-anchor mismatch, queue bounds,
explicit gap/quarantine recovery, failure isolation and the file transaction.
The incident-specific CI workflow also defines an isolated pinned NixOS VM
qualification using synthetic kernel messages and actual journal rotation:
verify the disabled option, enabled timer and file permissions, observe the
original incident, rotate/vacuum the disposable journal, verify the retained
cursor and explicit gap, then acknowledge and resume. The workflow contains
no real user journal or upload path. Its result must be checked for the exact
revision; a fixture pass does not qualify the VM, physical storage durability,
pstore or remote delivery. Separately approve destination, payload, authority
and retention before implementing any remote transport.
