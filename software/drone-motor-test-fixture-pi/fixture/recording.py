"""Run files are ordinary CSV + JSON, so Excel/Python/MATLAB can read them."""
import csv
import copy
import time
import queue
import threading
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

FIELDS = ["utc", "t_s", "run_s", "state", "target_pct", "output_pct", "pulse_us",
          "thrust_n", "current_a", "voltage_v", "temperature_c", "power_w",
          "efficiency_g_per_w", "raw_thrust_v", "raw_current_v", "raw_voltage_v",
          "sensor_age_s", "mode", "sample_index", "temperature_age_s",
          "raw_temperature_c", "corrected_temperature_c", "temperature_calibration_status",
          "filtered_thrust_n", "filtered_current_a", "filtered_voltage_v",
          "filtered_temperature_c", "filtered_power_w", "filtered_efficiency_g_per_w", "filter_warmup"]

class RunLog:
    def __init__(self, directory, config, mode, tare, label, specimen=None, test_plan=None):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
        self.meta_path = self.directory / (self.id + ".json")
        self.metadata = {"id": self.id, "label": label[:100], "mode": mode,
                         "started_utc": datetime.now(timezone.utc).isoformat(),
                         "ended_utc": None, "stop_reason": None, "samples": 0,
                         "tare_n": tare, "config": copy.deepcopy(config),
                         "schema_version": 2, "specimen": copy.deepcopy(specimen or {}),
                         "test_plan": copy.deepcopy(test_plan or {"type": "manual"}),
                         "saved": False, "discarded": False, "retention_days": 3,
                         "timing": "ADC scan-relative sample time; host UTC estimate; output is commanded, not measured"}
        self._save()
        self.file = (self.directory / (self.id + ".csv")).open("x", newline="", encoding="utf-8")
        self.writer = csv.DictWriter(self.file, FIELDS, extrasaction="ignore")
        self.writer.writeheader()
        self.file.flush()
        self.last_flush = time.monotonic()
    def _save(self):
        temp = self.meta_path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.metadata, indent=2, allow_nan=False), encoding="utf-8")
        temp.replace(self.meta_path)
    def write(self, sample):
        self.writer.writerow(sample)
        if time.monotonic() - self.last_flush >= 1:
            self.file.flush()
            self.last_flush = time.monotonic()
        self.metadata["samples"] += 1
    def close(self, reason):
        self.file.close()
        self.metadata["ended_utc"] = datetime.now(timezone.utc).isoformat()
        self.metadata["stop_reason"] = reason
        self._save()


class BufferedRunLog:
    """Disk I/O runs outside the control thread; a bounded backlog faults the run."""
    def __init__(self, *args):
        self.sink = RunLog(*args)  # Must succeed before any motor pulse.
        self.id = self.sink.id
        self.error = None
        self.reason = "Application interrupted"
        self.pending = queue.Queue(maxsize=max(256, int(self.sink.metadata["config"]["sample_hz"] * 4)))
        self.closing = threading.Event()
        self.done = threading.Event()
        self.worker = threading.Thread(target=self._worker, name="run-writer", daemon=True)
        self.worker.start()

    def write(self, sample):
        if self.error:
            raise OSError(str(self.error))
        if self.closing.is_set():
            raise OSError("Recording already closing")
        try:
            self.pending.put_nowait(dict(sample))
        except queue.Full:
            raise OSError("Recording queue full: storage cannot keep up")

    def close(self, reason):
        self.reason = reason
        self.closing.set()

    def wait(self, timeout=2):
        return self.done.wait(timeout)

    def _worker(self):
        try:
            while not self.closing.is_set() or not self.pending.empty():
                try:
                    row = self.pending.get(timeout=0.05)
                except queue.Empty:
                    continue
                self.sink.write(row)
        except Exception as exc:
            self.error = exc
        finally:
            try:
                reason = self.reason
                if self.error:
                    reason += "; recording failure: " + str(self.error)
                self.sink.close(reason)
            except Exception as exc:
                self.error = self.error or exc
            self.done.set()
