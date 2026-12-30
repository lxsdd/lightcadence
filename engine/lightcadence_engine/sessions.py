"""Server-owned session/lease state and latest-value render mailboxes.

All methods are synchronous and must be invoked on the owning engine event
loop. A future transport adapter must serialize per-device output and
revalidate intents immediately before I/O. This core cannot lock external
LAN clients, observe physical light output, or restore actual hardware.
"""
from dataclasses import dataclass, field, replace, fields
from enum import StrEnum
from math import isfinite
import re
from time import monotonic
from uuid import uuid4
from typing import Callable, Mapping

from .effects import Effect, EffectKind, LightTarget, GroupStaticEffect, SpectrumPaletteEffect, DJ_AUTO_CYCLE, dj_auto_phase
from .audio import AudioSignal


def ordered_positions(devices):
    return {d:i/max(1,len(devices)-1) for i,d in enumerate(devices)}


class SessionError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class TimelineStart:
    """One explicit server-monotonic anchor, never a second renderer."""
    anchor: float
    latest_start_seconds: float

    def validate(self, effect, now):
        if (effect.kind is not EffectKind.TIMELINE or effect.loop or not effect.auto_end
                or any(type(v) not in (int, float) or not isfinite(v)
                       for v in (self.anchor, self.latest_start_seconds, now))
                or not 0 <= self.latest_start_seconds < effect.duration
                or not 0 <= now - self.anchor <= self.latest_start_seconds
                or now - self.anchor >= effect.duration):
            raise SessionError("timed launch outside explicit one-shot admission window")


class Conflict(SessionError):
    def __init__(self, owners: Mapping[str, str]):
        self.owners = dict(owners)
        super().__init__("device already belongs to another session")


class StaleRevision(SessionError):
    pass


class Phase(StrEnum):
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"


class StopPolicy(StrEnum):
    RESTORE = "restore"
    OFF = "off"
    HOLD = "hold"


@dataclass(frozen=True, slots=True)
class DeviceState:
    power: bool
    target: LightTarget
    kelvin: int | None = None
    native_hsv: str | None = None

    def __post_init__(self):
        if type(self.power) is not bool or not isinstance(self.target, LightTarget):
            raise ValueError("invalid device snapshot")
        if self.kelvin is not None and (type(self.kelvin) is not int or not 1700 <= self.kelvin <= 6500
                or (self.target.red, self.target.green, self.target.blue) != (1, 1, 1)
                or not 0.01 <= self.target.brightness <= 1):
            raise ValueError("invalid color temperature snapshot")
        if self.native_hsv is not None:
            if (self.kelvin is not None or not isinstance(self.native_hsv, str)
                    or not re.fullmatch(r"[0-9a-f]{12}", self.native_hsv)):
                raise ValueError("invalid native HSV snapshot")
            h, sat, value = (int(self.native_hsv[i:i+4], 16) for i in (0, 4, 8))
            if h > 360 or sat > 1000 or value > 1000:
                raise ValueError("invalid native HSV channels")


@dataclass(frozen=True, slots=True)
class SessionSnapshot:
    id: str
    zone_id: str
    phase: Phase
    revision: int
    generation: int
    devices: tuple[str, ...]
    detached: tuple[str, ...]
    started_at: float
    effect: Effect
    stop_policy: StopPolicy


@dataclass(frozen=True, slots=True)
class Frame:
    session_id: str
    generation: int
    device_id: str
    sequence: int
    target_time: float
    target: LightTarget


@dataclass(frozen=True, slots=True)
class StopIntent:
    session_id: str
    generation: int
    device_id: str
    state: DeviceState


