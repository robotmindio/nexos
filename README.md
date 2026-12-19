# NexOS

**A persistent operating environment for human and agent work.**

NexOS makes workspaces, bounded delegation, recoverable execution and inspectable effects first-class resources. People can use ordinary applications, manipulate state directly, compose typed capabilities or delegate to a model-driven agent within the same work context.

The reference direction is upstream Linux with a portable user-space runtime. NixOS supplies the initial reproducible qualification VM and a later reference distribution. The first product is a useful managed project workspace; the long-term architecture also supports generated interfaces, reusable procedures, federated compute and separately qualified physical-system adapters.

## What is in this repository

This repository contains the engineering specification, execution program and two NixOS live editions for VM development. The specification validator checks schemas, examples, dependencies, requirement coverage, evidence records and documentation references. The NexOS runtime is still pending.

| Area | Start here |
| --- | --- |
| Vision and value beyond AI | [Vision](docs/VISION.md), [opportunity costs](docs/OPPORTUNITY-COSTS.md) |
| Product and interaction | [Product design](docs/PRODUCT-DESIGN.md), [ten experiences](docs/USER-EXPERIENCE.md) |
| Actual AI-native behavior | [AI-native runtime](docs/AI-NATIVE.md) |
| Requirements and document ownership | [Constitution](docs/CONSTITUTION.md), [specification rules](docs/SPECIFICATION.md) |
| Architecture and recovery | [Architecture](docs/ARCHITECTURE.md), [state and recovery](docs/STATE-AND-RECOVERY.md), [platform](docs/PLATFORM.md) |
| Authority and protocols | [Security](docs/SECURITY.md), [ontology](docs/ONTOLOGY.md), [protocols](docs/PROTOCOLS.md) |
| Machine-readable contracts | [Contract registry](contracts/README.md) |
| Existing RobotMind integration | [Verified source discovery and remaining gates](docs/INTEGRATION.md) |
| Engineering sessions | [AGENTS.md](AGENTS.md), [start mandate](program/START-HERE.md), [execution procedure](program/EXECUTION.md) |
| Program and acceptance | [Program](program/PROGRAM.md), [plan](program/plan.json), [state](program/state.json), [conformance](conformance/ACCEPTANCE.md) |
| Review findings, in Spanish | [Exhaustive proposal review](audits/REVIEW-2026-11-24.es.md) |
| Primary technical sources | [Source register](docs/SOURCES.md) |

## First integrated result

Create a managed workspace, run a real typed operation under bounded authority, inspect its receipts, branch managed state, validate/promote a change, interrupt/recover a task and resume from a persistent shell. Core use remains available with inference disabled. A separate AI milestone adds a real model, authorized context, adaptive plans and independently verified outcomes.

This delivers a concrete product while preserving the wider vision. Generated views, demonstration learning, reference-image lifecycle, federation and accelerated hardware extend independently qualified profiles. They are not all prerequisites for a local-runtime release.

## Build and boot the live ISOs

On an `x86_64` Linux host with Nix installed, run the build script for the edition you want. [nexos.nix](nexos.nix) defines the shared settings and includes Git and `appimage-run`. The Plasma edition adds KDE Plasma 6, its KWin Wayland compositor and Firefox through the [Plasma module](profiles/plasma.nix). Both editions use the Nixpkgs revision in [flake.lock](flake.lock).

