"""Install the two fixture launchers and their dependencies on Raspberry Pi OS."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def install(root, pigpio_only=False):
    def run(*command, cwd=root):
        print("Running", *command, flush=True)
        subprocess.run(command, cwd=cwd, check=True)

    try:
        run("sudo", "apt-get", "update")
    except subprocess.CalledProcessError:
        print("APT update failed. If a Release file is 'not valid yet', compare the "
              "Universal time below with the current UTC time. Enable network time "
              "with sudo timedatectl set-ntp true, then retry after synchronization.",
              file=sys.stderr, flush=True)
        try:
            subprocess.run(["timedatectl", "status"], timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            print("Clock status unavailable. Run date -u on the Pi.", file=sys.stderr)
        raise
    packages = [] if pigpio_only else ["git", "build-essential", "python3-tk", "python3-venv"]
    run("sudo", "apt-get", "install", "-y", "python3-pigpio", "pigpio", *packages)
    try:
        run("sudo", "systemctl", "enable", "--now", "pigpiod.service")
    except subprocess.CalledProcessError:
        from fixture.pigpio_service import diagnosis
        print(diagnosis(), file=sys.stderr)
        raise
    if pigpio_only:
        interpreter = root / ".venv/bin/python"
        run(str(interpreter) if interpreter.is_file() else "/usr/bin/python3",
            "-m", "fixture.pigpio_service")
        return
    # The upstream installer builds some root-owned objects here. Use the OS temp area.
    driver = tempfile.mkdtemp(prefix="fixture-daqhats-")
    run("git", "clone", "--depth", "1", "--branch", "v1.5.0.1",
        "https://github.com/mccdaq/daqhats.git", driver)
    run("sudo", "./install.sh", cwd=driver)
    run("/usr/bin/python3", "-m", "venv", "--system-site-packages", ".venv")
    run(".venv/bin/python", "-m", "pip", "install", driver)
    run(".venv/bin/python", "check-fixture.py")
    run("/usr/bin/python3", "install-fixture.py")


if __name__ == "__main__":
    if sys.platform != "linux" or os.geteuid() == 0 or not Path("/proc/device-tree/model").exists():
        sys.exit("Run python3 setup-pi.py as your usual desktop user on the Raspberry Pi.")
    try:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--pigpio-only", action="store_true")
        install(Path(__file__).resolve().parent, parser.parse_args().pigpio_only)
    except (OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Setup stopped: {exc}")
