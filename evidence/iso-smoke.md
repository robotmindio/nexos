# Live ISO smoke test

## NEX-015 — OpenCode and Codex on clean Nes installations

Built both standalone Nes ISOs from `81f67ab9ba63af749f0af328033e7c7841555eca` with pinned Nixpkgs `0dc498bfe49baeb18b0f9891e800b53bb2603193`. Tested on December 22, 2026 in BIOS-mode x86_64 QEMU 8.2.2 with KVM, `-cpu host` on an AMD Ryzen 7 5800H, two vCPUs, networking disabled, and 2 GiB RAM for Server Nes or 3 GiB for Desktop Nes.

For each ISO, booted its live system and used `nixos-install --system` with the corresponding installed system closure embedded in the media. The installer wrote each system to a separate blank 24 GiB QCOW2 disk on VirtIO. Each disk then booted through GRUB on AHCI with the ISO detached and the installed ext4 root mounted by label. A serial shell on the disposable guest verified the running system closure and `/etc/nexos-release`, then ran `command -v` and `--version` for both programs as an unprivileged user. Both commands resolved under `/run/current-system/sw/bin` and exited zero on each edition.

| Flavor | ISO bytes | ISO SHA-256 | OpenCode | Codex |
| --- | ---: | --- | --- | --- |
| Server Nes | 2,504,294,400 | `7e2c6d2f2d9db35e2649690db4eab8157311130e162b1d37a6688911236ffc15` | `1.19.3` | `0.146.0` |
| Desktop Nes | 4,912,717,824 | `2c3c079464277e88df9cbfb078780c62982b7400223b4778ba621adf7e2eef9c` | `1.19.3` | `0.146.0` |

On a separate boot of the same Server Nes installation with the generic QEMU CPU (`qemu64`), OpenCode exited 132 and Codex exited zero. The successful runs exposed AVX2, AVX, SSE4.2 and POPCNT. Nix evaluation also confirmed the two packages are scoped to the Nes flavors. The specification validator passed and the Python suite reported 62 cases with five skips.

## Unified installer USB

Verified the unified installer output of `6af00b82af7805e88fe0de41315c5e3505e61f04` with pinned Nixpkgs `0dc498bfe49baeb18b0f9891e800b53bb2603193`. The 4,382,429,184-byte ISO has SHA-256 `46f9f61392d1bde8d3ab6e6fe1585ca2284ad412058be6bb2fb0e0ce070c1676`. The final revision evaluated to the exact built output. `xorriso` reported hybrid MBR and GPT partition records, BIOS and UEFI boot entries, and one Nix store SquashFS. The BIOS and UEFI menus both offered all four flavors.

Two independent verifiers booted the same ISO as read-only USB mass storage in x86_64 QEMU 8.2.2 with KVM. Each flavor installed through its guided installer onto a separate blank 20 GiB virtio disk and booted with the ISO detached. Each installed test account authenticated, and the guest reported the selected flavor and an active update timer. Both Server installers offered only the target disk. Cancelling at disk confirmation left that target unpartitioned before the confirmed installation.

| Flavor | Firmware | Installer | Update trigger |
| --- | --- | --- | --- |
| Server | BIOS | Guided console | systemd timer with a shortened test delay |
| Desktop | UEFI | Calamares | Packaged systemd service |
| Server Nes Flavor | UEFI | Guided console | Packaged systemd service |
| Desktop Nes Flavor | BIOS | Calamares | Packaged systemd service |

The initial installs resolved NexOS `stable` to `80453fbe152575b14a2e22be43ab3980f2faad5b`. After `stable` advanced to `6af00b82af7805e88fe0de41315c5e3505e61f04`, all four guests activated the published release and wrote that revision to their lock files while retaining their selected flavors and enabled timers. The standard Server's timer recorded an actual trigger. The test removed the runtime delay override and verified the hourly schedule. Both Servers retained a local test file across the update.

