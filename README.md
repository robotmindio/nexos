# NexOS

NexOS is a desktop distribution for people moving their everyday PC to Linux. The NixOS-based preview targets 64-bit Intel and AMD PCs. You can try it on your own hardware before installing, then get automatic updates with a previous system version available to boot.

## Try the desktop

The preview ISO is built from source on an x86_64 Linux host with Git and Nix. A prebuilt installer download is pending.

```bash
git clone https://github.com/robotmindio/nexos.git
cd nexos
./build-iso.sh installer
```

Write the ISO from `result-installer/iso/` to a USB drive and boot from it, or open it in [QEMU/KVM](docs/INSTALL.md#build-and-boot-the-live-isos). Choose **NexOS Desktop** to open a live KDE Plasma session. On the computer you plan to switch, check your network, sound, and displays. Open the files and web tools you use for work and try the Linux apps your day depends on.

The live desktop includes Firefox with uBlock Origin and lets you launch compatible AppImages from the file manager. When you're ready to install, open **Install NexOS** and follow the [installation guide](docs/INSTALL.md#install-an-edition-to-disk).

## Living with NexOS

The guided installer enables automatic updates from NexOS `stable`. Open **System Settings → NexOS** to see your installed release and the last update result, or check for updates manually. If a system update causes a boot failure, select a previous NixOS system version from the boot menu.

Guided installation, reboot, and updates have been tested in x86_64 QEMU/KVM. If you try NexOS, tell us which app, device, or setup step decided whether you could keep using it as your main system. [Test results](evidence/iso-smoke.md) · [Share your experience](https://github.com/robotmindio/nexos/issues/new)

## Development

The [product plan](docs/VISION.md) covers planned project workspaces that retain task state and record changes so you can pick work back up after an interruption. See the [contributor instructions](AGENTS.md) and [implementation state](program/state.json) for the current engineering work.

```bash
python3 -m pip install -r requirements-spec.txt
python3 scripts/validate_spec.py
python3 -m unittest discover -s scripts/tests -v
```

Licensing terms are pending.
