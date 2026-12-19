# Local workspace candidate

Run a bounded note operation and inspect its output and receipt after restarting the broker. The candidate uses an unprivileged Linux account, one private state directory and a local Unix socket. Use new disposable data.

From the repo root, open a shell with both programs in each terminal.

```sh
nix shell .#local-workspace
```

With Cargo, build the programs and add them to your shell path instead.

```sh
cargo build --locked --manifest-path runtime/Cargo.toml
export PATH="$PWD/runtime/target/debug:$PATH"
```

Run the broker in one terminal and use the same state path from another.

```sh
state="$(mktemp -d)"
nexosd --state "$state" init first-project
printf '%s\n' 'Review notes for the next release' > "$state/input.txt"
printf 'State directory for this demo: %s\n' "$state"
nexosd --state "$state" serve --disposable
```

```sh
# Set state to the path printed by the broker terminal.
nexosctl --state "$state" capabilities first-project
nexosctl --state "$state" write first-project release-notes "$state/input.txt"
nexosctl --state "$state" status first-project release-notes
```

The write prints the managed file path, the artifact's SHA-256 digest and the effect receipt. Stop the broker with Ctrl+C, start it again with the same state, and run the status command. An exact write retry with the same key returns the existing applied result. Change the key to intentionally create another note.

The local integration tests launch the real broker and provider. They exercise an EOF at each abrupt process exit, startup recovery, retry, duplicate keys, mismatched revisions, authenticated-principal checks and denied writes. To reproduce those tests, run:

```sh
cargo test --locked --manifest-path runtime/Cargo.toml
```

After running a note, check the actual prepared action, dispatch, receipt and usage records with the repository schemas and Python's `jsonschema` package.

```sh
python3 runtime/tests/verify_records.py "$state"
```

## Local protocol

Messages use version `0.1.0`, one request per connection and the length-prefixed JSON format in [PROTOCOLS.md](../docs/PROTOCOLS.md). The broker binds the connection to the local account using Linux peer credentials. State is private to that account. The offline `init` command owns workspace enrollment and the initial, single-operation write grant with seven-day validity. It can initialize a workspace without a write grant using `--without-write-grant`. An exclusive state lock prevents enrollment or simultaneous broker startup during service.

The candidate method payloads are closed objects. The existing contract owns preparation, invocation and effect record fields.

| Method | Parameters | Result |
| --- | --- | --- |
| `session.hello` | Empty object | Bound principal and candidate profile. |
| `workspaces.get` | `workspace_id` | Workspace enrollment, current authority identifiers, managed directory and resource revision. Accepts an ID or local workspace name. |
| `capabilities.list` | `workspace_id` | The authorized manifests and the end of this small listing. |
| `invocations.prepare` | Canonical preparation request | Prepared action and broker-computed digest. The managed resource is an append-only namespace with fixed enrollment revision 0. |
| `invocations.commit` | Canonical invocation | Exact authorized result or durable progress for this action and key. |
| `invocations.get`, `receipts.list`, `resources.inspect` | `workspace_id`, `invocation_id` | Durable state, observed receipts, and a verified file path for an applied artifact. |

SQLite WAL with full synchronization owns local reservations, admitted intents, dispatch records and receipts. The tested provider receives bounded text through stdin and writes to a staging descriptor. There is one in-flight dispatch, a 16 KiB limit per write, and a per-workspace ceiling of 256 KiB and 64 invocations. The broker publishes by a no-overwrite operation at an invocation-specific managed path, then synchronizes the artifact directory before recording success. Abandoned staging data is removed on startup under the broker lock.

An interruption before dispatch leaves an admitted intent for explicit retry. A dispatch without a published artifact records `not_applied` after restart and remains eligible for an exact retry under a valid grant. A published artifact is reconciled by reading and verifying the exact contents before storing an applied receipt. An unexpected existing file produces an unknown result and keeps the reservation. A completed result whose artifact later changes fails the readback integrity check. These rules apply to this provider and managed state.

The worker is a fixed program under the same trusted Linux account. This exercise covers process interruption on local storage. OS sandbox qualification, machine power-loss tests, arbitrary jobs, delegation, restore-driven grant rotation and independent package qualification remain separate.