The Desktop Nes BIOS guest showed a black framebuffer with QEMU's virtio VGA device after installed GRUB. Changing the test VM to standard VGA exposed the expected Plasma login screen without guest edits. After the update, the installed account authenticated on each desktop and opened Konsole in a Plasma 6.6.6 Wayland session. Both desktops rebooted with the updated lock, the graphical target and the update timer active.

The 27 Python tests, specification validator, Bash syntax check and `nix flake check --no-build` passed.

## Installed desktop rollout

The Desktop ISO built from `a9ee82ccfe5267a0f20c6d5edec3fb0908e37acb` has SHA-256 `3d3a5fd52b55b0bfcbc2a496836d8206a94fba24a0215dbc3584efcd935aba22`. The published flake at `a3b5263a6314e3715679f9daf1ed6281466220d1` resolves to the same ISO output. The unattended installer installed that revision on a blank QEMU disk. The disk booted with the update timer enabled, Plasma animations set to `0`, pointer speed set to `0.4` and the Firefox sponsorship policy present.

A separate installed Desktop VM ran the real `update-nexos` command from `da0b07d444fb562b09e5ea349d4852b721f2b6e8`. The updater fetched and activated `a9ee82ccfe5267a0f20c6d5edec3fb0908e37acb`. It preserved an existing user preference file and rebooted with animations disabled. The test imported the prebuilt KWin package from a read-only virtual block device before checking for updates. An earlier import attempt through QEMU firmware configuration was stopped because that transport was too slow.

The Desktop Nes preferences candidate booted from an ISO with SHA-256 `8532ff2bdcdb49597278fb756632fb3554cf99e00f7bb59809f8ecc76`. The live console mapped Caps Lock to Control, locale1 reported US Dvorak with `ctrl:nocaps`, and the bundled Calamares keyboard module used locale1 for its initial selection.

## Desktop update controls

A Desktop guest opened **System Settings → NexOS** and displayed its installed release, the last check timestamp and the result of a real check against `stable`. **Check now** opened the dedicated administrator authentication prompt. Cancelling kept the previous check timestamp. Authenticating started `update-nexos.service` and advanced the displayed timestamp when the service completed. The panel retained the restart prompt when the next boot generation selected Desktop Nes. An invalid flake caused a failed check and left the lock file byte-identical. The kernel restart notice was checked against the booted/current kernel paths without changing kernels in the guest.

## Desktop Firefox defaults

Evaluated the live and installed configuration for all four flavors. Both desktops include the Firefox policies and the bundled uBlock Origin extension. The Server flavors evaluate Firefox as disabled. In a NexOS Desktop QEMU/KVM guest without a NIC, Firefox 160.0.1 reported sponsored shortcuts, stories and address-bar suggestions disabled on a new profile. Signed uBlock Origin 1.77.4 installed and was active at first launch. Disabling and removing it persisted across browser restarts.

## Breeze Dark default

Booted the Desktop and Desktop Nes release configurations in QEMU 10.2.4 with KVM and fresh disks. Both Plasma sessions loaded the `org.kde.breezedark.desktop` global theme, the `BreezeDark` color scheme, the `Breeze` widget style and the `org.kde.breeze` window decoration. Both guests reported an active `update-nexos.timer`. `nix flake check --no-build` and the 27 repository tests passed.

Evaluated both live and installed Desktop flavors with `org.kde.breezedark.desktop` as the default global theme. The two Server flavors evaluated without a Plasma theme. `nix flake check --no-build` passed.

A Desktop Nes VM booted with Klassy Kite Light on the old configuration. The same disk booted with the new configuration and Plasma loaded the `BreezeDark` color scheme, the `Breeze` widget style and the `org.kde.breeze` window decoration. The test user's home file persisted. Selecting Breeze Twilight through Plasma's theme tool and restarting preserved that selection. A separate guest with `nexos.wallpaper` set showed the supplied NexOS image with Breeze Dark. The guests used QEMU 10.2.4 with KVM and the patched KWin wrapper in a stock Plasma session.

## Desktop and Nes defaults

