# NexOS

**A persistent operating environment for human and agent work.**

NexOS makes workspaces, bounded delegation, recoverable execution and inspectable effects first-class resources. People can use ordinary applications, manipulate state directly, compose typed capabilities or delegate to a model-driven agent within the same work context.

The reference direction is upstream Linux with a portable user-space runtime. NixOS supplies the initial reproducible qualification VM and a later reference distribution. The first product is a useful managed project workspace; the long-term architecture also supports generated interfaces, reusable procedures, federated compute and separately qualified physical-system adapters.

## What is in this repository

This repository contains the engineering specification, execution program and NixOS live editions for VM development. The specification validator checks schemas, examples, dependencies, requirement coverage, evidence records and documentation references. The NexOS runtime is still pending.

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

On an `x86_64` Linux host with Nix installed, build one USB image with all four flavors.

```bash
./build-iso.sh installer  # result-installer/iso/
```

Write the ISO to a USB drive with an image-writing tool, then boot from the drive. Select your flavor from the NexOS boot menu. The image supports both BIOS and UEFI. All four flavors use the Nixpkgs revision in [flake.lock](flake.lock).

| Flavor | Includes |
| --- | --- |
| NexOS Server | The headless base with Git and `appimage-run` |
| NexOS Desktop | NexOS Server plus KDE Plasma 6, KWin Wayland and Firefox |
| NexOS Server Nes Flavor | NexOS Server plus terminal Emacs and Tailscale |
| NexOS Desktop Nes Flavor | NexOS Desktop plus terminal Emacs and Tailscale from Server Nes Flavor |

Both desktop flavors use **Breeze Dark** by default on the live desktop and in disk installations. Theme selections made in System Settings take precedence.

Both desktop flavors disable Plasma animations by default. Mice and touchpads default to natural scrolling and a pointer speed of `0.4` on the libinput scale of −1 to 1. Both Nes flavors default to US Dvorak with Caps Lock mapped to Control. Existing per-device, user and machine settings take precedence over the flavor defaults.

Firefox on both desktop flavors ships with sponsored suggestions disabled and uBlock Origin installed. Users can manage the extension in Firefox's Add-ons Manager.

To build an image for just one flavor, pass its name to the build script.

```bash
./build-iso.sh server       # result-server/iso/
./build-iso.sh desktop      # result-desktop/iso/
./build-iso.sh server-nes   # result-server-nes/iso/
./build-iso.sh desktop-nes  # result-desktop-nes/iso/
```

Running `./build-iso.sh` without arguments builds NexOS Server in `result/iso/`. Boot an image in a VM with QEMU and access to `/dev/kvm`.

```bash
qemu-system-x86_64 -enable-kvm -smp 2 -m 2048 -nic none -cdrom result-server/iso/*.iso -nographic
qemu-system-x86_64 -enable-kvm -smp 2 -m 4096 -nic none -vga virtio -cdrom result-desktop/iso/*.iso
```

Run `git --version` in the console or in Konsole on the Plasma desktop. To leave QEMU in console mode, press `Ctrl+A` followed by `X`.

Run an AppImage from any edition with `appimage-run ./Application.AppImage`.

In Plasma, right-click a local AppImage in Dolphin and choose **Run AppImage**. Choose **Add AppImage to Launcher** to create an application shortcut with a name you choose. The shortcut points to the original file, so keep it in the location you selected.

## Install an edition to disk

Select your flavor in the USB boot menu and connect to the internet once the live system starts. Both guided installers check that the selected flavor is available on NexOS `stable` and enable automatic updates after installation. Use the manual installation recipe to try a locally built flavor before it reaches stable.

- **Desktop and Desktop Nes Flavor** — Choose **Install NexOS** on the live desktop. The graphical wizard guides you through language, keyboard, time zone, account, and disk setup. Select **Erase disk** for an installation that uses the entire selected disk. Review the summary before confirming.
- **Server and Server Nes Flavor** — Run `sudo install-nexos` from the live console. The assistant asks for a disk, a username, a computer name, and a password. It shows the exact disk path to confirm before erasing. It supports internal disks of at least 16 GiB and chooses the bootloader for BIOS or UEFI automatically. Use `nmtui` first if you need to connect to Wi‑Fi.

