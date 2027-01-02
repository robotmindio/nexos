#!/usr/bin/env bash
# Standalone Ubuntu Live first-stage hardware evidence. No network or device writes.
set -eu
exec /usr/bin/python3 -I -B - "$@" <<'PY'
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

def run(*args, seconds=5):
    try:
        p = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=seconds, check=False,
                           env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"})
        return p.returncode, p.stdout[:4_000_000].decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return None, ""

def value(*args):
    rc, output = run(*args)
    return output.strip() if rc == 0 else ""

def read(path):
    try:
        with Path(path).open() as stream:
            return stream.read(4096).strip()
    except OSError:
        return ""

def mountfield(path, field, exact=False):
    return value("findmnt", "-n", "-M" if exact else "-T", str(path), "-o", field)

def live_ok():
    return (re.search(r"(?:^|\s)boot=casper(?:\s|$)", read("/proc/cmdline"))
            and re.search(r'(?m)^ID="?ubuntu"?$', read("/etc/os-release"))
            and mountfield("/", "FSTYPE") == "overlay")

def disk_parent(source):
    # Reject mapper, network, loop, stacked or ambiguous sources.
    if not re.fullmatch(r"/dev/(?:sd[a-z]+[0-9]*|nvme[0-9]+n[0-9]+(?:p[0-9]+)?|mmcblk[0-9]+(?:p[0-9]+)?)", source):
        return ""
    typ = value("lsblk", "-dn", "-o", "TYPE", source)
    parent = value("lsblk", "-dn", "-o", "PKNAME", source)
    if typ == "disk" and not parent:
        return source
    if typ == "part" and re.fullmatch(r"[a-z0-9]+", parent):
        return "/dev/" + parent
    return ""

def output_dir(selected):
    if not live_ok():
        raise SystemExit("Refused: boot Ubuntu USB in Try Ubuntu (casper overlay), not the installed system.")
    if selected is None:
        fs = mountfield("/tmp", "FSTYPE")
        if fs == "tmpfs":
            return Path("/tmp")
        # A persistent live overlay could be backed by the suspect disk. Only
        # accept a RAM-backed upperdir; verify it rather than assuming /cow.
        opts = mountfield("/", "FS-OPTIONS")
        upper = re.search(r"(?:^|,)upperdir=([^,]+)", opts)
        if (fs == "overlay" and mountfield("/tmp", "TARGET") == "/" and upper
                and mountfield(upper[1], "FSTYPE") == "tmpfs"):
            return Path("/tmp")
        if Path("/dev/shm").is_dir() and mountfield("/dev/shm", "FSTYPE") == "tmpfs":
            return Path("/dev/shm")
        raise SystemExit("Refused: cannot confirm /tmp or /dev/shm is RAM-backed. Use an explicitly mounted second USB.")
    target = Path(selected).resolve(strict=True)
    source = mountfield(target, "SOURCE", exact=True)
    disk = disk_parent(source)
    boot = disk_parent(mountfield("/cdrom", "SOURCE", exact=True))
    if (not disk or not boot or disk == boot or
            value("lsblk", "-dn", "-o", "TRAN", disk) != "usb"):
        raise SystemExit("Refused: output must be the root of a separately mounted USB disk, distinct from boot USB.")
    return target

def numeric(text):
    return int(text) if re.fullmatch(r"-?[0-9]{1,20}", str(text)) else None

def fields(doc, keys):
    if not isinstance(doc, dict):
        return {}
    return {k: numeric(doc[k]) for k in keys if k in doc and numeric(doc[k]) is not None}

def json_command(*args):
    rc, raw = run(*args, seconds=8)
    try:
        return json.loads(raw) if rc is not None else None
    except (ValueError, RecursionError):
        return None

