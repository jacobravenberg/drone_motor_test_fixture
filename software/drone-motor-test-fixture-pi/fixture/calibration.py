"""Measured calibration corrections; raw inputs are always retained."""
import copy
import json
import math
from pathlib import Path
from uuid import uuid4


def validate_temperature(profile):
    if not profile:
        return
    from .config import number
    if profile.get("kind") != "exponential_bias":
        raise ValueError("Unsupported temperature calibration kind")
    for key in ("anchor_c", "bias_c", "amplitude_c", "decay_c", "input_min_c", "input_max_c"):
        number(profile[key], "temperature calibration " + key)
    if profile["amplitude_c"] < 0 or profile["decay_c"] <= 0:
        raise ValueError("Temperature amplitude must be nonnegative and decay positive")
    if profile["input_min_c"] >= profile["input_max_c"] or profile["anchor_c"] != profile["input_min_c"]:
        raise ValueError("Temperature calibration needs an ordered range anchored at its minimum")


def temperature_fields(raw_c, config):
    profile = config.get("temperature_calibration")
    corrected = None
    status = "not_configured"
    if raw_c is None:
        status = "invalid"
    elif profile:
        if profile["input_min_c"] <= raw_c <= profile["input_max_c"]:
            bias = profile["bias_c"] + profile["amplitude_c"] * math.exp(
                -(raw_c-profile["anchor_c"]) / profile["decay_c"])
            corrected = raw_c-bias
            status = "applied"
        else:
            # Continue with the boundary bias, avoiding exponential growth far
            # below the measured interval. Preserve provenance in the CSV.
            boundary = max(profile["input_min_c"], min(profile["input_max_c"], raw_c))
            bias = profile["bias_c"] + profile["amplitude_c"] * math.exp(
                -(boundary-profile["anchor_c"]) / profile["decay_c"])
            corrected = raw_c-bias
            status = "boundary_bias_estimate"
    return dict(raw_temperature_c=raw_c, corrected_temperature_c=corrected,
                temperature_calibration_status=status)


def diagnostic_fields(sample, config):
    """Add measured load/temperature while keeping diagnostic ADC fields raw."""
    from .config import convert
    fields = temperature_fields(sample.get("raw_temperature_c", sample.get("temperature_c")), config)
    fields["calibrated_thrust_n"] = None
    calibration = config["channels"]["thrust_n"]
    if calibration.get("scale") is not None and calibration.get("offset") is not None:
        fields["calibrated_thrust_n"] = convert(sample["raw_thrust_v"], calibration)
    bounds = calibration.get("measured_range_v")
    load_input = sample["raw_thrust_v"]
    if calibration.get("input_transform") == "magnitude":
        load_input = abs(load_input)
    fields["load_calibration_status"] = ("not_configured" if fields["calibrated_thrust_n"] is None
        else "outside_range" if bounds and not bounds[0] <= load_input <= bounds[1]
        else "applied")
    return fields


def apply_update(config_path, update_path):
    """Merge only the supplied load/temperature calibration, backing up config."""
    from .config import load, validate
    path = Path(config_path)
    original = path.read_bytes()
    candidate = copy.deepcopy(load(path))
    update = json.loads(Path(update_path).read_text(encoding="utf-8"))
    if set(update) != {"load", "temperature_calibration"}:
        raise ValueError("Calibration update must contain only load and temperature_calibration")
    if candidate["channels"]["thrust_n"]["channel"] != update["load"]["channel"]:
        raise ValueError("This load calibration was measured for CH1; check the configured load channel")
    candidate["channels"]["thrust_n"].update(update["load"])
    candidate["temperature_calibration"] = update["temperature_calibration"]
    validate(candidate)
    # Keep every other setting and commissioning confirmation exactly as supplied.
    backup = path.with_name(path.name + ".before-calibration-" + uuid4().hex[:8] + ".bak")
    with backup.open("xb") as stream:
        stream.write(original)
    temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(candidate, indent=2, allow_nan=False)+"\n", encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return backup