The release configuration replaces only the KWin package used by the Wayland session at the top of the KDE package set. The Desktop and Desktop Nes guests both ran the patched compositor and reported animation duration factor `0`, natural scrolling, and default and active pointer speed `0.4` on synthetic mice and touchpads. A per-device switch to `-0.2` took precedence over the system default. The Desktop Nes guest also reported English (Dvorak) and the console mapped Caps Lock to Control. The VM builds reused the other Plasma packages.

Evaluated the four installed flavors at base `009500e` with the local settings changes and pinned Nixpkgs `0dc498bfe49baeb18b0f9891e800b53bb2603193`. Both Nes flavors include terminal Emacs. Every managed flavor enables the hourly NexOS update timer. A host with an explicit French console keymap retained that keymap when evaluated with Desktop Nes.

A Desktop Nes guest running QEMU 10.2.4 with KVM and no NIC reported **English (Dvorak)** through KWin. The keymap returned by `xkbcli dump-keymap-wayland` mapped `<AD01>` to `apostrophe` and `<CAPS>` to `Control_L`. The active virtual console mapped keycode 16 to apostrophe and keycode 58 to Control. Plasma read `AnimationDurationFactor=0`. The guest reported GNU Emacs 30.2 and an active `update-nexos.timer`. KWin recognized the synthetic relative mouse and touchpad and reported natural scrolling enabled on both. Stock KWin 6.6.6 reported speed `0` on both despite the configured `0.4`, which led to the downstream defaults patch. The pinned KWin header defines the range as −1 to 1.

The pointer test used the exact patched KWin package from the Desktop profile through the NixOS Wayland wrapper in a Desktop Nes guest. The running process resolved to `/nix/store/7x8894risdmgbx1223jivdfjpb8424rx-kwin-6.6.6/bin/.kwin_wayland-wrapped`. Both devices reported D-Bus `defaultPointerAcceleration=0.4`, `pointerAcceleration=0.4` and `naturalScroll=true`. After setting the speed to `-0.2` and rebooting, both devices kept `-0.2` as their active value and `0.4` as their default. The fixture used the rest of the stock Plasma packages. `nix flake check --no-build` evaluated the full profiles and live images. The full build was stopped during the downstream `plasma-workspace` rebuild after the targeted KWin test passed.

The Desktop Nes Calamares extension built with `useLocale1: true` and `guessLayout: false`. The evaluated live image supplies `us(dvorak)` and `ctrl:nocaps` to locale1. The Nes profile derives its default virtual console map from the keyboard selection recorded by the installer.

The [NexOS wallpaper](../assets/wallpapers/nexos.png) was generated with ImageGen, saved as a 1672 × 941 RGB PNG and checked visually. Its SHA-256 is `3c037b0867b25b15e5bdce4a06f0b30e1643c2a19f3b70944b2db79cebdf7576`.

> Create an original landscape 16:9 desktop wallpaper for NexOS. Quiet layered mountain ridgelines in midnight blue and muted teal, with a subtle warm glow at the distant horizon. Clean silhouettes, softly textured surfaces, and broad low-detail areas where desktop icons remain legible. Edge-to-edge composition. No text, logo, watermark, UI, or borders.

## Tailscale in Nes flavors

With the shared Nes profile change and pinned Nixpkgs `0dc498bfe49baeb18b0f9891e800b53bb2603193`, evaluated all four installed and live configurations. Both Nes flavors include the Tailscale CLI and enable its service by default. The two standard configurations evaluate the service as disabled.

Booted the installed Server Nes configuration in QEMU 10.2.4 with KVM, two vCPUs, 1536 MiB RAM and no NIC. `systemctl is-active tailscaled.service` returned `active`, `tailscale version` reported `1.104.5`, and `tailscale status --json` reported `NeedsLogin`. `systemctl list-timers --no-pager update-nexos.timer` showed the scheduled check and `systemctl show update-nexos.service -p Type` returned `oneshot`. The ISO digests in the next section refer to the preceding build.

## Server, Desktop and Nes flavors