def smart(controller):
    doc = json_command("nvme", "smart-log", "-o", "json", controller)
    keys = ("critical_warning", "temperature", "available_spare", "available_spare_threshold",
            "percentage_used", "media_errors", "num_err_log_entries", "unsafe_shutdowns",
            "power_cycles", "power_on_hours", "warning_temp_time", "critical_comp_time")
    result = fields(doc, keys)
    source = "nvme-cli" if result else "unavailable"
    if not result:
        doc = json_command("smartctl", "-j", "-a", controller)
        if isinstance(doc, dict):
            result = fields(doc.get("nvme_smart_health_information_log"), keys)
            passed = doc.get("smart_status", {})
            if isinstance(passed, dict) and type(passed.get("passed")) is bool:
                result["smart_passed"] = passed["passed"]
            if result:
                source = "smartctl"
    # Never emit error LBA, namespace IDs, firmware strings, serials, or raw messages.
    error = json_command("nvme", "error-log", "-e", "8", "-o", "json", controller)
    entries = error.get("errors") if isinstance(error, dict) else error
    result["recent_error_status"] = [
        fields(item, ("error_count", "status_field")) for item in entries[:8]
        if isinstance(item, dict) and fields(item, ("error_count", "status_field"))
    ] if isinstance(entries, list) else []
    result["health_available"] = source != "unavailable"
    result["health_source"] = source
    result["error_log_available"] = isinstance(entries, list)
    return result

PATTERNS = {
    "storage_io": r"\bi/o error\b|blk_update_request|buffer i/o|critical medium error|nvme.*(?:timeout|reset|abort|failed)",
    "filesystem": r"(?:ext4-fs|btrfs|xfs).*(?:error|corrupt|abort)",
    "pci_aer": r"\baer\b|pcie bus error|pcieport.*(?:error|fatal)",
    "gpu_nvidia": r"\bnvrm\b|\bxid\b|nouveau.*(?:fault|error|timeout)",
    "gpu_other": r"(?:amdgpu|i915|drm).*(?:fault|hang|reset|error|timeout)",
    "memory_hardware": r"\bmce\b|machine check|hardware error|edac.*(?:error|ce|ue)",
    "oom": r"out of memory|oom-kill|killed process",
    "thermal": r"thermal.*(?:critical|throttl|trip)|temperature above threshold",
    "kernel_fault": r"kernel panic|kernel bug|oops:|soft lockup|hard lockup|hung task",
}

def log_counts(raw):
    return {k: sum(bool(re.search(p, line, re.I)) for line in raw.splitlines()) for k,p in PATTERNS.items()}

def hardware():
    out = []
    for p in sorted(Path("/sys/bus/pci/devices").glob("*"))[:256]:
        klass = read(p / "class")
        if not re.fullmatch(r"0x[0-9a-f]{6}", klass) or klass[2:4] not in ("01","03","06"):
            continue
        row = {"class": klass}
        for field in ("vendor", "device"):
            x = read(p / field)
            if re.fullmatch(r"0x[0-9a-f]{4}", x):
                row[field] = x
        driver = (p / "driver").resolve().name if (p / "driver").is_symlink() else ""
        if re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", driver):
            row["driver"] = driver
        for name in ("aer_dev_correctable","aer_dev_nonfatal","aer_dev_fatal","aer_rootport_total_err_cor",
                     "aer_rootport_total_err_fatal","aer_rootport_total_err_nonfatal"):
            v = read(p / name)
            nums = [int(x) for x in re.findall(r"(?m)^(?:[A-Za-z_ ]+\s+)?([0-9]{1,20})$", v)]
            if nums:
                row[name + "_total_reported"] = nums[-1]
        out.append(row)
    return out

def list_sysfs(path):
    """Distinguish unreadable/missing inventory from an observed empty one."""
    try:
        return sorted(Path(path).iterdir())
    except OSError:
        return None

def storage_inventory():
    nvme = list_sysfs("/sys/class/nvme")
    controllers = [p.name for p in nvme or [] if re.fullmatch(r"nvme[0-9]+", p.name)]
    blocks = list_sysfs("/sys/block")
    devices = []
    for p in blocks or []:
        name = p.name
        if not re.fullmatch(r"(?:sd[a-z]+|nvme[0-9]+n[0-9]+|mmcblk[0-9]+|vd[a-z]+|xvd[a-z]+)", name):
            continue
        if len(devices) >= 64:
            break
        sectors = numeric(read(p / "size"))  # Linux sysfs units are 512 bytes.
        location = str(p.resolve())
        transport = ("usb" if re.search(r"/usb[0-9]+/", location) else
                     "nvme" if name.startswith("nvme") else
                     "mmc" if name.startswith("mmc") else
                     "virtio" if re.search(r"/virtio[0-9]+/", location) else
                     "ata" if re.search(r"/ata[0-9]+/", location) else "unknown")
        devices.append({"name": name, "type": "disk", "transport_hint": transport,
                        "size_bytes": sectors * 512 if sectors is not None and sectors >= 0 else None})
    return {"nvme_inventory_available": nvme is not None,
            "nvme_controller_count": len(controllers) if nvme is not None else None,
            "nvme_health_probe_limit": 16,
            "block_inventory_available": blocks is not None, "physical_disk_candidates": devices,
            "block_entry_count": len(blocks) if blocks is not None else None,
            "block_candidates_limited_to": 64}, controllers[:16]

