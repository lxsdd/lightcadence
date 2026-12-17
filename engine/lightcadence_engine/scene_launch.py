"""Resolve a saved scene against one immutable library revision, not client copies."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from json import dumps
from math import isfinite
import os
import re
from uuid import uuid4

from .effects import decode_effect
from .enrollment import AdmissionFailureDetails
from .sessions import StaleRevision, StopPolicy, TimelineStart


class SceneLaunches:
    """Session provenance and same-instance replay fence for saved-scene launches."""
    def __init__(self):
        self.requests = {}
        self.origins = {}

    def prepare(self, body, library, *, bindings=None, transports=None):
        required = {"op", "request_id", "scene_id", "library_revision", "devices"}
        optional = {"audio_source", "floorplan_id", "path_id", "start_at", "latest_start_seconds", "occurrence_id", "expected_content_fingerprint"}
        if not isinstance(body, dict) or not required <= body.keys() or not body.keys() <= required | optional:
            raise ValueError("invalid saved-scene launch fields")
        request = body["request_id"]
        if not isinstance(request, str) or not request.strip():
            raise ValueError("invalid request identity")
        previous = self.requests.get(request)
        if previous is not None:
            if previous[0] != body or previous[1] is None:
                raise ValueError("saved-scene request conflicts or outcome pending")
            if isinstance(previous[1], AdmissionFailureDetails):
                # Replay a settled refusal, not the admission transaction.
                # No raw exception or traceback is retained in history.
                error = OSError("saved-scene admission refused")
                error.admission_details = deepcopy(previous[1])
                raise error
            return previous[1], None
        return None, (str(uuid4()), *self.resolve(body,library,bindings=bindings,transports=transports))

    def resolve(self, body, library, *, bindings=None, transports=None):
        """Read-only resolution shared by saved-scene admission and review."""
        if library.fault:
            raise OSError("library unavailable")
        if type(body["library_revision"]) is not int or body["library_revision"] != library.data["revision"]:
            raise StaleRevision("refresh library")
        snapshot = library.snapshot()
        scene = next((s for s in snapshot["scenes"] if s["id"] == body["scene_id"]), None)
        if scene is None:
            raise ValueError("unknown saved scene")
        zone = next(z for z in snapshot["zones"] if z["id"] == scene["zone_id"])
        # HA must validate exactly the ordered registry selection it observed.
        if body["devices"] != zone["devices"]:
            raise StaleRevision("zone membership changed")
        positions = None
        if ("floorplan_id" in body) != ("path_id" in body):
            raise ValueError("complete path reference required")
        saved_path = scene.get("spatial_path")
        floor_id, path_id = body.get("floorplan_id"), body.get("path_id")
        if saved_path is not None:
            if "path_id" in body and (floor_id, path_id) != (saved_path["floorplan_id"], saved_path["path_id"]):
                raise StaleRevision("saved spatial path differs from requested path")
            floor_id, path_id = saved_path["floorplan_id"], saved_path["path_id"]
        path = None
        if saved_path is not None or "path_id" in body:
            path = next((p for p in snapshot["spatial_paths"] if
                         p["floorplan_id"] == floor_id and p["path_id"] == path_id
                         and p["zone_id"] == zone["id"]), None)
            if path is None or path["positions"] is None:
                raise ValueError("missing or incomplete spatial path")
            if saved_path is not None and saved_path["geometry_fingerprint"] != path["geometry_fingerprint"]:
                raise StaleRevision("saved spatial geometry changed; explicitly review and save again")
            positions = path["positions"]
        params = deepcopy(scene["effect"])
        if params["kind"] == "mixed_static" and ("path_id" in body or saved_path is not None):
            raise ValueError("fixed scene does not accept a spatial effect path")
        template = decode_effect(params, template=True)
        if template.audio_source is not None:
            source = body.get("audio_source")
            if not isinstance(source, str) or not source.strip():
                raise ValueError("explicit audio source required")
            params["audio_source"] = source
        elif "audio_source" in body:
            raise ValueError("audio source only allowed for audio scenes")
        effect = decode_effect(params)
        effect.validate_targets(zone["devices"])
        # Include both model and individual correction rows: native CT
        # exclusions remain cumulative even when the individual profile wins.
        # No endpoints, tokens or local keys are included in this contract.
        bindings = bindings or {}
        transports = transports or {}
        relevant = {}
        for device in zone["devices"]:
            binding = bindings.get(device)
            profiles = [] if binding is None else [p for p in snapshot["calibrations"]
                if p["selector"] in (binding, {**binding, "device_id": device})]
            relevant[device] = {"binding": binding, "transport": transports.get(device),
                                "profiles": sorted(profiles, key=lambda p: p["id"])}
        evidence = {"schema": "lightcadence-scene-content-v1", "scene_id": scene["id"],
                    "zone_id": zone["id"], "devices": zone["devices"], "effect": params,
                    "stop_policy": scene["stop_policy"], "floorplan_id": floor_id, "path_id": path_id,
                    "geometry": path["geometry_fingerprint"] if path else None, "positions": positions,
                    "participants": relevant}
        fingerprint = sha256(dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        if "expected_content_fingerprint" in body:
            expected = body["expected_content_fingerprint"]
            if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
                raise ValueError("invalid expected content fingerprint")
            if expected != fingerprint:
                raise StaleRevision("saved show content changed since review")
        origin = {"scene_id": scene["id"], "content_fingerprint": fingerprint, "scene_revision": scene["revision"], "scene_name": scene["name"],
                  "zone_revision": zone["revision"], "library_revision": snapshot["revision"],
                  "floorplan_id": floor_id, "path_id": path_id}
        return zone["id"], zone["devices"], effect, StopPolicy(scene["stop_policy"]), positions, origin

    def prepare_timing(self, body, library, effect, clock, wall_clock):
        keys = {"start_at", "latest_start_seconds", "occurrence_id"}
        if not keys & body.keys():
            return None, None
        if not keys <= body.keys() or library.directory is None or library.lock is None or library.fault:
            raise ValueError("timed launch requires all timing fields and a healthy persistent library")
        stamp, latest, occurrence = (body[k] for k in ("start_at", "latest_start_seconds", "occurrence_id"))
        if (not isinstance(stamp, str) or not isinstance(occurrence, str) or not occurrence.strip()
                or type(latest) not in (int, float) or not isfinite(latest)):
            raise ValueError("invalid explicit timed launch fields")
        utc = datetime.fromisoformat(stamp)
        if utc.utcoffset() is None:
            raise ValueError("timezone-aware absolute start required")
        utc = utc.astimezone(timezone.utc)
        wall = wall_clock()
        now = clock()
        if not isfinite(wall) or not isfinite(now):
            raise ValueError("invalid server clock")
        delay = wall - utc.timestamp()
        timing = TimelineStart(now - delay, float(latest))
        timing.validate(effect, now)
        # One owner-defined occurrence shared by alternative scene selections.
        # Canonical UTC instant fences equivalent timezone spellings.
        key = sha256(dumps([occurrence, utc.isoformat()], separators=(",", ":")).encode("utf-8")).hexdigest()
        return timing, {"start_at_utc": utc.isoformat(), "latest_start_seconds": float(latest),
                        "occurrence_id": occurrence, "receipt_key": key}

    def begin(self, body, library=None, timed=None):
        if timed is not None:
            # Consume BEFORE asynchronous admission. A crash or uncertain
            # attempt must never replay automatically, even across a restart.
            # The library already owns an exclusive process lock. Receipts
            # are owner-local, independent of library revisions and imports.
            path = library.directory / ("timed-occurrence-" + timed["receipt_key"])
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                raise ValueError("timed occurrence already attempted; no replay") from None
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            directory = os.open(library.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        self.requests[body["request_id"]] = (deepcopy(body), None)

    def refuse(self, body, details):
        if not isinstance(details, AdmissionFailureDetails):
            raise ValueError("settled admission details required")
        if self.requests.get(body["request_id"]) != (body, None):
            raise ValueError("saved-scene request no longer pending")
        self.requests[body["request_id"]] = (deepcopy(body), deepcopy(details))

    def finish(self, body, session, origin):
        self.origins[session.id] = origin
        self.requests[body["request_id"]] = (deepcopy(body), session.id)
