# Backups and recovery

The Backups page in **System Settings → NexOS** shows system restore points and personal backups by day. **Back up settings** saves a personal backup. Use **More backup actions → Back up system configuration** to save a system backup as an administrator. Open any version to review what changed and what it contains.

## Recover this computer

NexOS records the system configuration before applying a channel update or changing flavors. The system scanner also observes supported changes under `/etc/nixos`, including the configuration lock. A version is available for a boot rollback when NexOS can pair its configuration with a retained bootable NixOS generation.

Select a system restore point in Backups, review its files and confirm as an administrator. Reboot into the selected configuration. Home files and live service data keep their current contents. If the new release caused the problem, review the held release in Backups before resuming automatic application.

If the system cannot start, use a previous generation in the bootloader. Older generations from before the backup feature can still offer a bootloader fallback. Use a backup-aware generation for managed restore and update holds.

## Protect this computer

In **System Settings → NexOS → Backups**, open backup protection. Choose a folder on a USB drive or mounted NAS, or an HTTPS S3-compatible repository. Choose a backup password and add any personal files or folders you want to protect. NexOS uses your home directory as the starting point for those paths. Select **Back up now** to create the first recovery point. Backups shows the last usable point and any problem with the latest attempt.

Every point includes the NexOS flavor and release, portable system settings such as time zone, locale and console keymap, and supported personal settings and apps. The time zone is the effective system setting at publication (not the initial installer selection). Portable recovery seeds the saved zone without turning it into a read-only administrative declaration. Personal settings include Plasma and GTK preferences, wallpaper assets and registered AppImages. Restoring recreates supported packages from their pinned Nixpkgs revisions and keeps the recipient's existing package choices. The preview identifies package sources that need manual installation.

For S3, prepare the bucket and give the backup credentials access to its chosen prefix. Use an address like `s3:https://storage.example.com/bucket/nexos`. Keep the repository address, backup password and any credentials you will need to read it somewhere you can access when this computer is unavailable.

### Version the portable setup in GitHub

