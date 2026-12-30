"""Pure Color4 comparison plan and per-case counter receipts.

No network, file, device or installation access. The caller must explicitly
admit every case through the normal owner-local physical API, and wait for
confirmed stop before starting the next. Transport receipts are not optical
measurements and never grant hardware qualification.
"""
from dataclasses import dataclass, asdict
import json
from math import isfinite

from .effects import decode_effect, linear_channel
from .chroma import scene_parameters

RATES = (10, 15, 20, 25)
BRIGHTNESSES = (.10, .25, .50)
DURATION = 24


@dataclass(frozen=True, slots=True)
class TrialCase:
    label: str
    fps: int
    brightness: float
    period: int
    phase: float
    spatial: bool = False
    curve: str = "linear_light"

    def __post_init__(self):
        if (not isinstance(self.label, str) or not self.label
                or type(self.fps) is not int or self.fps not in RATES
                or type(self.brightness) not in (int, float)
                or self.brightness not in BRIGHTNESSES
                or type(self.period) is not int or self.period not in (16, 72)
                or type(self.phase) not in (int, float) or self.phase not in (0., .5)
                or type(self.spatial) is not bool
                or (self.period == 72) != (self.phase == .5)
                or (self.spatial and self.phase != 0.)
                or self.curve not in ("linear_light", "srgb_code", "shifted_linear", "stationary_blue", "stationary_red")
                or (self.curve != "linear_light" and
                    (self.spatial or self.period != 72 or self.phase != .5
                     or self.fps != 25 or self.brightness != .25))):
            raise ValueError("invalid bounded comparison case")


def rate_cases():
    return tuple(TrialCase(f"sync-{fps}", fps, .25, 16, 0.) for fps in RATES)


def colour_cases(fps, *, include_spatial=False):
    if type(fps) is not int or fps not in RATES or type(include_spatial) is not bool:
        raise ValueError("select an explicit comparison rate")
    cases = tuple(TrialCase(f"blue-{round(b*100)}", fps, b, 72, .5)
                  for b in BRIGHTNESSES)
    if include_spatial:
        cases += (TrialCase("spatial", fps, .25, 16, 0., True),)
    return cases


def blue_probe_cases():
    """Two controlled alternatives to the existing 25-FPS blue-25 baseline.

    These are hypotheses, not a calibrated correction or hardware guarantee.
    The second moves the pure-blue crossing from 12 to 6 seconds, distinct
    from the usual 8-second renewal cadence.
    """
    return (TrialCase("blue-code-ramp",25,.25,72,.5,curve="srgb_code"),
            TrialCase("blue-shifted",25,.25,72,.5,curve="shifted_linear"))


def stationary_cases():
    """Matched no-transition controls, same duration, level and cadence."""
    return (TrialCase("hold-blue",25,.25,72,.5,curve="stationary_blue"),
            TrialCase("hold-red",25,.25,72,.5,curve="stationary_red"))


def studio_cases():
    """Historical R9/R11 cases and two isolated controls; never automatic."""
    return rate_cases() + colour_cases(25) + blue_probe_cases() + stationary_cases()


def studio_templates():
    return [{"id":c.label,"fps":c.fps,"brightness":c.brightness,
             "duration_seconds":DURATION,"curve":c.curve} for c in studio_cases()]


def _blue_tracks(case, devices):
    # Existing static layers and MAX compositing: blue stays at full channel
    # value, while green decreases and red increases. Master sets brightness.
    def track(name, color, points):
        leaf = {"kind":"static","period_seconds":4,"brightness":1.,
                "color":color,"width":.25}
        return {"name":name,"devices":list(devices),"clips":[{
            "start":0,"duration":DURATION,"fade_in":0,"fade_out":0,
            "keyframes":[{"time":at,"value":level,"curve":"linear"} for at,level in points],
            "layer":{"effect":leaf,"opacity":1.,"blend":"max"}}]}
    if case.curve == "srgb_code":
        # Piecewise-linear approximation of equal 8-bit code increments,
        # using the existing canonical conversion (not double gamma).
        codes = [*range(0,256,16),255]
        red = [(0.,0.)]+[(12+12*k/255,linear_channel(k)) for k in codes]
        green = [(12*(255-k)/255,linear_channel(k)) for k in reversed(codes)]+[(24.,0.)]
    elif case.curve == "shifted_linear":
        green = [(0.,.5),(6.,0.),(24.,0.)]
        red = [(0.,0.),(6.,0.),(18.,1.),(24.,1.)]
    else:
        raise ValueError("unknown blue probe")
    return [track("Blue base",[0,0,1],[(0.,1.)]),
            track("Green ramp",[0,1,0],green),
            track("Red ramp",[1,0,0],red)]


