# Live ISO smoke test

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

The disk tests used the [README recipe](../README.md#install-an-edition-to-disk), ext4, BIOS GRUB and a test user. The initial console install hit a disabled flakes feature when `nixos-install` used the default Nixpkgs lookup. Passing the bundled channel explicitly with `-I` resolved the error and was used for both successful installs.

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
