# Initial local workspace workflow

Implementation revision `18b12f9612667ff6d5358ac040a19e3be17577f5` is based on `da0b07d444fb562b09e5ea349d4852b721f2b6e8`. The test target was an unprivileged Ubuntu 24.04 x86_64 Linux account on kernel `7.0.0-44-generic` with a temporary ext4 directory, Rust `1.93.1 (01f6ddf75 2026-02-11)`, and the pinned Cargo dependencies. The process topology was the compiled CLI, local broker and fixed worker. No external execution provider or model participated.

## Commands and results

- `cargo test --locked --manifest-path runtime/Cargo.toml` exited 0 with four real process integration tests. They exercised artifact creation and receipt readback after restart, exact retry, changed-input conflicts, denied workspace writes, unsupported protocol versions, duplicate nested keys, mismatched principals and stale resource revisions.
- `cargo clippy --locked --manifest-path runtime/Cargo.toml --all-targets -- -D warnings` exited 0.
- `cargo build --locked --manifest-path runtime/Cargo.toml` exited 0. Following the [runtime runbook](../runtime/README.md), a separate CLI smoke run wrote the 59-byte text `Release review: verify Desktop updates before publication.` with a trailing newline. `cmp` reported matching source and artifact bytes. The artifact and the receipt both reported SHA-256 `67df252863272fe21cb3ef2c1d0c13b98adce633945803cc8afa2fcee795107c`.
- `python3 runtime/tests/verify_records.py "$state"` exited 0 on the smoke state and checked one actual prepared action, dispatch, receipt and usage record each against the version `0.1.0` schemas.
- The broker startup reads back SQLite WAL and `synchronous=FULL`; tests did not override either database setting.

The crash runner exited the broker with code 86 after durable admission, after storing dispatch intent, after synchronizing the worker staging file, or after publishing the artifact with both directories synchronized. Restart left the admission pending explicit retry, recorded `not_applied` for the two unpublished dispatches, and verified the completed publication from disk before recording it as applied. Replaying the exact invocation produced one final artifact. A separate test edited a published file after stopping the broker but before recovery. The broker recorded an unknown outcome and declined to replay the effect.

The current evidence demonstrates a fixed managed provider under a trusted local OS account. The pinned [RobotMind discovery](../docs/INTEGRATION.md) assigns general durable workflows to Recuriant and remote provisioning to the workspace provisioner. This candidate owns only its local admission journal and note effect. Independent P01 qualification, the pinned NixOS runtime tuple, machine power-loss testing, and stronger worker isolation remain open.

The packaged candidate also passed all four process tests during `nix build .#local-workspace`. A NexOS Desktop Nes guest under QEMU 10.2.4 with KVM and no NIC ran the packaged broker and CLI. After terminating the broker with `SIGKILL`, the restarted broker returned the applied receipt. The output matched the source bytes, with SHA-256 `3bcaa1cb2d52458e1c7e23bf0de675af838a627705b4d8a5aef6ce60d51fa260`. An exact retry returned the same recorded result. This guest smoke test covers the packaged path. Independent qualification of the full tuple is pending.
