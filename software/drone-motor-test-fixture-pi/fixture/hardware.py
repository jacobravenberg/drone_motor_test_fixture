"""Hardware boundary. Adapt these classes if the ESC/protocol or sensors change."""
import math
import time
from .config import convert
from .calibration import temperature_fields

class PigpioESC:
    """Pi 3B+ / conventional servo PWM. No DShot or automatic ESC calibration."""
    def __init__(self, config):
        from .pigpio_service import connect
        self.config = config
        self.gpio = config["esc"]["gpio_bcm"]
        self.pi = connect(config)
        import pigpio
        self.pulse_us = 0
        try:
            self._check(self.pi.set_servo_pulsewidth(self.gpio, 0))
            self._check(self.pi.set_mode(self.gpio, pigpio.OUTPUT))
        except Exception:
            self.pi.stop()
            raise
    @staticmethod
    def _check(result):
        if result < 0:
            raise RuntimeError(f"pigpio write failed: {result}")
    def write(self, percent, enabled):
        e = self.config["esc"]
        pulse = round(e["min_pulse_us"] + percent / 100 * (e["max_pulse_us"] - e["min_pulse_us"])) if enabled else 0
        self._check(self.pi.set_servo_pulsewidth(self.gpio, pulse))
        self.pulse_us = pulse
    def close(self):
        try:
            self.write(0, False)
        finally:
            self.pi.stop()

class MCCSensors:
    """Continuous hardware-clocked ADC scans; separate 1 Hz thermocouple reads."""
    def __init__(self, config, raw_only=False):
        from daqhats import mcc128, mcc134, AnalogInputMode, AnalogInputRange, TcTypes, OptionFlags
        self.config = config
        self.raw_only = raw_only
        self.temperature_error = ""
        self.analog = mcc128(config["mcc128"]["address"])
        self.analog.a_in_mode_write(getattr(AnalogInputMode, config["mcc128"]["mode"]))
        self.analog.a_in_range_write(getattr(AnalogInputRange, config["mcc128"]["range"]))
        self.thermal = mcc134(config["mcc134"]["address"])
        self.thermal.tc_type_write(config["mcc134"]["channel"], getattr(TcTypes, config["mcc134"]["thermocouple"]))
        self.thermal.update_interval_write(1)
        self.tc_errors = {mcc134.OPEN_TC_VALUE, mcc134.OVERRANGE_TC_VALUE, mcc134.COMMON_MODE_TC_VALUE}
        self.temp = None
        self.temperature_fields = temperature_fields(None, config)
        self.temp_at = self.next_temp = 0
        self.range_volts = {"BIP_10V": 10, "BIP_5V": 5, "BIP_2V": 2, "BIP_1V": 1}[config["mcc128"]["range"]]
        self.channels = sorted(config["channels"], key=lambda key: config["channels"][key]["channel"])
        mask = sum(1 << config["channels"][key]["channel"] for key in self.channels)
        self.actual_hz = self.analog.a_in_scan_actual_rate(len(self.channels), config["sample_hz"])
        self.count = max(1, round(self.actual_hz * .05))
        self.index = 0
        self.started = time.monotonic()
        self.scanning = False
        try:
            self.analog.a_in_scan_start(mask, int(self.actual_hz*5), self.actual_hz, OptionFlags.CONTINUOUS)
            self.scanning = True
        except Exception:
            self.analog.a_in_scan_cleanup()
            raise

    def read_batch(self, throttle):
        now = time.monotonic()
        if now >= self.next_temp:
            temp = self.thermal.t_in_read(self.config["mcc134"]["channel"])
            if temp in self.tc_errors or not math.isfinite(temp):
                if not self.raw_only:
                    raise RuntimeError("Thermocouple open, overrange, or common-mode error")
                self.temperature_error = "Thermocouple open, overrange, or common-mode error"
                temp = None
            else:
                self.temperature_error = ""
            self.temp, self.temp_at, self.next_temp = temp, now, now+1
            self.temperature_fields = temperature_fields(temp, self.config)
        result = self.analog.a_in_scan_read(self.count, .25)
        if result.hardware_overrun or result.buffer_overrun:
            raise RuntimeError("ADC scan overrun; restart acquisition before another run")
        if not result.running or result.timeout or not result.data:
            raise RuntimeError("ADC scan stopped or timed out")
        n = len(self.channels)
        if len(result.data) % n:
            raise RuntimeError("Incomplete ADC scan frame")
        raw_names = {"thrust_n":"raw_thrust_v", "current_a":"raw_current_v", "voltage_v":"raw_voltage_v"}
        rows = []
        for offset in range(0, len(result.data), n):
            values = {}
            warnings = []
            for metric, raw in zip(self.channels, result.data[offset:offset+n]):
                if not math.isfinite(raw):
                    raise RuntimeError(f"{metric}: ADC invalid or at input-range rail")
                if abs(raw) >= self.range_volts*.999:
                    if not self.raw_only:
                        raise RuntimeError(f"{metric}: ADC invalid or at input-range rail")
                    warnings.append(f"{metric}: ADC at input-range rail")
                values[raw_names[metric]] = raw
                if not self.raw_only:
                    values[metric] = convert(raw, self.config["channels"][metric])
            self.index += 1
            corrected = self.temperature_fields["corrected_temperature_c"]
            values.update(self.temperature_fields)
            values.update(temperature_c=self.temp if self.raw_only or corrected is None else corrected,
                          temperature_age_s=max(0,time.monotonic()-self.temp_at),
                          sample_index=self.index, _sample_at=self.started+(self.index-1)/self.actual_hz)
            if self.raw_only:
                values.update(temperature_error=self.temperature_error,input_warning="; ".join(warnings))
            rows.append(values)
        return rows

    def read(self, throttle):
        return self.read_batch(throttle)[-1]

    def close(self):
        if self.scanning:
            try: self.analog.a_in_scan_stop()
            finally:
                self.analog.a_in_scan_cleanup()
                self.scanning = False