def transfer_report_owner(fd):
    """Only the already-created report descriptor is affected; never a path."""
    uid, gid = os.environ.get("SUDO_UID", ""), os.environ.get("SUDO_GID", "")
    if not (uid.isdecimal() and gid.isdecimal() and 0 < int(uid) < 2**32-1 and 0 <= int(gid) < 2**32-1):
        return False
    try:
        os.fchown(fd, int(uid), int(gid))
        return True
    except OSError:
        return False

def main():
    parser = argparse.ArgumentParser(description="Ubuntu Live read-only diagnostic; no uploads or installation.")
    parser.add_argument("--output-dir", help="Root of an already mounted, separately selected second USB")
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit("Run with sudo.")
    target = output_dir(args.output_dir)
    fd, filename = tempfile.mkstemp(prefix="nexos-live-diagnostic-", suffix=".jsonl", dir=target)
    owned = transfer_report_owner(fd)
    print("Report:", filename, flush=True)
    if not owned:
        print("Report ownership unchanged; sudo may be required to read it.", flush=True)
    with os.fdopen(fd, "w") as report:
        def emit(section, data):
            report.write(json.dumps({"section":section,"data":data}, sort_keys=True) + "\n")
            report.flush()
            os.fsync(report.fileno())
            print("Saved:", section, flush=True)
        emit("scope", {"mode":"Ubuntu Live, read only","raw_logs_exported":False,
                       "invoking_user_owns_report":owned,
                       "limitations":"No disk test, mount, repair, stress, upload or diagnosis of past installed boot."})
        # Samples use bounded fixed-schema fields only, never raw command output.
        kernel = value("uname", "-r")
        emit("kernel", {"release": kernel if re.fullmatch(r"[0-9][A-Za-z0-9.+_-]{0,63}",kernel) else "unavailable",
                        "efi":Path("/sys/firmware/efi").is_dir()})
        firmware = {}
        for label in ("bios_vendor","bios_version","bios_date"):
            v=read("/sys/class/dmi/id/" + label)
            if re.fullmatch(r"[A-Za-z0-9 ._()/+-]{1,64}",v):
                firmware[label]=v
        emit("firmware",firmware)
        rc, raw = run("dmesg", "--color=never", seconds=5)
        emit("kernel_signals",{"available":rc==0,"counts":log_counts(raw) if rc==0 else {}})
        emit("pci_storage_gpu",hardware())
        nvidia = read("/sys/module/nvidia/version")
        emit("nvidia_module", {"version":nvidia if re.fullmatch(r"[0-9][A-Za-z0-9._+-]{0,47}",nvidia) else "unavailable"})
        memory = {}
        for k in ("MemTotal","MemAvailable","SwapTotal","SwapFree"):
            match=re.search(r"(?m)^"+k+r":\s+([0-9]+)\s+kB$",read("/proc/meminfo"))
            if match: memory[k+"_KiB"]=int(match[1])
        memory["edac_counts"] = [
            {k:numeric(read(p/k)) for k in ("ce_count","ue_count")}
            for p in sorted(Path("/sys/devices/system/edac/mc").glob("mc[0-9]*"))[:16]]
        emit("memory",memory)
        emit("thermal_millidegrees", [n for p in sorted(Path("/sys/class/thermal").glob("thermal_zone*/temp"))[:64]
                                      if (n:=numeric(read(p))) is not None])
        inventory, controllers = storage_inventory()
        emit("storage_inventory", inventory)
        for name in controllers:
            if Path("/dev",name).exists():
                emit("nvme_health", {"controller":name, **smart("/dev/"+name)})
            else:
                emit("nvme_health", {"controller":name, "health_available":False,
                                     "error_log_available":False, "device_node_available":False})
        emit("complete", {"nvme_tools_optional":True,"no_self_tests":True})
    print("Finished. Keep or copy this report before rebooting; RAM files disappear.",flush=True)

if __name__ == "__main__":
    main()
PY
