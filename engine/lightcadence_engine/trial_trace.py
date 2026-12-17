"""Bounded original submission evidence for the existing Color4 test sessions.

No new I/O, retry, polling, clock or optical inference. The test-specific
buffer is sized for the already bounded 60 s / 25 FPS trial contract.
"""
from math import ceil, isfinite
from copy import deepcopy

from .trial_plan import COUNTERS

MAX_SAMPLES = 1501


class TrialTrace:
    def __init__(self, session, fps, positions, metrics):
        self.id = session.id
        self.generation = session.generation
        self.started = session.started_at
        self.duration = session.effect.duration
        self.fps = fps
        self.positions = dict(positions)
        self.baseline = {d:{k:metrics[d][k] for k in COUNTERS} for d in self.positions}
        self.frames = {d:[] for d in self.positions}
        self.renewals = {d:[] for d in self.positions}
        self.invalid = False
        self.truncated = False
        self.provenance = None

    def record(self, frame, started, wire, renewal):
        if (frame.session_id != self.id or frame.generation != self.generation
                or frame.device_id not in self.frames):
            self.invalid = True
            return
        d = frame.device_id
        rows = self.frames[d]
        at = started-self.started
        target = frame.target_time-self.started
        if (not isfinite(at) or not isfinite(target) or not 0 <= target <= at
                or (rows and (at < rows[-1]["send_seconds"] or frame.sequence <= rows[-1]["sequence"]))):
            self.invalid = True
            return
        if len(rows) >= MAX_SAMPLES:
            self.truncated = True
            return
        rgb = level = None
        if (isinstance(wire,tuple) and len(wire)==5
                and wire[:3]==(self.id,self.generation,frame.sequence)
                and type(wire[3]) is int and 0<=wire[3]<=0xffffff
                and type(wire[4]) is int and 1<=wire[4]<=100):
            rgb,level=wire[3:]
        rows.append({"sequence":frame.sequence,"send_seconds":at,
                     "target_seconds":target,"rgb":rgb,"brightness_pct":level})
        if renewal is not None:
            self.record_renewal(d,frame.generation,renewal,started)

    def record_renewal(self, device, generation, renewal, observed_at):
        """Capture a successful existing handshake even without a color send."""
        if generation!=self.generation or device not in self.renewals:
            self.invalid=True
            return
        if renewal is None:
            return
        start,end=renewal
        if not (isfinite(start) and isfinite(end) and isfinite(observed_at)
                and self.started<=start<=end<=observed_at):
            self.invalid=True
            return
        rows=self.renewals[device]
        item={"start_seconds":start-self.started,"end_seconds":end-self.started}
        if rows and rows[-1]==item:
            return
        if rows and item["start_seconds"]<rows[-1]["end_seconds"]:
            self.invalid=True
            return
        if len(rows)>=MAX_SAMPLES:
            self.truncated=True
            return
        rows.append(item)

    def report(self, session, evidence, metrics):
        devices={}
        by_sequence={}
        elapsed=evidence.get("active_seconds")
        window_valid=(session.phase=="stopped" and not session.detached
                      and session.generation==self.generation+1
                      and type(elapsed) in (float,int) and isfinite(elapsed) and elapsed>=0
                      and not self.invalid and not self.truncated)
        for d,rows in self.frames.items():
            deltas={k:metrics[d][k]-self.baseline[d][k] for k in COUNTERS}
            times=[row["send_seconds"] for row in rows]
            gaps=sorted((b-a)*1000 for a,b in zip(times,times[1:]))
            for row in rows:
                by_sequence.setdefault(row["sequence"],[]).append(row["send_seconds"])
            # Interior inter-frame gaps do not describe the entire active window.
            # Include both edges only for a complete, count-matched local trace.
            window_timing=None
            if (window_valid and len(rows)==deltas["submitted"]
                    and (not times or times[-1]<=elapsed)):
                start_gap=times[0]*1000 if times else None
                end_gap=(elapsed-times[-1])*1000 if times else None
                window_timing={"start_gap_ms":start_gap,"end_gap_ms":end_gap,
                               "max_gap_ms":max(gaps+[start_gap,end_gap]) if times else elapsed*1000}
            devices[d]={"counters":deltas,"captured":len(rows),
                        "first_seconds":times[0] if times else None,
                        "last_seconds":times[-1] if times else None,
                        "p95_gap_ms":gaps[ceil(.95*len(gaps))-1] if gaps else None,
                        "max_gap_ms":max(gaps,default=None),
                        "window_timing":window_timing,
                        "wire_values_complete":bool(rows) and all(row["rgb"] is not None for row in rows),
                        "frames":deepcopy(rows),"renewals":deepcopy(self.renewals[d])}
        offsets=[(max(v)-min(v))*1000 for v in by_sequence.values()
                 if len(v)==len(devices) and len(devices)>1]
        restored=(session.phase=="stopped" and not session.detached and session.stop_policy=="restore")
        complete=(restored and evidence.get("stop_reason")=="auto_end"
                  and type(elapsed) in (float,int) and isfinite(elapsed)
                  and self.duration<=elapsed<=self.duration+.25
                  and session.generation==self.generation+1)
        clean=all(row["counters"]["submitted"]>0 and
                  not any(row["counters"][k] for k in COUNTERS[2:]) for row in devices.values())
        assessable=(not self.invalid and not self.truncated and not session.detached and
                    all(row["captured"]>=2 and row["captured"]==row["counters"]["submitted"]
                        for row in devices.values()))
        return {"schema_version":1,"id":self.id,"requested_fps":self.fps,
                "duration_seconds":self.duration,"active_seconds":elapsed,
                "stop_reason":evidence.get("stop_reason"),"measurement_complete":complete,
                "restore_confirmed_by_engine":restored,"transport_clean":clean,
                "cadence_assessable":assessable,"trace_truncated":self.truncated,
                "trace_invalid":self.invalid,"participants":len(devices),
                "shared_sequence_count":len(offsets),"observed_sequence_count":len(by_sequence),
                "max_shared_send_offset_ms":max(offsets,default=None),
                "profile_provenance":deepcopy(self.provenance),
                "devices":devices,"hardware_qualified":False}
