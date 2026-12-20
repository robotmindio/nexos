import argparse
import base64
import hashlib
import html
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def appimage_path(path):
    image = Path(path).resolve(strict=True)
    if not image.is_file():
        raise ValueError("Choose an AppImage file.")
    with image.open("rb") as stream:
        header = stream.read(11)
    if not header.startswith(b"\x7fELF") or header[8:] not in (b"AI\x01", b"AI\x02"):
        raise ValueError(f"{image.name} is not an AppImage.")
    return image


def add_to_launcher(image):
    message = (
        "<p>Add an AppImage you trust. The shortcut will use this file:</p>"
        f"<p>{html.escape(str(image))}</p><p>Application name</p>"
    )
    dialog = subprocess.run(
        ["kdialog", "--title", "Add AppImage to Launcher", "--inputbox", message, image.stem],
        stdout=subprocess.PIPE,
        text=True,
    )
    if dialog.returncode == 1:
        return
    dialog.check_returncode()
    name = dialog.stdout.strip()
    if not name or any(character in name for character in "\r\n\0"):
        raise ValueError("Enter a single-line application name.")
    name = name.replace("\\", "\\\\").replace("\t", "\\t")

    data_home = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data_home.is_absolute():
        data_home = Path.home() / ".local/share"
    applications = data_home / "applications"
    applications.mkdir(parents=True, exist_ok=True)

    path_bytes = os.fsencode(image)
    app_id = hashlib.sha256(path_bytes).hexdigest()
    # Keep path characters out of the desktop Exec command line.
    encoded_path = base64.urlsafe_b64encode(path_bytes).decode("ascii")
    desktop_entry = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={name}\n"
        f"Exec=nexos-appimage launch {encoded_path}\n"
        "TryExec=nexos-appimage\n"
        "Icon=application-x-executable\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
    )
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=applications, prefix=".nexos-appimage-", delete=False
    ) as entry:
        staged = Path(entry.name)
        try:
            entry.write(desktop_entry)
            entry.close()
            staged.replace(applications / f"nexos-appimage-{app_id}.desktop")
        finally:
            staged.unlink(missing_ok=True)
    if os.environ.get("NEXOS_APPIMAGE_BACKUPS") == "1":
        subprocess.run(
            ["systemctl", "--user", "--no-block", "start", "nexos-personal-backup.service"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def main():
    parser = argparse.ArgumentParser(description="Run or register an AppImage in Plasma.")
    parser.add_argument("action", choices=("run", "add", "launch"))
    parser.add_argument("file")
    args = parser.parse_args()
    try:
        path = args.file
        if args.action == "launch":
            path = os.fsdecode(base64.b64decode(path, altchars=b"-_", validate=True))
        image = appimage_path(path)
        if args.action == "add":
            add_to_launcher(image)
        else:
            result = subprocess.run(["appimage-run", str(image)], check=False)
            if result.returncode:
                raise ValueError(f"{image.name} exited with status {result.returncode}.")
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"nexos-appimage: {error}", file=sys.stderr)
        subprocess.run(
            ["kdialog", "--title", "AppImage", "--error", f"<p>{html.escape(str(error))}</p>"],
            check=False,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