Provide an initialized private repository and a fine-grained token restricted to that repository with **Contents: Read and write**. NexOS commits a setup summary under `nexos/<device-id>/setup.json`. It records the flavor, release, portable system settings, supported theme preferences, pinned Nixpkgs app references and the completed encrypted point. The GitHub history shows these changes by recovery point. [GitHub repository contents permissions](https://docs.github.com/en/rest/repos/contents?apiVersion=2022-11-28).

The encrypted repository contains the full recovery point, including personal settings, app assets and selected file contents. You can recover directly from it with the repository password. If GitHub is unavailable, its status is shown separately and the encrypted point remains usable.

## Recover on a replacement computer

1. Boot the NexOS installer USB and choose **Restore NexOS**. From a live terminal, run `sudo restore-nexos`.
2. Open the encrypted repository. For a USB drive or NAS, mount it before entering its path. For S3, enter the repository address and credentials. Choose the computer and date and review the flavor, release, settings, apps and files.
3. Choose the destination disk, account and computer name. Confirm the erase only after reviewing the backup. NexOS installs the selected flavor with hardware settings for this computer, then restores personal data as the new account.

Use a fresh account password and enroll the new device in services such as Tailscale. A restore report identifies the selected-file recovery directory and any apps requiring attention. Arbitrary `/etc/nixos` customizations stay in the original computer's system history. Use the system configuration export for manual migration of those changes.

With a local copy and no internet, the installer offers the release bundled on the USB. Review the saved and bundled versions before choosing it. The installer builds the proposed system before erasing the destination. It recovers settings, AppImages and files from the backup. If pinned Nix apps need downloads, it leaves a retry command for when the new computer is online.

To recover personal settings or files on an existing installation, choose **Browse backups** and review a point. Use **Recover files** to open a separate recovery directory while keeping the current setup. For a one-time encrypted personal migration, use **Export backup** and **Import backup**.

## Use backups from a terminal

```bash
nexos-system-backup list
sudo nexos-system-backup save
sudo nexos-system-backup restore --yes SYSTEM_ID
sudo nexos-system-backup resume

nexos-personal-backup list
nexos-personal-backup save
nexos-personal-backup show PERSONAL_ID
nexos-personal-backup restore --yes PERSONAL_ID
nexos-personal-backup export --repository /media/backup/nexos --id PERSONAL_ID
nexos-personal-backup list-external --repository /media/backup/nexos
nexos-personal-backup import --repository /media/backup/nexos --snapshot EXTERNAL_ID

nexos-recovery configure
nexos-recovery backup
nexos-recovery status
nexos-recovery mirror
nexos-recovery list --configured
nexos-recovery show --configured POINT_ID
nexos-recovery verify --configured POINT_ID
nexos-recovery restore --configured --yes POINT_ID
nexos-recovery restore --configured --yes --only-files POINT_ID
```

`configure` collects the backup password at the terminal. To inspect a repository on another computer, leave off `--configured` and supply the connection when prompted. On Server, use `systemctl --user list-timers nexos-recovery.timer` to see the schedule and `journalctl --user -u nexos-recovery.service` to check the last automatic run. For a server that backs up when the operator is signed out, enable that backup account's systemd user manager at boot with `sudo loginctl enable-linger ACCOUNT`.

Restore a system point from a backup-aware generation and restart. Import adds a personal restore point to the account's history so you can review it before applying.

For a configuration-only entry, an administrator can use `sudo nexos-system-backup export SYSTEM_ID` to stream a verified tar archive for manual recovery. Its contents have the same sensitivity as `/etc/nixos`. Automatic system restore covers root-owned ordinary configuration files (including hidden files, spaces and Unicode names) within the capture budget. A symlink, ACL, shared-writable file or oversized tree needs separate administrator backup.

### Recover from an old backup validator

Older NexOS releases reject hidden names, many ordinary filenames, or more than 256 configuration entries before they can install an update. On an enrolled machine with that specific error, run the current stable updater from its Nix package once:

```bash
sudo nix run --refresh github:robotmindio/nexos/stable#update-nexos
```

This uses the current backup checker and the normal update transaction, including verified snapshots, the shared lock, and the retained boot fallback. Do not remove configuration files or bypass the backup. Once the update is applied, use `sudo update-nexos` as usual. Installed releases now use a small launcher that selects the current immutable stable updater before running the normal transaction, including for the automatic update service. If stable advances during preparation, the transaction stops safely and a retry selects the new updater. If booting an older generation for a managed restore, the current checker is also available as `sudo nix run --refresh github:robotmindio/nexos/stable#nexos-system-backup -- restore --yes SYSTEM_ID`. Old checkers may not read or restore trees with names or counts outside their original limits; new checkers continue to read the existing history format. If a tree is still rejected because of ownership, links, depth, size, or the new entry budget, inspect the reported limitation before retrying.

## Include documents or server data

Use the account that can read the selected files. For a database or other stateful service, use the application's documented backup command to produce a consistent dump in a selected directory. A restore puts the dump in the recovery directory for re-import with a compatible version of the application's recovery tools. Review live service data and captured exports separately when planning a rollback.

Existing standalone selected-file backups use their own history and commands.

```bash
nexos-personal-backup configure-external --repository /media/backup/nexos --include Documents
nexos-personal-backup backup-data
nexos-personal-backup list-data --repository /media/backup/nexos
nexos-personal-backup restore-data --yes --repository /media/backup/nexos --snapshot DATA_ID --target ~/Recovered
```

Data restore creates a new directory for review.

## Disk use

The live system and local history work on ext4. System history accepts a configuration tree up to 8 MiB and 4096 entries including directories and keeps up to 12 points within 64 MiB, with the current and two earlier verified boot generations protected when available. Nix store space for those generations is additional. The personal repository keeps up to 20 points and has an 8 GiB storage budget, with temporary staging space budgeted separately. An unchanged personal scan reuses its previous result without writing a copy of your apps. Backups shows the stored history size.

Send large file backups to a separate device or object store. The scheduled operation reads selected files, and Restic reuses content already stored in the repository. Published recovery points retain their referenced settings and data snapshots. An incomplete attempt leaves previous points available. Keep those referenced snapshots when maintaining the repository with Restic.
