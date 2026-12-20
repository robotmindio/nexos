# Persistent Workspaces development checks

The submitted worktree is based on `f3aebcc` on `main`. The implementation lives in [the local runtime](../workspace_runtime/daemon.py), [the desktop client](../profiles/workspaces-ui/main.cpp), and [the Plasma profile](../profiles/workspaces.nix). The checks below concern the local Desktop module on the tested host. Independent release-profile qualification is pending.

## Build and desktop wiring

`nix build --no-link 'path:.#nexos-workspaces' 'path:.#nexos-workspaces-ui'` built the runtime and Qt client. The final tested outputs were `x0rgqdnjjvji8s7dh8q48mj64793bhw1-nexos-workspaces-runtime-0.1.0` and `mhijllsjqp79lpp230kz5gnm3n6yvir2-nexos-workspaces-ui-0.1.0`. Evaluation of `nixosConfigurations.nexos-desktop` and `nixosConfigurations.nexos-desktop-nes` confirmed the user service launches the packaged `nexosd`. The wider flake evaluation reached the installer and ISO outputs after checking the configurations and module packages. It was stopped during the additional ISO evaluation.

## Continuity and handoff with real local inputs

On x86_64 Linux with kernel `7.0.0-44-generic`, KDE KIO 6.6.6 recorded a real PDF open in `recently-used.xbel` in a disposable account home. Okular 26.04.3 saved page 3 in that document's metadata. With Backups unconfigured, the packaged service discovered the reference and retained its page across a service restart. The packaged Qt client opened the document using Return under Xvfb and a separate D-Bus session. The test observed the exact `--page 3` invocation and confirmed the real PDF window appeared. The viewer launch used an environment-only wrapper to isolate the host portal in this test.

The packaged CLI delegated that PDF to a local test client in Bubblewrap. It read the selected input through the scoped local socket, submitted a separate result and returned its input revision in the review record. The Ubuntu host's AppArmor policy allowed its own `/usr/bin/bwrap` and refused the Nix store launcher's loopback setup. The launcher now prefers the host's configured command path, with packaged dependencies available when the host does not supply them. The denied start stopped without running the worker. The subsequent packaged check passed using Bubblewrap 0.9.0.

## Regression checks and remaining qualification

`make test-spec` passed all 60 repository tests with Restic 0.18.1 on the command path. The seven workspace tests passed again after the transport and execution lifecycle changes. They cover cleared history, privacy settings, malformed sources, exact PDF position matching, persistence, changed revisions, revocation, separate result receipts and idempotent submissions. A real namespace test denies a host connection and an ungranted read while accepting a scoped result. The specification validator and whitespace checks passed.

The workspace sandbox check uses a deterministic client in place of model inference. Desktop and Desktop Nes boot and installed-session qualification, adaptive model execution and application-specific graphical control remain separate checks. The Backups action opens the existing settings module. Portable export of workspace context remains an optional extension.

## Follow-up fixes

On the same host, `nix build --no-link --print-out-paths .#nexos-workspaces .#nexos-workspaces-ui` built the corrected packages from the Git flake. The outputs were `p2jsf4ww4ndy3a6gsk62pr6iij9nzkkr-nexos-workspaces-runtime-0.1.0` and `3gs119mbvg5vxs1shcb0cl1bi6kims2l-nexos-workspaces-ui-0.1.0`. The SHA-256 of `git diff --binary -- flake.nix profiles/plasma.nix profiles/workspaces.nix profiles/workspaces-runtime.nix profiles/workspaces-ui workspace_runtime scripts/tests/test_workspace_sources.py scripts/tests/test_workspaces_runtime.py` was `ef67a0ab50ca2b5f7d53555b6e873c15d02932820199716a0328c4232c546d9a`. Desktop and Desktop Nes evaluations reported Backups available for installed profiles and unavailable in Live profiles. A controlled launcher fixture verified that the packaged CLI reports an immediate Backups launch failure.

The packaged service returned page 3 from the saved Okular metadata and delegated the real PDF to the packaged Python client through Bubblewrap. The worker read the PDF through its grant, reported a separate result, and had access to its Nix dependencies. The unrelated Qt package was absent inside the worker. The review contained the PDF's exact input revision. In Xvfb, the packaged desktop client kept the real task in review after an objective edit and accepted it by keyboard after restoring the reviewed objective.

All 62 tests in `make test-spec` passed with Restic 0.18.1 on the command path. The nine workspace tests verify the KDE privacy setting across a paused restart, clearing entries before their first scan, skipping activity from the pause interval, a paged list with 128 tasks and long Unicode objectives, rejected stale reviews, the version 1 database migration, cleanup of intact review copies, and preservation of edited copies. The real Bubblewrap test checks that the host terminal's standard input and output are disconnected. The specification validator and `git diff --check` passed. Independent qualification of the installed and Live sessions remains pending.