The Plasma edition defaults to the [Klassy](https://github.com/paulmcauley/klassy) Kite Light theme with a bottom panel and the bundled **Opal Fruits** preset for KWin window decorations. These defaults apply to the live desktop and disk installations. Users can change their own look in System Settings.

```bash
./build-iso.sh console    # result/iso/
./build-iso.sh plasma     # result-plasma/iso/
```

Running `./build-iso.sh` without arguments builds the console edition. Boot either image in a VM with QEMU and access to `/dev/kvm`.

```bash
qemu-system-x86_64 -enable-kvm -smp 2 -m 2048 -nic none -cdrom result/iso/*.iso -nographic
qemu-system-x86_64 -enable-kvm -smp 2 -m 4096 -nic none -vga virtio -cdrom result-plasma/iso/*.iso
```

Run `git --version` in the console or in Konsole on the Plasma desktop. To leave QEMU in console mode, press `Ctrl+A` followed by `X`.

Run an AppImage from either edition with `appimage-run ./Application.AppImage`.

In Plasma, right-click a local AppImage in Dolphin and choose **Run AppImage**. Choose **Add AppImage to Launcher** to create an application shortcut with a name you choose. The shortcut points to the original file, so keep it in the location you selected.

## Install an edition to disk

Boot the ISO for the edition you want and connect to the internet. Both guided installers use the NexOS `stable` channel and enable automatic updates after installation.

- **Plasma** — Choose **Install NexOS** on the live desktop. The graphical wizard guides you through language, keyboard, time zone, account, and disk setup. Select **Erase disk** for an installation that uses the entire selected disk. Review the summary before confirming.
- **Console** — Run `sudo install-nexos` from the live console. The assistant asks for a disk, a username, a computer name, and a password. It shows the exact disk path to confirm before erasing. It supports internal disks of at least 16 GiB and chooses the bootloader for BIOS or UEFI automatically. Use `nmtui` first if you need to connect to Wi‑Fi.

When installation is complete, reboot and remove the installation media.

### Unattended QEMU installation

On an x86_64 Linux host with Nix, QEMU/KVM, Python 3 and OpenSSL, run the launcher from the NexOS checkout.

```bash
./scripts/run-vm.sh install
./scripts/run-vm.sh start
```

The installer boots the Plasma ISO and installs NexOS on a temporary 32 GiB disk. It fetches the versioned configuration and any missing packages using outbound NAT. It publishes the disk at `~/vms/nexos-plasma.qcow2` after installation and shutdown succeed. An existing image with data is rejected. The installed VM uses BIOS, Full HD and outbound NAT. Log in as `nexos` with the password in the private host file `~/vms/nexos-plasma.password`.

### Manual installation

Boot the desired edition and use the [NixOS manual installation steps](https://nixos.org/manual/nixos/stable/#sec-installation-manual) to prepare and mount the target filesystem at `/mnt`. Once the target filesystems are mounted, generate the host configuration and copy the edition modules from the live system.

```bash
sudo nixos-generate-config --root /mnt
sudo install -m 0644 /etc/nexos/install/* /mnt/etc/nixos/
```

Add `./edition.nix` to the `imports` list in `/mnt/etc/nixos/configuration.nix` alongside `./hardware-configuration.nix`. Finish configuring the bootloader and user accounts for your machine, then run the installer with the Nixpkgs source bundled in the ISO.

```bash
sudo nixos-install -I nixpkgs=/nix/var/nix/profiles/per-user/root/channels/nixos
```

`edition.nix` imports the shared package list in both editions and also imports the Plasma module when installing from the Plasma ISO.

The [ISO build and boot tests](evidence/iso-smoke.md) record the results and SHA-256 digests for both editions.

## Update an installed edition

### Automatic updates

Systems installed by either guided installer or the unattended VM launcher enroll in the `stable` channel. Inside NexOS, `/etc/nixos/flake.lock` pins the exact NexOS commit and its Nixpkgs revision. The `update-nexos.timer` schedules a check five minutes after boot as well as hourly checks, with a randomized delay of up to ten minutes. The updater saves the new lock after the generation activates successfully.

Run these commands inside NexOS to apply an update immediately, see the next scheduled check, or inspect previous runs.

```bash
sudo update-nexos
systemctl list-timers update-nexos.timer
journalctl -u update-nexos.service
```

### Publish a stable release

From the verified release commit in the NexOS checkout, push to `stable`. Enrolled clients apply the release at their next check.

```bash
git push origin HEAD:refs/heads/stable
```

### Enroll an existing VM

If the VM already uses a versioned flake, edit `/etc/nixos/flake.nix` so `inputs.nexos.url` points to `github:robotmindio/nexos/stable` and the machine's module list includes `nexos.nixosModules.updates`. Run these commands once inside the VM to activate the timer.

```bash
sudo nix flake lock path:/etc/nixos
sudo nixos-rebuild switch --flake path:/etc/nixos#nexos
```

### Manually installed editions

Rebuild the ISO for fresh live boots and installs. On a manually installed system that imports local copies of the NexOS modules, update those modules under `/etc/nixos/` and run `sudo nixos-rebuild switch`. The rebuild uses that system's Nixpkgs source and needs the packages in its Nix store or access to a binary cache.

## Verify this package

From the repository root:

```bash
python3 -m pip install -r requirements-spec.txt
python3 scripts/validate_spec.py --report evidence/spec-validation.json
python3 -m unittest discover -s scripts/tests -v
```

The checked-in report records the inputs checked and tool versions. Re-run it after edits. The 15 engineering packages and seven release profiles remain pending; successful specification checks do not change those states.

## Begin implementation

Use [the bounded M1 mandate](program/START-HERE.md), then [AGENTS.md](AGENTS.md). P00 resolves the actual target pins and the first integration contract. P01 immediately exercises a real operation rather than delivering empty services. Continue through the assigned milestone without stopping at each commit; preserve exact checkpoints when a session must end.

The first qualification target is a CPU-only x86_64 Linux/KVM/QEMU environment with a NixOS guest and explicitly managed storage. The live ISO provides the guest for initial development. P00 also covers the runtime toolchain, storage and integration contracts.

## Project status and licensing

Specification version `0.1.0`, reviewed 2026-11-24. Architecture decisions are proposed implementation defaults with measured revisit gates. The source repository is public at `robotmindio/nexos`. Licensing and distribution of built images remain owner-selected decisions.
