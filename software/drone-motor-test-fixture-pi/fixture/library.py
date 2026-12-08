"""Local run library, portable archives and ML-friendly CSV export."""
import csv
import json
import re
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from .metadata import identified, validate_metadata, KEYS
from .recording import FIELDS
from .display_time import format_mst

def utcnow():
    return datetime.now(timezone.utc)

def atomic_json(path, value):
    path = Path(path)
    temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)

class RunLibrary:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.errors = []

    def path(self, run_id, suffix):
        if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", run_id):
            raise ValueError("Invalid run identifier")
        return self.directory / (run_id + suffix)

    def list(self, discarded=False):
        rows, self.errors = [], []
        for path in self.directory.glob("*.json"):
            try:
                meta = json.loads(path.read_text(encoding="utf-8-sig"))
                if self.path(meta["id"], ".json") != path:
                    raise ValueError("Run identifier does not match filename")
                if not self.path(meta["id"], ".csv").is_file():
                    raise ValueError("Run CSV is missing")
                if bool(meta.get("discarded")) == discarded:
                    rows.append(meta)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self.errors.append(f"{path.name}: {exc}")
        return sorted(rows, key=lambda m: m.get("started_utc", ""), reverse=True)

    def get(self, run_id):
        return json.loads(self.path(run_id, ".json").read_text(encoding="utf-8-sig"))

    def update(self, run_id, **changes):
        meta = self.get(run_id)
        if not meta.get("ended_utc"):
            raise ValueError("Stop the test before changing its recording")
        if "specimen" in changes:
            changes["specimen"] = validate_metadata(changes["specimen"])
        meta.update(changes)
        atomic_json(self.path(run_id, ".json"), meta)
        return meta

    @staticmethod
    def expires(meta):
        # Old files, retained specimens, interrupted/active records are never auto-deleted.
        if meta.get("schema_version") != 2 or meta.get("saved") or identified(meta.get("specimen", {})) or not meta.get("ended_utc"):
            return None
        try:
            ended=datetime.fromisoformat(meta["ended_utc"])
            if ended.tzinfo is None:return None
            return ended + timedelta(days=3)
        except (ValueError,TypeError,OverflowError):
            return None  # Preserve records with unrecognized timestamps.

    @classmethod
    def status(cls, meta):
        if meta.get("discarded"): return "Discarded"
        if not meta.get("ended_utc"): return "Interrupted / incomplete"
        if meta.get("saved"): return "Saved"
        if identified(meta.get("specimen", {})): return "Identified - retained"
        expiry = cls.expires(meta)
        return "Temporary until " + format_mst(expiry, "%b %d %H:%M %Z") if expiry else "Legacy - retained"

    def expire(self, now=None):
        now, deleted = now or utcnow(), []
        for meta in self.list() + self.list(discarded=True):
            expiry = self.expires(meta)
            if expiry and expiry <= now:
                # Only the exact validated two files for this known record.
                self.path(meta["id"], ".csv").unlink(missing_ok=True)
                self.path(meta["id"], ".json").unlink(missing_ok=True)
                deleted.append(meta["id"])
        return deleted

    def completed(self):
        return [m for m in self.list() if m.get("ended_utc")]

    def pending(self):
        return [m for m in self.completed() if m.get("schema_version") == 2 and not m.get("saved")]

    def save_bundle(self, destination, ids=None):
        records = self.completed() if ids is None else [self.get(i) for i in ids]
        if not records: raise ValueError("There are no completed runs to save")
        if any(not m.get("ended_utc") for m in records): raise ValueError("Stop recording before saving")
        dest = Path(destination)
        if dest.resolve().parent == self.directory.resolve():
            raise ValueError("Choose a location outside the internal run library")
        temp = dest.with_name(dest.name + "." + uuid4().hex + ".tmp")
        try:
            with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                manifest = {"format": "drone-motor-test-fixture", "version": 2, "saved_utc": utcnow().isoformat(),
                            "runs": [m["id"] for m in records]}
                archive.writestr("manifest.json", json.dumps(manifest, indent=2))
                for meta in records:
                    kept = dict(meta, saved=True, discarded=False)
                    archive.writestr("runs/"+meta["id"]+".json", json.dumps(kept, indent=2, allow_nan=False))
                    archive.write(self.path(meta["id"], ".csv"), "runs/"+meta["id"]+".csv")
            with zipfile.ZipFile(temp) as archive:
                if archive.testzip(): raise OSError("Archive integrity check failed")
            temp.replace(dest)
            # Retain locally only after the portable file has succeeded.
            for meta in records: self.update(meta["id"], saved=True, saved_utc=utcnow().isoformat())
        finally:
            temp.unlink(missing_ok=True)
        return len(records)

    def import_bundle(self, source):
        # Read exact members, never extract user-supplied paths.
        imported = []
        with zipfile.ZipFile(source) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            if manifest.get("format") != "drone-motor-test-fixture" or manifest.get("version") != 2:
                raise ValueError("This is not a supported test archive")
            prepared = []
            for old_id in manifest["runs"]:
                self.path(old_id, ".csv")
                meta = json.loads(archive.read("runs/"+old_id+".json"))
                if meta.get("id") != old_id or not meta.get("ended_utc"):
                    raise ValueError("Archive contains an invalid or incomplete run")
                validate_metadata(meta.get("specimen", {}))
                csv_name = "runs/"+old_id+".csv"
                # Verify all CRCs before making anything visible in the library.
                with archive.open(csv_name) as data:
                    while data.read(1024*1024): pass
                prepared.append((old_id, meta, csv_name))
            for old_id, meta, csv_name in prepared:
                new_id = old_id if not self.path(old_id, ".json").exists() and not self.path(old_id, ".csv").exists() else old_id[:80]+"-"+uuid4().hex[:8]
                meta.update(id=new_id, imported_from_id=old_id, saved=True, discarded=False)
                dest = self.path(new_id, ".csv")
                try:
                    with archive.open(csv_name) as data, dest.open("xb") as output:
                        while chunk := data.read(1024*1024): output.write(chunk)
                    atomic_json(self.path(new_id, ".json"), meta)
                except Exception:
                    dest.unlink(missing_ok=True)
                    raise
                imported.append(new_id)
        return imported

    def export_csv(self, destination, ids=None):
        records = self.completed() if ids is None else [self.get(i) for i in ids]
        if not records: raise ValueError("There are no completed runs to export")
        dest = Path(destination)
        if dest.resolve().parent == self.directory.resolve():
            raise ValueError("Choose a location outside the internal run library")
        extra = ["run_id", "run_label", "started_utc", "tare_n", "test_plan_json", "configuration_json"] + KEYS
        temp = dest.with_name(dest.name+"."+uuid4().hex+".tmp")
        total = 0
        try:
            with temp.open("w", newline="", encoding="utf-8") as output:
                writer = csv.DictWriter(output, extra+FIELDS, extrasaction="ignore")
                writer.writeheader()
                for meta in records:
                    if not meta.get("ended_utc"): raise ValueError("Stop recording before exporting")
                    info = dict(meta.get("specimen", {}), run_id=meta["id"], run_label=meta.get("label", ""),
                                started_utc=meta.get("started_utc"), tare_n=meta.get("tare_n"),
                                test_plan_json=json.dumps(meta.get("test_plan", {}), separators=(",", ":")),
                                configuration_json=json.dumps(meta.get("config", {}), separators=(",", ":")))
                    with self.path(meta["id"], ".csv").open(newline="", encoding="utf-8-sig") as data:
                        for row in csv.DictReader(data):
                            writer.writerow(dict(row, **info))
                            total += 1
            temp.replace(dest)
        finally:
            temp.unlink(missing_ok=True)
        return total

    def chart_rows(self, run_id, limit=3000):
        path = self.path(run_id, ".csv")
        with path.open(encoding="utf-8-sig", newline="") as data:
            total = sum(1 for _ in csv.DictReader(data))
        stride = max(1, (total+limit-1)//limit)
        rows = []
        with path.open(encoding="utf-8-sig", newline="") as data:
            for i, row in enumerate(csv.DictReader(data)):
                if i % stride == 0 or i == total-1:
                    rows.append({k: v if k in ("utc", "mode", "state", "temperature_calibration_status") else float(v) if v else None for k,v in row.items()})
        return rows, total