When installation is complete, reboot and remove the installation media.

### Unattended QEMU installation

On an x86_64 Linux host with Nix, QEMU/KVM, Python 3 and OpenSSL, run the launcher from the NexOS checkout.

```bash
./scripts/run-vm.sh install
./scripts/run-vm.sh start
```

The installer boots the NexOS Desktop ISO and installs it on a temporary 32 GiB disk. It fetches the versioned configuration and any missing packages using outbound NAT. It publishes the disk at `~/vms/nexos-plasma.qcow2` after installation and shutdown succeed. An existing image with data is rejected. The installed VM uses BIOS, Full HD and outbound NAT. Log in as `nexos` with the password in the private host file `~/vms/nexos-plasma.password`.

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

`edition.nix` imports the modules for the edition you booted.

The [ISO build and boot tests](evidence/iso-smoke.md) record the tested editions and their SHA-256 digests.

## Update an installed edition

### Switch flavors

On an installed desktop with NexOS updates enabled, open **System Settings → NexOS** or search for **Flavor**. Select **NexOS Desktop Nes Flavor**, click **Apply**, authenticate as an administrator, and restart when prompted. If your two computers already take automatic NexOS updates, the first release containing the picker delivers it to both. On a server, run `sudo nexos-flavor` for the same choices.

A flavor switch builds the next boot generation using the computer’s existing NixOS configuration. Bundled apps and services follow the flavor. Machine-specific packages, per-user installs, files and preferences remain in place. AppImage shortcuts remain available on the Plasma flavors while their original files are present.

If the new generation fails to boot, choose the previous generation from the boot menu. Run `sudo nexos-flavor` and choose the previous flavor to make it the persistent selection again.

### Set the Desktop Nes Flavor wallpaper

Download the [NexOS wallpaper](assets/wallpapers/nexos.png) and select it with **Add Image** in Plasma’s desktop wallpaper settings. To use it as the shared Desktop Nes Flavor default, set `nexos.wallpaper = ../assets/wallpapers/nexos.png;` in [the Desktop Nes profile](profiles/desktop-nes.nix) and include the change in a release. Plasma uses the image with Breeze Dark and keeps custom wallpaper selections.

Add shared Nes packages and settings in [the Server Nes profile](profiles/server-nes.nix). Both Nes flavors use this profile.

### Connect a Nes machine to Tailscale

Both Nes flavors include the Tailscale command and start its service at boot. Run `sudo tailscale up` and open the link it prints to sign in and join your Tailscale network. Check the connection with `tailscale status`. [Tailscale Linux guide](https://tailscale.com/docs/install/linux)

### Automatic updates

Systems installed by either guided installer or the unattended VM launcher track the NexOS `stable` channel. The updater checks for a published release and applies it using the machine’s selected flavor. The timer schedules a check five minutes after boot plus hourly checks, with a randomized delay of up to ten minutes. The updater records the release in `/etc/nixos/flake.lock` after the new generation activates successfully.

On a managed desktop, open **System Settings → NexOS** to see the installed release, last check, result and any restart prompt. **Check now** runs the same updater as the automatic timer.

Run these commands in Konsole or a terminal on the NexOS machine.

| To see or do this | Command |
| --- | --- |
| Last and next scheduled check | `systemctl list-timers update-nexos.timer` |
| Current service status | `systemctl status update-nexos.service` |
| Recent update results | `sudo journalctl -u update-nexos.service -n 30 --no-pager` |
| Check and apply an update now | `sudo systemctl start update-nexos.service` |
| Watch update output live | `sudo journalctl -fu update-nexos.service` |

Run `sudo update-nexos` for an immediate check with output in your terminal. In the output, **NexOS is current** means the machine already has the published release. **NexOS activated** followed by a commit means the update succeeded. If a flavor change is waiting for a restart, boot into the selected flavor first.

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