Evaluated all four live and installed configurations with Nixpkgs `0dc498bfe49baeb18b0f9891e800b53bb2603193`. The Server configurations are headless and the Desktop configurations enable Plasma. In the installed configurations, the package list of each Nes flavor adds only `emacs-nox` to its corresponding standard flavor. Both Desktop configurations use the standard Plasma wallpaper defaults.

Built the following images with `./build-iso.sh server-nes` and `./build-iso.sh desktop-nes` from `vm-launcher` at `cc964e19c6baf2dfafc793e4c2ef4bff9b3e10d1` with the flavor changes. Booted both under QEMU 8.2.2 BIOS with KVM, two vCPUs and no disk or NIC. Both reported their new names and ran GNU Emacs 30.2 in batch mode. Server Nes Flavor booted headless and Desktop Nes Flavor exposed the Plasma shell.

| ISO | SHA-256 |
| --- | --- |
| NexOS Server Nes Flavor | `e0894e3cea5d3085216a8a0a88f0261be63f6ff69df4f32e03d602ef008a9784` |
| NexOS Desktop Nes Flavor | `b9a9e1af029cafdd4b04dbfcb151bf32b752572d7e2f8c476da9ce5677c377ab` |

An installed QEMU 10.2.4 guest started with the legacy `nexos.nixosModules.plasma` import and reported NexOS Desktop. The chooser displayed all four new names. The first switch attempt exceeded the 240-second test watchdog during cold Nix evaluation while the desktop ISO was building. A retry with `nexos-flavor desktop-nes` prepared the next generation. The same disk booted as NexOS Desktop Nes Flavor with the fixture's home file, Plasma, the KDE settings module and Emacs 30.2. The installed fixture used QEMU direct kernel boot with an external boot hook.

The code diff from the base revision, as produced by `git diff --binary -- .gitignore build-iso.sh flake.nix nexos.nix profiles scripts`, has SHA-256 `621febd1fc24a22977263dd73d0de2e79c7b700ff89c9a172d97e7b60178f445`.

## Initial flavor picker

Built with `./build-iso.sh personal-server` and `./build-iso.sh personal-workstation` from `vm-launcher` at `cc964e19c6baf2dfafc793e4c2ef4bff9b3e10d1` with the personal flavor patch and Nixpkgs `0dc498bfe49baeb18b0f9891e800b53bb2603193`. Booted both in BIOS-mode QEMU 8.2.2 with KVM, two vCPUs, no disk and no NIC. Personal Server used 1536 MiB, reported its flavor, ran Git 2.54.0 and lacked the Plasma shell executable. Personal Workstation used 3584 MiB, reported its flavor, ran Git 2.54.0 and exposed both the Plasma shell and the bundled wallpaper file.

| ISO | SHA-256 |
| --- | --- |
| Personal Server | `bb8ac8b51a3a6ec633ae5e1b0ad8161633a888b3a01ad567214b3b6a7d5bd58b` |
| Personal Workstation | `e862040392600854bb5f4e99026220cb9fd19f25aad8aba0351c9b2f1e7be095` |

Opened the NexOS page through Plasma System Settings in an installed QEMU 10.2.4 guest. The packaged `nexos-flavor` command staged and selected Personal Workstation from a Plasma installation, then Personal Server from the same disk. The test used both guided-install and VM-launcher flake layouts. The running system stayed on its original flavor until shutdown. Both subsequent boots reported the requested flavor. The test account kept a home file, a user-installed Git profile, a separately configured Hello package and its custom Plasma wallpaper selection. Personal Server booted without the Plasma shell. The command rejected a non-root caller and an invalid flavor, and the invalid request left the installed flake byte for byte unchanged.

Searching for **flavor** found the NexOS page in System Settings. Selecting **Plasma** and pressing **Apply** prompted for administrator authentication. Cancelling kept Apply available for a retry. Authenticating saved the Plasma module selection and prepared the Plasma boot generation. The page prompted for a restart. The test prompted a change to the authorization failure message, and the revised KDE module built successfully.

