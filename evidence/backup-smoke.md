# NexOS backup smoke test

The backup release is `03bf3b52db8fc0e48cacd6555789eeeb8bf4e128`, with Nixpkgs pinned at `0dc498bfe49baeb18b0f9891e800b53bb2603193`.

## Configuration and boot recovery

An independent verifier booted an installed ext4 Desktop on x86_64 QEMU 8.2.2 with KVM and UEFI. The fixture used a disposable QCOW2 overlay over a previously verified `6af00b8` disk. It applied an earlier backup-aware revision from a local Git input and booted it. NexOS saved a paired restore point with the running and selected NixOS generations verified.

The verifier used `nexos-flavor desktop-nes` with the final revision as the local Git input. The operation saved a restore point, recorded its pending boot and built the selected generation. After reboot the guest reported Desktop Nes and loaded the configuration change used in the test. An invalid restore ID left the selected configuration in place. Restoring the verified Desktop point selected its generation, restored its lock file and held the newer revision.

The next reboot started Desktop from the saved system closure, with the original lock and a newer home file still present. The system scanner completed the pending restore and left the release held. An explicit `nexos-system-backup resume` cleared the hold.

## Personal backup and migration

In the installed Desktop VM, a changed KDE color scheme was saved by the packaged user service. The backup preview identified the changed KDE settings file. Restoring the earlier point restored its color scheme while preserving an unrelated document. A subsequent unchanged scan reported `changed: false`.

Three tests using the pinned Restic 0.18.1 exercised encrypted export and import into a different home, wallpaper and AppImage recovery, launcher regeneration, selected data recovery, missing repository handling and a read-only-state check of the unchanged scan. A separate real Nix profile test migrated a pinned `hello` installation into a different home with `jq` already installed and verified both remained available.

## Settings

The pinned KDE package was built and opened in native `kcmshell6` with controlled CLI fixtures. The verifier exercised the merged timeline, change preview, restore confirmation, cancelled restore, optional app installation, export and import. The password reached the CLI through stdin. The verifier loaded the release plugin with genuine QML cache files created by the pre-feature plugin and observed the new Backups page. The installed VM checks above exercised the real packaged backup commands and services.

The interface refinement in `688c77519e54a5b9fc42ae751c5d33d0fd64e952` was built and tested in Breeze Dark at 675 px and 420 px with controlled CLI fixtures. The verifier checked the direct settings backup, an unchanged save, recovery after an administrator helper failed to start, the selected import folder, and automatic review of the exact imported version. The restore confirmation preserved cancellation and optional app installation. Import opened the review without restoring.

An ext4 Desktop UEFI guest updated from public `03bf3b5` to `688c775` with the installed updater. Both previous backup IDs remained in the history. In the real KDE System Settings window the date-grouped history and one-click settings backup rendered, and the packaged personal tool reported that the settings were already backed up.

## Public stable updates

Two disposable overlays booted previously installed `6af00b8` images and applied the public `03bf3b5` release. Desktop on UEFI ran the installed update command. Its lock, selected flavor, graphical login, system restore point and personal backup all verified, with the installed backup and update timers active. The installed KDE module opened Backups and displayed both real entries. The first system and personal histories used 9.13 KiB and 1.04 MiB of local storage respectively in that fixture.

Server on BIOS used the real updater service triggered by a temporary shortened timer. Its journal and lock recorded the exact published release. After reboot, its backup was labeled as a verified boot generation, the home marker was present, and the production hourly schedule was active. A deliberately aborted operation in the test fixture held the exact public release. The genuine updater returned the held result and left the lock and running closure unchanged. After `resume`, the updater ran successfully.

The 40 repository tests, specification validator, Bash syntax and diff checks passed. Flake evaluation passed without building the entire installer closure. The backup smoke test covers the ext4 NixOS fixture and the supported application settings and data scopes in the [backup guide](../docs/BACKUPS.md).
