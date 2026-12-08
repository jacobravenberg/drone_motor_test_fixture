"""Explicit units and unknown values make run metadata useful outside this app."""
import math

# key, label, numeric type (None means text), unit; fields are optional.
GROUPS = {
    "Motor": [
        ("motor_id","Motor identifier",None,""),("motor_brand","Brand",None,""),
        ("motor_model","Model",None,""),("motor_kv","KV",float,"rpm/V"),
        ("motor_diameter_mm","Outer diameter",float,"mm"),("motor_length_mm","Body length",float,"mm"),
        ("stator_diameter_mm","Stator diameter",float,"mm"),("stator_height_mm","Stator height",float,"mm"),
        ("motor_coil_count","Number of coils",int,""),("motor_slot_count","Stator slots",int,""),
        ("motor_magnet_poles","Magnet poles",int,""),("motor_mass_g","Motor mass",float,"g")],
    "Propeller": [
        ("prop_id","Propeller identifier",None,""),("prop_brand","Brand",None,""),("prop_model","Model",None,""),
        ("prop_diameter_in","Diameter",float,"in"),("prop_pitch_in","Pitch",float,"in"),
        ("prop_blade_count","Blades",int,""),("prop_material","Material",None,""),
        ("prop_mass_g","Propeller mass",float,"g"),("rotation","Rotation (CW/CCW)",None,"")],
    "ESC & conditions": [
        ("esc_brand","ESC brand",None,""),("esc_model","ESC model",None,""),
        ("esc_firmware","ESC firmware",None,""),("esc_rating_a","ESC rating",float,"A"),
        ("battery_chemistry","Battery chemistry",None,""),("battery_cells","Series cells",int,""),
        ("battery_capacity_mah","Capacity",float,"mAh"),("ambient_temperature_c","Ambient temperature",float,"C"),
        ("ambient_pressure_kpa","Ambient pressure",float,"kPa"),("notes","Notes",None,"")]
}
FIELDS = [item for group in GROUPS.values() for item in group]
KEYS = [item[0] for item in FIELDS]

def validate_metadata(data):
    result = {}
    for key, label, numeric, unit in FIELDS:
        value = data.get(key)
        if value is None or str(value).strip()=="":
            result[key] = None
        elif numeric:
            if isinstance(value,bool):
                raise ValueError(f"{label} must be numeric")
            try: number = float(value)
            except (TypeError,ValueError): raise ValueError(f"{label} must be numeric")
            if not math.isfinite(number) or (key != "ambient_temperature_c" and number <= 0):
                raise ValueError(f"{label} must be a finite positive value")
            if numeric is int and number != int(number):
                raise ValueError(f"{label} must be a whole number")
            result[key] = numeric(number)
        else:
            text = str(value).strip()
            if len(text)>2000: raise ValueError(f"{label} is too long")
            result[key] = text
    return result

def identified(data):
    motor = bool(data.get("motor_id") or (data.get("motor_brand") and data.get("motor_model")))
    prop = bool(data.get("prop_id") or (data.get("prop_diameter_in") and data.get("prop_pitch_in") and data.get("prop_blade_count")))
    return motor and prop

def summary(data):
    motor = data.get("motor_id") or " ".join(str(data.get(k) or "") for k in ("motor_brand","motor_model")).strip() or "Unidentified motor"
    prop = data.get("prop_id") or (f"{data['prop_diameter_in']:g} x {data.get('prop_pitch_in') or '?'} in" if data.get("prop_diameter_in") else "unidentified propeller")
    return f"{motor} / {prop}"
