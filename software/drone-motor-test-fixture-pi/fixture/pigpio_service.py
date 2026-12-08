"""Local pigpio connection and read-only service diagnostics for the fixture."""
import getpass
import os
from pathlib import Path
import shutil
import subprocess
import sys


def output(*command):
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace",
                              timeout=3).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def diagnosis():
    unit = "pigpiod.service"
    state = output("systemctl", "show", unit, "-p", "LoadState", "-p", "ActiveState",
                   "-p", "Result", "-p", "UnitFileState", "-p", "ExecMainStatus")
    if "LoadState=not-found" in state:
        advice = "The pigpiod system service is missing."
    elif "ActiveState=failed" in state:
        advice = "The daemon failed. Check the journal below for its startup error."
    elif "ActiveState=inactive" in state:
        advice = "The daemon is stopped."
    elif "ActiveState=active" in state:
        advice = "Service active. Check its port and socket options with systemctl cat pigpiod."
    else:
        advice = "Check systemctl status pigpiod."
    journal = output("journalctl", "-b", "-u", unit, "-n", "5", "--no-pager")
    return (f"{advice}\n{state}\nDaemon executable: {shutil.which('pigpiod') or 'not in PATH'}"
            f"\nPython: {sys.executable}\n{journal[-700:]}\n"
            "From the app folder, run: python3 setup-pi.py --pigpio-only")


def connect(config=None):
    options = (config or {}).get("pigpio", {})
    if not isinstance(options, dict):
        raise ValueError("config.json pigpio must be an object")
    args = {}
    if "host" in options:
        host = options["host"]
        if not isinstance(host, str) or not host.strip():
            raise ValueError("pigpio.host must be a hostname or IP address")
        args["host"] = host.strip()
    if "port" in options:
        port = options["port"]
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("pigpio.port must be an integer from 1 to 65535")
        args["port"] = port
    host = args.get("host", os.environ.get("PIGPIO_ADDR", "localhost"))
    port = args.get("port", os.environ.get("PIGPIO_PORT", "8888"))
    print(f"pigpio endpoint {host!r}:{port!r}, config overrides={args!r}, "
          f"PIGPIO_ADDR={os.getenv('PIGPIO_ADDR')!r}, PIGPIO_PORT={os.getenv('PIGPIO_PORT')!r}, "
          f"user={getpass.getuser()}, python={sys.executable}, cwd={Path.cwd()}, "
          f"driver={__file__}", file=sys.stderr, flush=True)
    try:
        import pigpio
    except ImportError as exc:
        raise RuntimeError(f"Cannot import pigpio: {exc}\n{diagnosis()}") from exc
    print(f"pigpio module={getattr(pigpio, '__file__', 'unknown')}", file=sys.stderr, flush=True)
    client = pigpio.pi(**args)
    if not client.connected:
        raise RuntimeError(f"Cannot connect to pigpiod at {host}:{port}. Local Pi diagnostics:\n" + diagnosis())
    return client


if __name__ == "__main__":
    try:
        from .config import load
        client = connect(load(Path(__file__).resolve().parents[1] / "config.json"))
        try:
            print("Local pigpiod responded, version", client.get_pigpio_version())
        finally:
            client.stop()
    except (RuntimeError, OSError) as exc:
        sys.exit(str(exc))
