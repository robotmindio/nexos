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
the previous 24 hours, in chronological journal order, and then resumes from
the last committed cursor. A scan consumes at most 256 selected entries.
It groups repeated signatures within a boot and observed release, deduplicates
recent exact event identity (up to 1,024 keys), and coalesces repeated updater
statuses. At most 128 distinct summaries are retained, with an explicit
`evicted_records` count when the queue overflows. Invalid matching journal
metadata increments `invalid_journal_entries`. There is no claim of
unbounded retention, globally lossless journaling or exactly-once delivery.

The root-owned 0700 directory stores a 0600 snapshot containing both records
and cursor. The collector uses a single local lock, file fsync, atomic replace
and directory fsync on a healthy filesystem. It never commits a partial
journal read, advances only processed entries, and does not reset a failed
cursor silently. An independent valid updater status can still be collected
when the journal source is unavailable. Source problems set structured flags
and fail the scan so the timer can retry. A stopped, corrupt or inaccessible
journal may omit events; journal retention and any gaps still require
investigation. A storage write error stops the scan instead of logging raw
data or assuming the queue is durable. A failed directory fsync after replace
leaves crash durability unknown. Local evidence cannot be guaranteed when the
disk itself is failing; this stage does not enable pstore, alter journald
retention, automatically repair a filesystem, or promise crash capture during
sudden power loss.

## Verification required before broader use

The local collector can be tested against an isolated synthetic journal and
updater-status fixture with:

```sh
python3 -m unittest discover -s scripts/tests -p test_incidents.py -v
```

Fixtures verify parsing, privacy, replay, queue bounds, failure isolation and
the file transaction, not live journald access, Nix evaluation, physical
storage durability, real pstore or remote delivery. Verify the opt-in and
default-disabled module on pinned NixOS/VM, validate real local journal and
permissions, and separately approve the destination, payload, authority and
retention policy before implementing any remote transport.