The installed fixture used an external boot hook and QEMU direct kernel boot. The first workstation ISO assembly ran out of disk space while building a separate full-disk VM image. Cancelling that fixture build and switching to a guest with a host-backed Nix store freed space for the successful ISO retry.

The final code diff from the base revision, as produced by `git diff --binary -- .gitignore build-iso.sh flake.nix nexos.nix profiles scripts`, has SHA-256 `5e4ac63806ae2a37bcc6d98fd8b2d2edaa83f03560fdb418a25d2776624ac4cb`.

## Plasma AppImage actions

Built the Plasma ISO from `3063235`. ISO SHA-256 is `07a3b1a733d49254761f11c70527373aca2eb91dad5d3591f8c644c4128f82e7`.

An offscreen Qt test used the pinned KDE KIO file-action API to load both Dolphin actions for one AppImage. The actions were hidden for a text file and for a multiple-file selection. Triggering Run dispatched to the packaged helper. The development host denied bubblewrap's user namespace, so execution was verified on the rebuilt ISO under QEMU/KVM.

The guest ran a non-executable type 2 fixture whose filename contained spaces, quotes, a percent sign, a dollar sign, and Unicode. With controlled responses to the name dialog, cancelling created no entry and repeated registration left one entry. Launching that desktop entry executed the original AppImage, and a file with an AppImage extension but an invalid header was rejected. `desktop-file-validate` accepted the generated entry.

## ISO boot menus and live Wi-Fi

Built both ISOs from `91ccffd` with the pinned Nixpkgs revision. In QEMU 8.2.2 with KVM, Console rendered the BIOS menu at 800 × 600 and Plasma rendered the UEFI menu at 1920 × 1200. Both guests continued into their live sessions. An earlier UEFI build printed the countdown token literally. The tested build showed the **Enter to boot** hint.

| Edition | ISO SHA-256 |
| --- | --- |
| Console | `e470f5008c037d9acd35588ab3ab8f91bc8c399d17fb8500b8fc36785cb5be9b` |
| Plasma | `ea6d91d7b767b98dec1edf8e3583d5e8f15deed8aa6aa1738f042a5a3d3c4978` |

In the Plasma live guest, KWallet reported disabled and NetworkManager allowed the live user to create system connections. The Plasma network applet's handler submitted one password to a WPA2 access point over `mac80211_hwsim`. The supplicant reached `completed` and NetworkManager recorded `psk-flags=0`. The fixture tested wireless authentication and ended while NetworkManager was acquiring an IP address.

## Guided ISO installers

Built the Console ISO from `0ba288b`. The Plasma ISO built from `ec3bb9e` matched the Plasma output evaluated after the Console fixes.

| Edition | ISO SHA-256 |
| --- | --- |
| Console | `8b7161b6cb4da10b5d117f262af5b9a9445f5ab47418f9b48044fff25c6feb04` |
| Plasma | `82bdf3e8e50fd4c102e773921489f5b9775fdd64dfd963d7f579342cc8821b1a` |

Under QEMU 8.2.2 and KVM, the Plasma ISO opened Calamares automatically at 1920 × 1080. The desktop showed the **Install NexOS** shortcut and the wizard showed the language, location, keyboard, user, disk, summary, installation, and finish steps. The graphical test stopped at the welcome screen.

On the Console ISO, cancelling at the erase confirmation left a new QCOW2 without allocated guest data. Earlier BIOS and UEFI runs showed that the pinned `lsblk` rejected combining raw and list output. The next UEFI run reached the mount and selected the wrong filesystem type for the ext4 partition. The final installer specifies the filesystem types when mounting.

The final Console ISO installed NexOS on a new 20 GiB QCOW2 in BIOS mode. The UEFI test ran the final Console script on the preceding Console ISO with the same runtime dependencies and a separate 20 GiB QCOW2. Both systems booted from their new disks with the ISO detached, and the test account authenticated. In both systems, `update-nexos.timer` was active, `appimage-run` was available, and `/etc/nixos/flake.lock` was present.

## AppImage support in the base profile

Built both editions from commit `04669cd`, which enables `appimage-run` in `nexos.nix`.

