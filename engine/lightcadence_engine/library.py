"""One engine-owned versioned zone/scene library. No device or HA writes."""
from copy import deepcopy
from datetime import datetime, timezone
from dataclasses import asdict
import fcntl
import json
import re
import os
from pathlib import Path
import tempfile
from uuid import UUID, uuid4

from .chroma import _unique_pairs
from .effects import decode_effect, encode_preset, EffectKind
from .sessions import StaleRevision, StopPolicy
from .spatial import geometry, spatial_paths, related_lights
from .calibration import Correction, compile_profiles, PROFILE_FIELDS, OPTIONAL_PROFILE_FIELDS, DRAFT_FIELDS, decode_draft
from .scene_drafts import DRAFT_FIELDS as SCENE_DRAFT_FIELDS, decode_scene_draft, source_identity, mixed_scene_preset


def exact(obj, keys):
    if not isinstance(obj, dict) or set(obj) != set(keys):
        raise ValueError("invalid library fields")


def name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("nonempty name required")
    return value.strip()


def members(value):
    if (not isinstance(value, list) or not value or
            not all(isinstance(d, str) and d.strip() for d in value) or
            len(set(value)) != len(value)):
        raise ValueError("unique ordered devices required")
    return list(value)


def effect(value):
    return encode_preset(decode_effect(value, template=True))


