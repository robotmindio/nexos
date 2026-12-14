import json
import os
from pathlib import Path
import re
import secrets
import selectors
import stat
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = (
    b"if sudo modprobe qemu_fw_cfg && sudo bash /sys/firmware/qemu_fw_cfg/"
    b"by_name/opt/nexos/install/raw; then printf '\\nNEXOS_INSTALL_%s\\n' OK; "
    b"sudo systemctl poweroff; else printf '\\nNEXOS_INSTALL_%s\\n' FAILED; fi\n"
)


def require_empty_disk(disk):
    if disk.is_symlink() or (disk.exists() and not disk.is_file()):
        raise ValueError(f"Expected a regular QCOW2 file at {disk}")
    if disk.exists():
        info = json.loads(subprocess.check_output(["qemu-img", "info", "-f", "qcow2", "--output=json", disk]))
        allocated = json.loads(subprocess.check_output(["qemu-img", "map", "-f", "qcow2", "--output=json", disk]))
        if info.get("backing-filename") or info.get("snapshots") or any(region["present"] for region in allocated):
            raise ValueError(f"The VM disk contains data: {disk}. Use run-vm.sh start to boot it.")


def login_password(path):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as existing:
            metadata = os.fstat(existing.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
                raise ValueError(f"Expected a private credential file owned by the current user at {path}")
            password = existing.read(34)
            if not re.fullmatch(r"[-\w]{32}\n", password, re.ASCII):
                raise ValueError(f"Invalid credential file at {path}")
            return password.encode()

    password = f"{secrets.token_urlsafe(24)}\n"
    with os.fdopen(fd, "w") as credential:
        credential.write(password)
        credential.flush()
        os.fsync(credential.fileno())
    return password.encode()


def run_installer(args):
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as vm:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(vm.stdout, selectors.EVENT_READ)
                deadline = time.monotonic() + 1800
                started = completed = False
                tail = b""
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise TimeoutError("Timed out waiting for the NexOS installer")
                    chunk = os.read(vm.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    tail = (tail + chunk)[-8192:]
                    if started:
                        sys.stdout.buffer.write(chunk)
                        sys.stdout.buffer.flush()
                    elif b"nixos@nexos:" in tail:
                        print("Running the NexOS installer in the VM.", flush=True)
                        vm.stdin.write(BOOTSTRAP)
                        vm.stdin.flush()
                        started = True
                    if b"NEXOS_INSTALL_FAILED" in tail:
                        raise RuntimeError("The guest installer failed")
                    completed |= b"NEXOS_INSTALL_OK" in tail

            if vm.wait() != 0 or not completed:
                if not started:
                    sys.stderr.buffer.write(tail)
                raise RuntimeError("The installer VM exited before completing the installation")
        finally:
            if vm.poll() is None:
                vm.terminate()
                vm.wait(timeout=10)


def install(disk):
    require_empty_disk(disk)
    iso_dir = ROOT / "result-plasma/iso"
    if not iso_dir.is_dir():
        subprocess.run([ROOT / "build-iso.sh", "plasma"], check=True)
    isos = list(iso_dir.glob("*.iso"))
    if len(isos) != 1 or not isos[0].is_file():
        raise ValueError(f"Expected exactly one Plasma ISO in {iso_dir}")

    upstream = subprocess.check_output(
        ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"], cwd=ROOT, text=True
    ).strip()
    if not re.fullmatch(r"origin/[A-Za-z0-9_./-]+", upstream):
        raise ValueError(f"Expected a published NexOS branch on origin, got {upstream}")

    password_file = disk.with_suffix(".password")
    password = login_password(password_file)
    with tempfile.TemporaryDirectory(prefix=".nexos-install-", dir=disk.parent) as directory:
        work = Path(directory)
        image = work / disk.name
        subprocess.run(["qemu-img", "create", "-f", "qcow2", image, "32G"], check=True)
        image.chmod(0o600)
        (work / "ref").write_text(upstream.removeprefix("origin/"))
        with (work / "password-hash").open("wb") as output:
            subprocess.run(["openssl", "passwd", "-6", "-stdin"], input=password, stdout=output, check=True)

        qemu = [
            "qemu-system-x86_64", "-enable-kvm", "-smp", "2", "-m", "4096",
            "-nic", "user,model=virtio", "-display", "none", "-monitor", "none", "-serial", "stdio",
            "-drive", f"file={str(image).replace(',', ',,')},format=qcow2,if=virtio",
            "-cdrom", isos[0], "-boot", "once=d",
        ]
        for key, path in {
            "install": ROOT / "scripts/install-vm-guest.sh",
            "config": ROOT / "profiles/installed-vm.nix",
            "ref": work / "ref",
            "password": work / "password-hash",
        }.items():
            qemu.extend(["-fw_cfg", f"name=opt/nexos/{key},file={str(path).replace(',', ',,')}"])

        print(f"Booting the installer for NexOS from {upstream}.", flush=True)
        run_installer(qemu)
        require_empty_disk(disk)
        os.replace(image, disk)

    print(f"Installed NexOS to {disk}.\nLogin: nexos\nPassword file: {password_file}")


if __name__ == "__main__":
    try:
        install(Path(sys.argv[1]))
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"NexOS installation failed: {error}") from None
