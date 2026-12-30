# Install and update NexOS

Run host commands from the root of the NexOS checkout.

## Build and boot the live ISOs

On an `x86_64` Linux host with Nix installed, build one USB image with all four flavors.

```bash
./build-iso.sh installer  # result-installer/iso/
```

Write the ISO to a USB drive with an image-writing tool, then boot from the drive. Select your flavor from the NexOS boot menu. The image supports both BIOS and UEFI. All four flavors use the Nixpkgs revision in [flake.lock](../flake.lock).

| Flavor | Includes |
| --- | --- |
| NexOS Server | The headless base with Git and `appimage-run` |
| NexOS Desktop | NexOS Server plus KDE Plasma 6, KWin Wayland and Firefox |
| NexOS Server Nes Flavor | NexOS Server plus terminal Emacs, OpenSSH server and Tailscale |
| NexOS Desktop Nes Flavor | NexOS Desktop plus terminal Emacs, OpenSSH server and Tailscale from Server Nes Flavor |

Both desktop flavors use **Breeze Dark** by default on the live desktop and in disk installations. Theme selections made in System Settings take precedence.

Both desktop flavors disable Plasma animations by default. Mice and touchpads default to natural scrolling and a pointer speed of `0.4` on the libinput scale of −1 to 1. Both Nes flavors default to US Dvorak with Caps Lock mapped to Control. Existing per-device, user and machine settings take precedence over the flavor defaults.

Firefox on both desktop flavors ships with sponsored suggestions disabled and uBlock Origin installed. Users can manage the extension in Firefox's Add-ons Manager.

Both Nes flavors include OpenCode (`opencode`) and OpenAI Codex (`codex`). For OpenCode checks in QEMU/KVM, use `-cpu host` on an AVX2-capable host. OpenCode failed with an illegal instruction under QEMU's `qemu64` model during verification.

All four flavors use Zsh as the default login shell in live and installed sessions. NexOS supplies its startup configuration automatically, so the first interactive shell does not ask users to generate a Zsh configuration. A shell set for an account in the NixOS configuration takes precedence.

Both Nes flavors include Bat, Delta, direnv, eza, fd, fzf, Lazygit, ripgrep, Starship and Zoxide. Desktop Nes also includes KeePassXC.

To build an image for just one flavor, pass its name to the build script.

```bash
./build-iso.sh server       # result-server/iso/
./build-iso.sh desktop      # result-desktop/iso/
./build-iso.sh server-nes   # result-server-nes/iso/
./build-iso.sh desktop-nes  # result-desktop-nes/iso/
```

Running `./build-iso.sh` without arguments builds NexOS Server in `result/iso/`. Boot an image in a VM with QEMU and access to `/dev/kvm`. The first command opens the unified installer boot menu. Select **NexOS Desktop** to try the live desktop.

