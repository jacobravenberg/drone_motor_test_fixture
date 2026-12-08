"""Control state machine. Motor output, sampling and UI never share a blocking DAQ read."""
import copy
import threading
import time
from collections import deque
from datetime import datetime, timezone, timedelta
from .config import number, METRICS, validate
from .filtering import FilterBank
from .metadata import validate_metadata
from .recording import BufferedRunLog as RunLog

class Controller:
    def __init__(self, config, esc, sensors, mode, run_dir, clock=time.monotonic):
        self.config, self.esc, self.sensors = config, esc, sensors
        self.mode, self.run_dir, self.clock = mode, run_dir, clock
        if hasattr(sensors, "actual_hz"):
            config["sample_hz"] = sensors.actual_hz
        self.filters = FilterBank(config["sample_hz"], config.get("filter", {"kind":"off"}))
        self.filtered = {}
        self.ramp = None
        self.hold_started = None
        self.utc_epoch = datetime.now(timezone.utc)
        self.last_history = float("-inf")
        self.lock = threading.RLock()
        self.state = "IDLE"
        self.message = "Hardware ready; verify fixture before arming"
        self.target = self.output = self.tare_n = 0.0
        self.epoch = self.last_tick = clock()
        self.latest = None
        self.sensor_at = None
        self.sensor_error = None
        self.sensor_seq = self.logged_seq = self.history_seq = 0
        self.history = deque(maxlen=3000)
        self.owner = self.run_token = None
        self.command_seq = -1
        self.last_ui = self.armed_at = self.run_started = 0
        self.log = None
        self.finishing_logs = []
        self.last_run_id = None
        self.exit_event = threading.Event()
        self.threads = []
        self.closed = False

    def ingest(self, data, at=None):
        """Only called after a complete, successful sensor read."""
        for key in (*METRICS, "raw_thrust_v", "raw_current_v", "raw_voltage_v"):
            number(data[key], key)
        if data.get("raw_temperature_c") is not None:
            number(data["raw_temperature_c"], "raw_temperature_c")
        with self.lock:
            if self.closed:
                return
            self.sensor_error = None
            self.latest = dict(data)
            self.sensor_at = self.clock() if at is None else at
            self.sensor_seq += 1
            self._filter_latest()
            row = self._sample(self.sensor_at)
            self._record(row)
            # Check every acquired sample, before display reduction or smoothing.
            if self.state in ("ARMING", "ARMED"):
                error = self._health_error(self.clock())
                if error: self._stop(error, fault=True)

    def _filter_latest(self):
        values = dict(self.latest)
        values["thrust_n"] -= self.tare_n
        self.filtered = self.filters.process(values)

    def _record(self, row):
        now = row["t_s"]
        if now - self.last_history >= .049:
            self.last_history = now
            self.history_seq += 1
            row["seq"] = self.history_seq
            self.history.append(row)
        if self.log is not None and row["run_s"] >= 0:
            try: self.log.write(row)
            except Exception as exc: self._stop("Run recording failed: " + str(exc), fault=True)

    def configure_test(self, candidate):
        """Change run settings only while stopped; acquisition rate needs a restart."""
        with self.lock:
            if self.state != "IDLE": raise ValueError("Stop and reset before editing test settings")
            validate(candidate, hardware=self.mode == "hardware")
            if candidate["sample_hz"] != self.config["sample_hz"]:
                raise ValueError("Restart the app to change acquisition rate")
            self.config.update(copy.deepcopy(candidate))
            self.filters = FilterBank(self.config["sample_hz"], self.config.get("filter", {"kind":"off"}))
            if self.latest: self._filter_latest()


    def _health_error(self, now):
        if self.sensor_error:
            return self.sensor_error
        if self.latest is None or self.sensor_at is None:
            return "Waiting for sensors"
        if now - self.sensor_at > self.config["limits"]["sensor_timeout_seconds"]:
            return "Sensor data timed out"
        v, lim = self.latest, self.config["limits"]
        if abs(v["current_a"]) > lim["max_current_a"]:
            return "Current limit exceeded"
        if abs(v["thrust_n"] - self.tare_n) > lim["max_thrust_n"]:
            return "Thrust limit exceeded"
        if max(v["temperature_c"], v.get("raw_temperature_c", v["temperature_c"])) > lim["max_temperature_c"]:
            return "Temperature limit exceeded"
        if v["voltage_v"] > lim["max_voltage_v"]:
            return "Voltage limit exceeded"
        if v["voltage_v"] < lim["min_voltage_v"]:
            return "Supply voltage below minimum"
        return None

    def arm(self, client, label="Untitled run", specimen=None, plan=None):
        with self.lock:
            if self.closed:
                raise ValueError("Controller is closed")
            self._check_recordings()
            if any(not log.done.is_set() for log in self.finishing_logs):
                raise ValueError("Previous recording is still being saved; try again shortly")
            if self.state != "IDLE":
                raise ValueError("Disarm or reset the fault before arming")
            error = self._health_error(self.clock())
            if error:
                raise ValueError(error)
            specimen = validate_metadata(specimen or {})
            if plan is not None:
                plan = {"type":"ramp",
                        "target_pct":number(plan["target_pct"], "Ramp target", 0, self.config["limits"]["max_throttle_pct"]),
                        "ramp_rate_pct_s":number(plan["ramp_rate_pct_s"], "Ramp rate", .1, self.config["limits"]["ramp_up_pct_per_second"]),
                        "hold_seconds":number(plan["hold_seconds"], "Hold seconds", 0, 86400)}
            # Record creation must succeed before any arming pulse is sent.
            log = RunLog(self.run_dir, self.config, self.mode, self.tare_n, str(label), specimen, plan)
            self.log = log
            self.owner, self.run_token = client, log.id
            self.last_run_id = log.id
            self.command_seq = -1
            self.last_ui = self.armed_at = self.run_started = self.clock()
            self.target = self.output = 0.0
            self.ramp, self.hold_started = plan, None
            self.filters = FilterBank(self.config["sample_hz"], self.config.get("filter", {"kind":"off"}))
            self._filter_latest()
            self.state = "ARMING"
            self.message = "Holding minimum PWM for ESC arming"
            try:
                self.esc.write(0, True)
            except Exception as exc:
                self._stop("ESC output error: " + str(exc), fault=True)
                raise ValueError(self.message) from exc
            self._record(self._sample(self.clock()))
            return self.run_token

    def command(self, client, token, seq, target=None):
        # None is a heartbeat only; it never overwrites the current ramp target.
        if target is not None:
            target = number(target, "throttle", 0, self.config["limits"]["max_throttle_pct"])
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            raise ValueError("Invalid command sequence")
        with self.lock:
            if self.state not in ("ARMING", "ARMED") or client != self.owner or token != self.run_token:
                raise ValueError("This interface does not own an active run")
            if seq <= self.command_seq:
                raise ValueError("Stale command")
            if self.state == "ARMING" and target not in (0, None):
                raise ValueError("Wait for ESC arming at zero throttle")
            self.command_seq, self.last_ui = seq, self.clock()
            if target is not None:
                self.target = target
                if self.state == "ARMED":
                    self.ramp, self.hold_started = None, None

    def _stop(self, reason, fault=False):
        """Remove pulses before disk writes. Failure stays visibly latched."""
        self.target = self.output = 0.0
        self.ramp, self.hold_started = None, None
        self.owner = self.run_token = None
        try:
            self.esc.write(0, False)
        except Exception as exc:
            fault = True
            reason += "; OUTPUT STOP UNCONFIRMED: " + str(exc) + ". Use physical power cutoff."
        self.state = "FAULT" if fault else "IDLE"
        self.message = reason
        if self.log is not None:
            log, self.log = self.log, None
            try:
                log.close(reason)
                self.finishing_logs.append(log)
            except Exception as exc:
                self.state = "FAULT"
                self.message += "; log finalization failed: " + str(exc)

    def stop(self, reason="Stopped by operator", fault=False):
        with self.lock:
            # An ordinary stop must not silently clear a latched fault.
            self._stop(reason if self.state != "FAULT" else self.message,
                       fault=fault or self.state == "FAULT")

    def reset(self):
        with self.lock:
            if self.state != "FAULT":
                raise ValueError("No fault to reset")
            error = self._health_error(self.clock())
            if error:
                raise ValueError(error)
            try:
                self.esc.write(0, False)
            except Exception as exc:
                raise ValueError("Output stop is still unconfirmed") from exc
            self.state, self.message = "IDLE", "Fault reset. Arm manually to start a new run."
            self.target = self.output = 0.0

    def tare(self):
        with self.lock:
            if self.state != "IDLE":
                raise ValueError("Tare only while disarmed")
            if self.latest is None or self.sensor_at is None or self.clock() - self.sensor_at > self.config["limits"]["sensor_timeout_seconds"]:
                raise ValueError("A fresh sensor reading is required")
            self.tare_n = self.latest["thrust_n"]
            self.filters = FilterBank(self.config["sample_hz"], self.config.get("filter", {"kind":"off"}))
            self._filter_latest()
            self.message = f"Load tared by {self.tare_n:.3f} N for this session"

    def tick(self):
        with self.lock:
            if self.closed:
                return
            self._check_recordings()
            now = self.clock()
            elapsed = now - self.last_tick
            dt = min(max(elapsed, 0), 0.1)
            self.last_tick = now
            if self.state in ("ARMING", "ARMED"):
                error = self._health_error(now)
                if now - self.last_ui > self.config["limits"]["ui_timeout_seconds"]:
                    error = f"Interface heartbeat lost (no UI update for {now-self.last_ui:.2f} s)"
                if elapsed > self.config["limits"]["ui_timeout_seconds"]:
                    error = "Control loop delayed"
                if error:
                    self._stop(error, fault=True)
                else:
                    if self.state == "ARMING" and now - self.armed_at >= self.config["esc"]["arming_seconds"]:
                        self.state, self.message = "ARMED", "Armed. Move the slider to command throttle."
                    if self.state == "ARMED" and self.ramp:
                        self.target = self.ramp["target_pct"]
                        self.message = "Ramping to target" if self.hold_started is None else "Holding target"
                    requested = self.target if self.state == "ARMED" else 0
                    # Increasing throttle is limited; decreasing throttle is immediate.
                    self.output = min(requested, self.output + (self.ramp["ramp_rate_pct_s"] if self.ramp else self.config["limits"]["ramp_up_pct_per_second"]) * dt)
                    try:
                        self.esc.write(self.output, True)
                    except Exception as exc:
                        self._stop("ESC output error: " + str(exc), fault=True)
                    if self.state == "ARMED" and self.ramp and abs(self.output-self.target) < 1e-9:
                        if self.hold_started is None: self.hold_started = now
                        if now-self.hold_started >= self.ramp["hold_seconds"]:
                            self._stop("Ramp and hold completed")

    def _check_recordings(self):
        if self.log is not None and self.log.error:
            self._stop("Run recording failed: " + str(self.log.error), fault=True)
        for log in list(self.finishing_logs):
            if log.done.is_set():
                self.finishing_logs.remove(log)
                if log.error:
                    self._stop("Run finalization failed: " + str(log.error), fault=True)

    def wait_for_logs(self, timeout=2):
        """Only use while stopped or in tests; never block the active control loop."""
        return all(log.wait(timeout) for log in list(self.finishing_logs))

    def sensor_failed(self, error):
        with self.lock:
            if self.closed:
                return
            self.sensor_error = "Sensor error: " + str(error)
            self._stop(self.sensor_error, fault=True)

    def _sample(self, now):
        row = dict(self.latest)
        row["thrust_n"] -= self.tare_n
        power = row["voltage_v"] * row["current_a"]
        row.update(utc=(self.utc_epoch + timedelta(seconds=now-self.epoch)).isoformat(),
                   t_s=round(now - self.epoch, 4), run_s=round(now - self.run_started, 4) if self.log else 0,
                   state=self.state, target_pct=self.target, output_pct=self.output,
                   pulse_us=self.esc.pulse_us, power_w=power,
                   efficiency_g_per_w=(row["thrust_n"] / 9.80665 * 1000 / power) if power > 0.5 else None,
                   sensor_age_s=round(max(0,self.clock() - self.sensor_at), 4), mode=self.mode)
        row.update(self.filtered)
        return row

    def snapshot(self, since=0, include_history=True):
        with self.lock:
            now = self.clock()
            return {"state": self.state, "message": self.message, "mode": self.mode,
                    "target_pct": self.target, "output_pct": self.output, "pulse_us": self.esc.pulse_us,
                    "owner": self.owner, "run_id": self.run_token, "last_run_id": self.last_run_id,
                    "tare_n": self.tare_n, "health_error": self._health_error(now),
                    "sample": self._sample(self.sensor_at) if self.latest else None,
                    "ramp": copy.deepcopy(self.ramp),
                    "history": [r for r in self.history if r["seq"] > since] if include_history else [],
                    "seq": self.history_seq, "recording": self.log is not None,
                    "arming_remaining": max(0, self.config["esc"]["arming_seconds"] - (now - self.armed_at)) if self.state == "ARMING" else 0}

    def start(self):
        def sampler():
            while not self.exit_event.is_set():
                started = self.clock()
                try:
                    with self.lock:
                        throttle = self.output
                    # Vendor I/O remains outside the control lock.
                    batch = self.sensors.read_batch(throttle) if hasattr(self.sensors, "read_batch") else [self.sensors.read(throttle)]
                    for data in batch:
                        if self.exit_event.is_set(): break
                        self.ingest(data, data.pop("_sample_at", None))
                except Exception as exc:
                    if not self.exit_event.is_set():
                        self.sensor_failed(exc)
                self.exit_event.wait(.001 if hasattr(self.sensors, "read_batch") else max(0, 1 / self.config["sample_hz"] - (self.clock() - started)))
        def control():
            while not self.exit_event.is_set():
                try:
                    self.tick()
                except Exception as exc:
                    self.stop("Control error: " + str(exc), fault=True)
                self.exit_event.wait(0.05)
        self.threads = [threading.Thread(target=sampler, name="sensors", daemon=True),
                        threading.Thread(target=control, name="control", daemon=True)]
        for thread in self.threads:
            thread.start()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.exit_event.set()
        self.stop("Application closed")
        for thread in self.threads:
            thread.join(timeout=1)
        self.wait_for_logs()
        try:
            self.esc.close()
        finally:
            self.sensors.close()