| Edition | ISO SHA-256 |
| --- | --- |
| Console | `05eb36cdb9af4bc7666065ab306e1441ecdcd59233e486ab4c1a407a2c93888b` |
| Plasma | `a50a0a6049c064a7e2eb3a32c55674de16ae425c3aeb35371bf6507bcbbd175a` |

Each ISO booted in a separate headless QEMU 8.2.2 KVM guest with no NIC or disk. In both guests, `appimage-run` extracted and executed a local type 2 AppImage fixture. The bundled `/etc/nexos/install/nexos.nix` matched the base module in the checkout.

## AppImage support in the Plasma edition

Built the Plasma ISO from commit `b906f09` with `./build-iso.sh plasma`. Its SHA-256 is `58993c2b0e03979961dafc40f647395d5ad9ec888891e1f76698128ce35b8521`.

A fresh QEMU 8.2.2 KVM guest booted the ISO with standard VGA, no network, and no disk. `appimage-run` unpacked a local type 2 test fixture and ran its `AppRun` entry point. The bundled `/etc/nexos/install/plasma.nix` matched the source module byte for byte. Nix evaluation confirmed that the option is enabled for Plasma and disabled for Console.

## Stable channel updates

Enrolled the installed Plasma VM in `stable` at `3a9f9ae`. `sudo update-nexos` reported that the system was current. After advancing `stable` to `5a6020d`, the `update-nexos.timer` triggered the packaged service, which activated the new generation and recorded the new commit in `/etc/nixos/flake.lock`. The test shortened the timer delay with a runtime drop-in and removed it afterward. The shipped hourly timer was enabled and active after the test.

## Automated Plasma VM installation

Ran `./scripts/run-vm.sh install` on an empty 32 GiB QCOW2 using the Firefox ISO below. After the installer powered off, `./scripts/run-vm.sh start` booted the installed system from `/dev/vda1` under QEMU 8.2.2 and KVM, with BIOS and outbound NAT. The `nexos` account authenticated with the generated credential. The graphical target was active, the framebuffer was 1920 × 1080, and `firefox --version` reported `Mozilla Firefox 160.0.1`.

The installation locked NexOS at `dd4f4de` and followed its Nixpkgs revision. `nix flake update nexos --flake path:/etc/nixos` moved the lock to `1738235`, and `nixos-rebuild switch --flake path:/etc/nixos#nexos` completed on the installed VM. A concurrent launcher invocation refused to open the disk during installation. The first attempt hit a lock-file hash mismatch and left the target empty. The successful retry created the lock before invoking `nixos-install`.

## Firefox in the Plasma edition

Built the Plasma ISO with `./build-iso.sh plasma`. Its Nix store output matched the output evaluated from commit `0b76d4c`. The ISO SHA-256 is `64c7fa91133a7d65165022230eed8a646b672690bb9549335cd01416a2a9c797`.

A fresh QEMU 8.2.2 guest booted the ISO under KVM with BIOS, two virtual CPUs, 4096 MiB RAM, standard VGA, and no NIC or disk. From the guest serial shell, `firefox --version` returned `Mozilla Firefox 160.0.1`. The SHA-256 of `/etc/nexos/install/plasma.nix` matched the source module. The Console configuration evaluated `programs.firefox.enable` to `false`.

## Klassy and Opal Fruits

Built the Plasma ISO from the Nix configuration at commit `4baaee6bb8b8470693c925d65ff2170a4e26f9a4` on 2026-11-25 with Klassy `6.5.3`. The ISO SHA-256 is `e5c518358d78516bf554826182ab7b811d4e1b95f4eaa4dcad1f699367f34ddb`.

A fresh live session under QEMU/KVM selected Klassy Kite Light with the bottom panel. KWin read `org.kde.klassy`, the Opal Fruits button placement `MFS` and `HAI_X`, `StyleSuessigKite` and a corner radius of `5`. The session used the regenerated Klassy icons. KWin mapped `org.kde.klassy.so` and a Konsole window mapped `klassy6.so` during the test. The installation copy of `plasma.nix` matched the tested source byte for byte.