```bash
qemu-system-x86_64 -enable-kvm -smp 2 -m 4096 -nic none -vga std -cdrom result-installer/iso/*.iso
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

### Time zone settings

Both desktop installers save the chosen zone as `nexos.initialTimeZone`, a seed
rather than a permanent lock. Open **System Settings → Date & Time** to change
it later; the chosen zone is retained across normal boots and updates. An
administrator may still declare `time.timeZone` for a deliberately fixed host.

For a desktop installed before this change, first install the new stable release:

```bash
sudo update-nexos
sudo nexos-system-backup save
sudoedit /etc/nixos/configuration.nix
```

Replace the installer-generated `time.timeZone = "…";` declaration with
`nexos.initialTimeZone = "…";`, retaining its exact zone. If it was a custom or
intentionally fixed configuration, do not change it implicitly. For an older
restored installation, make the equivalent change only in the generated
`recovery-settings.nix` (replace `time.timeZone = preferences.timeZone;` with
`nexos.initialTimeZone = preferences.timeZone;`). Apply and verify:

```bash
sudo nixos-rebuild switch --flake path:/etc/nixos#nexos
timedatectl status
```

Now change the zone using Date & Time and verify it again. A normal stable
update intentionally changes only the release lock, so an existing explicit
administrator configuration is never silently rewritten. If the rebuild fails,
restore the verified system backup; do not remove `/etc/localtime` or bypass
backup checks.


### NVIDIA graphics

The guided Desktop and Desktop Nes installations select a driver for supported
NVIDIA graphics before the first reboot. NexOS matches the local PCI device and
subsystem IDs against the driver versions pinned in the release. It uses the
current open kernel modules for supported modern GPUs and the 580-series
proprietary modules for supported older GPUs. Recognized Intel or AMD hybrid
laptops with an integrated boot GPU use PRIME render offload for either
supported driver branch. Automatic selection does not explicitly enable extra power
management options. Explicit graphics settings, custom flake layouts and
hardware outside the supported combinations keep their existing configuration.
The selected modules still use NVIDIA's proprietary userspace.
[NVIDIA driver options in NixOS](https://wiki.nixos.org/wiki/NVIDIA)

If the USB cannot reach the graphical installer, try **Options → No
modesetting** or **Options → Disable display-manager** to diagnose the live
boot. Driver selection runs when installing onto the disk.

### Recover this computer from an external backup

On the live desktop, open **Restore NexOS**. On the console, run `sudo restore-nexos`. Connect the encrypted backup, choose the computer and date, and review the flavor and contents before selecting a destination disk. The restore wizard verifies the selected point before asking for permission to erase the disk. See [Backups and recovery](BACKUPS.md#recover-on-a-replacement-computer) for the coverage and credentials.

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

The [ISO build and boot tests](../evidence/iso-smoke.md) record the tested editions and their SHA-256 digests.

## Update an installed edition

### Switch flavors

On an installed desktop with NexOS updates enabled, open **System Settings → NexOS** or search for **Flavor**. Select **NexOS Desktop Nes Flavor**, click **Apply**, authenticate as an administrator, and restart when prompted. If your two computers already take automatic NexOS updates, the first release containing the picker delivers it to both. On a server, run `sudo nexos-flavor` for the same choices.

A flavor switch builds the next boot generation using the computer’s existing NixOS configuration. Bundled apps and services follow the flavor. Machine-specific packages, per-user installs, files and preferences remain in place. AppImage shortcuts remain available on the Plasma flavors while their original files are present.

If the new generation fails to boot, choose the previous generation from the boot menu. Run `sudo nexos-flavor` and choose the previous flavor to make it the persistent selection again.

### Set the Desktop Nes Flavor wallpaper

Download the [NexOS wallpaper](../assets/wallpapers/nexos.png) and select it with **Add Image** in Plasma’s desktop wallpaper settings. To use it as the shared Desktop Nes Flavor default, set `nexos.wallpaper = ../assets/wallpapers/nexos.png;` in [the Desktop Nes profile](../profiles/desktop-nes.nix) and include the change in a release. Plasma uses the image with Breeze Dark and keeps custom wallpaper selections.

Add shared Nes packages and settings in [the Server Nes profile](../profiles/server-nes.nix). Both Nes flavors use this profile.

### Nes dotfiles

Server Nes and Desktop Nes automatically install the public [Nes dotfiles](https://github.com/robotmindio/nes-dotfiles) in `/etc/nexos/dotfiles` and link the bundle at `~/.config/nes-dotfiles` at user-session startup. Zsh loads shared aliases, tool integrations and the Starship fallback even for accounts with no personal startup files. Git and Emacs load shared settings before each account’s own configuration. Existing personal configuration takes precedence; no manual setup is required.

Local terminal Emacs sessions connect `C-y` (paste) and `M-w` / `C-w` (copy / cut) to the system clipboard on Wayland or X11. Headless, batch, daemon and SSH sessions keep their own kill ring; the terminal emulator’s paste shortcut (usually `Ctrl+Shift+V`) remains available when connected over SSH.

In Zsh, type the beginning of a command and press ↑ or ↓ to move through matching history entries. With an empty prompt, the arrows browse the full history. Key bindings in your `~/.zshrc` take precedence.

The Git ignore file is linked at `~/.config/git/ignore` if that path is absent. SSH defaults (`ssh/config`), Leiningen profile (`lein/profiles.clj`), and Emacs user service (`systemd/emacs.service`) are included in the installed bundle for optional activation. See the [bundle setup instructions](https://github.com/robotmindio/nes-dotfiles/blob/main/README.md) to enable them for an account.

The shared working guide is at `/etc/nexos/dotfiles/AGENTS.md`. When the user session starts, NexOS links it from the default Codex path `~/.codex/AGENTS.md` and OpenCode path `~/.config/opencode/AGENTS.md` where those files are absent. Existing account files take precedence. Accounts with custom configuration directories can link to the same shared guide from those directories. Put project-specific guidance in the repository's `AGENTS.md`. [OpenCode instructions](https://opencode.ai/docs/instructions/)

### Connect to a Nes machine over SSH

Both Nes flavors start `sshd.service` at boot. Connect with `ssh your-user@machine-address` using an account on that machine. The default SSH port is TCP 22.

### Connect a Nes machine to Tailscale

Both Nes flavors include the Tailscale command and start its service at boot. Run `sudo tailscale up` and open the link it prints to sign in and join your Tailscale network. Check the connection with `tailscale status`. [Tailscale Linux guide](https://tailscale.com/docs/install/linux)

### Automatic updates

Systems installed by either guided installer or the unattended VM launcher track the NexOS `stable` channel. The updater checks for a published release and applies it using the machine’s selected flavor. The timer schedules a check five minutes after boot plus hourly checks, with a randomized delay of up to ten minutes. The updater records the release in `/etc/nixos/flake.lock` after the new generation activates successfully.

On a managed desktop, open **System Settings → NexOS** to see the installed release, current activity, time in the current phase, total elapsed time, and any restart prompt. The last completed check and result are displayed separately from a running check. Failed checks include the phase, exit code and a short explanation. **Check now** runs the same updater as the automatic timer; terminal-started updates also appear in the panel.

Run these commands in Konsole or a terminal on the NexOS machine.

| To see or do this | Command |
| --- | --- |
| Last and next scheduled check | `systemctl list-timers update-nexos.timer` |
| Current service status | `systemctl status update-nexos.service` |
| Recent update results | `sudo journalctl -u update-nexos.service -n 30 --no-pager` |
| Check and apply an update now | `sudo systemctl start update-nexos.service` |
| Watch update output live | `sudo journalctl -fu update-nexos.service` |

Run `sudo update-nexos` for an immediate check with output in your terminal. In the output, **NexOS is current** means the machine already has the published release. **NexOS activated** followed by a commit means the update succeeded. If a flavor change is waiting for a restart, boot into the selected flavor first.

The command announces each phase and repeats its activity with elapsed time every ten seconds while a command is running. If another update, backup or flavor change holds the shared lock, it reports the wait before blocking; a lock-holder PID is included when available. The wait has no arbitrary timeout because another operation may still be applying system changes. Nix download and build output remains visible in the terminal or service journal. The panel refreshes activity every two seconds and uses an indeterminate progress bar, since Nix does not provide a reliable overall percentage.

Scheduled system configuration scans are opportunistic. An update, flavor change, or explicit system backup holds the shared lock until its transaction finishes. If a scheduled scan encounters the lock, it logs that it was deferred without writing backup state and the existing 15-minute timer retries after the unit becomes inactive. The update's verified pre-change backup and post-change recording remain mandatory; a real scan/backup error is not a successful deferral. During configuration activation the scheduled unit does not make system startup wait for its scan to complete.

These progress details require the updated updater and Settings panel. An already-running older updater keeps its previous output behavior until it finishes; an older service without progress metadata is identified as running without detailed progress. Reopen System Settings after installing this release to load the new panel.

Open **System Settings → NexOS → Backups** to see saved configuration versions, restore a retained system generation, or move your personal setup to another installed computer. [Backups and recovery](BACKUPS.md)

On an enrolled Desktop or Desktop Nes installation, the first update installs
the new updater. Its next check with the same release can prepare a separate
NVIDIA boot generation. Restart to load the selected driver. If the new
generation has display problems, boot the previous generation and restore its
configuration through **System Backups**. The attempted migration stays on hold
for that release.

### Update release packages

Maintainers can update the package sources from a repository checkout on Linux:

```bash
./actualizar_nexos.sh
```

The command takes no arguments. It requires Nix, network access and GitHub
credentials with permission to push to this repository. The launcher provides
Python and Git from the checkout's locked Nixpkgs input. No additional GitHub
API login is required for the public repository's verification results.

The updater fetches `origin/stable` and prepares a separate worktree, preserving
the original checkout and its local edits. It refreshes all flake inputs, uses
`nixos-unstable` as the Nixpkgs source, and updates the uBlock Origin and bundled
Nes dotfiles pins where configured. These are the versions available from those
sources; individual upstream projects may have newer releases. The NexOS Git
release branch remains `stable`, and `system.stateVersion` stays unchanged.

It validates the NVIDIA catalog, evaluates the flake without building it,
runs the existing tests and fast-forwards the candidate to `stable`. Standard
free GitHub-hosted runners then prepare Cachix and independently verify a cold
download with builds disabled. The command waits for those two jobs to finish
successfully for the exact published commit; it does not compile downstream cache outputs locally
or need a Cachix token. This direct publication mode assumes a development
fleet: until the cache workflow is successful, a client may still need to
compile missing packages locally. Wait for the confirmation before updating
the test machine. With unchanged pins the script makes no new commit or build.
Use [the ISO build script](#build-and-boot-the-live-isos) for new installer images.

If a step fails, the candidate is retained. Run `git pull` in the stable
checkout and then run the same command again. If remote stable has changed,
the updater archives the previous state and prepares a fresh candidate from
the new stable commit, preserving the previous worktree and any local edits.
If stable is unchanged, it resumes the retained candidate. An NVIDIA catalog
mismatch requires updating the supported PCI IDs from the corresponding driver
sources; changing only the catalog version labels is insufficient. If a push
is rejected because stable advanced, retry the same command to rebuild and
validate against stable; the updater never force-pushes. If the push succeeded
but waiting for Actions was interrupted, run the command again to resume
waiting for that exact stable commit without pushing or downloading again.

### Package reuse and optional release cache

NexOS uses the locked Nixpkgs binary cache where possible. The global zshenv
supplies a missing first-shell file before Zsh's new-user check, preserving
existing startup files instead of rebuilding Zsh. Firefox's distribution
add-on is a small wrapper around upstream firefox-unwrapped, not a browser
source build; keep this behavior so uBlock is available offline and can be
disabled or removed. Do not replace it with a forcing enterprise policy.

Stock KWin does not honor the configured pointer acceleration in its default
getter or fallback string (see the negative and positive Wayland device
evidence in [iso-smoke.md](../evidence/iso-smoke.md)). The small downstream
patch is required for 0.4 defaults and user override precedence. Prefer
upstream once the same behavior is independently verified. Until then, the
optional managed cache prebuilds the patched KWin runtime targets for both
desktop editions. Other downstream outputs are enumerated explicitly by the
flake's `cache-*` packages. In particular, the pinned Python 3.14.11 docs
require the doc-only upstream workaround from Nixpkgs
[#607275](https://github.com/NixOS/nixpkgs/pull/607275); publish that exact
output too, only while the local workaround is active. The interpreter is
unchanged and upstream paths remain reusable from cache.nixos.org.

The public managed-signing cache is `https://robotmindio-nexos.cachix.org`,
with cache.nixos.org as upstream and its public key in `release-cache.json`.
The scoped read/write token lives in the GitHub Actions environment
`nexos-release-cache`, never Git or client configuration. The publisher first
checks the signatures for the exact locked downstream outputs and skips compilation
and upload for already available outputs, even when authenticated. It builds
only missing paths (deduplicating identical editions), uses both caches as
substituters, publishes and verifies signatures. A separate fresh runner
substitutes every declared output with builds disabled, without write credentials.

The workflow runs only on pushes to `stable`, not on a schedule. It first
checks the exact downstream outputs, compiles only missing paths, and checks an
independent client download. The package updater checks the exact stable SHA,
workflow identity and both successful jobs. A failed cache run is reported as
a published development release with a cache not yet confirmed, not as success.
No signing token is passed through the local maintainer script or the client.

First activation adds the public cache and trust key to enrolled clients;
subsequent updates can substitute the cached paths. No credentials are installed
on clients, official NixOS cache and signature checking remain enabled. Build
only these public repository targets, never an arbitrary machine's closure.
Test a cold client update, speed/default, hotplug, user overrides, and rollback
before claiming fleet-wide acceptance. If retaining releases, check compressed
unique missing upstream bytes and use an appropriate retention policy. No
hardware-specific proprietary drivers are uploaded by this workflow.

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
