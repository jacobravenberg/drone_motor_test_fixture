"""Configuration checks and the one place that converts ADC volts to units."""
import json
import math
from pathlib import Path

METRICS = ("thrust_n", "current_a", "voltage_v", "temperature_c")
# Pins used by the stacked DAQ HAT interfaces/addressing or reserved EEPROM.
RESERVED_GPIO = {0, 1, 2, 3, 7, 8, 9, 10, 11, 12, 13, 21, 26}

def number(value, name, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if low is not None and value < low or high is not None and value > high:
        raise ValueError(f"{name} is outside {low}..{high}")
    return float(value)

def integer(value, name, low, high):
    number(value, name, low, high)
    if not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return int(value)

def validate(config, hardware=False):
    from .calibration import validate_temperature
    validate_temperature(config.get("temperature_calibration"))
    number(config["sample_hz"], "sample_hz", 10, 2000)
    from .filtering import validate_filter
    validate_filter(config.get("filter", {"kind":"off"}), config["sample_hz"])
    limits = config["limits"]
    number(limits["max_throttle_pct"], "max_throttle_pct", 1, 100)
    number(limits["ramp_up_pct_per_second"], "ramp rate", 0.1, 100)
    for key in ("max_current_a", "max_voltage_v", "max_thrust_n", "max_temperature_c"):
        number(limits[key], key, 0.1, 100000)
    number(limits["min_voltage_v"], "min_voltage_v", 0, limits["max_voltage_v"])
    for key in ("ui_timeout_seconds", "sensor_timeout_seconds"):
        number(limits[key], key, 0.25, 5)
    if limits["sensor_timeout_seconds"] <= 1 / config["sample_hz"]:
        raise ValueError("Sensor timeout must exceed one sample interval")
    esc = config["esc"]
    gpio = integer(esc["gpio_bcm"], "gpio_bcm", 2, 27)
    if gpio in RESERVED_GPIO:
        raise ValueError(f"BCM GPIO {gpio} conflicts with DAQ HAT/reserved pins")
    if esc["protocol"] != "servo_50hz":
        raise ValueError("This driver implements conventional 50 Hz servo pulses only")
    number(esc["min_pulse_us"], "min_pulse_us", 500, 2499)
    number(esc["max_pulse_us"], "max_pulse_us", esc["min_pulse_us"] + 1, 2500)
    number(esc["arming_seconds"], "arming_seconds", 1, 30)
    a, t = config["mcc128"], config["mcc134"]
    integer(a["address"], "MCC128 address", 0, 7)
    integer(t["address"], "MCC134 address", 0, 7)
    if a["address"] == t["address"]:
        raise ValueError("Stacked HAT addresses must be different")
    if a["mode"] not in ("SE", "DIFF") or a["range"] not in ("BIP_10V", "BIP_5V", "BIP_2V", "BIP_1V"):
        raise ValueError("Unsupported MCC128 input mode or range")
    integer(t["channel"], "thermocouple channel", 0, 3)
    if t["thermocouple"] not in tuple("TYPE_" + x for x in "JKTBERSN"):
        raise ValueError("Unsupported thermocouple type")
    used = []
    for key in ("thrust_n", "current_a", "voltage_v"):
        ch = config["channels"][key]
        used.append(integer(ch["channel"], key + " channel", 0, 7 if a["mode"] == "SE" else 3))
        if hardware or ch["scale"] is not None:
            if number(ch["scale"], key + " scale") == 0:
                raise ValueError("Calibration scale cannot be zero")
        if hardware or ch["offset"] is not None:
            number(ch["offset"], key + " offset")
    if len(set(used)) != len(used):
        raise ValueError("Each analog signal needs its own MCC128 channel")
    test = config.get("test", {})
    number(test.get("target_pct", 20), "Ramp target", 0, limits["max_throttle_pct"])
    number(test.get("ramp_rate_pct_s", 5), "Test ramp rate", .1, limits["ramp_up_pct_per_second"])
    number(test.get("hold_seconds", 5), "Hold seconds", 0, 86400)
    return config

def load(path, hardware=False):
    return validate(json.loads(Path(path).read_text(encoding="utf-8-sig")), hardware)

def convert(volts, calibration):
    """Engineering value = ADC volts * scale + offset. Keep signed readings."""
    measured = number(volts, "ADC voltage")
    if calibration.get("input_transform") == "magnitude":
        measured = abs(measured)
    result = measured * calibration["scale"] + calibration["offset"]
    return number(result, "calibrated value")

def two_point(v1, y1, v2, y2):
    """Use known physical values (newtons, amps, volts), not assumed sensor specs."""
    for n, v in zip(("v1", "y1", "v2", "y2"), (v1, y1, v2, y2)):
        number(v, n)
    if abs(v2 - v1) < 1e-9:
        raise ValueError("Calibration voltages must be distinct")
    scale = (y2 - y1) / (v2 - v1)
    offset = y1 - v1 * scale
    if number(scale, "calibration scale") == 0:
        raise ValueError("Known calibration values must be distinct")
    number(offset, "calibration offset")
    return {"scale": scale, "offset": offset}
