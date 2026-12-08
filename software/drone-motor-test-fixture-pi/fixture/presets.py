"""Independent, local specimen presets; recorded runs keep their own snapshots."""
import json
from pathlib import Path
from uuid import uuid4
from .library import atomic_json, utcnow
from .metadata import GROUPS, validate_metadata
from .display_time import format_mst


def group_values(group, data):
    keys = [field[0] for field in GROUPS[group]]
    validated = validate_metadata({key: data.get(key) for key in keys})
    return {key: validated[key] for key in keys}


def signature(group, data):
    return group, json.dumps(group_values(group, data), sort_keys=True)


def default_title(group, data):
    if group == "Motor":
        title = data.get("motor_id") or " ".join(str(data.get(k) or "") for k in ("motor_brand", "motor_model")).strip()
        if data.get("motor_kv"):
            title = (title + " · " if title else "") + f"{data['motor_kv']:g} KV"
    elif group == "Propeller":
        title = data.get("prop_id") or " ".join(str(data.get(k) or "") for k in ("prop_brand", "prop_model")).strip()
        if data.get("prop_diameter_in"):
            size = f"{data['prop_diameter_in']:g} x {data.get('prop_pitch_in') or '?'} in"
            title = (title + " · " if title else "") + size
        if data.get("prop_blade_count"):
            title = (title + " · " if title else "") + f"{data['prop_blade_count']} blades"
    else:
        title = " ".join(str(data.get(k) or "") for k in ("esc_brand", "esc_model")).strip()
        if data.get("battery_cells"):
            title = (title + " · " if title else "") + f"{data['battery_cells']}S"
    if not title:
        first = next((f"{label}: {data[key]}" for key, label, _, _ in GROUPS[group] if data.get(key) is not None), "")
        title = group + (" · " + first if first else "")
    return " ".join(title.split())[:120]


def details(group, data):
    lines = []
    for key, label, _, unit in GROUPS[group]:
        value = data.get(key)
        display = "Unknown" if value is None else f"{value:g}" if isinstance(value, (int, float)) else str(value)
        lines.append(f"{label}: {display}" + (f" {unit}" if unit and value is not None else ""))
    return "\n".join(lines)


class PresetStore:
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        if not self.path.exists():
            return []
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8-sig"))
            if doc.get("version") != 1 or not isinstance(doc.get("items"), list):
                raise ValueError("Unsupported configuration library")
            items = []
            for item in doc["items"]:
                if item["group"] not in GROUPS or not isinstance(item["title"], str) or not item["title"].strip():
                    raise ValueError("Invalid configuration entry")
                values = group_values(item["group"], item["values"])
                if not any(v is not None for v in values.values()):
                    raise ValueError("Empty configuration entry")
                items.append(dict(item, values=values))
            return items
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ValueError("Cannot read configurations.settings. Preserve the file and repair it before saving configurations.") from exc

    @staticmethod
    def add(items, group, data, title=None):
        values = group_values(group, data)
        if not any(v is not None for v in values.values()):
            if title is not None:
                raise ValueError("Enter at least one specification before saving this configuration.")
            return
        if title is not None:
            title = " ".join(title.split())
            if not title or len(title) > 120:
                raise ValueError("Give this configuration a name of 1 to 120 characters.")
        existing = next((item for item in items if signature(item["group"], item["values"]) == signature(group, values)), None)
        if existing:
            if title is not None:
                existing["title"] = title
                existing["updated_utc"] = utcnow().isoformat()
            return
        items.append(dict(id=uuid4().hex, group=group, title=title or default_title(group, values),
                          values=values, updated_utc=utcnow().isoformat()))

    def save(self, group, data, title):
        items = self.read()
        self.add(items, group, data, title)
        atomic_json(self.path, dict(version=1, items=items))

    def remember(self, data):
        items = self.read()
        before = json.dumps(items, sort_keys=True)
        for group in GROUPS:
            self.add(items, group, data)
        if json.dumps(items, sort_keys=True) != before:
            atomic_json(self.path, dict(version=1, items=items))

    def options(self, group, runs=()):
        items = [dict(item, source="Saved configuration") for item in self.read() if item["group"] == group]
        seen = {signature(group, item["values"]) for item in items}
        for run in runs:
            if run.get("discarded") or not run.get("ended_utc"):
                continue
            try:
                values = group_values(group, run.get("specimen", {}))
            except (ValueError, TypeError, AttributeError):
                continue
            key = signature(group, values)
            if key in seen or not any(value is not None for value in values.values()):
                continue
            seen.add(key)
            items.append(dict(id="run-" + str(run["id"]), group=group, title=default_title(group, values),
                              values=values, source=f"{run.get('label', 'Test')} · {format_mst(run.get('started_utc'))}"))
        return sorted(items, key=lambda item: item["title"].casefold())
