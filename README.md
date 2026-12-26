# NexOS

NexOS is a Linux desktop for everyday PCs, built on NixOS and KDE Plasma. The preview targets 64-bit Intel and AMD computers.

## Try it

Build the preview on a Linux PC with Nix. Boot it from USB or in a VM to try the desktop before installing. [Build and boot the preview](docs/INSTALL.md#build-and-boot-the-live-isos)

## After installing

The guided installer enables automatic updates. If an update prevents startup, you can select an earlier system version from the boot menu. [Installation and updates](docs/INSTALL.md)

## Maintainer updates

From a repository checkout, run `./actualizar_nexos.sh` to prepare, check and publish package updates (including prebuilding signed binaries when the release cache is configured) to `stable`. Requires Nix and GitHub write access; no arguments or separate download are needed. [Package update workflow](docs/INSTALL.md#update-release-packages)

[Roadmap](docs/VISION.md) · [Contributing](AGENTS.md)