@dataclass(slots=True)
class _Session:
    id: str
    zone_id: str
    effect: Effect
    positions: dict[str, float]
    originals: dict[str, DeviceState]
    policy: StopPolicy
    started_at: float
    phase: Phase = Phase.RUNNING
    revision: int = 1
    generation: int = 1
    detached: set[str] = field(default_factory=set)
    sequence: int = 0
    latest: dict[str, int] = field(default_factory=dict)
    pending_stop: dict[str, StopIntent] = field(default_factory=dict)
    stop_failed: set[str] = field(default_factory=set)
    last_target_time: float | None = None
    timeline_anchor: float | None = None
    timeline_offset: float = 0.
    timeline_paused: bool = False
    clock_locked: bool = False
    frozen_audio: tuple[float, float, float] | AudioSignal | None = None
    master_gain: float = 1.
    gains: list[float] = field(default_factory=list)
    muted: list[bool] = field(default_factory=list)
    solo: list[bool] = field(default_factory=list)
    comparison: dict[str, LightTarget] | None = None
    reference: str | None = None
    scene_variants: tuple[dict[str, LightTarget], dict[str, LightTarget]] | None = None
    scene_variant: str = "A"
    compact_bands: int = 0
    dj_auto_anchor: float | None = None  # independent live Auto-DJ clock; never changes original session start
    dj_auto_rendered_at: float | None = None

    def snapshot(self) -> SessionSnapshot:
        return SessionSnapshot(
            self.id, self.zone_id, self.phase, self.revision, self.generation,
            tuple(self.positions), tuple(sorted(self.detached)), self.started_at,
            self.effect, self.policy,
        )