The first boot with only system-wide window defaults selected Breeze because Plasma initialized the session from its global theme. Selecting Klassy as the global theme resolved that priority conflict. The guest shut down at the end of the successful test.

## Console and Plasma editions

Built on 2026-11-25 from the Nix configuration at commit `c5ddf1cac31c4ee09affe82edee6db9aa1c16dff`. Both builds used Nixpkgs `0dc498bfe49baeb18b0f9891e800b53bb2603193`. The console build ran from a clean clone, and the Plasma derivation matched the derivation evaluated from that clone.

| Edition | Bytes | SHA-256 |
| --- | ---: | --- |
| Console | 1,538,981,888 | `c0cbc49db936d094bd995f0d9507e99d8342a15e95c0d072a9b8494dad014d55` |
| Plasma | 3,613,261,824 | `df979f6f93c37ef2a0c6a22e8df8a5b055b6a1cf50f3b4ddec53d87fac9ddcb2` |

Both ISOs booted under QEMU `8.2.2` with KVM, BIOS and no network or persistent disk, and both returned `git version 2.54.0`. The console guest had neither `kwin_wayland` nor `plasmashell`. The Plasma guest used virtio VGA and reported `active` for both `plasma-kwin_wayland.service` and `plasma-plasmashell.service`.

Both live images exposed `/etc/nexos/install/edition.nix`. The console file imported `./nexos.nix`. The Plasma file imported `./nexos.nix` and `./plasma.nix`. Both editions installed successfully to fresh virtual disks and booted without the ISO. Git 2.54.0 was available in both installed systems. The Plasma services were active on the Plasma installation, and the console installation lacked both desktop executables.

The disk tests used the [manual installation recipe](../docs/INSTALL.md#manual-installation), ext4, BIOS GRUB and a test user. The initial console install hit a disabled flakes feature when `nixos-install` used the default Nixpkgs lookup. Passing the bundled channel explicitly with `-I` resolved the error and was used for both successful installs.

## Original single-edition image

Built and booted on 2026-11-24 from source commit `6624b9b2460819090b4fd3f2146b7dfaab82cbda`. The baseline used a clean clone. The second clone changed only `networking.hostName` in `nexos.nix`. Both builds used Nixpkgs `0dc498bfe49baeb18b0f9891e800b53bb2603193` from `flake.lock`.

The `x86_64-linux` host ran Ubuntu 24.04.5 LTS, Linux `7.0.0-43-generic`, Nix `2.34.4` and QEMU `8.2.2`. Both guests ran NixOS `26.05.20261122.0dc498b (Yarara)` with Linux `6.18.64`. The guests used KVM, BIOS, two virtual CPUs and 2048 MiB RAM, with no NIC or persistent disk attached.

| `networking.hostName` | `hostname` in guest | `/etc/nexos-release` | ISO SHA-256 |
| --- | --- | --- | --- |
| `nexos` | `nexos` | `NAME=NexOS`, `HOSTNAME=nexos` | `0721ce67399fd3c937b3f8436de185a13674323d1eebdb5e7de36e229743266e` |
| `nexos-config-check` | `nexos-config-check` | `NAME=NexOS`, `HOSTNAME=nexos-config-check` | `60d7833b218c8b92ba13cad069dcd4bb674075381311fdaaa1e9d61dd8312b75` |

Both build commands exited with status `0`. Both guests reached the serial shell and reported `active` for `multi-user.target`. Each ISO was 1,498,152,960 bytes.

```bash
./build-iso.sh
sha256sum result/iso/*.iso
qemu-system-x86_64 -enable-kvm -smp 2 -m 2048 -nic none -cdrom result/iso/*.iso -nographic
```

In the guest, run `hostname`, `cat /etc/nexos-release`, `uname -r`, `nixos-version` and `systemctl is-active multi-user.target`. Change the hostname in `nexos.nix` and repeat the build and boot to check that the new value appears in the next guest.

P00 implementation and independent qualification remain pending.
