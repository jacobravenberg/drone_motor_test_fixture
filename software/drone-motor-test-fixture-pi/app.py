#!/usr/bin/env python3
"""Native Raspberry Pi desktop app. Connects to the fixture's real inputs."""
import argparse
import signal
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from fixture.config import load
from fixture.controller import Controller
from fixture.hardware import PigpioESC, MCCSensors
from fixture.ui import FixtureApp
from fixture.locking import LibraryLock

ROOT = Path(__file__).resolve().parent

def main():
    parser = argparse.ArgumentParser(description="Native Drone Motor Test Fixture touchscreen app")
    parser.add_argument("--mode", choices=("main", "live", "sensors", "hardware"), default="main")
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "runs")
    parser.add_argument("--fullscreen", action="store_true")
    args = parser.parse_args()
    if args.mode == "main":
        args.mode = "hardware"
    try:
        config = load(args.config, hardware=args.mode == "hardware")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"Configuration error: {exc}\n")
    if args.mode in ("live", "sensors", "hardware") and sys.platform != "linux":
        parser.exit(2, "Real MCC inputs require the Raspberry Pi with its MCC drivers.\n")
    controller = esc = root = hardware_lock = library_lock = sensors = None
    try:
        library_lock = LibraryLock(args.data_dir)
        if args.mode in ("live", "sensors", "hardware"):
            # Enforce one motor controller across configurations/data directories.
            import fcntl
            hardware_lock = (Path(tempfile.gettempdir()) / "drone-motor-test-fixture-hardware.lock").open("a")
            try:
                fcntl.flock(hardware_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Another hardware instance is already running")
        root = tk.Tk(className="MotorTestFixture")
        root.withdraw()
        if args.mode == "live":
            from fixture.live import LiveController
            from fixture.charts import METRIC_INFO
            for key in ("thrust_n","current_a","voltage_v"):
                cal=config['channels'][key]
                if cal.get('scale') is None or cal.get('offset') is None:
                    name,_,color=METRIC_INFO[key]
                    METRIC_INFO[key]=(name+' input','ADC V',color)
            controller=LiveController(config,args.data_dir)
            controller.start()
            app=FixtureApp(root,controller,ROOT,args.config,args.fullscreen)
        elif args.mode == "sensors":
            from fixture.sensor_monitor import SensorReader, SensorMonitorApp
            controller = SensorReader(config)
            app = SensorMonitorApp(root, controller, ROOT, args.config, args.fullscreen)
        else:
            esc = PigpioESC(config)
            sensors = MCCSensors(config)
            controller = Controller(config, esc, sensors, args.mode, args.data_dir)
            # Drain the scan while widgets/fonts load; output stays disarmed.
            controller.start()
            app = FixtureApp(root, controller, ROOT, args.config, args.fullscreen)
        # Finish initial layout/font/paint work before presenting live controls.
        # Do not run a nested event loop or synthesize motor/input commands.
        root.update_idletasks()
        root.deiconify()
        print(f"Drone Motor Test Fixture | native desktop | {args.mode.upper()}", flush=True)
        print("Sensor diagnostics only; motor disabled. File > Export saves displayed points." if args.mode=="sensors"
              else f"Run files: {args.data_dir.resolve()}", flush=True)
        signal.signal(signal.SIGTERM, lambda *_: app.close(prompt=False))
        signal.signal(signal.SIGINT, lambda *_: app.close(prompt=False))
        root.mainloop()
    except Exception as exc:
        parser.exit(1, f"Application error: {exc}\n")
    finally:
        if controller:
            controller.close()
        elif esc:
            esc.close()
            if sensors: sensors.close()
        if hardware_lock:
            hardware_lock.close()
        if library_lock:
            library_lock.close()
        if root:
            try:
                root.destroy()
            except tk.TclError:
                pass

if __name__ == "__main__":
    main()
