"""One render loop and explicit, mutually exclusive preview/physical runtimes."""
import asyncio
import hashlib
import json
from dataclasses import asdict
from math import isfinite, ceil, floor
from time import monotonic, time
from uuid import uuid4

from .effects import LightTarget, KelvinTarget, PowerOffTarget, linear_channel, decode_effect, Effect, EffectKind, GroupStaticEffect
from .calibration import compile_profiles, raw_targets, selector, supports_native_white, validate_raw, Correction, native_ct_command, decode_draft, scene_raw_target
from .sessions import Conflict, DeviceState, Phase, SessionManager, StopPolicy, ordered_positions
from .enrollment import PhysicalSessions, AdmissionFailureDetails
from .audio import AudioHub
from .library import ProjectLibrary
from .scene_launch import SceneLaunches
from .scene_drafts import AUTHORED_SCHEMA, create_authored_draft, decode_scene_draft, prepare_scene_draft, raw_state, mixed_scene_preset


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or not value.keys() <= set(required) | set(optional):
        raise ValueError("invalid request fields")
    return value


def identity(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("nonempty identity required")
    return value


def parse_start(body):
    devices = body["devices"]
    if not isinstance(devices, list) or not devices:
        raise ValueError("select devices")
    for device in devices:
        identity(device)
    if len(set(devices)) != len(devices):
        raise ValueError("duplicate device")
    effect = decode_effect(body["effect"])
    positions = body.get("positions")
    if positions is not None and not isinstance(positions, dict):
        raise ValueError("invalid positions")
    return devices, effect, positions


def parse_manual_state(body):
    if isinstance(body, dict) and "kelvin" in body:
        fields(body, ("power", "kelvin", "brightness_pct"))
        bright = body["brightness_pct"]
        if type(bright) is not int or not 1 <= bright <= 100 or type(body["kelvin"]) is not int:
            raise ValueError("invalid CT state")
        return DeviceState(body["power"], LightTarget(1, 1, 1, bright / 100), body["kelvin"])
    if isinstance(body, dict) and "rgb" in body:
        fields(body, ("power", "rgb", "brightness_pct"))
        rgb, bright = body["rgb"], body["brightness_pct"]
        if not isinstance(rgb, list) or len(rgb) != 3 or type(bright) is not int or not 1 <= bright <= 100:
            raise ValueError("invalid sRGB state")
        return DeviceState(body["power"], LightTarget(*(linear_channel(c) for c in rgb), bright / 100))
    fields(body, ("power", "target"))
    target = fields(body["target"], ("red", "green", "blue", "brightness"))
    return DeviceState(body["power"], LightTarget(**target))


class PreviewRuntime:
    """Authoritative session state and last rendered targets, independent of clients."""

    def __init__(self, clock=monotonic, *, wall_clock=time):
        self.clock = clock
        self.wall_clock = wall_clock
        self.instance_id = str(uuid4())
        self.manager = SessionManager(clock)
        self.library = ProjectLibrary()
        self.scene_launches = SceneLaunches()
        self.audio = AudioHub(clock)
        self.manager.audio_provider = self.audio.signal
        self.manager.audio_start_check = self.require_live_audio
        self.manager.target_correction = lambda d, t: self.calibrate(d, t, allow_dim=True)
        self._calibration_cache = (None, {})
        self.device_bindings = {}
        self.targets = {}

    def correction(self, device):
        # Cache compiled immutable profiles by library revision. The normal
        # manager calls this once after all scene/mixer/audio composition.
        lib = self.library
        key = (id(lib), lib.data["revision"])
        if self._calibration_cache[0] != key:
            self._calibration_cache = (key, compile_profiles(lib.data["calibrations"]))
        binding = self.device_bindings.get(device)
        if binding is None or binding["transport"]=="ha_reported_dimmer":
            return None
        profiles = self._calibration_cache[1]
        return profiles.get(selector({**binding, "device_id": device})) or profiles.get(selector(binding))

    def ct_allowed(self, device, command):
        # Model restrictions remain in force even with an individual correction.
        if command is None or command[1] == 0:
            return True
        self.correction(device)  # refresh the existing revision-keyed cache
        binding = self.device_bindings.get(device)
        if binding is None or binding["transport"]=="ha_reported_dimmer":
            return False
        profiles = self._calibration_cache[1]
        return not any(profile.blocks_ct(command) for key in (selector(binding), selector({**binding, "device_id": device}))
                       if (profile := profiles.get(key)) is not None)

    def output_allowed(self, device, target):
        if isinstance(target,PowerOffTarget):
            return True
        transport = self.device_transports[device]
        return self.ct_allowed(device, native_ct_command(target, transport.get("white_kelvin")))

    def state_allowed(self, device, state):
        # Actual captured/manual native state is not RGB-to-fixed-white projection.
        return (not state.power or state.kelvin is None or
                self.ct_allowed(device, (state.kelvin, round(state.target.brightness * 100))))

    def calibrate(self, device, target, *, allow_dim=False):
        if isinstance(target,PowerOffTarget):
            return target
        transport = getattr(self, "device_transports", {}).get(device, {})
        correction = self.correction(device)
        if isinstance(target, KelvinTarget):
            if not hasattr(self, "device_transports"):
                return target  # nominal preview, not a device projection
            native_ct = supports_native_white(transport)
            if correction is None:
                if not native_ct:
                    raise ValueError("record RGB white anchors before projecting Kelvin")
                result = target
            else:
                result = correction.white_target(target, native_ct)
            return validate_raw(result, transport, allow_dim=allow_dim)
        if transport.get("white_kelvin") is not None:
            return target
        return target if correction is None else correction.apply(target)

    def comparison_targets(self, value, devices):
        targets = {d: validate_raw(t, self.device_transports[d])
                   for d,t in raw_targets(value, devices).items()}
        if any(not self.output_allowed(d, t) for d, t in targets.items()):
            raise ValueError("comparison target in excluded native CT range")
        return targets

    def validate_primary_devices(self, devices):
        if not isinstance(devices, (list, tuple)) or not all(isinstance(d, str) for d in devices):
            raise ValueError("select primary light identities")
        if set(devices) & self.library.related_lights().keys():
            raise ValueError("related light entity must not be controlled independently")

    def library_command(self, body):
        if body.get("op") == "library_import":
            self.validate_primary_devices(body.get("devices"))
        if body.get("kind") == "zones" and body.get("op") == "library_save":
            value = body.get("value")
            if isinstance(value, dict):
                self.validate_primary_devices(value.get("devices"))
        if body.get("kind") == "floorplans":
            old = next((p for p in self.library.data["floorplans"] if p["id"] == body.get("id")), None)
            new = body.get("value")
            def has_aliases(plan):
                return (isinstance(plan, dict) and isinstance(plan.get("features"), list)
                        and any(isinstance(f, dict) and f.get("related_device_ids") for f in plan["features"]))
            if has_aliases(old) or has_aliases(new):
                physical = getattr(self, "physical", None)
                journal = getattr(physical, "journal", None)
                if (any(s.phase is not Phase.STOPPED for s in self.manager.snapshots())
                        or getattr(physical, "_reserved", set()) or getattr(journal, "records", {})):
                    raise ValueError("stop shows and resolve recovery before editing related light placements")
        if body.get("kind") == "scene_drafts" and body.get("op") == "library_save":
            draft=decode_scene_draft(body.get("value"))
            self.validate_primary_devices([row["binding"]["id"] for row in draft["devices"] if row["binding"] is not None])
        if body.get("kind") == "calibration_drafts":
            fields(body, ("op", "revision", "kind", "id", "value"))
            if not hasattr(self, "physical"):
                raise ValueError("drafts require enrolled physical candidate")
            if body["op"] == "library_save":
                value = body["value"]
                targets = decode_draft(value)
                self.validate_primary_devices(list(targets))
                ref, device = value["reference"], value["device"]
                sel = value["profile"]["selector"]
                if (self.device_bindings.get(ref) != value["reference_binding"] or
                        self.device_bindings.get(device) != {k:v for k,v in sel.items() if k != "device_id"}):
                    raise ValueError("draft enrollment binding changed")
                for d, target in targets.items():
                    validate_raw(target, self.device_transports[d])
                source = value["source"]
                if source is not None:
                    active = next((p for p in self.library.data["calibrations"] if p["id"] == source["id"] and p["revision"] == source["revision"]), None)
                    if active is not None and active["selector"] != sel:
                        raise ValueError("draft source selector mismatch")
                # Draft content is deliberately inactive; full native profile
                # capability validation still happens on explicit profile save.
        if body.get("kind") == "calibrations":
            # No ordinary running show may change calibration under its feet.
            # Raw comparisons are explicitly exempt because they bypass correction.
            if any(s.phase is not Phase.STOPPED and (self.manager.comparison_state(s.id) is None or "variant" in self.manager.comparison_state(s.id))
                   for s in self.manager.snapshots()) or getattr(getattr(self, "physical", None), "_reserved", set()):
                raise ValueError("stop ordinary shows before changing calibration")
            fields(body, ("op", "revision", "kind", "id", "value"))
            old = next((p for p in self.library.data["calibrations"] if p["id"] == body["id"]), None)
            new = body["value"] if body["op"] == "library_save" and isinstance(body["value"], dict) else {}
            old_ranges = old.get("excluded_ct",[]) if old else []
            new_ranges = new.get("excluded_ct",[])
            if (old_ranges != new_ranges or (old_ranges and old["selector"] != new.get("selector"))) and any(
                    s.phase is not Phase.STOPPED for s in self.manager.snapshots()):
                raise ValueError("stop comparisons before changing CT exclusions")
            if body["op"] == "library_save":
                if not isinstance(body["value"], dict):
                    raise ValueError("invalid calibration value")
                sel = body["value"].get("selector")
                selector(sel)
                device = sel.get("device_id")
                if device is not None:
                    self.validate_primary_devices([device])
                if device is not None and self.device_bindings.get(device) != {k:v for k,v in sel.items() if k != "device_id"}:
                    raise ValueError("calibration binding mismatch")
                if device is None and sel not in self.device_bindings.values():
                    raise ValueError("unknown enrolled model binding")
                profile = Correction.decode(body["value"])
                if profile.excluded_ct:
                    for d, binding in self.device_bindings.items():
                        if (device is not None and d != device) or binding != {k:v for k,v in sel.items() if k != "device_id"}:
                            continue
                        transport = self.device_transports[d]
                        if not supports_native_white(transport) or any(
                            not transport["ct_min_kelvin"] <= lo <= hi <= transport["ct_max_kelvin"]
                            for lo, hi, _, _ in profile.excluded_ct):
                            raise ValueError("CT exclusion outside enrolled native capability")
                if profile.white_points:
                    for d, binding in self.device_bindings.items():
                        if (device is not None and d != device) or binding != {k:v for k,v in sel.items() if k != "device_id"}:
                            continue
                        transport = self.device_transports[d]
                        for _, command in profile.white_points:
                            target = (KelvinTarget(1,1,1,1,command) if type(command) is int
                                      else LightTarget(*command,1))
                            validate_raw(target, transport)
                            if supports_native_white(transport) != isinstance(target, KelvinTarget):
                                raise ValueError("white anchor must use the enrolled native white mode")
        self.library.command(body)

    def tick(self):
        at = self.clock()
        active = {}
        for session in self.manager.running_snapshots():
            if self.manager.auto_end_due(session.id, at):
                self.manager.begin_stop(session.id, session.revision)
                self.manager.finish_stop(session.id, self.manager.snapshot(session.id).revision)
                continue
            self.manager.render(session.id, at)
            for device in session.devices:
                frame = self.manager.take_latest(device)
                if frame is not None and self.manager.frame_is_current(frame):
                    active[device] = asdict(frame)
        self.targets = active

    def state(self):
        return {
            "schema_version": 1,
            "instance_id": self.instance_id,
            "output_mode": "preview",
            "physical_output_enabled": False,
            "sessions": [self.session_state(s) for s in self.manager.snapshots()],
            "targets": self.targets,
            "audio_sources": self.audio.snapshot(),
            "audio_meter": True,
            "library": self.library.snapshot(),
        }

    def session_state(self, session):
        result = asdict(session)
        origin = self.scene_launches.origins.get(session.id)
        if origin is not None:
            result["scene_origin"] = dict(origin)
        comparison = self.manager.comparison_state(session.id)
        if comparison is not None:
            result["comparison"] = {"reference": comparison["reference"], "targets": {d:asdict(t) for d,t in comparison["targets"].items()}}
            if "variant" in comparison:
                result["comparison"]["variant"] = comparison["variant"]
        elif session.phase is Phase.RUNNING and not isinstance(session.effect,GroupStaticEffect) and session.effect.kind is not EffectKind.MIXED_STATIC:
            result["mix"] = self.manager.mix_state(session.id)
        auto=self.manager.dj_auto_state(session.id)
        if auto is not None:
            result["auto_dj"]={**auto,"source_live":self.audio.is_live(session.effect.audio_source)}
        timeline = self.manager.timeline_state(session.id)
        if timeline is not None:
            if session.effect.auto_end:
                timeline["auto_end"] = True
                timeline["ending"] = session.id in getattr(self, "_ending", {})
            result["timeline"] = timeline
        return result

    def draft_comparison_status(self, row, physical):
        """Check the exact A (uncorrected original) / B (corrected edited goal) pair.

        This is a read-only compatibility check, not session admission or optical
        confirmation. Missing targets are not an implicit OFF or captured state.
        """
        original, goal, device = row["original"], row["goal"], row["device_id"]
        if original is None and goal is None:
            return {"ab_status":"unchanged"}
        if original is None or goal is None:
            return {"ab_status":"blocked","ab_reason":"A/B requires explicit targets on both sides; unchanged is not OFF"}
        if device is None:
            return {"ab_status":"unresolved","ab_reason":"Explicit registry binding required"}
        if not physical:
            return {"ab_status":"nominal_only","ab_reason":"No native transport projection"}
        if device not in self.device_bindings:
            return {"ab_status":"not_enrolled","ab_reason":"No enrolled transport or safety profile"}
        if row["status"] not in ("projected","off_preserved"):
            return {"ab_status":"blocked","ab_reason":"B: "+row.get("reason","Native goal projection unavailable")}
        def target(value):
            raw=raw_state(value)
            return PowerOffTarget() if raw=={"state":"off"} else scene_raw_target(raw)
        try:
            self.validate_scene_comparison({device:target(original)})
        except ValueError as exc:
            return {"ab_status":"blocked","ab_reason":"A: "+str(exc)}
        try:
            edited=target(goal)
            corrected=edited if isinstance(edited,PowerOffTarget) else self.calibrate(device,edited)
            self.validate_scene_comparison({device:corrected})
        except ValueError as exc:
            return {"ab_status":"blocked","ab_reason":"B: "+str(exc)}
        if (original=={"state":"off"}) != (goal=={"state":"off"}):
            return {"ab_status":"blocked","ab_reason":"A/B cannot switch between ON and OFF on one lease"}
        return {"ab_status":"ready"}

    def scene_draft_operation(self, body):
        """Shared inactive prepare and review, including unsaved edits."""
        op=body["op"]
        if op=="scene_draft_publish":
            fields(body,("op","revision","value","scene_key","draft_id","draft_revision","fingerprint"),("replace_scene_id",))
            replacement=body.get("replace_scene_id")
            if "replace_scene_id" in body:
                identity(replacement)
                physical=getattr(self,"physical",None)
                if (getattr(physical,"_reserved",set()) or
                        any(origin["scene_id"]==replacement and self.manager.phase(sid) is not Phase.STOPPED
                            for sid,origin in self.scene_launches.origins.items())):
                    raise ValueError("settle admission and stop the saved scene before updating it")
            review=self.scene_draft_operation({"op":"scene_draft_review","revision":body["revision"],
                       "value":body["value"],"scene_key":body["scene_key"]})["scene_draft_review"]
            from .sessions import StaleRevision
            if body["fingerprint"]!=review["fingerprint"]:
                raise StaleRevision("review changed before fixed scene publication")
            if not review["publish_ready"]:
                raise ValueError("complete compatible fixed scene required")
            scene_id=self.library.publish_scene_draft(body["revision"],body["draft_id"],
                          body["draft_revision"],body["value"],body["scene_key"],replacement)
            return {**self.state(),"published_scene_id":scene_id}
        fields(body,("op","revision","document","name") if op=="scene_draft_prepare" else
               ("op","revision","bindings","name") if op=="scene_draft_create" else
               ("op","revision","value","scene_key"))
        from .sessions import StaleRevision
        if type(body["revision"]) is not int or body["revision"]!=self.library.data["revision"]:
            raise StaleRevision("refresh scene draft library")
        if self.library.fault:
            raise OSError("library unavailable")
        if op=="scene_draft_prepare":
            return {**self.state(),"prepared_scene_draft":prepare_scene_draft(body["document"],body["name"])}
        if op=="scene_draft_create":
            draft=create_authored_draft(body["bindings"],body["name"])
            self.validate_primary_devices([r["binding"]["id"] for r in draft["devices"]])
            return {**self.state(),"prepared_scene_draft":draft}
        draft=decode_scene_draft(body["value"])
        self.validate_primary_devices([r["binding"]["id"] for r in draft["devices"] if r["binding"] is not None])
        scene=next((x for x in draft["scenes"] if x["key"]==body["scene_key"]),None)
        if scene is None:
            raise ValueError("unknown draft scene")
        physical=hasattr(self,"physical")
        rows={}
        parsed={}
        for device in draft["devices"]:
            key=device["key"]
            goal=scene["targets"][key]
            binding=device["binding"]
            row={"original":scene["original"][key],"goal":goal,"device_id":binding["id"] if binding else None}
            rows[key]=row
            raw=raw_state(goal)
            if raw is None:
                row["status"]="unchanged"
            elif binding is None:
                row.update(status="unresolved",reason="Explicit registry binding required")
            elif physical and binding["id"] not in self.device_bindings:
                row.update(status="not_enrolled",reason="No enrolled transport or safety profile")
            else:
                nominal=None if raw=={"state":"off"} else scene_raw_target(raw)
                row["nominal"]=None if nominal is None else asdict(nominal)
                if physical:
                    parsed[binding["id"]]=nominal
                else:
                    row.update(status="preview_only",reason="No native transport projection")
        if physical:
            projections=self.project_scene_rows(parsed)
            for row in rows.values():
                if "status" not in row:
                    row.update(projections[row["device_id"]])
        for row in rows.values():
            if draft["source_schema"]==AUTHORED_SCHEMA:
                row.update(ab_status="unchanged" if row["goal"] is None else "blocked",
                           ab_reason="New scene has no imported A/B baseline")
            else:
                row.update(self.draft_comparison_status(row,physical))
        comparison_ready=(physical and any(row["ab_status"]=="ready" for row in rows.values())
                          and all(row["ab_status"] in ("unchanged","ready") for row in rows.values()))
        # No partial export masquerading as a whole scene. Omit unchanged,
        # preserve explicit OFF, and keep nominal versus corrected separate.
        active=[(d,rows[d["key"]]) for d in draft["devices"] if rows[d["key"]]["goal"] is not None]
        nominal_entities=None
        native_entities=None
        if active and all(d["binding"] is not None for d,_ in active):
            nominal_entities={d["binding"]["entity_id"]:row["goal"] for d,row in active}
            if physical and all(row["status"] in ("off_preserved","projected") for _,row in active):
                native_entities={d["binding"]["entity_id"]:row["ha"] for d,row in active}
        publish_ready=False
        publish_reason=None
        try:
            _name,devices,preset=mixed_scene_preset(draft,scene["key"])
            if physical:
                self.require_effect_compatibility(decode_effect(preset),devices)
            publish_ready=True
        except ValueError as exc:
            publish_reason=str(exc)
        fingerprint=hashlib.sha256(json.dumps([self.instance_id,body["revision"],draft,scene["key"]],
                                            sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
        return {**self.state(),"scene_draft_review":{"instance_id":self.instance_id,"revision":body["revision"],
                "scene_key":scene["key"],"name":scene["name"],"targets":rows,"fingerprint":fingerprint,
                "complete":physical and all(row["status"] in ("unchanged","off_preserved","projected") for row in rows.values()),
                "comparison_ready":comparison_ready,"publish_ready":publish_ready,"publish_reason":publish_reason,"nominal_entities":nominal_entities,
                "native_entities":native_entities,"hardware_qualified":False}}

    def review_effect_template(self, body):
        """Review the exact unsaved editor template, without acquiring any lease."""
        fields(body,("op","revision","devices","effect"),("sample_elapsed",))
        from .sessions import StaleRevision
        if type(body["revision"]) is not int or body["revision"]!=self.library.data["revision"]:
            raise StaleRevision("refresh effect library")
        if self.library.fault:
            raise OSError("library unavailable")
        devices=body["devices"]
        if (not isinstance(devices,list) or not devices
                or not all(isinstance(d,str) and d.strip() for d in devices)
                or len(set(devices))!=len(devices)):
            raise ValueError("unique effect targets required")
        self.validate_primary_devices(devices)
        report={"instance_id":self.instance_id,"revision":body["revision"],
                "valid":False,"hardware_qualified":False}
        try:
            effect=decode_effect(body["effect"],template=True)
            effect.validate_targets(devices)
            duration=effect.duration if effect.kind is EffectKind.TIMELINE else None
            if duration is not None and (not isfinite(duration) or duration<=0):
                raise ValueError("finite positive timeline duration required")
            compatibility=self.effect_compatibility(effect,devices) if hasattr(self,"physical") else None
            sample = None
            if "sample_elapsed" in body:
                elapsed = body["sample_elapsed"]
                if (duration is None or type(elapsed) not in (int,float) or not isfinite(elapsed)
                        or not 0 <= elapsed <= duration or effect.audio_source is not None):
                    raise ValueError("sample requires a non-audio timeline and elapsed time within its duration")
                coords = ordered_positions(devices)
                if hasattr(self,"physical"):
                    rows = self.sample_effect_rows(effect,devices,coords,elapsed)
                else:
                    rows = {d: {"nominal":asdict(effect.render(elapsed,coords[d],None,d)),
                                "position":coords[d],"status":"preview_only"} for d in devices}
                sample = {"elapsed":elapsed,"positions":"ordered_devices","targets":rows,
                          "hardware_qualified":False}
        except (ValueError,TypeError,OverflowError) as exc:
            report["reason"]=str(exc)
        else:
            report.update(valid=True,duration_seconds=duration,compatibility=compatibility,
                          audio_selection_required=effect.audio_source is not None)
            if sample is not None:
                report["sample"] = sample
        return {**self.state(),"effect_template_review":report}

    def command(self, body):
        if isinstance(body,dict) and body.get("op")=="effect_template_review":
            return self.review_effect_template(body)
        if isinstance(body, dict) and body.get("op") in ("scene_draft_prepare","scene_draft_create","scene_draft_review","scene_draft_publish"):
            return self.scene_draft_operation(body)
        if isinstance(body, dict) and body.get("op") == "scene_start":
            replay, launch = self.scene_launches.prepare(body, self.library, bindings=self.device_bindings,
                transports=getattr(self, "device_transports", {}))
            if replay is None:
                request, zone, devices, effect, _policy, positions, origin = launch
                self.validate_primary_devices(devices)
                self.require_live_audio(effect)
                timing, timed = self.scene_launches.prepare_timing(body, self.library, effect, self.clock, self.wall_clock)
                self.scene_launches.begin(body, self.library, timed)
                session = self.manager.start(request, zone,
                    {d: DeviceState(False, LightTarget(0, 0, 0, 0)) for d in devices},
                    effect, StopPolicy.HOLD, positions, timeline_start=timing)
                if timed is not None:
                    origin["timing"] = {k:v for k,v in timed.items() if k != "receipt_key"}
                    origin["timing"]["admission_delay_seconds"] = session.started_at - timing.anchor
                self.scene_launches.finish(body, session, origin)
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") == "dj_intensity":
            fields(body,("op","session_id","revision","brightness"))
            self.manager.dj_intensity(identity(body["session_id"]),body["revision"],body["brightness"],
                lambda effect,devices: effect.validate_targets(devices))
            self.tick();return self.state()
        if isinstance(body, dict) and body.get("op") == "dj_beat_color":
            fields(body,("op","session_id","revision","color"))
            self.manager.dj_beat_color(identity(body["session_id"]),body["revision"],body["color"],
                lambda effect,devices: effect.validate_targets(devices))
            self.tick();return self.state()
        if isinstance(body, dict) and body.get("op") == "dj_spectrum_control":
            fields(body,("op","session_id","revision","palette","tuning"))
            self.manager.dj_spectrum_control(identity(body["session_id"]),body["revision"],
                body["palette"],body["tuning"],lambda effect,devices: effect.validate_targets(devices))
            self.tick();return self.state()
        if isinstance(body, dict) and body.get("op") == "mix_control":
            fields(body, ("op", "session_id", "revision", "action", "value"), ("index",))
            if (body["action"] != "master") != ("index" in body):
                raise ValueError("group index required only for group controls")
            self.manager.mix_control(identity(body["session_id"]), body["revision"],
                                     body["action"], body["value"], body.get("index"))
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") == "timeline_control":
            fields(body, ("op", "session_id", "revision", "action"), ("position",))
            if (body["action"] == "seek") != ("position" in body):
                raise ValueError("position required only for seek")
            self.manager.timeline_control(identity(body["session_id"]), body["revision"],
                                          body["action"], body.get("position"))
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") in ("library_save", "library_delete", "library_import"):
            self.library_command(body)
            return self.state()
        fields(body, ("op",), ("request_id", "zone_id", "devices", "effect", "positions",
                               "session_id", "revision", "device_id"))
        op = body["op"]
        if op == "start":
            fields(body, ("op", "request_id", "zone_id", "devices", "effect"), ("positions",))
            devices, effect, positions = parse_start(body)
            self.validate_primary_devices(devices)
            self.manager.start(identity(body["request_id"]), identity(body["zone_id"]),
                               {d: DeviceState(False, LightTarget(0, 0, 0, 0)) for d in devices},
                               effect, StopPolicy.HOLD, positions)
        elif op == "detach":
            fields(body, ("op", "session_id", "revision", "device_id"))
            self.manager.detach(identity(body["session_id"]), body["revision"], identity(body["device_id"]))
        elif op == "stop":
            fields(body, ("op", "session_id", "revision"))
            sid = identity(body["session_id"])
            self.manager.begin_stop(sid, body["revision"])
            current = self.manager.snapshot(sid)
            self.manager.finish_stop(sid, current.revision)
        else:
            raise ValueError("unknown preview operation")
        self.tick()
        return self.state()

    def validate_audio(self, effect):
        if effect.audio_source is not None and effect.audio_source not in self.audio.sources:
            raise ValueError("unknown audio source")

    def require_live_audio(self, effect):
        if effect.audio_source is not None and not self.audio.is_live(effect.audio_source):
            raise ValueError("audio source not live")

    async def close(self):
        self.library.close()

    async def run(self):
        # Render cadence is a target, not a cap on physical-device performance.
        # Never enqueue missed ticks after a stall.
        interval = 1 / 60
        loop = asyncio.get_running_loop()
        deadline = loop.time()
        while True:
            self.tick()
            deadline += interval
            if deadline < loop.time():
                deadline = loop.time()
            await asyncio.sleep(max(0, deadline - loop.time()))


class PhysicalRuntime(PreviewRuntime):
    """Explicit composition candidate, default deployment remains preview-only.

    No preview/physical lease split: the only manager is the original
    PhysicalSessions manager. Targets are render intent, not measured light.
    The injected StatePort must independently verify device identity/state.
    Deployment requires explicit local configuration; hardware remains unqualified.
    """

    def __init__(self, profiles, state_port, *, enabled=False, clock=monotonic, journal=None,
                 transport_factory=None, wall_clock=time, ha_authority=None):
        if enabled is not True:
            raise ValueError("physical candidate requires explicit opt-in")
        self.clock = clock
        self.wall_clock = wall_clock
        self.instance_id = str(uuid4())
        profiles = tuple(profiles)
        self.physical = PhysicalSessions(profiles, state_port, enabled=True, clock=clock, journal=journal,
                                         transport_factory=transport_factory, ha_authority=ha_authority)
        self.manager = self.physical.manager
        self.library = ProjectLibrary()
        self.scene_launches = SceneLaunches()
        self.audio = AudioHub(clock)
        self.manager.audio_provider = self.audio.signal
        self.manager.audio_start_check = self.require_live_audio
        self.manager.target_correction = lambda d, t: self.calibrate(d, t, allow_dim=True)
        self._calibration_cache = (None, {})
        self.device_bindings = {p.device_id: ({"model":"ha_dimmer","firmware":"unreported","transport":p.transport}
            if p.transport=="ha_reported_dimmer" else {"model":p.model,"firmware":p.firmware,"transport":p.transport}) for p in profiles}
        self.targets = {}
        self.physical.white_preflight = self.validate_white_goals
        self.physical.effect_preflight = self.require_effect_compatibility
        self.physical.dj_members_preflight = self.validate_primary_devices
        self._closing = False
        self._manual = {}
        # Bounded by the enrolled device set; the existing request-ID ledger
        # remains authoritative for idempotent explicit retries.
        self._manual_latest = {}
        self._ending = {}
        self.enrolled_devices = tuple(sorted(p.device_id for p in profiles))
        # Configuration is the single source of truth, independent of the
        # WebSocket app being constructed or its channel being connected.
        self._ha_extension_profiles = tuple(sorted((p for p in profiles
            if p.transport == "ha_reported_dimmer"), key=lambda p:p.device_id))
        self.device_transports = {p.device_id: {"kind": p.transport, "interval_seconds": p.interval,
            **({"white_kelvin": p.white_kelvin, "ct_min_kelvin": p.ct_min_kelvin, "ct_max_kelvin": p.ct_max_kelvin}
               if getattr(p,"white_kelvin",None) is not None else
                {"dual_mode": True, "ct_min_kelvin": p.ct_min_kelvin, "ct_max_kelvin": p.ct_max_kelvin}
                if getattr(p,"dual_mode",False) else {})} for p in profiles}
        self.physical.output.frame_allowed = self.output_allowed
        self.physical.state_allowed = self.state_allowed
        if hasattr(state_port, "set_ct_guard"):
            state_port.set_ct_guard(self.ct_allowed)
        for adapter in self.physical._adapters.values():
            adapter.state_allowed = self.state_allowed

    def dj_blocked_devices(self, session):
        output=self.physical.output
        return [d for d in session.devices if self.physical._adapters[d].terminal_failure()
                or output._terminal_owners.get(d)==session.id or d in output._release_failed]

    def fence_dj_outputs(self, session):
        # Terminal transport fences follow owner identity, not frame generation.
        # Updating healthy participants must never retry/reacquire failed ones.
        blocked=self.dj_blocked_devices(session)
        for d in blocked:
            self.physical.output._fence_terminal(d,session.id,self.physical.output.devices[d])
        if session.devices and len(blocked)==len(session.devices):
            raise ValueError("no healthy DJ output; stop and restore first")

    def validate_white_goals(self, effect, devices):
        goals = effect.white_goals(devices)
        if goals and self.library.fault:
            raise OSError("calibration library unavailable")
        for device, kelvin in goals:
            self.calibrate(device, KelvinTarget(1, 1, 1, 1., kelvin), allow_dim=True)

    def _fence_auto_end(self):
        at = self.clock()
        for sid in self.manager.running_ids():
            if self.manager.auto_end_due(sid, at):
                # Fence output synchronously, before scheduling one stop transaction.
                session = self.manager.snapshot(sid)
                self.manager.begin_stop(sid, session.revision)
                self.physical.note_trial_stop(sid, at, "auto_end")
                revision = self.manager.snapshot(sid).revision
                task = asyncio.create_task(self.physical.stop(sid, revision))
                self._ending[sid] = task
                task.add_done_callback(lambda done, sid=sid: self._end_done(sid, done))

    async def run(self):
        # Keep the 60 Hz render grid. A pending Chroma mailbox can wake the
        # output coordinator between render ticks, but cannot shorten its
        # configured minimum interval or replay missed frames.
        interval = 1 / 60
        loop = asyncio.get_running_loop()
        deadline = loop.time()
        while True:
            if loop.time() >= deadline:
                self.tick()
                deadline += interval
                if deadline < loop.time():
                    deadline = loop.time() + interval
            elif not self._closing:
                # The same auto-end fence also protects early output wakes.
                self._fence_auto_end()
                self.physical.output.pump(precise_only=True)
            now = loop.time()
            wake = deadline
            if not self._closing:
                delay = self.physical.output.next_frame_delay()
                if delay is not None:
                    # Bound even a due-now wake; never busy-spin on an event
                    # loop with coarse timer resolution.
                    wake = min(wake, now + max(.001, delay))
            await asyncio.sleep(max(0., wake - loop.time()))

    def tick(self):
        if self._closing:
            return
        self._fence_auto_end()
        self.physical.tick()
        active = {}
        for session in self.manager.running_snapshots():
            for device in session.devices:
                frame = self.manager.peek_latest(device)
                if frame is not None and self.manager.frame_is_current(frame):
                    active[device] = asdict(frame)
        self.targets = active

    def _end_done(self, sid, task):
        self._ending.pop(sid, None)
        if not task.cancelled():
            task.exception()
        # Failed or uncertain stop remains STOPPING; only explicit retry can
        # repeat it. No auto retry, no release of unconfirmed device leases.

    def state(self):
        from .trial_plan import studio_templates
        result = super().state()
        result.update(trial_templates=studio_templates(),output_mode="physical_candidate", physical_output_enabled=True,
                      hardware_qualified=False, enrolled_devices=self.enrolled_devices,
                      device_transports=self.device_transports, calibration_bindings=self.device_bindings,
                      calibration_coverage=self.calibration_coverage(),
                      transport_metrics=self.physical.output.metrics(),
                      trial_frame_rates=dict(self.physical.trial_rates),
                      trial_evidence=self.physical.trial_evidence(),
                      communication_budgets={d:budget for d,a in self.physical._adapters.items()
                          if callable(read_budget:=getattr(a.state_port,"budget_snapshot",None))
                          and (budget:=read_budget(a.profile)) is not None},
                      transport_status={
                          device: asdict(status)
                          for device, status in self.physical.output.status.items()
                          if self.manager.owner(device) == status.session_id
                          and self.manager.snapshot(status.session_id).generation == status.generation
                      })
        for row in result["sessions"]:
            row["dj_members_editable"]=(row["id"] not in self.scene_launches.origins and
                self.physical.dj_editable(self.manager.snapshot(row["id"])))
            if row["phase"] == Phase.STOPPING:
                row["stop_progress"] = self.physical.output.stop_progress(row["id"],row["devices"])
            if row["phase"]==Phase.RUNNING and row["effect"]["kind"] in (EffectKind.AUDIO_BEAT,EffectKind.AUDIO_SPECTRUM):
                row["dj_blocked_devices"]=self.dj_blocked_devices(self.manager.snapshot(row["id"]))

        # Last manual receipt per device, available in the existing read-only
        # snapshot. This is historical native readback, not a new device probe.
        result["manual_receipts"] = {}
        for device, request_id in self._manual_latest.items():
            fingerprint, receipt = self._manual[request_id]
            row = {"request_id": request_id, "op": fingerprint[0],
                   "outcome": receipt[0] if receipt is not None else "pending"}
            if receipt is not None and receipt[1] is not None:
                row["observation"] = {"device_id": device, "state": asdict(receipt[1])}
            result["manual_receipts"][device] = row
        # A point-in-time native report, scoped to the current session epoch.
        # It is neither continuously fresh readback nor optical confirmation.
        result["tuya_static_readback"]={
            d:dict(report) for d,a in self.physical._adapters.items()
            if (report:=getattr(getattr(a,"transport",None),"static_readback",None)) is not None
            and self.manager.running_output_epoch(d)==(report["session_id"],report["generation"])}
        channel=getattr(self,"ha_channel",None)
        if channel is not None:
            result["ha_channel"]=channel.status()
            # Exact existing non-secret profile rows, not reconstructed from HA
            # cache. An additive offline candidate must retain every old row.
            result["ha_extension_profiles"]=[{"ha_registry_id":p.device_id,"transport":p.transport,
                "binding_sha256":p.binding_sha256,"interval":p.interval}
                for p in self._ha_extension_profiles]
        journal = self.physical.journal
        result.update(recovery_required=journal.snapshot() if journal is not None else [],
                      recovery_journal_fault=journal.fault if journal is not None else False,
                      maintenance_holds=journal.maintenance_snapshot() if journal is not None else [],
                      maintenance_attempts=[{"device_id":d,"outcome":row["outcome"],"dispatched_at":row["dispatched_at"],"binding_matches":journal.keys.get(d)==row["binding"]} for d,row in sorted(journal.maintenance_history.items())] if journal is not None else [],
                      maintenance_supported_devices=[d for d in self.enrolled_devices
                                                     if self.physical.maintenance_supported(d)])
        return result

    def project_target(self, d, nominal):
        """One native projection path for pair and full-scene proposals."""
        from .chroma import scene_parameters
        from .tuya_lan import project_state
        if self.device_bindings[d]["transport"]=="ha_reported_dimmer":
            raise ValueError("HA dimmer scene projection not yet supported")
        if nominal.brightness == 0 or max(nominal.red,nominal.green,nominal.blue) == 0:
            raise ValueError("native export requires nonblack on targets")
        if not isinstance(nominal, KelvinTarget):
            validate_raw(nominal, self.device_transports[d])
        target = self.calibrate(d, nominal)
        if not self.output_allowed(d, target):
            raise ValueError("projected target in excluded native CT range")
        if isinstance(target, KelvinTarget):
            bright = round(target.brightness*100)
            attrs = {"state":"on","color_temp_kelvin":target.kelvin,"brightness":max(1,round(bright*255/100))}
            command = {"kelvin":target.kelvin,"brightness_pct":bright}
        elif self.device_bindings[d]["transport"] == "tuya_v35":
            native = project_state(DeviceState(True, target)).native_hsv
            h,s,v = (int(native[i:i+4],16) for i in (0,4,8))
            if not v:
                raise ValueError("calibrated target quantizes to zero")
            attrs = {"state":"on","hs_color":[h,s/10],"brightness":max(1,round(v*255/1000))}
            command = {"native_hsv":native}
        else:
            _, value, bright, *_ = scene_parameters(target)
            if not value or not round(target.brightness*100):
                raise ValueError("calibrated target quantizes to zero")
            attrs = {"state":"on","rgb_color":[value>>16,value>>8&255,value&255],"brightness":max(1,round(bright*255/100))}
            command = {"rgb":attrs["rgb_color"],"brightness_pct":bright}

        return {"nominal":asdict(nominal),"corrected":asdict(target),"native":command,"ha":attrs}

    def project_scene_rows(self, parsed):
        """Single native scene projection for live inspection and inactive drafts."""
        rows = {}
        for d, nominal in parsed.items():
            if nominal is None:
                rows[d] = {"status":"off_preserved","ha":{"state":"off"},"profile":None,
                           "off_comparison_supported":callable(getattr(self.physical._adapters[d].state_port,"power_off",None))}
                continue
            try:
                row = self.project_target(d, nominal)
            except ValueError as exc:
                rows[d] = {"status":"blocked","reason":str(exc),"profile":self.projection_profile(d)}
            else:
                try:
                    self.validate_scene_comparison({d:nominal})
                    self.validate_scene_comparison({d:self.calibrate(d,nominal)})
                except ValueError as exc:
                    comparison_reason = str(exc)
                else:
                    comparison_reason = None
                rows[d] = {**row,"status":"projected","profile":self.projection_profile(d),
                           "comparison_blocked":comparison_reason}
        return rows

    def effect_compatibility(self, effect, devices):
        """Whole-domain conservative proof against declared native CT exclusions.

        Not a physical safety certificate: unrecorded hardware limits, transient
        firmware behavior and competing clients are outside this contract.
        """
        if self.library.fault:
            raise OSError("calibration library unavailable")
        effect.validate_targets(devices)
        if isinstance(effect,GroupStaticEffect):
            required={d for d in devices if (self.device_transports.get(d,{}).get("kind")=="ha_reported_dimmer"
                      or self.device_transports.get(d,{}).get("white_kelvin") is not None)}
            if set(effect.neutral_devices)!=required:
                raise ValueError("group profile mask differs from configured capabilities")
        rows = {}
        for device in devices:
            row = {"status":"clear_declared_limits","ranges":[],"reasons":[]}
            rows[device] = row
            if device not in self.device_bindings:
                row.update(status="incompatible",reasons=["Device not enrolled"])
                continue
            if self.device_bindings[device]["transport"]=="ha_reported_dimmer":
                if (effect.kind is not EffectKind.STATIC or
                        (effect.color!=(1.,1.,1.) and not (isinstance(effect,GroupStaticEffect) and device in effect.neutral_devices))
                        or round(effect.brightness*255)<1):
                    row.update(status="incompatible",reasons=["HA dimmer requires positive static white brightness"])
                continue
            if effect.kind is EffectKind.MIXED_STATIC:
                try:
                    nominal=effect.render(0.,0.,device_id=device)
                    if not isinstance(nominal,PowerOffTarget):
                        self.project_target(device,nominal)
                    self.validate_scene_comparison({device:self.calibrate(device,nominal,allow_dim=True)})
                except ValueError as exc:
                    row.update(status="incompatible",reasons=[str(exc)])
                continue
            transport = self.device_transports[device]
            correction = self.correction(device)
            for span in effect.output_envelopes(device):
                try:
                    if span["mode"] == "kelvin":
                        target = self.calibrate(device, KelvinTarget(1,1,1,span["upper"],span["kelvin"]),allow_dim=True)
                        command = native_ct_command(target,transport.get("white_kelvin"))
                        # Native white correction has a monotone brightness curve.
                        minimum = correction.minimum if correction is not None and span["upper"]>0 else 0.
                    elif transport.get("white_kelvin") is not None:
                        # All RGB channels and premultiplied composition are
                        # bounded by one. Fixed-white RGB bypasses correction.
                        command = (transport["white_kelvin"],None)
                        target = LightTarget(1,1,1,span["upper"])
                        minimum = 0.
                    else:
                        continue
                except ValueError as exc:
                    row["status"]="incompatible"
                    row["reasons"].append(str(exc))
                    continue
                if command is None:
                    # Explicit white projected via recorded RGB anchors; no
                    # native CT command exists. Other constraints remain unknown.
                    continue
                upper = min(100,ceil(100*target.brightness))
                lower = max(1,floor(100*minimum))
                blocked = [level for level in range(lower,upper+1)
                           if not self.ct_allowed(device,(command[0],level))]
                row["ranges"].append({**span,"native_kelvin":command[0],
                    "positive_pct_min":lower if upper>=lower else None,
                    "positive_pct_max":upper if upper>=lower else None,
                    "excluded_pct":blocked})
                if blocked and row["status"]!="incompatible":
                    row["status"]="potential_overlap"
            if row["status"]=="potential_overlap":
                row["reasons"].append("Whole-effect envelope intersects excluded native CT range")
        return {"scope":"declared_native_ct_exclusions","covers_live_mixer":not isinstance(effect,GroupStaticEffect) and effect.kind is not EffectKind.MIXED_STATIC,
                "covers_all_elapsed":True,"hardware_qualified":False,
                "clear":all(row["status"]=="clear_declared_limits" for row in rows.values()),
                "devices":rows}

    def require_effect_compatibility(self, effect, devices):
        report = self.effect_compatibility(effect,devices)
        if not report["clear"]:
            raise ValueError("effect compatibility blocked: "+ "; ".join(
                reason for row in report["devices"].values() for reason in row["reasons"]))

    def review_saved_scene(self, body):
        """Read-only exact saved scene sample. Never creates a session or calls an adapter."""
        fields(body,("op","scene_id","library_revision","devices","elapsed"),("audio_source","floorplan_id","path_id"))
        elapsed=body["elapsed"]
        if type(elapsed) not in (int,float) or not isfinite(elapsed) or elapsed<0:
            raise ValueError("finite nonnegative sample time required")
        zone, devices, effect, _policy, positions, origin = self.scene_launches.resolve(body,self.library, bindings=self.device_bindings,
            transports=self.device_transports)
        self.validate_primary_devices(devices)
        self.validate_audio(effect)
        coords=positions if positions is not None else ordered_positions(devices)
        compatibility=self.effect_compatibility(effect,devices)
        compact = len(devices) if positions is None and len(devices) < 3 and effect.kind is EffectKind.AUDIO_SPECTRUM else 0
        rows=self.sample_effect_rows(effect,devices,coords,elapsed,compact_bands=compact)
        return {**self.state(),"saved_scene_review":{"instance_id":self.instance_id,**origin,
            "elapsed":elapsed,"audio_fallback":effect.audio_source is not None,
            "compatibility":compatibility,
            "sample_clear":all(row["status"]=="sample_not_excluded" for row in rows.values()),"targets":rows}}

    def sample_effect_rows(self, effect, devices, coords, elapsed, *, compact_bands=0):
        """Shared nominal/calibrated sample for saved and unsaved review; no device I/O."""
        rows={}
        for d in devices:
            nominal=(effect.render(elapsed,coords[d],None,d,compact_bands=compact_bands)
                     if compact_bands else effect.render(elapsed,coords[d],None,d))
            row={"nominal":asdict(nominal),"position":coords[d],"profile":None,"transport":None,
                 "owner":self.manager.owner(d),"recovery_required":bool(self.physical.journal and self.physical.journal.recovery_conflicts((d,)))}
            if d not in self.device_bindings:
                rows[d]={**row,"status":"blocked","reason":"Device not enrolled"}
                continue
            row.update(profile=self.projection_profile(d),transport=self.device_transports[d])
            try:
                if effect.kind is not EffectKind.MIXED_STATIC:
                    self.validate_white_goals(effect,[d])
                corrected=self.calibrate(d,nominal,allow_dim=True)
                if effect.kind is EffectKind.MIXED_STATIC:
                    self.validate_scene_comparison({d:corrected})
                row["corrected"]=asdict(corrected)
                if not self.output_allowed(d,corrected):
                    raise ValueError("Sample target in excluded native CT range")
            except ValueError as exc:
                row.update(status="blocked",reason=str(exc))
            else:
                row.update(status="sample_not_excluded")
            rows[d]=row
        return rows

    def validate_scene_comparison(self, targets):
        from .chroma import scene_parameters
        from .tuya_lan import project_state
        for d, target in targets.items():
            if isinstance(target,PowerOffTarget):
                if not callable(getattr(self.physical._adapters[d].state_port,"power_off",None)):
                    raise ValueError("explicit power-only path unavailable")
                continue
            validate_raw(target, self.device_transports[d])
            if not self.output_allowed(d,target) or target.brightness <= 0 or max(target.red,target.green,target.blue) == 0:
                raise ValueError("unsafe or dark scene comparison target")
            if self.device_bindings[d]["transport"] == "tuya_v35":
                if not int(project_state(DeviceState(True,target)).native_hsv[8:12],16):
                    raise ValueError("scene comparison quantizes to zero")
            elif isinstance(target,KelvinTarget):
                if not round(target.brightness*100):
                    raise ValueError("scene comparison quantizes to zero")
            else:
                _, value, _, *_ = scene_parameters(target)
                if not value or not round(target.brightness*100):
                    raise ValueError("scene comparison quantizes to zero")

    def calibration_coverage(self):
        """Derived enrollment/profile coverage only; no optical or transport probe."""
        lib = self.library
        key = (lib, lib.data["revision"], lib.fault)
        cached = getattr(self, "_coverage_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        profiles = lib.data["calibrations"]
        by_selector = {selector(row["selector"]):row for row in profiles}
        related = lib.related_lights()
        rows = {}
        matched = set()
        for device, binding in self.device_bindings.items():
            if binding["transport"]=="ha_reported_dimmer":
                # No native RGB/CT calibration coverage is asserted.
                continue
            model = by_selector.get(selector(binding))
            individual = by_selector.get(selector({**binding,"device_id":device}))
            for row in (model,individual):
                if row is not None:
                    matched.add(row["id"])
            active = individual if individual is not None else model
            transport = self.device_transports[device]
            points = active["points"] if active is not None else []
            brightness = active["brightness"] if active is not None else []
            whites = active.get("white_points",[]) if active is not None else []
            goals = ((255,255,255),(255,176,112),(128,176,255),(255,64,64),(64,255,128),(64,64,255))
            missing_rgb = [list(goal) for goal in goals if not any(tuple(p["goal"]) == goal for p in points)] if transport.get("white_kelvin") is None else []
            drafts = [row for row in lib.data["calibration_drafts"] if row["device"] == device]
            def compatible(row):
                return (row["reference"] not in related and device not in related and
                        self.device_bindings.get(row["reference"]) == row["reference_binding"] and
                        {k:v for k,v in row["profile"]["selector"].items() if k != "device_id"} == binding)
            rows[device] = {"profile":self.projection_profile(device), "related":device in related,
                "rgb_capable":transport.get("white_kelvin") is None,
                "native_white":supports_native_white(transport),
                "rgb_anchors":len(points),"brightness_anchors":len(brightness),
                "white_goals_kelvin":[p["goal"] for p in whites],
                "missing_rgb_goals":missing_rgb,
                "missing_brightness_pct":[level for level in (25,50,75) if not any(p["goal"] == level/100 for p in brightness)],
                "model_exclusions":len(model.get("excluded_ct",[])) if model else 0,
                "device_exclusions":len(individual.get("excluded_ct",[])) if individual else 0,
                "compatible_drafts":sum(compatible(row) for row in drafts),
                "incompatible_drafts":sum(not compatible(row) for row in drafts)}
        result = {"revision":lib.data["revision"],"fault":lib.fault,"devices":rows,
                  "unmatched_profiles":[{"id":row["id"],"name":row["name"]} for row in profiles if row["id"] not in matched],
                  "missing_device_drafts":sum(row["device"] not in self.device_bindings for row in lib.data["calibration_drafts"])}
        self._coverage_cache = (key,result)
        return result

    def projection_profile(self, device):
        binding = self.device_bindings[device]
        for key in ({**binding, "device_id":device}, binding):
            for row in self.library.data["calibrations"]:
                if row["selector"] == key:
                    return {"id":row["id"],"revision":row["revision"],"name":row["name"],
                            "scope":"device" if "device_id" in key else "model"}
        return None

    def review_quota_maintenance(self, body):
        """No device I/O; no new lease, recovery action or persisted evidence."""
        from .quota_maintenance import review_uptime
        fields(body, ("op", "samples"))
        samples = body["samples"]
        if not isinstance(samples, dict):
            raise ValueError("maintenance samples must be keyed by enrolled device")
        ports = {d:a for d,a in self.physical._adapters.items()
                 if a.profile.transport in ("yeelight_tcp", "chroma_v2")
                 and callable(getattr(a.state_port, "budget_snapshot", None))}
        if not set(samples) <= ports.keys():
            raise ValueError("sample for non-Yeelight or unenrolled device")
        now = self.wall_clock()
        if type(now) not in (int, float) or not isfinite(now) or now < 0:
            raise ValueError("invalid local observation clock")
        # A local pending start/manual/recovery operation is also a busy state.
        busy = bool(self.physical._reserved or
                    any(self.manager.owner(d) is not None for d in self.enrolled_devices))
        journal = self.physical.journal
        rows = {}
        for d, adapter in ports.items():
            sample = samples.get(d)
            source = "caller_reported" if sample is not None else "none"
            if isinstance(sample, dict) and "miio_did" in sample:
                did = sample["miio_did"]
                if type(did) is not int or not 0 < did <= 0xffffffff:
                    raise ValueError("invalid reported miIO identity")
                match = getattr(adapter.state_port, "maintenance_did_matches", None)
                if not callable(match) or not match(adapter.profile,did):
                    sample, source = None, "provider_did_mismatch"
                else:
                    sample = {k:v for k,v in sample.items() if k != "miio_did"}
                    source = "provider_did_matched_reported"
            row = review_uptime(adapter.profile, sample, now)
            row["sample_source"] = source
            budget = adapter.state_port.budget_snapshot(adapter.profile)
            blockers = ["external_writer_coordination_unverified", "device_uptime_unverified",
                        "restart_not_authorized"]
            if busy:
                blockers.append("local_show_or_operation_active")
            if journal is None or journal.fault or journal.recovery_conflicts((d,)):
                blockers.append("recovery_unresolved_or_journal_unavailable")
            if journal is not None:
                blockers.extend(journal.maintenance_conflicts((d,)).values())
                blockers.extend(journal.recovery_conflicts((d,)).values())
            row.update(native_quota_rejections=budget["native_quota_rejections"],
                       native_quota_hold_seconds=budget["admission_hold_seconds"],
                       quota_history_scope="engine_process_only",
                       firmware_lockup_confirmed=False, reboot_authorized=False,
                       maintenance_blockers=blockers)
            rows[d] = row
        # The existing HA client validates the full engine snapshot envelope.
        return {**self.state(), "quota_maintenance_review": {
            "mode":"reported_evidence_only", "hardware_qualified":False,
            "automatic_restart_enabled":False, "devices":rows}}

    async def command(self, body):
        if self._closing:
            raise ValueError("runtime closing")
        if isinstance(body,dict) and body.get("op") in ("trial_review","trial_save","trial_history","trial_saved_read"):
            op=body["op"]
            if op=="trial_history":
                fields(body,("op",))
                return {**self.state(),"test_history":self.library.test_history()}
            if op=="trial_saved_read":
                fields(body,("op","session_id"))
                return {**self.state(),"trial_result":self.library.read_test_result(identity(body["session_id"]))}
            fields(body,("op","session_id") if op=="trial_review" else
                   ("op","session_id","rating","note","visual_restore"))
            sid=identity(body["session_id"])
            result=self.physical.trial_result(sid)
            if op=="trial_save":
                if (body["rating"] not in ("not_rated","good","steps","stutter","flicker","dropout","colour_difference")
                        or not isinstance(body["note"],str) or len(body["note"])>1024
                        or type(body["visual_restore"]) is not bool):
                    raise ValueError("invalid visual assessment")
                if any(s.phase is not Phase.STOPPED for s in self.manager.snapshots()) or self.physical._reserved:
                    raise ValueError("settle sessions before writing test result")
                result["visual"]={"rating":body["rating"],"note":body["note"],
                                  "restore":body["visual_restore"]}
                self.library.save_test_result(result)
            return {**self.state(),"trial_result":result}
        if isinstance(body, dict) and body.get("op") == "trial_prepare":
            from .trial_plan import studio_cases, request
            fields(body, ("op","template","request_id","devices"))
            if not isinstance(body["devices"],list):
                raise ValueError("explicit devices required")
            devices = body["devices"]
            self.validate_primary_devices(devices)
            candidates = [c for c in studio_cases() if c.label == body["template"]]
            if len(candidates) != 1:
                raise ValueError("unknown comparison template")
            if any(d not in self.device_bindings or
                   self.device_bindings[d]["model"] != "color4" or
                   self.device_bindings[d]["transport"] != "chroma_v2" or
                   not 0 < self.device_transports[d]["interval_seconds"] <= .1
                   for d in devices):
                raise ValueError("comparison requires enrolled Color4 Chroma")
            prepared = request(candidates[0],devices,instance_id=self.instance_id,
                               request_id=identity(body["request_id"]))
            return {**self.state(),"trial_preparation":{"template":body["template"],
                    "request":prepared,"library_revision":self.library.data["revision"],
                    "device_io":False}}
        if isinstance(body, dict) and body.get("op") == "admission_review":
            fields(body, ("op","devices"))
            self.validate_primary_devices(body["devices"])
            rows = await self.physical.review_admission(body["devices"])
            return {**self.state(),"admission_review":{"devices":rows,
                        "state_read_only":True,"hardware_qualified":False}}
        if isinstance(body, dict) and body.get("op") == "quota_maintenance_review":
            return self.review_quota_maintenance(body)
        if isinstance(body,dict) and body.get("op")=="maintenance_hold":
            fields(body,("op","device_id"))
            self.physical.reserve_maintenance(body["device_id"])
            return self.state()
        if isinstance(body,dict) and body.get("op")=="maintenance_cancel_unused":
            fields(body,("op","device_id","record_id","no_restart_attempted"))
            self.physical.cancel_unused_maintenance(body["device_id"],body["record_id"],body["no_restart_attempted"])
            return self.state()
        if isinstance(body,dict) and body.get("op")=="effect_template_review":
            return self.review_effect_template(body)
        if isinstance(body,dict) and body.get("op") in ("scene_draft_prepare","scene_draft_create","scene_draft_review","scene_draft_publish"):
            return self.scene_draft_operation(body)
        if isinstance(body, dict) and body.get("op") == "calibration_project":
            fields(body, ("op", "revision", "devices", "targets"))
            if type(body["revision"]) is not int or body["revision"] != self.library.data["revision"]:
                from .sessions import StaleRevision
                raise StaleRevision("refresh calibration library")
            if self.library.fault:
                raise OSError("library unavailable")
            devices = body["devices"]
            if not isinstance(devices, list) or not devices or not all(isinstance(d,str) and d in self.device_bindings for d in devices) or len(set(devices)) != len(devices):
                raise ValueError("select unique enrolled lights")
            self.validate_primary_devices(devices)
            requested = raw_targets(body["targets"], devices)
            projected = {d:self.project_target(d, nominal) for d, nominal in requested.items()}
            return {**self.state(),"calibration_projection":{"instance_id":self.instance_id,"revision":body["revision"],"targets":projected}}
        if isinstance(body, dict) and body.get("op") == "calibration_scene_project":
            fields(body, ("op", "revision", "devices", "targets"))
            if type(body["revision"]) is not int or body["revision"] != self.library.data["revision"]:
                from .sessions import StaleRevision
                raise StaleRevision("refresh calibration library")
            if self.library.fault:
                raise OSError("library unavailable")
            devices, values = body["devices"], body["targets"]
            if (not isinstance(devices, list) or not devices
                    or not all(isinstance(d,str) and d in self.device_bindings for d in devices)
                    or len(set(devices)) != len(devices) or not isinstance(values, dict) or set(values) != set(devices)):
                raise ValueError("select unique enrolled scene lights")
            self.validate_primary_devices(devices)
            # Validate the entire input structure before projecting individual rows.
            parsed = {}
            for d, value in values.items():
                if value == {"state":"off"}:
                    parsed[d] = None
                else:
                    parsed[d] = scene_raw_target(value)
            rows = self.project_scene_rows(parsed)
            return {**self.state(),"scene_projection":{"instance_id":self.instance_id,
                "revision":body["revision"],"targets":rows,
                "complete":all(row["status"] != "blocked" for row in rows.values())}}
        if isinstance(body, dict) and body.get("op") == "scene_review":
            return self.review_saved_scene(body)
        if isinstance(body,dict) and body.get("op")=="scene_draft_ab_start":
            fields(body,("op","revision","value","scene_key","fingerprint","request_id","include_off"))
            from .sessions import StaleRevision
            review=self.scene_draft_operation({"op":"scene_draft_review","revision":body["revision"],
                         "value":body["value"],"scene_key":body["scene_key"]})["scene_draft_review"]
            if body["fingerprint"]!=review["fingerprint"]:
                raise StaleRevision("review changed draft before comparison")
            if not review["comparison_ready"] or type(body["include_off"]) is not bool:
                raise ValueError("complete compatible draft A/B required")
            rows=[row for row in review["targets"].values() if row["ab_status"]=="ready"]
            def raw_target(value):
                raw=raw_state(value)
                return PowerOffTarget() if raw=={"state":"off"} else scene_raw_target(raw)
            baseline={row["device_id"]:raw_target(row["original"]) for row in rows}
            edited={row["device_id"]:raw_target(row["goal"]) for row in rows}
            corrected={d:t if isinstance(t,PowerOffTarget) else self.calibrate(d,t) for d,t in edited.items()}
            off={d for d,t in baseline.items() if isinstance(t,PowerOffTarget)}
            if body["include_off"] != bool(off):
                raise ValueError("explicit matching OFF consent required")
            self.validate_scene_comparison(baseline)
            self.validate_scene_comparison(corrected)
            # Same original lease, original-state capture, journal and RESTORE
            # path as native scene A/B. No scene save, activation or HA writes.
            await self.physical.start(identity(body["request_id"]),
                "Draft A/B comparison (including OFF)" if off else "Draft A/B comparison (on targets only)",
                list(baseline),Effect(EffectKind.STATIC),StopPolicy.RESTORE,
                comparison=baseline,comparison_alt=corrected)
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") == "calibration_scene_start":
            fields(body, ("op","revision","request_id","devices","targets"))
            from .sessions import StaleRevision
            if type(body["revision"]) is not int or body["revision"] != self.library.data["revision"]:
                raise StaleRevision("refresh calibration library")
            if self.library.fault:
                raise OSError("library unavailable")
            devices = body["devices"]
            if not isinstance(devices,list) or not devices or not all(isinstance(d,str) and d in self.device_bindings for d in devices) or len(set(devices)) != len(devices):
                raise ValueError("select unique enrolled scene lights")
            self.validate_primary_devices(devices)
            values = body["targets"]
            if not isinstance(values,dict) or set(values) != set(devices):
                raise ValueError("one scene target per device required")
            baseline = {d:PowerOffTarget() if value == {"state":"off"} else scene_raw_target(value) for d,value in values.items()}
            self.validate_scene_comparison(baseline)
            corrected = {d:t if isinstance(t,PowerOffTarget) else self.calibrate(d,t) for d,t in baseline.items()}
            self.validate_scene_comparison(corrected)
            await self.physical.start(identity(body["request_id"]), "Scene A/B comparison (including OFF)" if any(isinstance(t,PowerOffTarget) for t in baseline.values()) else "Scene A/B comparison (on targets only)", devices,
                Effect(EffectKind.STATIC), StopPolicy.RESTORE, comparison=baseline, comparison_alt=corrected)
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") == "calibration_scene_switch":
            fields(body, ("op","session_id","revision","variant"))
            if self.library.fault:
                raise OSError("library unavailable")
            self.manager.scene_comparison_switch(identity(body["session_id"]),body["revision"],body["variant"],self.validate_scene_comparison)
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") == "calibration_start":
            fields(body, ("op", "request_id", "devices", "reference", "targets"))
            devices = body["devices"]
            if not isinstance(devices, list) or len(devices) < 2 or not all(isinstance(d, str) and d in self.device_bindings for d in devices) or len(set(devices)) != len(devices) or body["reference"] not in devices:
                raise ValueError("select distinct enrolled comparison lamps")
            self.validate_primary_devices(devices)
            targets = self.comparison_targets(body["targets"], devices)
            await self.physical.start(identity(body["request_id"]), "Calibration comparison", devices,
                Effect(EffectKind.STATIC), StopPolicy.RESTORE, comparison=targets, reference=body["reference"])
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") == "calibration_adjust":
            fields(body, ("op", "session_id", "revision", "targets"))
            sid = identity(body["session_id"])
            session = self.manager.snapshot(sid)
            self.manager.comparison_adjust(sid, body["revision"], self.comparison_targets(body["targets"], session.devices))
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") == "scene_start":
            replay, launch = self.scene_launches.prepare(body, self.library, bindings=self.device_bindings,
                transports=getattr(self, "device_transports", {}))
            if replay is None:
                request, zone, devices, effect, policy, positions, origin = launch
                self.validate_primary_devices(devices)
                self.require_live_audio(effect)
                timing, timed = self.scene_launches.prepare_timing(body, self.library, effect, self.clock, self.wall_clock)
                self.scene_launches.begin(body, self.library, timed)
                try:
                    session = await self.physical.start(request, zone, devices, effect, policy, positions, timeline_start=timing)
                except OSError as exc:
                    details = getattr(exc, "admission_details", None)
                    if isinstance(details, AdmissionFailureDetails):
                        self.scene_launches.refuse(body, details)
                    raise
                if timed is not None:
                    origin["timing"] = {k:v for k,v in timed.items() if k != "receipt_key"}
                    origin["timing"]["admission_delay_seconds"] = session.started_at - timing.anchor
                self.scene_launches.finish(body, session, origin)
            self.tick()
            return self.state()
        if isinstance(body,dict) and body.get("op")=="dj_members":
            fields(body,("op","request_id","session_id","revision","audio_source","devices","action"))
            if body["session_id"] in self.scene_launches.origins:raise ValueError("saved scene membership is fixed")
            if body["action"]=="add":self.validate_primary_devices(body["devices"])
            await self.physical.dj_edit(identity(body["request_id"]),identity(body["session_id"]),body["revision"],
                                        identity(body["audio_source"]),body["devices"],body["action"])
            self.tick()
            return self.state()
        if isinstance(body,dict) and body.get("op")=="live_static":
            fields(body,("op","session_id","revision","color","brightness"),("kelvin",))
            sid=identity(body["session_id"])
            if sid in self.physical.trial_rates or sid in self._ending:
                raise ValueError("fixed trial or ending session")
            session=self.manager.snapshot(sid)
            self.validate_primary_devices(session.devices)
            if any(self.physical._adapters[d].terminal_failure() for d in session.devices):
                raise ValueError("uncertain output; stop and restore first")
            kelvin = body.get("kelvin")
            if session.effect.kind is EffectKind.WHITE:
                if type(kelvin) is not int or any(
                        not (tr := self.device_transports[d]).get("dual_mode")
                        or not tr["ct_min_kelvin"] <= kelvin <= tr["ct_max_kelvin"]
                        for d in session.devices):
                    raise ValueError("live white requires a common native variable CT range")
            elif "kelvin" in body:
                raise ValueError("Kelvin requires a running white effect")
            def validate(effect, devices):
                self.validate_white_goals(effect, devices)
                self.require_effect_compatibility(effect, devices)
            self.manager.live_static(sid,body["revision"],body["color"],body["brightness"],
                                     validate,kelvin=kelvin)
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") == "dj_intensity":
            fields(body,("op","session_id","revision","brightness"))
            sid=identity(body["session_id"])
            if sid in self.physical.trial_rates or sid in self._ending:
                raise ValueError("fixed trial or ending session")
            session=self.manager.snapshot(sid);self.validate_primary_devices(session.devices)
            def validate(effect,devices):
                effect.validate_targets(devices);self.require_effect_compatibility(effect,devices)
                self.fence_dj_outputs(session)
            self.manager.dj_intensity(sid,body["revision"],body["brightness"],validate)
            self.tick();return self.state()
        if isinstance(body, dict) and body.get("op") == "dj_beat_color":
            fields(body,("op","session_id","revision","color"))
            sid=identity(body["session_id"])
            if sid in self.physical.trial_rates or sid in self._ending:
                raise ValueError("fixed trial or ending session")
            session=self.manager.snapshot(sid);self.validate_primary_devices(session.devices)
            def validate(effect,devices):
                effect.validate_targets(devices);self.require_effect_compatibility(effect,devices)
                self.fence_dj_outputs(session)
            self.manager.dj_beat_color(sid,body["revision"],body["color"],validate)
            self.tick();return self.state()
        if isinstance(body, dict) and body.get("op") == "dj_spectrum_control":
            fields(body,("op","session_id","revision","palette","tuning"))
            sid=identity(body["session_id"])
            if sid in self.physical.trial_rates or sid in self._ending:
                raise ValueError("fixed trial or ending session")
            session=self.manager.snapshot(sid)
            self.validate_primary_devices(session.devices)
            def validate(effect,devices):
                effect.validate_targets(devices);self.require_effect_compatibility(effect,devices)
                self.fence_dj_outputs(session)
            self.manager.dj_spectrum_control(sid,body["revision"],body["palette"],body["tuning"],validate)
            self.tick();return self.state()
        if isinstance(body, dict) and body.get("op") == "mix_control":
            fields(body, ("op", "session_id", "revision", "action", "value"), ("index",))
            if (body["action"] != "master") != ("index" in body):
                raise ValueError("group index required only for group controls")
            sid = identity(body["session_id"])
            if sid in self.physical.trial_rates:
                raise ValueError("rate trial mixer is fixed; stop remains available")
            self.manager.mix_control(sid, body["revision"],
                                     body["action"], body["value"], body.get("index"))
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") == "timeline_control":
            fields(body, ("op", "session_id", "revision", "action"), ("position",))
            if (body["action"] == "seek") != ("position" in body):
                raise ValueError("position required only for seek")
            sid = identity(body["session_id"])
            if sid in self.physical.trial_rates:
                # A trial has a bounded, unpaused time window. Explicit stop
                # always remains available, including failed restore recovery.
                raise ValueError("rate trial timeline cannot pause or seek")
            self.manager.timeline_control(sid, body["revision"],
                                          body["action"], body.get("position"))
            self.tick()
            return self.state()
        if isinstance(body, dict) and body.get("op") in ("library_save", "library_delete", "library_import"):
            self.library_command(body)
            return self.state()
        fields(body, ("op",), ("request_id", "zone_id", "devices", "effect", "positions",
                               "session_id", "revision", "device_id", "stop_policy", "state", "record_id", "decision", "trial_fps", "brightness_pct", "require_unleased", "recheck_only", "retry_devices", "confirm_restore_retry"))
        op = body["op"]
        manual_result = None
        manual_observation = None
        if op == "start":
            fields(body, ("op", "request_id", "zone_id", "devices", "effect"),
                   ("positions", "stop_policy", "trial_fps"))
            devices, effect, positions = parse_start(body)
            self.validate_primary_devices(devices)
            if "trial_fps" in body and type(body["trial_fps"]) is not int:
                raise ValueError("explicit integer trial frame rate required")
            session = await self.physical.start(identity(body["request_id"]), identity(body["zone_id"]),
                                      devices, effect, StopPolicy(body.get("stop_policy", "restore")),
                                      positions, trial_fps=body.get("trial_fps"))
            if "trial_fps" in body:
                self.physical.bind_trial_provenance(session.id,{
                    "library_revision":self.library.data["revision"],
                    "profiles":{d:self.projection_profile(d) for d in devices},
                    "effect":asdict(effect)})
        elif op == "detach":
            fields(body, ("op", "session_id", "revision", "device_id"))
            await self.physical.detach(identity(body["session_id"]), body["revision"],
                                       identity(body["device_id"]))
        elif op == "stop":
            fields(body, ("op", "session_id", "revision"), ("retry_devices", "confirm_restore_retry"))
            sid = identity(body["session_id"])
            retry=()
            if "retry_devices" in body or "confirm_restore_retry" in body:
                if (body.get("confirm_restore_retry") is not True
                        or not isinstance(body.get("retry_devices"),list) or not body["retry_devices"]):
                    raise ValueError("explicit isolated restore retry confirmation required")
                retry=tuple(identity(d) for d in body["retry_devices"])
            if sid in self._ending and retry:
                raise ValueError("automatic stop in progress")
            await self.physical.stop(sid, body["revision"], response_timeout=2.,
                                     retry_devices=retry)
        elif op == "recover":
            fields(body, ("op", "device_id", "record_id", "decision"))
            manual_result = await self.physical.recover(identity(body["device_id"]),
                identity(body["record_id"]), body["decision"])
        elif op in ("manual_set", "manual_off", "manual_on", "manual_brightness"):
            fields(body, ("op", "request_id", "device_id") + (("state",) if op=="manual_set" else ("brightness_pct",) if op=="manual_brightness" else ()),
                   ("require_unleased", "recheck_only"))
            require_unleased = "require_unleased" in body
            if require_unleased and body["require_unleased"] is not True:
                raise ValueError("invalid manual ownership guard")
            request_id = identity(body["request_id"])
            device = identity(body["device_id"])
            self.validate_primary_devices([device])
            state = parse_manual_state(body["state"]) if op == "manual_set" else body["brightness_pct"] if op=="manual_brightness" else None
            if op=="manual_brightness" and (type(state) is not int or not 1<=state<=100):
                raise ValueError("invalid manual brightness")
            fingerprint = (op, device, state, require_unleased)
            previous = self._manual.get(request_id)
            if "recheck_only" in body:
                # A check may never become a write, even if the request was
                # never received, is still running, or has been superseded.
                if (body["recheck_only"] is not True or not require_unleased
                        or previous is None or previous[0] != fingerprint
                        or previous[1] is None or self._manual_latest.get(device) != request_id):
                    raise ValueError("manual readback requires latest completed direct request")
                matches, observed = await self.physical.manual_recheck(device, op, state)
                result = self.state()
                result["manual_recheck"] = {
                    "request_id": request_id, "device_id": device, "matches": matches,
                    "observation": {"device_id": device, "state": asdict(observed)}}
                # Keep the original write receipt historical. This is a new
                # observation, not confirmation of past delivery.
                return result
            if previous is not None:
                if previous[0] != fingerprint or previous[1] is None:
                    raise ValueError("manual request conflict or pending")
                manual_result,manual_observation = previous[1]
            else:
                self._manual[request_id] = (fingerprint, None)
                # Never replay an uncertain manual write under the same ID,
                # even after cancellation or loss of the HTTP response.
                try:
                    # No suspension between this check and manual_handover's
                    # reservation. Only legacy calls may detach a session.
                    if require_unleased:
                        owner = self.manager.owner(device)
                        if owner is not None:
                            raise Conflict({device: owner})
                    # An overlapping request cannot write until the holder
                    # finishes. Keep its ID for deduplication but don't hide
                    # the holder's readback behind a rejected request.
                    latest = self._manual_latest.get(device)
                    if device in self.device_transports and (latest is None or self._manual[latest][1] is not None):
                        self._manual_latest[device] = request_id
                    if op=="manual_brightness":
                        manual_result,manual_observation=await self.physical.manual_brightness(device,state)
                    else:
                        manual_result = (await self.physical.manual_set(device, state) if op == "manual_set"
                                         else await self.physical.manual_power(device, op == "manual_on"))
                except BaseException:
                    self._manual[request_id] = (fingerprint, ("unconfirmed",None))
                    raise
                self._manual[request_id] = (fingerprint, (manual_result,manual_observation))
        else:
            raise ValueError("unknown physical operation")
        self.tick()
        result = self.state()
        if manual_result is not None:
            result["manual_result"] = manual_result
        if manual_observation is not None:
            result["manual_observation"]={"device_id":device,"state":asdict(manual_observation)}
        return result

    async def close(self):
        # The render task and HTTP handlers must have ended first. No blind
        # restore on shutdown: durable entries remain for explicit recovery.
        self._closing = True
        try:
            if self._ending:
                await asyncio.gather(*tuple(self._ending.values()), return_exceptions=True)
            await self.physical.close()
        finally:
            self.library.close()
