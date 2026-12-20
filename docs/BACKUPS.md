# Backups and recovery

The Backups page in **System Settings → NexOS** shows system restore points and personal backups by day. **Back up settings** saves a personal backup. Use **More backup actions → Back up system configuration** to save a system backup as an administrator. Open any version to review what changed and what it contains.

## Recover this computer

NexOS records the system configuration before applying a channel update or changing flavors. The system scanner also observes supported changes under `/etc/nixos`, including the configuration lock. A version is available for a boot rollback when NexOS can pair its configuration with a retained bootable NixOS generation.

Select a system restore point in Backups, review its files and confirm as an administrator. Reboot into the selected configuration. Home files and live service data keep their current contents. If the new release caused the problem, review the held release in Backups before resuming automatic application.

If the system cannot start, use a previous generation in the bootloader. Older generations from before the backup feature can still offer a bootloader fallback. Use a backup-aware generation for managed restore and update holds.

## Set up another computer

Export a personal backup from Backups to an encrypted repository on a USB drive or mounted NAS. Keep the repository password where you can recover it.

Install the desired flavor from the NexOS USB and sign in to the new account. Open **System Settings → NexOS → Backups → Import backup**, select the backup folder and enter its password. NexOS opens the imported version for review. Choose **Restore backup** to apply it. The fresh installation supplies the new computer's bootloader, disk identifiers and account. Enroll the new device in services such as Tailscale from that computer.

The personal backup captures supported Plasma and GTK settings, wallpaper assets, registered AppImages and the user's Nix package profile. Restoring with **Install missing apps** recreates supported packages from their pinned Nixpkgs revisions and keeps the recipient's existing package choices. The preview identifies package sources that need manual installation. Administrator configuration stays in the original computer's system history.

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
```

Restore a system point from a backup-aware generation and restart. Import adds a personal restore point to the account's history so you can review it before applying.

For a configuration-only entry, an administrator can use `sudo nexos-system-backup export SYSTEM_ID` to stream a verified tar archive for manual recovery. Its contents have the same sensitivity as `/etc/nixos`. Automatic system restore covers root-owned ordinary configuration files within the capture budget. A symlink, ACL, shared-writable file or oversized tree needs separate administrator backup.

## Back up documents or server data

From the account that can read the files, configure a mounted external repository with home-relative paths. The password prompt uses the terminal. The account's user timer backs up the selection daily while its systemd manager is running. The command can also be run manually.

```bash
nexos-personal-backup configure-external --repository /media/backup/nexos --include Documents
nexos-personal-backup backup-data
nexos-personal-backup list-data --repository /media/backup/nexos
nexos-personal-backup restore-data --yes --repository /media/backup/nexos --snapshot DATA_ID --target ~/Recovered
```

Data restore creates a new directory for review. For a database or other stateful service, prepare a consistent dump in a selected directory and use the application's recovery tools to re-import it.

## Disk use

The live system and local history work on ext4. System history accepts a configuration tree up to 8 MiB and keeps up to 12 points within 64 MiB, with the current and two earlier verified boot generations protected when available. Nix store space for those generations is additional. The personal repository keeps up to 20 points and has an 8 GiB storage budget, with temporary staging space budgeted separately. An unchanged personal scan reuses its previous result without writing a copy of your apps. Backups shows the stored history size.

Send large file backups to another disk or mounted NAS. The data backup reads selected files during its scheduled run. Restic reuses content already stored in the repository.