class SessionManager:
    """One in-process lease per device, independent sessions, revisioned reads."""

    def __init__(self, clock: Callable[[], float] = monotonic):
        self._clock = clock
        self.audio_provider = None
        self.audio_start_check = None
        self.target_correction = None
        self._sessions: dict[str, _Session] = {}
        self._owners: dict[str, str] = {}
        self._requests: dict[str, tuple[tuple, str]] = {}
        self._mailboxes: dict[str, Frame] = {}
        self._mailbox_drops: dict[str, int] = {}

    @staticmethod
    def _identity(value: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise SessionError("stable non-empty identity required")

    def _get(self, session_id: str) -> _Session:
        try:
            return self._sessions[session_id]
        except KeyError as exc:
            raise SessionError("unknown session") from exc

    def _revision(self, session_id: str, revision: int) -> _Session:
        session = self._get(session_id)
        if type(revision) is not int or revision != session.revision:
            raise StaleRevision("refresh the server snapshot")
        return session

    def snapshot(self, session_id: str) -> SessionSnapshot:
        return self._get(session_id).snapshot()

    def snapshots(self) -> tuple[SessionSnapshot, ...]:
        return tuple(s.snapshot() for s in self._sessions.values())

    def running_ids(self) -> tuple[str, ...]:
        """Only current owners can render; history and STOPPING stay fenced.

        Derive from the authoritative lease map, not a second mutable index.
        Return a stable iteration snapshot of IDs, never copy historical state.
        """
        return tuple(sid for sid in dict.fromkeys(self._owners.values())
                     if self._sessions[sid].phase is Phase.RUNNING)

    def running_snapshots(self) -> tuple[SessionSnapshot, ...]:
        return tuple(self._sessions[sid].snapshot() for sid in self.running_ids())

    def phase(self, session_id: str) -> Phase:
        return self._get(session_id).phase

    def owner(self, device_id: str) -> str | None:
        return self._owners.get(device_id)

    def running_output_epoch(self, device_id: str) -> tuple[str, int] | None:
        """Read the live running owner/generation without copying session members.

        Only the owning event loop calls this; consumers must recheck after
        every await and still validate the actual frame before submission.
        """
        owner = self._owners.get(device_id)
        if owner is None:
            return None
        session = self._sessions[owner]
        return (owner, session.generation) if session.phase is Phase.RUNNING else None

    def start(self, request_id: str, zone_id: str, devices: Mapping[str, DeviceState],
              effect: Effect, stop_policy: StopPolicy = StopPolicy.RESTORE,
              positions: Mapping[str, float] | None = None, *, comparison=None, reference=None, comparison_alt=None,
              timeline_start: TimelineStart | None = None) -> SessionSnapshot:
        self._identity(request_id)
        self._identity(zone_id)
        if not isinstance(effect, Effect) or not isinstance(stop_policy, StopPolicy):
            raise SessionError("invalid effect or stop policy")
        originals = dict(devices)
        if not originals:
            raise SessionError("select at least one device")
        for device, state in originals.items():
            self._identity(device)
            if not isinstance(state, DeviceState):
                raise SessionError("invalid original device state")
        effect.validate_targets(originals)
        if positions is None:
            coordinates = ordered_positions(originals)
        else:
            coordinates = dict(positions)
            if coordinates.keys() != originals.keys():
                raise SessionError("positions must match selected devices")
            if not all(isinstance(x, (int, float)) and not isinstance(x, bool)
                       and isfinite(x) and 0 <= x <= 1 for x in coordinates.values()):
                raise SessionError("invalid device position")
        if comparison_alt is not None and (comparison is None or reference is not None or set(comparison_alt) != set(originals) or not all(isinstance(v, LightTarget) for v in comparison_alt.values())):
            raise SessionError("invalid scene comparison variants")
        if comparison is not None and (set(comparison) != set(originals) or (comparison_alt is None and (reference not in originals or len(originals) < 2)) or stop_policy is not StopPolicy.RESTORE or not all(isinstance(v, LightTarget) for v in comparison.values())):
            raise SessionError("invalid calibration comparison")
        if timeline_start is not None and (not isinstance(timeline_start, TimelineStart) or comparison is not None):
            raise SessionError("invalid timed launch")
        # Freeze the original layout across detach and idempotent retry.
        compact = (len(originals) if positions is None and len(originals) < 3
                   and effect.kind is EffectKind.AUDIO_SPECTRUM else 0)
        fingerprint = (zone_id, tuple(originals.items()), effect, stop_policy, timeline_start, compact,
                       tuple(sorted(coordinates.items())), None if comparison is None else tuple(sorted(comparison.items())), reference,
                       None if comparison_alt is None else tuple(sorted(comparison_alt.items())))
        previous = self._requests.get(request_id)
        if previous is not None:
            if previous[0] != fingerprint:
                raise SessionError("request ID reused with different content")
            return self.snapshot(previous[1])
        if self.audio_start_check is not None:
            self.audio_start_check(effect)
        conflicts = {d: self._owners[d] for d in originals if d in self._owners}
        if conflicts:
            raise Conflict(conflicts)
        now = self._clock()
        if not isfinite(now):
            raise SessionError("invalid engine clock")
        if timeline_start is not None:
            timeline_start.validate(effect, now)
        session = _Session(str(uuid4()), zone_id, effect, coordinates, originals,
                           stop_policy, now, compact_bands=compact)
        if isinstance(effect,SpectrumPaletteEffect) and effect.variation_seconds:
            session.dj_auto_anchor=now
        if timeline_start is not None:
            session.timeline_anchor = timeline_start.anchor
            session.clock_locked = True
        session.comparison = None if comparison is None else dict(comparison)
        session.reference = reference
        if comparison_alt is not None:
            session.scene_variants = (dict(comparison), dict(comparison_alt))
        count = len(effect.layers) + len(effect.tracks)
        session.gains = [1.] * count
        session.muted = [False] * count
        session.solo = [False] * count
        self._sessions[session.id] = session
        self._owners.update((d, session.id) for d in originals)
        self._mailbox_drops.update((d, 0) for d in originals)
        self._requests[request_id] = (fingerprint, session.id)
        return session.snapshot()

    @staticmethod
    def dj_editable(snapshot):
        # Only direct, non-persisted DJ shows have a mutable participant list.
        return (snapshot.phase is Phase.RUNNING and snapshot.zone_id == "Musik · Direktauswahl"
                and snapshot.stop_policy is StopPolicy.RESTORE
                and snapshot.effect.kind in (EffectKind.AUDIO_BEAT, EffectKind.AUDIO_SPECTRUM)
                and isinstance(snapshot.effect.audio_source, str) and bool(snapshot.effect.audio_source))

    def dj_members(self, session_id, revision, source):
        session = self._revision(session_id, revision)
        if (not self.dj_editable(session.snapshot()) or session.comparison is not None
                or session.effect.audio_source != source):
            raise SessionError("not an editable direct DJ session")
        return session.snapshot()

    def dj_restore_intent(self, session_id, revision, source, device):
        current = self.dj_members(session_id, revision, source)
        session = self._get(session_id)
        if self._owners.get(device) != session_id or device not in session.originals:
            raise SessionError("not a current DJ member")
        return StopIntent(session_id, current.generation, device, session.originals[device])

    def dj_attach(self, session_id, revision, source, originals):
        current = self.dj_members(session_id, revision, source)
        session = self._get(session_id)
        originals = dict(originals)
        if not originals or any(not isinstance(state, DeviceState) for state in originals.values()):
            raise SessionError("select exact new snapshots")
        for d in originals:
            self._identity(d)
        conflicts = {d:self._owners[d] for d in originals if d in self._owners}
        if conflicts:
            raise Conflict(conflicts)
        session.effect.validate_targets((*current.devices, *originals))
        if self.audio_start_check is not None:
            self.audio_start_check(session.effect)
        # Keep previous positions, timing, mixer and generation byte-for-byte.
        # New lamps use the existing spectrum positions cyclically; the next
        # normal render publishes their first frame on this same session clock.
        coordinates = {d:((len(current.devices)+i)%3)/2
                       for i,d in enumerate(originals)}
        session.positions.update(coordinates)
        session.originals.update(originals)
        session.detached.difference_update(originals)
        self._owners.update((d,session_id) for d in originals)
        self._mailbox_drops.update((d,0) for d in originals)
        session.revision += 1
        return session.snapshot()

    def detach(self, session_id: str, revision: int, device_id: str) -> SessionSnapshot:
        session = self._revision(session_id, revision)
        if self._owners.get(device_id) != session.id:
            raise SessionError("device is not owned by session")
        self._release_device(session, device_id)
        session.detached.add(device_id)
        session.revision += 1
        if not session.positions:
            session.phase = Phase.STOPPED
            session.generation += 1
        return session.snapshot()

    def _release_device(self, session: _Session, device_id: str) -> None:
        del self._owners[device_id]
        del session.positions[device_id]
        del session.originals[device_id]
        if isinstance(session.effect,GroupStaticEffect) and device_id in session.effect.neutral_devices:
            session.effect=replace(session.effect,neutral_devices=tuple(d for d in session.effect.neutral_devices if d!=device_id))
        session.latest.pop(device_id, None)
        session.pending_stop.pop(device_id, None)
        session.stop_failed.discard(device_id)
        self._mailboxes.pop(device_id, None)
        self._mailbox_drops.pop(device_id, None)

    def _timeline_elapsed(self, session, at):
        anchor = session.started_at if session.timeline_anchor is None else session.timeline_anchor
        elapsed = session.timeline_offset + (0. if session.timeline_paused else max(0., at - anchor))
        return elapsed if session.effect.loop else min(elapsed, session.effect.duration)

    def timeline_state(self, session_id):
        session = self._get(session_id)
        if session.effect.kind is not EffectKind.TIMELINE or session.phase is Phase.STOPPED:
            return None
        duration = session.effect.duration
        elapsed = self._timeline_elapsed(session, self._clock())
        playhead = elapsed % duration if session.effect.loop else elapsed
        result = {"duration": duration, "playhead": playhead,
                  "ended": not session.effect.loop and elapsed >= duration, "loop": session.effect.loop,
                  "paused": session.timeline_paused}
        if session.clock_locked:
            result["clock_locked"] = True
        if session.effect.tempo_map is not None:
            result.update(beat=session.effect.authored_time(playhead),
                          duration_beats=session.effect.authored_duration)
        if session.effect.markers:
            result["markers"] = [{"name": m.name, "time": m.time,
                                  "seconds": session.effect.seconds(m.time)} for m in session.effect.markers]
        return result

    def auto_end_due(self, session_id, at):
        session = self._get(session_id)
        return (session.phase is Phase.RUNNING and session.effect.kind is EffectKind.TIMELINE
                and session.effect.auto_end and not session.timeline_paused
                and self._timeline_elapsed(session, at) >= session.effect.duration)

    def timeline_control(self, session_id, revision, action, position=None):
        session = self._revision(session_id, revision)
        if session.phase is not Phase.RUNNING or session.effect.kind is not EffectKind.TIMELINE:
            raise SessionError("timeline session not controllable")
        if session.clock_locked:
            raise SessionError("absolute-time timeline cannot pause or seek; stop remains available")
        now = self._clock()
        if (not isfinite(now) or now < session.started_at
                or (session.last_target_time is not None and now < session.last_target_time)):
            raise SessionError("invalid engine clock")
        elapsed = self._timeline_elapsed(session, now)
        if action == "seek":
            if (type(position) not in (int, float) or not isfinite(position)
                    or not 0 <= position <= session.effect.duration):
                raise SessionError("seek outside timeline")
            elapsed = float(position)
        elif action == "pause":
            if position is not None or session.timeline_paused:
                raise SessionError("timeline already paused or invalid position")
            audio = (self.audio_provider(session.effect.audio_source, now)
                     if self.audio_provider is not None and session.effect.audio_source is not None else None)
            session.frozen_audio = audio.without_beat() if isinstance(audio, AudioSignal) else tuple(audio) if audio is not None else None
            session.timeline_paused = True
        elif action == "resume":
            if position is not None or not session.timeline_paused:
                raise SessionError("timeline not paused or invalid position")
            session.timeline_paused = False
            session.frozen_audio = None
        else:
            raise SessionError("unknown timeline action")
        session.timeline_offset = elapsed % session.effect.duration if session.effect.loop else elapsed
        session.timeline_anchor = now
        session.revision += 1
        session.generation += 1
        # Invalidate queued old-position frames before new rendering. No new
        # owner or device writer; physical coordinator serializes in-flight I/O.
        for device in session.positions:
            self.discard_latest(device)
            session.latest.pop(device, None)
        return session.snapshot()

    def live_static(self,session_id,revision,color,brightness,validate,*,kelvin=None):
        """Revisioned update of the current target; never reacquire or resnapshot."""
        session=self._revision(session_id,revision)
        if session.phase is not Phase.RUNNING or session.comparison is not None or session.effect.kind not in (EffectKind.STATIC, EffectKind.WHITE):
            raise SessionError("session is not a running static effect")
        if (session.effect.kind is EffectKind.WHITE and (type(kelvin) is not int or not 1700<=kelvin<=6500)
                or session.effect.kind is EffectKind.STATIC and kelvin is not None):
            raise SessionError("invalid static white target")
        if (not isinstance(color,list) or len(color)!=3 or
                any(type(v) not in (int,float) or not isfinite(v) or not 0<=v<=1 for v in color)
                or not any(color) or type(brightness) not in (int,float)
                or not isfinite(brightness) or not .01<=brightness<=1):
            raise SessionError("invalid positive static target")
        if session.effect.kind is EffectKind.WHITE and tuple(color)!=(1,1,1):
            raise SessionError("native white requires neutral RGB")
        effect=replace(session.effect,color=tuple(color),brightness=float(brightness),kelvin=kelvin)
        validate(effect,tuple(session.positions))
        if effect==session.effect:
            return session.snapshot()
        session.effect=effect
        session.revision+=1
        session.generation+=1
        for device in session.positions:
            self.discard_latest(device)
            session.latest.pop(device,None)
        return session.snapshot()

    def dj_intensity(self, session_id, revision, brightness, validate):
        """Absolute live DJ ceiling, not the relative legacy mixer value.

        Preserve timing, source, effect settings, leases and originals. Reset
        only the legacy relative master so the shown ceiling is unambiguous.
        """
        session=self._revision(session_id,revision)
        if (session.phase is not Phase.RUNNING or session.comparison is not None
                or session.effect.kind not in (EffectKind.AUDIO_BEAT,EffectKind.AUDIO_SPECTRUM)):
            raise SessionError("session is not a running DJ effect")
        if type(brightness) not in (int,float) or not isfinite(brightness) or not 0<=brightness<=1:
            raise SessionError("invalid DJ brightness")
        effect=replace(session.effect,brightness=float(brightness))
        validate(effect,tuple(session.positions))
        if effect==session.effect and session.master_gain==1:return session.snapshot()
        session.effect=effect;session.master_gain=1.
        session.revision+=1;session.generation+=1
        for device in session.positions:self.discard_latest(device);session.latest.pop(device,None)
        return session.snapshot()

    def dj_beat_color(self, session_id, revision, color, validate):
        """Change a live beat accent colour without lease or timing mutation."""
        session=self._revision(session_id,revision)
        if (session.phase is not Phase.RUNNING or session.comparison is not None or
                session.effect.kind is not EffectKind.AUDIO_BEAT):
            raise SessionError("session is not a running beat accent")
        if (not isinstance(color,list) or len(color)!=3 or any(type(v) not in (int,float) or
                not isfinite(v) or not 0<=v<=1 for v in color) or not any(color)):
            raise SessionError("invalid positive beat accent color")
        effect=replace(session.effect,color=tuple(color))
        validate(effect,tuple(session.positions))
        if effect==session.effect:return session.snapshot()
        session.effect=effect;session.revision+=1;session.generation+=1
        for device in session.positions:self.discard_latest(device);session.latest.pop(device,None)
        return session.snapshot()

    def dj_spectrum_control(self, session_id, revision, palette, tuning, validate):
        """Customize a running simple spectrum, including a plain scene spectrum.

        An explicit live command can promote the plain in-memory Effect only;
        persisted scenes and presets remain unchanged.
        """
        from .effects import decode_dj_visual
        session=self._revision(session_id,revision)
        if (session.phase is not Phase.RUNNING or session.comparison is not None or
                session.effect.kind is not EffectKind.AUDIO_SPECTRUM or
                type(session.effect) not in (Effect,SpectrumPaletteEffect)):
            raise SessionError("session is not a running customizable DJ spectrum")
        values=decode_dj_visual(tuning)
        if isinstance(session.effect,SpectrumPaletteEffect):
            effect=replace(session.effect,spectrum_palette=palette,**values)
        else:
            common={f.name:getattr(session.effect,f.name) for f in fields(Effect)}
            effect=SpectrumPaletteEffect(**common,spectrum_palette=palette,**values)
        validate(effect,tuple(session.positions))
        if effect==session.effect:return session.snapshot()
        previous_interval=(session.effect.variation_seconds if isinstance(session.effect,SpectrumPaletteEffect) else 0)
        if effect.variation_seconds!=previous_interval:
            # Enabling starts a clean Auto-DJ clock. A live interval edit
            # preserves the exact active phase and crossfade progress, and
            # rescales only the remaining dwell. Other live tuning leaves
            # the clock untouched. Manual session timing is never reset.
            if effect.variation_seconds:
                now=self._clock()
                if not isfinite(now):raise SessionError("invalid Auto-DJ clock")
                now=max(now,session.last_target_time if session.last_target_time is not None else now)
                if previous_interval and session.dj_auto_anchor is not None:
                    elapsed=max(0.,now-session.dj_auto_anchor)
                    phase=int(elapsed//previous_interval);local=elapsed%previous_interval
                    # Every valid interval >=15 s uses the same 3 s fade.
                    if local>3.:
                        local=3.+(local-3.)*(effect.variation_seconds-3.)/(previous_interval-3.)
                    session.dj_auto_anchor=now-(phase*effect.variation_seconds+local)
                else:session.dj_auto_anchor=now
            else:session.dj_auto_anchor=None
            session.dj_auto_rendered_at=None
        session.effect=effect
        session.revision+=1;session.generation+=1
        for device in session.positions:
            self.discard_latest(device);session.latest.pop(device,None)
        return session.snapshot()

    def mix_state(self, session_id):
        session = self._get(session_id)
        return {"master": session.master_gain, "groups": [
            {"gain": gain, "muted": mute, "solo": solo}
            for gain, mute, solo in zip(session.gains, session.muted, session.solo)]}

    def mix_control(self, session_id, revision, action, value, index=None):
        session = self._revision(session_id, revision)
        if session.phase is not Phase.RUNNING or session.comparison is not None or isinstance(session.effect,GroupStaticEffect) or session.effect.kind is EffectKind.MIXED_STATIC:
            raise SessionError("session not controllable")
        if action in ("master", "gain"):
            if type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= 1:
                raise SessionError("invalid fader value")
        elif action in ("mute", "solo"):
            if type(value) is not bool:
                raise SessionError("invalid toggle")
        else:
            raise SessionError("unknown mixer action")
        if action == "master":
            if index is not None:
                raise SessionError("master takes no group index")
            session.master_gain = float(value)
        else:
            if type(index) is not int or not 0 <= index < len(session.gains):
                raise SessionError("invalid mixer group index")
            if action == "gain":
                session.gains[index] = float(value)
            elif action == "mute":
                session.muted[index] = value
            else:
                session.solo[index] = value
        session.revision += 1
        session.generation += 1
        # Mix settings never change the original effect, timing, device
        # ownership or recovery intents. In-flight output is serialized by
        # the original coordinator; old queued generations are invalid.
        for device in session.positions:
            self.discard_latest(device)
            session.latest.pop(device, None)
        return session.snapshot()

    def comparison_state(self, session_id):
        session = self._get(session_id)
        if session.comparison is None:
            return None
        result = {"reference": session.reference, "targets": {d:t for d,t in session.comparison.items() if d in session.positions}}
        if session.scene_variants is not None:
            result["variant"] = session.scene_variant
        return result

    def comparison_adjust(self, session_id, revision, targets):
        session = self._revision(session_id, revision)
        if session.phase is not Phase.RUNNING or session.comparison is None or session.scene_variants is not None or set(targets) != set(session.positions):
            raise SessionError("comparison session not adjustable")
        session.comparison = dict(targets)
        session.revision += 1
        session.generation += 1
        for device in session.positions:
            self.discard_latest(device)
            session.latest.pop(device, None)
        return session.snapshot()

    def scene_comparison_switch(self, session_id, revision, variant, validate):
        session = self._revision(session_id, revision)
        if session.phase is not Phase.RUNNING or session.scene_variants is None or variant not in ("A","B"):
            raise SessionError("scene comparison not switchable")
        targets = {d:session.scene_variants[variant == "B"][d] for d in session.positions}
        validate(targets)
        if variant == session.scene_variant:
            return session.snapshot()
        session.comparison = targets
        session.scene_variant = variant
        session.revision += 1
        session.generation += 1
        for device in session.positions:
            self.discard_latest(device)
            session.latest.pop(device, None)
        return session.snapshot()

    def dj_auto_state(self,session_id):
        """Actual last-rendered engine phase, no optimistic browser clock."""
        s=self._get(session_id);e=s.effect;anchor=s.dj_auto_anchor
        if (s.phase is not Phase.RUNNING or anchor is None or
            not isinstance(e,SpectrumPaletteEffect) or not e.variation_seconds or s.comparison is not None):
            return None
        now=self._clock()
        if not isfinite(now):return None
        rendered=s.dj_auto_rendered_at is not None and s.dj_auto_rendered_at>=anchor
        observed=s.dj_auto_rendered_at if rendered else max(now,anchor)
        selection=dj_auto_phase(max(0.,observed-anchor),e.variation_seconds,e.spectrum_palette,e.motion_style)
        remaining=max(0.,anchor+(selection.phase+1)*e.variation_seconds-max(now,observed))
        next_style=DJ_AUTO_CYCLE[(selection.phase+1)%len(DJ_AUTO_CYCLE)]
        return {"rendered":rendered,"phase_index":selection.phase%len(DJ_AUTO_CYCLE)+1,"phase_count":len(DJ_AUTO_CYCLE),
                "palette":selection.current.palette,"focus":selection.current.focus,"motion":selection.current.motion,
                "previous_palette":selection.previous.palette,"previous_motion":selection.previous.motion,
                "transition_progress":selection.blend,"seconds_to_next":remaining,
                "next_palette":next_style.palette,"next_focus":next_style.focus,"next_motion":next_style.motion,
                "interval_seconds":e.variation_seconds}

    def render(self, session_id: str, target_time: float | None = None) -> int:
        session = self._get(session_id)
        if session.phase is not Phase.RUNNING:
            return 0
        at = self._clock() if target_time is None else target_time
        if (not isfinite(at) or at < session.started_at or
                (session.last_target_time is not None and at < session.last_target_time)):
            raise SessionError("render time must be finite and monotonic")
        session.last_target_time = at
        session.sequence += 1
        timeline = session.effect.kind is EffectKind.TIMELINE
        elapsed = self._timeline_elapsed(session, at) if timeline else at - session.started_at
        automatic=(isinstance(session.effect,SpectrumPaletteEffect) and session.effect.variation_seconds and
                   session.dj_auto_anchor is not None)
        auto_elapsed=max(0.,at-session.dj_auto_anchor) if automatic else None
        audio = (session.frozen_audio if timeline and session.timeline_paused else
                 self.audio_provider(session.effect.audio_source, at)
                 if self.audio_provider is not None and session.effect.audio_source is not None else None)
        has_solo = any(session.solo)
        gains = tuple(0. if muted or (has_solo and not solo) else gain
                      for gain, muted, solo in zip(session.gains, session.muted, session.solo))
        for device, position in session.positions.items():
            if session.comparison is not None:
                target = session.comparison[device]
            else:
                options={}
                if session.compact_bands:options["compact_bands"]=session.compact_bands
                if automatic:options["auto_elapsed"]=auto_elapsed
                target = session.effect.render(elapsed, position, audio, device, gains,**options)
                target = replace(target, brightness=target.brightness * session.master_gain)
                if self.target_correction is not None:
                    target = self.target_correction(device, target)
            frame = Frame(session.id, session.generation, device, session.sequence, at, target)
            session.latest[device] = frame.sequence
            self.discard_latest(device)
            self._mailboxes[device] = frame
        if automatic and session.comparison is None:session.dj_auto_rendered_at=at
        return len(session.positions)

    def peek_latest(self, device_id: str) -> Frame | None:
        """Read render intent without consuming the output worker's mailbox."""
        return self._mailboxes.get(device_id)

    def discard_latest(self, device_id: str) -> None:
        if self._mailboxes.pop(device_id, None) is not None:
            self._mailbox_drops[device_id] += 1

    def mailbox_metrics(self, device_id: str) -> dict[str, int]:
        return {"queued": int(device_id in self._mailboxes),
                "discarded": self._mailbox_drops.get(device_id, 0)}

    def take_latest(self, device_id: str) -> Frame | None:
        return self._mailboxes.pop(device_id, None)

    def frame_is_current(self, frame: Frame) -> bool:
        session = self._sessions.get(frame.session_id)
        return bool(session and session.phase is Phase.RUNNING
                    and session.generation == frame.generation
                    and self._owners.get(frame.device_id) == session.id
                    and session.latest.get(frame.device_id) == frame.sequence)

    def begin_stop(self, session_id: str, revision: int) -> tuple[StopIntent, ...]:
        session = self._revision(session_id, revision)
        if session.phase is Phase.STOPPED:
            return ()
        if session.phase is Phase.STOPPING:
            return tuple(session.pending_stop.values())
        session.phase = Phase.STOPPING
        session.revision += 1
        session.generation += 1
        for device in tuple(session.positions):
            self.discard_latest(device)
            session.latest.pop(device, None)
            if session.policy is StopPolicy.HOLD:
                continue
            original = session.originals[device]
            target = original if session.policy is StopPolicy.RESTORE else replace(original, power=False)
            session.pending_stop[device] = StopIntent(
                session.id, session.generation, device, target)
        return tuple(session.pending_stop.values())

    def stop_intent_is_current(self, intent: StopIntent) -> bool:
        session = self._sessions.get(intent.session_id)
        return bool(session and session.phase is Phase.STOPPING
                    and session.generation == intent.generation
                    and self._owners.get(intent.device_id) == session.id
                    and session.pending_stop.get(intent.device_id) == intent)

    def acknowledge_stop(self, intent: StopIntent, *, success: bool) -> SessionSnapshot:
        """Only transport results may acknowledge; failed restores keep ownership.

        A failed operation can be retried using the still-current intent or
        explicitly detached by the caller. It cannot be silently treated as success.
        """
        if type(success) is not bool or not self.stop_intent_is_current(intent):
            raise SessionError("stale or invalid stop acknowledgment")
        session = self._get(intent.session_id)
        if success:
            session.pending_stop.pop(intent.device_id)
            session.stop_failed.discard(intent.device_id)
        else:
            session.stop_failed.add(intent.device_id)
        session.revision += 1
        return session.snapshot()

    def finish_stop(self, session_id: str, revision: int) -> SessionSnapshot:
        session = self._revision(session_id, revision)
        if session.phase is Phase.STOPPED:
            return session.snapshot()
        if session.phase is not Phase.STOPPING or session.pending_stop:
            raise SessionError("stop has unfinished device intents")
        for device in tuple(session.positions):
            self._release_device(session, device)
        session.phase = Phase.STOPPED
        session.revision += 1
        return session.snapshot()
