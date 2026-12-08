"""Local durable recovery intent; never replays device commands at startup."""
import fcntl
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from .chroma import _unique_pairs
from .effects import LightTarget
from .sessions import DeviceState, StopPolicy


class RecoveryJournal:
    """One process per local journal. Sync only at ownership transitions, not frames.

    A failed durable update latches a fault until restart. A crash may leave
    conservative extra recovery entries, never a reason to blindly restore.
    """
    def __init__(self, directory, binding_keys):
        self.directory = Path(directory)
        self.path = self.directory / "recovery-v1.json"
        self.keys = dict(binding_keys)
        self.fault = False
        self._lock = None
        try:
            self._lock = os.open(self.directory / "recovery.lock",
                                 os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.records, self.maintenance = self.read_document(self.path)
            if not self.path.exists():
                self._save({})
            self.recovery = set(self.records)
        except BaseException:
            self.close()
            raise

    @classmethod
    def read_document(cls, path):
        path = Path(path)
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("invalid recovery journal")
        if not path.exists():
            return {}, {}
        raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
        if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int:
            raise ValueError("invalid recovery journal")
        version = raw["schema_version"]
        if (version not in (1, 2) or set(raw) !=
                ({"schema_version", "records"} if version == 1 else {"schema_version", "records", "maintenance"})
                or not isinstance(raw["records"], dict)):
            raise ValueError("invalid recovery journal")
        records, maintenance = raw["records"], raw.get("maintenance", {})
        if (not isinstance(maintenance, dict) or len(maintenance) > 1
                or (version == 2 and not maintenance) or set(records) & maintenance.keys()):
            raise ValueError("invalid maintenance reservation")
        for device, record in records.items():
            cls._validate(device, record)
        for device, record in maintenance.items():
            if (not isinstance(device, str) or not device or not isinstance(record, dict)
                    or set(record) != {"id", "binding", "phase"}
                    or not isinstance(record["id"], str) or not record["id"]
                    or not isinstance(record["binding"], str) or not record["binding"]
                    or record["phase"] != "reserved_no_dispatch"):
                raise ValueError("invalid maintenance record")
        return records, maintenance

    @classmethod
    def read_records(cls, path):
        records, maintenance = cls.read_document(path)
        if maintenance:
            raise ValueError("active maintenance requires maintenance-aware reader")
        return records

    @staticmethod
    def _validate(device, record):
        if (not isinstance(device, str) or not device or not isinstance(record, dict)
                or set(record) != {"id", "binding", "original", "policy"}
                or not isinstance(record["id"], str) or not record["id"]
                or not isinstance(record["binding"], str) or not record["binding"]):
            raise ValueError("invalid recovery record")
        StopPolicy(record["policy"])
        state = record["original"]
        if not isinstance(state, dict) or set(state) not in ({"power", "target"}, {"power", "target", "kelvin"}, {"power", "target", "native_hsv"}) or not isinstance(state["target"], dict):
            raise ValueError("invalid original state")
        return DeviceState(state["power"], LightTarget(**state["target"]), state.get("kelvin"), state.get("native_hsv"))

    def require_healthy(self):
        if self.fault or self._lock is None:
            raise OSError("recovery journal unavailable")

    def _save(self, records, maintenance=None):
        self.require_healthy()
        if maintenance is None:
            maintenance = self.maintenance
        if set(records) & maintenance.keys():
            raise ValueError("overlapping recovery and maintenance")
        # A legacy engine rejects v2 while a hold exists. Return to v1 only
        # after explicit unused-hold cancellation.
        document = ({"schema_version": 2, "records": records, "maintenance": maintenance}
                    if maintenance else {"schema_version": 1, "records": records})
        name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.directory,
                                             prefix=".recovery-", delete=False) as stream:
                name = stream.name
                json.dump(document, stream, allow_nan=False, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
            fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except BaseException:
            self.fault = True
            raise
        finally:
            if name is not None:
                try:
                    os.unlink(name)
                except FileNotFoundError:
                    pass
        self.records = records
        self.maintenance = maintenance

    def maintenance_conflicts(self, devices):
        # A removed or rebound identity must not bypass a held lamp by
        # re-enrolling it under a new registry key.
        if any(self.keys.get(d) != row["binding"] for d,row in self.maintenance.items()):
            return {d:"maintenance_binding_unresolved" for d in devices}
        return {d:"maintenance_reserved" for d in devices if d in self.maintenance}

    def reserve_maintenance(self, device):
        self.require_healthy()
        if self.maintenance or self.records or device not in self.keys:
            raise ValueError("maintenance reservation unavailable")
        record = {"id":uuid4().hex,"binding":self.keys[device],"phase":"reserved_no_dispatch"}
        self._save(self.records,{device:record})
        return record["id"]

    def cancel_unused_maintenance(self, device, record_id, no_restart_attempted):
        self.require_healthy()
        record = self.maintenance.get(device)
        if (no_restart_attempted is not True or record is None
                or record["id"] != record_id or self.keys.get(device) != record["binding"]
                or record["phase"] != "reserved_no_dispatch"):
            raise ValueError("maintenance cancellation identity or acknowledgment mismatch")
        # Not a reboot outcome or a hardware verification. No dispatch path
        # exists in this version. Never clear a future execution phase here.
        self._save(self.records,{})

    def maintenance_snapshot(self):
        return [{"device_id":d,"record_id":row["id"],"phase":row["phase"],
                 "binding_matches":self.keys.get(d)==row["binding"]}
                for d,row in sorted(self.maintenance.items())]

    def add(self, originals, policy):
        self.require_healthy()
        if set(originals) & self.records.keys() or self.maintenance_conflicts(originals):
            raise ValueError("device already recorded")
        records = dict(self.records)
        for device, state in originals.items():
            original = asdict(state)
            if state.kelvin is None:
                original.pop("kelvin")
            if state.native_hsv is None:
                original.pop("native_hsv")
            records[device] = {"id": uuid4().hex, "binding": self.keys[device],
                               "original": original, "policy": policy.value}
        self._save(records)

    def remove(self, devices):
        self.require_healthy()
        devices = set(devices) & self.records.keys()
        if devices:
            self._save({d: r for d, r in self.records.items() if d not in devices})
            self.recovery.difference_update(devices)

    def prepare_recovery(self, device, record_id):
        self.require_healthy()
        record = self.records.get(device)
        if (self.maintenance_conflicts((device,)) or device not in self.recovery or record is None or record["id"] != record_id
                or self.keys.get(device) != record["binding"]):
            raise ValueError("recovery identity or revision mismatch")
        state = self._validate(device, record)
        # Invalidate the old action before any write. Uncertain outcomes require
        # a fresh explicit decision rather than automatic same-ID replay.
        self._save({**self.records, device: {**record, "id": uuid4().hex}})
        return state

    def snapshot(self):
        return [{"device_id": d, "record_id": self.records[d]["id"],
                 "original": self.records[d]["original"], "policy": self.records[d]["policy"],
                 "binding_matches": self.keys.get(d) == self.records[d]["binding"]}
                for d in sorted(self.recovery)]

    def close(self):
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None
