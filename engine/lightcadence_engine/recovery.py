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
            self.records, self.maintenance, self.maintenance_history = self.read_document(self.path)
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
            return {}, {}, {}
        raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
        if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int:
            raise ValueError("invalid recovery journal")
        version = raw["schema_version"]
        shapes={1:{"schema_version","records"},2:{"schema_version","records","maintenance"},
                3:{"schema_version","records","maintenance","maintenance_history"}}
        if version not in shapes or set(raw)!=shapes[version] or not isinstance(raw["records"],dict):
            raise ValueError("invalid recovery journal")
        records, maintenance = raw["records"], raw.get("maintenance", {})
        if (not isinstance(maintenance, dict) or len(maintenance) > 1
                or (version == 2 and not maintenance) or set(records) & maintenance.keys()):
            raise ValueError("invalid maintenance reservation")
        for device, record in records.items():
            cls._validate(device, record)
        history=raw.get("maintenance_history",{})
        if not isinstance(history,dict) or (version==3 and not history):
            raise ValueError("invalid maintenance history")
        for device, record in history.items():
            if (not isinstance(device,str) or not device or not isinstance(record,dict)
                    or set(record)!={"id","binding","dispatched_at","outcome"}
                    or any(not isinstance(record[k],str) or not record[k] for k in ("id","binding"))
                    or type(record["dispatched_at"]) is not int or not 0<=record["dispatched_at"]<=2**53-1
                    or record["outcome"] not in ("uncertain","verified")):
                raise ValueError("invalid maintenance history record")
            if record["outcome"]=="uncertain" and (
                    device not in maintenance or maintenance[device].get("phase")!="dispatch_uncertain"):
                raise ValueError("missing uncertain maintenance hold")
        for device, record in maintenance.items():
            if (not isinstance(device,str) or not device or not isinstance(record,dict)
                    or any(not isinstance(record.get(k),str) or not record[k] for k in ("id","binding"))):
                raise ValueError("invalid maintenance record")
            phase=record.get("phase")
            if phase=="reserved_no_dispatch" and set(record)=={"id","binding","phase"}:
                continue
            if (version!=3 or phase!="dispatch_uncertain"
                    or set(record)!={"id","binding","phase","original","baseline"}
                    or history.get(device,{}).get("outcome")!="uncertain"
                    or any(history[device][k]!=record[k] for k in ("id","binding"))):
                raise ValueError("invalid attempted maintenance record")
            baseline=record["baseline"]
            if (not isinstance(baseline,dict) or set(baseline)!={"miio_did","uptime_seconds","observed_at"}
                    or type(baseline["miio_did"]) is not int or not 0<baseline["miio_did"]<=0xffffffff
                    or type(baseline["uptime_seconds"]) is not int
                    or not 45*86400<=baseline["uptime_seconds"]<=4294967
                    or type(baseline["observed_at"]) is not int
                    or not 0<=history[device]["dispatched_at"]-baseline["observed_at"]<=30):
                raise ValueError("invalid maintenance baseline")
            original=cls._validate(device,{"id":record["id"],"binding":record["binding"],
                                           "original":record["original"],"policy":"hold"})
            if original.power:
                raise ValueError("preventive maintenance requires off state")
        return records, maintenance, history

    @classmethod
    def read_records(cls, path):
        records, maintenance, history = cls.read_document(path)
        if maintenance or history:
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

    def _save(self, records, maintenance=None, history=None):
        self.require_healthy()
        if maintenance is None:
            maintenance = self.maintenance
        if history is None:
            history = self.maintenance_history
        if set(records) & maintenance.keys():
            raise ValueError("overlapping recovery and maintenance")
        # A legacy engine rejects v2 while a hold exists. Return to v1 only
        # after explicit unused-hold cancellation.
        document = ({"schema_version":3,"records":records,"maintenance":maintenance,
                     "maintenance_history":history} if history else
                    {"schema_version":2,"records":records,"maintenance":maintenance}
                    if maintenance else {"schema_version":1,"records":records})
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
        self.maintenance_history = history

    def maintenance_record(self, device, record_id, phase):
        self.require_healthy()
        row=self.maintenance.get(device)
        if (row is None or row["id"]!=record_id or row["phase"]!=phase
                or self.keys.get(device)!=row["binding"]):
            raise ValueError("maintenance identity, phase or revision mismatch")
        return row

    def begin_maintenance_attempt(self, device, record_id, baseline, original, now):
        from .quota_maintenance import MIN_RESTART_GAP_SECONDS
        row=self.maintenance_record(device,record_id,"reserved_no_dispatch")
        if any(self.keys.get(d)!=v["binding"] for d,v in self.maintenance_history.items()):
            raise ValueError("maintenance history binding unresolved")
        prior=self.maintenance_history.get(device)
        if prior is not None and now-prior["dispatched_at"]<MIN_RESTART_GAP_SECONDS:
            raise ValueError("maintenance cooldown active")
        state=asdict(original)
        if original.kelvin is None:
            state.pop("kelvin")
        if original.native_hsv is None:
            state.pop("native_hsv")
        intent={**row,"phase":"dispatch_uncertain","baseline":baseline,"original":state}
        history={**self.maintenance_history,device:{"id":record_id,"binding":row["binding"],
                                                   "dispatched_at":now,"outcome":"uncertain"}}
        # Persist before any possible restart. Even cancellation or lost reply
        # can never lead to a second dispatch using this record.
        self._save(self.records,{device:intent},history)

    def maintenance_original(self, device, record_id):
        row=self.maintenance_record(device,record_id,"dispatch_uncertain")
        return self._validate(device,{"id":row["id"],"binding":row["binding"],
                                      "original":row["original"],"policy":"hold"})

    def finish_verified_maintenance(self, device, record_id):
        self.maintenance_record(device,record_id,"dispatch_uncertain")
        history={**self.maintenance_history,device:{**self.maintenance_history[device],"outcome":"verified"}}
        self._save(self.records,{},history)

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

    def recovery_conflicts(self, devices):
        # A stale record for an absent/rebound key may still identify a real
        # lamp enrolled under a new key. The journal cannot establish that
        # the new key belongs to a different physical device.
        if any(self.keys.get(d)!=row["binding"] for d,row in self.records.items()):
            return {d:"recovery_binding_unresolved" for d in devices}
        return {d:"recovery_required" for d in devices if d in self.recovery}

    def add(self, originals, policy):
        self.require_healthy()
        if (set(originals) & self.records.keys() or self.maintenance_conflicts(originals)
                or self.recovery_conflicts(originals)):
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