def request(case, devices, *, instance_id, request_id, spatial_positions=None):
    if not isinstance(case, TrialCase):
        raise ValueError("explicit comparison case required")
    if not isinstance(devices, (tuple, list)) or not devices or len(devices) > 15 or any(
            not isinstance(d, str) or not d.strip() for d in devices) or len(set(devices)) != len(devices):
        raise ValueError("select unique explicitly enrolled Color4 cohort")
    if any(not isinstance(x, str) or not x.strip() for x in (instance_id, request_id)):
        raise ValueError("explicit instance and request identities required")
    if case.spatial:
        if (not isinstance(spatial_positions, dict) or set(spatial_positions) != set(devices)
                or not all(type(v) in (int, float) and isfinite(v) and 0 <= v <= 1
                           for v in spatial_positions.values())):
            raise ValueError("explicit spatial positions required")
        positions = dict(spatial_positions)
    else:
        if spatial_positions is not None:
            raise ValueError("spatial positions only for spatial case")
        positions = dict.fromkeys(devices, case.phase)
    leaf = {"kind":"rainbow", "period_seconds":case.period, "brightness":case.brightness,
            "color":[1,0,0], "width":.25}
    effect = {"kind":"timeline", "loop":False, "auto_end":True, "brightness":1.,
              "tracks":[{"name":"Color4 comparison", "devices":list(devices),
                         "clips":[{"start":0, "duration":DURATION, "fade_in":0, "fade_out":0,
                                   "keyframes":[], "layer":{"effect":leaf,"opacity":1,"blend":"over"}}]}]}
    if case.curve in ("stationary_blue", "stationary_red"):
        leaf["kind"] = "static"
        leaf["color"] = [0,0,1] if case.curve=="stationary_blue" else [1,0,0]
    elif case.curve != "linear_light":
        effect["tracks"] = _blue_tracks(case, devices)
        effect["brightness"] = case.brightness
    decode_effect(effect).validate_targets(devices)
    return {"op":"start","instance_id":instance_id,"request_id":request_id,
            "zone_id":"color4-comparison","devices":list(devices),"effect":effect,
            "positions":positions,"stop_policy":"restore","trial_fps":case.fps}


def blue_wire_audit(case):
    """Nominal uncalibrated original-renderer/Chroma mapping, no device I/O."""
    if not isinstance(case, TrialCase) or case.period != 72 or case.spatial:
        raise ValueError("select a blue-sector comparison")
    payload = request(case, ["synthetic"], instance_id="audit", request_id="audit")
    effect = decode_effect(payload["effect"])
    frames = []
    for i in range(DURATION*case.fps):
        at = i/case.fps
        target = effect.render(at, payload["positions"]["synthetic"], device_id="synthetic")
        _,rgb,level,_,_ = scene_parameters(target)
        frames.append((rgb >> 16, (rgb >> 8)&255, rgb&255, level))
    steps = [max(abs(a-b) for a,b in zip(left[:3],right[:3]))
             for left,right in zip(frames,frames[1:])]
    pure_blue = [i/case.fps for i,(r,g,b,level) in enumerate(frames) if r==g==0 and b==255]
    return {"curve":case.curve,"samples":len(frames),"black_frames":sum(not any(f[:3]) for f in frames),
            "minimum_blue_code":min(f[2] for f in frames),
            "brightness_codes":sorted({f[3] for f in frames}),
            "max_rgb_step":max(steps,default=0),
            "first_pure_blue_seconds":min(pure_blue,default=None),
            "calibration_applied":False,"optical_measurement":False}


COUNTERS = ("submitted","deduplicated","capacity_deferred","errors","prepare_errors",
            "safety_blocked","stop_unconfirmed","cleanup_errors")


