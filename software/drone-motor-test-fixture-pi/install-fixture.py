#!/usr/bin/env python3
"""Install local desktop/menu shortcuts; run on the Pi as the desktop user."""
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
MARKER = "X-Drone-Motor-Test-Fixture-Managed=true"


def desktop_string(value):
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def exec_argument(value):
    # Desktop entry string escapes are applied after Exec argument quoting.
    value = str(value).replace("%", "%%")
    quoted = '"' + "".join("\\"+c if c in ('"', chr(96), '$', '\\') else c for c in value) + '"'
    return desktop_string(quoted)


ENTRIES = {
    "main": ("local.DroneMotorTestFixture.desktop", "Drone Motor Test Fixture"),
    "sensors": ("local.MotorTestFixture.sensors.desktop", "Raw Sensor Data"),
}


def desktop_entry(app_dir, mode):
    _, name = ENTRIES[mode]
    command = ["/usr/bin/python3", app_dir/"desktop-launch.py", "--mode", mode]
    return "\n".join([
        "[Desktop Entry]", "Type=Application", "Name="+name,
        "Exec="+" ".join(exec_argument(arg) for arg in command),
        "Path="+desktop_string(app_dir),
        "Icon="+desktop_string(app_dir/"assets/motor-test.png"),
        "Terminal=false", "Categories=Utility;", MARKER, "",
    ])


def desktop_directory(home):
    try:
        result = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=3, check=True)
        path = Path(result.stdout.strip())
        if path.is_absolute():
            return None if path == home else path
    except (OSError, subprocess.SubprocessError):
        pass
    return home/"Desktop"


def install_entries(app_dir, applications, desktop):
    directories = set(filter(None, (applications, desktop)))
    entries = [(directory/filename, desktop_entry(app_dir, mode))
               for directory in directories for mode, (filename, _) in ENTRIES.items()]
    for target, _ in entries:
        if target.exists() and MARKER not in target.read_text(encoding="utf-8"):
            raise ValueError(f"Existing shortcut is not owned by this app: {target}")
    for target, content in entries:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name+"."+uuid4().hex+".tmp")
        try:
            temp.write_text(content, encoding="utf-8")
            temp.chmod(0o755)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    for directory in directories:
        for suffix in ("simulate", "live", "hardware"):
            old = directory/f"local.MotorTestFixture.{suffix}.desktop"
            if old.is_file() and MARKER in old.read_text(encoding="utf-8"):
                old.unlink()
    return [target for target, _ in entries]


def main():
    if sys.platform != "linux" or os.geteuid() == 0:
        raise SystemExit("Run this installer as your normal Pi desktop user.")
    home = Path.home()
    desktop = desktop_directory(home) or home/"Desktop"
    data_home = Path(os.environ.get("XDG_DATA_HOME", str(home/".local/share")))
    if not data_home.is_absolute():
        data_home = home/".local/share"
    for path in install_entries(ROOT, data_home/"applications", desktop):
        print("Installed", path)


if __name__ == "__main__":
    main()