class ProjectLibrary:
    """Revisioned whole-document CAS, stable IDs and atomic owner-local persistence."""
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory is not None else None
        self.lock = None
        self.fault = False
        self.data = {"schema_version": 1, "revision": 0, "zones": [], "scenes": [], "floorplans": [], "calibrations": [], "calibration_drafts": [], "scene_drafts": []}
        if self.directory is not None:
            try:
                self.lock = os.open(self.directory / "library.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.path = self.directory / "library-v1.json"
                self.data = self.read_document(self.path)
            except BaseException:
                self.close()
                raise

    @classmethod
    def read_document(cls, path):
        path = Path(path)
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("invalid library path")
        if not path.exists():
            return {"schema_version": 1, "revision": 0, "zones": [], "scenes": [], "floorplans": [], "calibrations": [], "calibration_drafts": [], "scene_drafts": []}
        doc = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
        # The original additive migrations are in memory only.
        if isinstance(doc, dict) and set(doc) == {"schema_version", "revision", "zones", "scenes"}:
            doc["floorplans"] = []
        if isinstance(doc, dict) and set(doc) == {"schema_version", "revision", "zones", "scenes", "floorplans"}:
            doc["calibrations"] = []
        if isinstance(doc, dict) and set(doc) == {"schema_version", "revision", "zones", "scenes", "floorplans", "calibrations"}:
            doc["calibration_drafts"] = []
        if isinstance(doc,dict) and set(doc)=={"schema_version","revision","zones","scenes","floorplans","calibrations","calibration_drafts"}:
            doc["scene_drafts"]=[]
        cls.validate(doc)
        return doc

    @staticmethod
    def validate(doc):
        exact(doc, ("schema_version", "revision", "zones", "scenes", "floorplans", "calibrations", "calibration_drafts", "scene_drafts"))
        if type(doc["schema_version"]) is not int or doc["schema_version"] != 1 or type(doc["revision"]) is not int or doc["revision"] < 0:
            raise ValueError("invalid library version")
        ids = set()
        zones = set()
        zone_members = {}
        for kind in ("zones", "scenes", "floorplans", "calibrations", "calibration_drafts", "scene_drafts"):
            if not isinstance(doc[kind], list):
                raise ValueError("invalid library collection")
            for obj in doc[kind]:
                keys = ("schema_version", "id", "revision", "updated_at", "name")
                exact(obj, keys + (("devices",) if kind == "zones" else ("zone_id", "effect", "stop_policy") + (("ha_source",) if isinstance(obj, dict) and "ha_source" in obj else ()) + (("spatial_path",) if isinstance(obj, dict) and "spatial_path" in obj else ()) + (("draft_source",) if isinstance(obj, dict) and "draft_source" in obj else ()) if kind == "scenes" else PROFILE_FIELDS[1:] + tuple(k for k in OPTIONAL_PROFILE_FIELDS if isinstance(obj, dict) and k in obj) if kind == "calibrations" else DRAFT_FIELDS[1:] if kind == "calibration_drafts" else SCENE_DRAFT_FIELDS[1:] if kind == "scene_drafts" else ("width", "height", "features") + (("source_scale",) if isinstance(obj, dict) and "source_scale" in obj else ())))
                if (type(obj["schema_version"]) is not int or obj["schema_version"] != 1 or
                        type(obj["revision"]) is not int or obj["revision"] < 1 or
                        not isinstance(obj["id"], str) or str(UUID(obj["id"])) != obj["id"] or obj["id"] in ids):
                    raise ValueError("invalid library identity")
                ids.add(obj["id"])
                name(obj["name"])
                if datetime.fromisoformat(obj["updated_at"]).utcoffset() is None:
                    raise ValueError("timestamp must be timezone aware")
                if kind == "zones":
                    members(obj["devices"])
                    zones.add(obj["id"])
                    zone_members[obj["id"]] = obj["devices"]
                elif kind == "scenes":
                    if obj["zone_id"] not in zones:
                        raise ValueError("unknown zone reference")
                    spec=decode_effect(obj["effect"],template=True)
                    spec.validate_targets(zone_members[obj["zone_id"]])
                    policy=StopPolicy(obj["stop_policy"])
                    if spec.kind is EffectKind.MIXED_STATIC and (policy is not StopPolicy.RESTORE or "spatial_path" in obj):
                        raise ValueError("fixed scene requires restore policy and no spatial path")
                    if "draft_source" in obj:
                        source=obj["draft_source"]
                        exact(source, ("draft_id","draft_revision","scene_key"))
                        if (spec.kind is not EffectKind.MIXED_STATIC or not isinstance(source["draft_id"],str)
                                or str(UUID(source["draft_id"]))!=source["draft_id"]
                                or type(source["draft_revision"]) is not int or source["draft_revision"]<1
                                or not isinstance(source["scene_key"],str) or not source["scene_key"].strip()):
                            raise ValueError("invalid fixed scene draft provenance")
                    if "spatial_path" in obj:
                        path = obj["spatial_path"]
                        exact(path, ("floorplan_id", "path_id", "geometry_fingerprint"))
                        if not all(isinstance(path[k], str) and path[k].strip() for k in ("floorplan_id", "path_id")) or not isinstance(path["geometry_fingerprint"], str) or not re.fullmatch("[0-9a-f]{64}", path["geometry_fingerprint"]):
                            raise ValueError("invalid saved spatial reference")
                    if "ha_source" in obj:
                        source = obj["ha_source"]
                        exact(source, ("registry_id", "fingerprint"))
                        if not isinstance(source["registry_id"], str) or not source["registry_id"].strip() or not isinstance(source["fingerprint"], str) or not re.fullmatch("[0-9a-f]{64}", source["fingerprint"]):
                            raise ValueError("invalid HA import provenance")
                elif kind == "floorplans":
                    geometry(obj, zones)
                elif kind == "calibration_drafts":
                    decode_draft({k:obj[k] for k in DRAFT_FIELDS})
                elif kind == "scene_drafts":
                    decode_scene_draft({k:obj[k] for k in SCENE_DRAFT_FIELDS})
        drafts = doc["calibration_drafts"]
        if len(drafts) > 64 or len({(d["reference"],d["device"]) for d in drafts}) != len(drafts):
            raise ValueError("one draft per ordered lamp pair; maximum 64 drafts")
        related_lights(doc["floorplans"])
        compile_profiles(doc["calibrations"])

    def related_lights(self):
        return related_lights(self.data["floorplans"])

    def snapshot(self):
        return {**deepcopy(self.data), "persistent": self.directory is not None, "fault": self.fault,
                "spatial_paths": spatial_paths(self.data["floorplans"], self.data["zones"])}

    def command(self, body):
        if isinstance(body, dict) and body.get("op") == "library_import":
            return self.import_scene(body)
        exact(body, ("op", "revision", "kind", "id", "value"))
        if self.fault or (self.directory is not None and self.lock is None):
            raise OSError("library unavailable")
        if type(body["revision"]) is not int or body["revision"] != self.data["revision"]:
            raise StaleRevision("refresh library")
        kind = body["kind"]
        if kind not in ("zones", "scenes", "floorplans", "calibrations", "calibration_drafts", "scene_drafts"):
            raise ValueError("unknown library collection")
        doc = deepcopy(self.data)
        rows = doc[kind]
        key = body["id"]
        old = next((row for row in rows if row["id"] == key), None)
        if key is not None and old is None:
            raise ValueError("unknown library object")
        if body["op"] == "library_delete":
            if old is None or body["value"] is not None:
                raise ValueError("invalid deletion")
            rows.remove(old)
        elif body["op"] == "library_save":
            value = body["value"]
            if kind == "zones":
                exact(value, ("name", "devices"))
                item = {"name": name(value["name"]), "devices": members(value["devices"])}
            elif kind == "scenes":
                if old is not None and old["effect"]["kind"]=="mixed_static":
                    raise ValueError("publish a revised draft instead of overwriting fixed scene")
                if isinstance(value,dict) and isinstance(value.get("effect"),dict) and value["effect"].get("kind")=="mixed_static":
                    raise ValueError("publish fixed scenes from an explicitly reviewed draft")
                exact(value, ("name", "zone_id", "effect", "stop_policy") + (("spatial_path",) if isinstance(value, dict) and "spatial_path" in value else ()))
                item = {"name": name(value["name"]), "zone_id": value["zone_id"],
                        "effect": effect(value["effect"]), "stop_policy": StopPolicy(value["stop_policy"]).value}
                if "spatial_path" in value:
                    ref = value["spatial_path"]
                    if ref is not None:
                        exact(ref, ("floorplan_id", "path_id"))
                        path = next((p for p in spatial_paths(doc["floorplans"], doc["zones"])
                                     if p["floorplan_id"] == ref["floorplan_id"] and p["path_id"] == ref["path_id"]
                                     and p["zone_id"] == item["zone_id"] and p["positions"] is not None), None)
                        if path is None:
                            raise ValueError("missing or incomplete spatial path")
                        item["spatial_path"] = {k: path[k] for k in ("floorplan_id", "path_id", "geometry_fingerprint")}
                elif old is not None and "spatial_path" in old:
                    # Older clients cannot silently erase stored spatial intent.
                    item["spatial_path"] = deepcopy(old["spatial_path"])
            elif kind == "calibration_drafts":
                decode_draft(value)
                item = deepcopy(value)
                if old is not None and (old["reference"],old["device"]) != (item["reference"],item["device"]):
                    raise ValueError("draft lamp pair is immutable")
            elif kind == "scene_drafts":
                decode_scene_draft(value)
                item=deepcopy(value)
                if old is not None and source_identity(old)!=source_identity(item):
                    raise ValueError("original scene evidence is immutable")
            elif kind == "calibrations":
                Correction.decode(value)
                item = deepcopy(value)
                item["name"] = name(item["name"])
            else:
                if not isinstance(value, dict):
                    raise ValueError("invalid floorplan")
                exact(value, ("name", "width", "height", "features") +
                      (("source_scale",) if "source_scale" in value else ()) +
                      (("new_zones",) if "new_zones" in value else ()))
                item = deepcopy(value)
                item["name"] = name(item["name"])
                new_zones = item.pop("new_zones", [])
                if not isinstance(new_zones, list) or (new_zones and old is not None):
                    raise ValueError("new zones require a new floor")
                if new_zones:
                    if not isinstance(item["features"], list) or not all(isinstance(f, dict) for f in item["features"]):
                        raise ValueError("invalid features")
                    placed = {f.get("device_id") for f in item["features"] if f.get("kind") in ("lamp", "strip")}
                    known_names = {z["name"].casefold() for z in doc["zones"]}
                    for zone in new_zones:
                        exact(zone, ("id", "name", "devices"))
                        title = name(zone["name"])
                        selected = members(zone["devices"])
                        if title.casefold() in known_names or not set(selected) <= placed:
                            raise ValueError("zone name conflict or unplaced primary light")
                        known_names.add(title.casefold())
                        doc["zones"].append({"schema_version": 1, "id": zone["id"], "revision": 1,
                            "updated_at": datetime.now(timezone.utc).isoformat(), "name": title,
                            "devices": selected})
            if kind == "scenes" and old is not None and "ha_source" in old:
                item["ha_source"] = deepcopy(old["ha_source"])
            item.update(schema_version=1, id=key or str(uuid4()), revision=1 if old is None else old["revision"] + 1,
                        updated_at=datetime.now(timezone.utc).isoformat())
            if old is None:
                rows.append(item)
            else:
                rows[rows.index(old)] = item
        else:
            raise ValueError("unknown library operation")
        doc["revision"] += 1
        self.validate(doc)
        if self.directory is not None:
            self._save(doc)
        self.data = doc

    def publish_scene_draft(self,revision,draft_id,draft_revision,value,scene_key,replace_scene_id=None):
        """One local library transaction for the fixed scene and its active zone."""
        if self.fault or (self.directory is not None and self.lock is None):
            raise OSError("library unavailable")
        if type(revision) is not int or revision!=self.data["revision"]:
            raise StaleRevision("refresh scene draft library")
        saved=next((r for r in self.data["scene_drafts"] if r["id"]==draft_id),None)
        if (saved is None or type(draft_revision) is not int or saved["revision"]!=draft_revision
                or {k:saved[k] for k in SCENE_DRAFT_FIELDS}!=value):
            raise StaleRevision("save and review the exact draft revision")
        title,devices,spec=mixed_scene_preset(value,scene_key)
        doc=deepcopy(self.data)
        stamp=datetime.now(timezone.utc).isoformat()
        linked=[r for r in doc["scenes"] if r.get("draft_source",{}).get("draft_id")==draft_id
                and r["draft_source"]["scene_key"]==scene_key]
        source={"draft_id":draft_id,"draft_revision":draft_revision,"scene_key":scene_key}
        old=None
        if replace_scene_id is not None:
            old=next((r for r in linked if r["id"]==replace_scene_id),None)
            if old is None:
                raise ValueError("replacement must identify the published source scene")
        elif linked:
            raise ValueError("source scene already published; explicitly update existing scene")
        # A stable scene ID is the HA action identity. Never change a shared
        # zone in place: reuse its exact membership or allocate a new zone.
        # Old groups remain available for other saved shows/floor references.
        old_zone=next((z for z in doc["zones"] if old and z["id"]==old["zone_id"]),None)
        if old_zone is not None and old_zone["devices"]==devices:
            zone_id=old_zone["id"]
        else:
            zone_id=str(uuid4())
            doc["zones"].append({"schema_version":1,"id":zone_id,"revision":1,"updated_at":stamp,
                                 "name":name(title)+" · Lichtstimmung","devices":devices})
        scene_id=old["id"] if old else str(uuid4())
        item={"schema_version":1,"id":scene_id,"revision":old["revision"]+1 if old else 1,
              "updated_at":stamp,"name":name(title),"zone_id":zone_id,"effect":spec,
              "stop_policy":"restore","draft_source":source}
        if old is None:
            doc["scenes"].append(item)
        else:
            doc["scenes"][doc["scenes"].index(old)]=item
        doc["revision"]+=1
        self.validate(doc)
        if self.directory is not None:
            self._save(doc)
        self.data=doc
        return scene_id

    def import_scene(self, body):
        """Atomic new zone + scene, never edit originals or an existing preset."""
        exact(body, ("op", "revision", "name", "devices", "effect", "ha_source"))
        if self.fault or (self.directory is not None and self.lock is None):
            raise OSError("library unavailable")
        if type(body["revision"]) is not int or body["revision"] != self.data["revision"]:
            raise StaleRevision("refresh library")
        doc = deepcopy(self.data)
        title = name(body["name"])
        stamp = datetime.now(timezone.utc).isoformat()
        zone = {"schema_version": 1, "id": str(uuid4()), "revision": 1, "updated_at": stamp,
                "name": title, "devices": members(body["devices"])}
        scene = {"schema_version": 1, "id": str(uuid4()), "revision": 1, "updated_at": stamp,
                 "name": title, "zone_id": zone["id"], "effect": effect(body["effect"]),
                 "stop_policy": StopPolicy.RESTORE.value, "ha_source": deepcopy(body["ha_source"])}
        doc["zones"].append(zone)
        doc["scenes"].append(scene)
        doc["revision"] += 1
        self.validate(doc)
        if self.directory is not None:
            self._save(doc)
        self.data = doc

    def save_test_result(self, result):
        # Same owner-local library lock and atomic fsync path, but no
        # schema change to library-v1.json; older engines ignore these files.
        if self.directory is None or self.lock is None or self.fault:
            raise OSError("persistent library required")
        if (not isinstance(result,dict) or result.get("hardware_qualified") is not False
                or result.get("schema_version")!=1 or str(UUID(result["id"]))!=result["id"]):
            raise ValueError("invalid test result")
        path = self.directory / ("test-result-"+result["id"]+".json")
        if path.is_symlink() or path.exists():
            if self.read_test_result(result["id"])!=result:
                raise ValueError("saved result is immutable")
            return
        self._save(result,destination=path,mark_fault=False)

    def read_test_result(self, key):
        if self.directory is None or str(UUID(key))!=key:
            raise ValueError("invalid test result identity")
        path = self.directory / ("test-result-"+key+".json")
        if path.is_symlink() or not path.is_file() or path.stat().st_size>16*1024*1024:
            raise ValueError("test result unavailable")
        result=json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=_unique_pairs)
        if (not isinstance(result,dict) or result.get("id")!=key
                or result.get("schema_version")!=1 or result.get("hardware_qualified") is not False):
            raise ValueError("invalid saved test result")
        return result

    def test_history(self):
        rows=[]
        invalid=0
        if self.directory is not None:
            for path in sorted(self.directory.glob("test-result-*.json")):
                try:
                    row=self.read_test_result(path.name[12:-5])
                    rows.append({k:row[k] for k in ("id","requested_fps","duration_seconds",
                        "active_seconds","stop_reason","measurement_complete","cadence_assessable",
                        "restore_confirmed_by_engine","participants","visual")})
                except (ValueError,KeyError,OSError,TypeError):
                    invalid+=1
        return {"persistent":self.directory is not None,"results":rows,"invalid_count":invalid}

    def _save(self, doc, *, destination=None, mark_fault=True):
        temp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.directory, prefix=".library-", delete=False) as f:
                temp = f.name
                json.dump(doc, f, allow_nan=False, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, self.path if destination is None else destination)
            fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except BaseException:
            if mark_fault:
                self.fault = True
            raise
        finally:
            if temp is not None:
                try:
                    os.unlink(temp)
                except FileNotFoundError:
                    pass

    def close(self):
        if self.lock is not None:
            os.close(self.lock)
            self.lock = None
