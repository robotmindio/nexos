# NexOS

NexOS is a Linux desktop for everyday PCs, built on NixOS and KDE Plasma. The preview targets 64-bit Intel and AMD computers.

## Try it

Build the preview on a Linux PC with Nix. Boot it from USB or in a VM to try the desktop before installing. [Build and boot the preview](docs/INSTALL.md#build-and-boot-the-live-isos)

## After installing

[Optional local incident collection](docs/INCIDENTS.md) records bounded, sanitized summaries on the installed machine without sending telemetry.

The guided installer enables automatic updates. If an update prevents startup, you can select an earlier system version from the boot menu. [Installation and updates](docs/INSTALL.md)

## Maintainer updates

From a repository checkout, run `./actualizar_nexos.sh` to prepare and validate package updates, push to `stable` and await cache publication on free GitHub-hosted runners. Requires Nix and GitHub write access; no arguments or local compiler/cache token are needed. [Package update workflow](docs/INSTALL.md#update-release-packages)

[Roadmap](docs/VISION.md) · [Contributing](AGENTS.md)