def receipt(case, devices, before, admitted, after, session_id, *, spatial_positions=None):
    """Compare counters of one completed case, never lifetime percentiles."""
    if not isinstance(case, TrialCase) or not devices or len(set(devices)) != len(devices):
        raise ValueError("explicit case cohort required")
    if (not before.get("instance_id") or before.get("instance_id") != after.get("instance_id")
            or before.get("output_mode") != "physical_candidate"
            or after.get("output_mode") != "physical_candidate"
            or before.get("library") != after.get("library")):
        raise ValueError("comparison instance or library changed")
    for snapshot in (before,after):
        if (snapshot.get("recovery_required") != [] or snapshot.get("maintenance_holds") != []
                or snapshot.get("recovery_journal_fault") is not False
                or not isinstance(snapshot.get("sessions"),list)
                or any(row.get("phase") != "stopped" for row in snapshot["sessions"])):
            raise ValueError("comparison requires settled recovery and sessions")
    old_ids = {row["id"] for row in before["sessions"]}
    if (admitted.get("instance_id") != before["instance_id"]
            or admitted.get("output_mode") != "physical_candidate"
            or admitted.get("library") != before["library"]
            or admitted.get("recovery_journal_fault") is not False
            or admitted.get("maintenance_holds") != []
            or not isinstance(admitted.get("sessions"),list)):
        raise ValueError("invalid admission snapshot")
    live = [row for row in admitted["sessions"] if row["id"] not in old_ids]
    new_sessions = [row for row in after["sessions"] if row["id"] not in old_ids]
    if (len(live) != 1 or live[0]["id"] != session_id
            or live[0].get("phase") != "running"
            or live[0].get("stop_policy") != "restore"
            or set(live[0].get("devices",())) != set(devices)
            or live[0].get("detached") not in ([],())
            or admitted.get("trial_frame_rates",{}).get(session_id) != case.fps
            or any(row.get("phase") != "stopped" for row in admitted["sessions"] if row["id"] in old_ids)
            or len(new_sessions) != 1 or new_sessions[0]["id"] != session_id
            or new_sessions[0].get("stop_policy") != "restore"
            # SessionManager releases all positions after confirmed stop.
            or new_sessions[0].get("devices") not in ([],())
            or new_sessions[0].get("detached") not in ([],())
            or after.get("trial_frame_rates",{}).get(session_id) != case.fps
            or {row["id"] for row in after["sessions"]} != old_ids | {session_id}):
        raise ValueError("comparison session or cohort changed")
    expected = request(case, devices, instance_id=before["instance_id"],
                       request_id="receipt", spatial_positions=spatial_positions)
    canonical = json.dumps(asdict(decode_effect(expected["effect"])), sort_keys=True)
    start, end = live[0], new_sessions[0]
    start_evidence = admitted.get("trial_evidence",{}).get(session_id,{})
    end_evidence = after.get("trial_evidence",{}).get(session_id,{})
    if (json.dumps(start.get("effect"),sort_keys=True) != canonical
            or json.dumps(end.get("effect"),sort_keys=True) != canonical
            or start.get("zone_id") != expected["zone_id"]
            or end.get("zone_id") != expected["zone_id"]
            or type(start.get("started_at")) not in (int,float)
            or not isfinite(start["started_at"])
            or end.get("started_at") != start["started_at"]
            or start.get("revision") != 1 or start.get("generation") != 1
            or start_evidence.get("positions") != expected["positions"]
            or end_evidence.get("positions") != expected["positions"]
            or start_evidence.get("stop_reason") is not None
            or start_evidence.get("active_seconds") is not None):
        raise ValueError("comparison effect, position or admission provenance changed")
    elapsed = end_evidence.get("active_seconds")
    cause = end_evidence.get("stop_reason")
    # Keep emergency stop immediately available. Incomplete runs can have a
    # confirmed restore and clean transport, but never a nominal FPS result.
    complete = (cause == "auto_end" and type(elapsed) in (int,float)
                and isfinite(elapsed) and DURATION <= elapsed <= DURATION + .25
                and end.get("generation") == start["generation"]+1
                and end.get("revision") == start["revision"]+len(devices)+2)
    rows = {}
    for d in devices:
        a,b = before["transport_metrics"][d],after["transport_metrics"][d]
        delta = {}
        for key in COUNTERS:
            if type(a.get(key)) is not int or type(b.get(key)) is not int or not 0 <= a[key] <= b[key]:
                raise ValueError("missing or nonmonotonic comparison counters")
            delta[key] = b[key]-a[key]
        if (b.get("in_flight") != 0 or b.get("queued") != 0
                or b.get("terminal_fenced") is not False):
            raise ValueError("comparison output still pending or fenced")
        rows[d] = delta
    submitted = sum(row["submitted"] for row in rows.values())
    clean = all(row["submitted"] > 0 and not any(row[k] for k in COUNTERS[2:]) for row in rows.values())
    return {"case":case.label,"curve":case.curve,"requested_fps":case.fps,"brightness":case.brightness,
            "duration_seconds":DURATION,"participants":len(rows),"submitted":submitted,
            "active_seconds":elapsed,"stop_reason":cause,
            "measurement_complete":complete,"comparison_valid":complete and clean,
            "mean_submitted_fps":submitted/(elapsed*len(rows)) if complete else None,
            "per_device":rows,"transport_pass":clean,
            "restore_confirmed_by_engine":True,"visual_acceptance":"pending",
            "hardware_qualified":False}
