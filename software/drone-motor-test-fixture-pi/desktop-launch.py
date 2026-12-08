#!/usr/bin/env python3
"""Native desktop entry point with an error dialog and a local launch log."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def command(app_dir, mode, config=None, fullscreen=True):
    if mode not in ("main", "sensors"):
        raise ValueError("Unknown launch mode")
    venv = app_dir/".venv"/"bin"/"python"
    interpreter = str(venv) if venv.is_file() else sys.executable
    args = [interpreter, str(app_dir/"app.py"), "--mode", mode]
    if config is not None:
        args += ["--config", str(config)]
    if fullscreen:
        args.append("--fullscreen")
    return args


def report_error(message):
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        try:
            messagebox.showerror("Motor Test — could not start", message, parent=root)
        finally:
            root.destroy()
    except Exception:
        print(message, file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("main", "sensors"), default="main")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--windowed", action="store_true")
    args = parser.parse_args(argv)
    logfile = ROOT/"runs"/"launcher.log"
    try:
        logfile.parent.mkdir(parents=True, exist_ok=True)
        with logfile.open("ab") as log:
            start = log.tell()
            log.write(("\n"+datetime.now(timezone.utc).isoformat()+" "+args.mode.upper()+"\n").encode("utf-8"))
            log.flush()
            result = subprocess.run(command(ROOT, args.mode, args.config, not args.windowed),
                                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            with logfile.open("rb") as log:
                log.seek(max(start, logfile.stat().st_size-3000))
                detail = log.read().decode("utf-8", errors="replace")
            report_error("The "+args.mode+" application did not start or exited with an error.\n\n"+
                         detail+"\n\nLaunch log: "+str(logfile))
        return result.returncode
    except (OSError, ValueError) as exc:
        report_error(str(exc)+"\n\nLaunch log: "+str(logfile))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
