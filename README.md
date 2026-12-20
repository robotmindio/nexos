# NexOS

NexOS is a Linux workstation project for developers who hand off code changes to agents. To finish an interrupted change, you need the diff, the checks that ran, and the work still pending. Those details can be scattered across your editor, shell history, and the agent's session.

The planned project workspace keeps that record with the task. The first use case is handing off a change in a branch with explicit limits on which files an agent can touch. When you come back, the workspace is designed to show the diff, the checks that ran, and where you can take over in your editor. The installable preview today is the NixOS desktop. [Workspace design](docs/PRODUCT-DESIGN.md)

## Try the desktop preview

The preview gives you a Plasma workstation with a maintained NixOS configuration. The guided installer enables automatic updates from NexOS `stable`. In **System Settings → NexOS**, you can see which release is installed, see the result of the last update check, or check again. If an update fails to boot, you can choose a previous system generation at startup.

Build the live image on an x86_64 Linux host with Git and Nix.

```bash
git clone https://github.com/robotmindio/nexos.git
cd nexos
./build-iso.sh installer
```

Boot the ISO from `result-installer/iso/` in [QEMU/KVM](docs/INSTALL.md#build-and-boot-the-live-isos) or write it to a USB drive and boot from it. Select **NexOS Desktop** for a live session. Open **Install NexOS** when you're ready to install. The [installation guide](docs/INSTALL.md) covers the other flavors, unattended VM setup, and updates.

The guided install, reboot, and update path has been tested on x86_64 QEMU/KVM. [Test results](evidence/iso-smoke.md)

## Feedback

Try the preview on a repository you already work on. Tell us whether you came back to NexOS for your next task or why you returned to your usual setup. If you use a coding agent, describe the last time you had to reconstruct what it did before you could continue. [Open an issue](https://github.com/robotmindio/nexos/issues/new)

## Contributing

Start with the [contributor instructions](AGENTS.md) and the [engineering program](program/START-HERE.md). The [architecture](docs/ARCHITECTURE.md) describes how the workspace is designed to work. The [implementation state](program/state.json) tracks what has been delivered.

```bash
python3 -m pip install -r requirements-spec.txt
python3 scripts/validate_spec.py
python3 -m unittest discover -s scripts/tests -v
```

Licensing and distribution of built images are pending.
