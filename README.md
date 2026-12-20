# NexOS

**Make this your year of Linux.**

NexOS Desktop is a NixOS-based Linux desktop for people whose work happens in a browser, an editor, and a terminal. If you want to switch to Linux and get on with that work, NexOS gives you a familiar desktop, a guided installer, and automatic system updates.

## Try NexOS Desktop

On an x86_64 Linux host with Git and Nix installed, build the live ISO.

```bash
git clone https://github.com/robotmindio/nexos.git
cd nexos
./build-iso.sh installer
```

Boot the ISO from `result-installer/iso/` in [QEMU/KVM](docs/INSTALL.md#build-and-boot-the-live-isos), or write it to a USB drive and boot from it. Choose **NexOS Desktop**. Use the live session to try the browser, your apps, and your hardware before you decide to install. When you're ready, open **Install NexOS** and follow the guided setup.

[Installation and update guide](docs/INSTALL.md) · [Unattended VM installation](docs/INSTALL.md#unattended-qemu-installation)

## What you can do today

- **Get to work in KDE Plasma 6.** Firefox comes with sponsored suggestions disabled and uBlock Origin installed. Git and a terminal are ready to use.
- **Launch portable apps from the file manager.** Right-click a compatible AppImage in Dolphin to run it or add it to the application launcher.
- **See where an update stands.** Guided installs automatically track NexOS `stable`. In **System Settings → NexOS**, you can see the installed revision, the result of the last check, and whether a restart is needed. If an update fails to boot, you can select a previous NixOS system generation from the boot menu.

One ISO includes all four flavors. Start with **Desktop** for a graphical workstation or **Server** for a headless system. The **Nes** variants add terminal Emacs, Tailscale, and Dvorak with Caps Lock mapped to Control. Guided installation and updates for all four flavors have been exercised in x86_64 QEMU/KVM. [Test results](evidence/iso-smoke.md)

If you try NexOS for your usual work, tell us what you could do and what would keep you from switching. Include the app, device, or workflow that matters to you. [Share feedback](https://github.com/robotmindio/nexos/issues)

## Where NexOS is going

NexOS is designed to give projects a workspace you can return to after an interruption. The planned runtime lets you delegate a task within explicit limits, see what changed, and resume supported work alongside your usual Linux apps. This workspace and agent runtime is a roadmap item. The installable system today is the NixOS-based distribution described above. [Product vision](docs/VISION.md) · [Design](docs/PRODUCT-DESIGN.md)

## Engineering

Start with the [contributor instructions](AGENTS.md) and [engineering program](program/START-HERE.md). The [constitution](docs/CONSTITUTION.md), [architecture](docs/ARCHITECTURE.md), and [contracts](contracts/README.md) describe the runtime. The [plan](program/plan.json), [current state](program/state.json), and [acceptance criteria](conformance/ACCEPTANCE.md) track its implementation and verification.

```bash
python3 -m pip install -r requirements-spec.txt
python3 scripts/validate_spec.py
python3 -m unittest discover -s scripts/tests -v
```

The specification validator checks the engineering documents, schemas, examples, and references. The [ISO evidence](evidence/iso-smoke.md) records separate boot, installation, and update checks. Licensing and distribution of built images remain open decisions.
