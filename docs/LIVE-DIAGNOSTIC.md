# Ubuntu Live first-stage hardware diagnostic (NEX-017)

Boot the Ubuntu USB into **Try Ubuntu**, not Install. Do not open the internal disk in Files. Download `scripts/nexos-live-diagnostic.sh` from the reviewed repository file to Downloads. In Terminal:

```sh
sudo bash ~/Downloads/nexos-live-diagnostic.sh
```

The script prints the report path, attempts to transfer report ownership to the invoking user via the newly created file descriptor before any output (warns if unsupported), and saves one sanitized JSON line per completed stage to RAM-backed /tmp, or an existing /dev/shm verified as tmpfs if /tmp cannot be proven RAM-backed. Copy that report before shutting down. If a separate USB is already mounted and explicitly selected, its mount root can instead be provided with `--output-dir /media/ubuntu/NAME`. The script refuses installed systems, unverified RAM backing for both default destinations, ambiguous USB source, or the boot USB. It never mounts a filesystem. No automatic upload or package installation.

Read-only observations: live kernel log category counts (not raw messages), bounded sysfs disk candidate inventory (names, sizes, transport hints only), explicit NVMe count or unknown, PCI storage/GPU controllers and bound drivers, accessible AER counts, BIOS metadata, RAM/EDAC and thermal snapshots, and optional NVMe health/error metadata. If nvme-cli or smartctl is absent, health fields may be unavailable; no tools are installed. NVMe temperature is reported in the tool’s native units; the report identifies its source. A missing warning is not proof of healthy hardware. The report contains no raw log, serial, MAC, IP, hostname, username, LBA, device label, credential, or installed filesystem inventory; BIOS version/vendor/date and PCI model IDs are retained as diagnostic metadata.

No SMART self-test, stress/load, reads of installed filesystems, fsck, service/driver/firmware modifications, or repair. Command calls have short subprocess timeouts; kernel-level uninterruptible I/O cannot be bounded by userspace, so completed stages are flushed progressively. A crash during the live session may lose RAM output. This first stage cannot identify intermittent RAM faults, reproduce installed-system logs, or establish a hardware root cause by itself.

Local synthetic tests: `python3 -m unittest discover -s scripts/tests -p test_live_diagnostic.py -v`. They exercise the actual script's logic with mock mounts, command outputs and temporary files; real hardware and Ubuntu Live boot are not qualified.
