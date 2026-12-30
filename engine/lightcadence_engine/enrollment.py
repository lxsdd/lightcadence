"""Explicit Chroma device enrollment and original-state transaction.

Not exposed by the preview runtime. The state port is an injected cooperating
state authority, not a proof of physical identity or optical output. It must
return a complete supported RGB state (including when off), and independently
read back confirmed state after a write. No discovery or implicit activation.
"""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from math import isfinite
from time import monotonic
from typing import Protocol

from .chroma import ChromaV2Adapter
from .ha_reported import HAReportedDimmer, HAReportedDimmerAdapter
from .trial_trace import TrialTrace
from .effects import Effect, EffectKind, LightTarget, PowerOffTarget
from .output import DeviceOutput, OutputCoordinator
from .sessions import Conflict, DeviceState, SessionError, SessionManager, StopPolicy, TimelineStart, Phase, ordered_positions


class AdmissionFailureDetails:
    """Authenticated API admission diagnostic; never serialize raw exceptions."""

    _REASONS = {
        "local aggregate TCP command budget exhausted": "local_budget_exhausted",
        "device reported native TCP quota rejection": "native_quota_rejected",
        "new native admission held after device quota rejection": "native_quota_held",
        "invalid RGB state": "invalid_state",
        "invalid CT state": "invalid_state",
        "Tuya status unavailable or unsupported": "tuya_state_unavailable",
        "incomplete Tuya state": "incomplete_state",
        "unsupported Tuya colour mode": "unsupported_or_external_mode",
        "invalid Tuya power state": "invalid_state",
        "invalid Tuya HSV state": "native_hsv_invalid",
        "Tuya transport unavailable": "tuya_transport_unavailable",
        "Tuya snapshot changed during transport acquisition": "tuya_snapshot_changed",
        "discovery identity or capabilities mismatch": "identity_or_capability_mismatch",
        "unsupported or active external device mode": "unsupported_or_external_mode",
        "invalid native mode flags": "invalid_native_mode_flags",
        "native flow and music mode active": "external_flow_and_music_active",
        "native flow mode active": "external_flow_active",
        "native music mode active": "external_music_active",
        "native HSV state not supported": "native_hsv_unsupported",
        "invalid native HSV state": "native_hsv_invalid",
        "unknown native color mode": "unknown_native_color_mode",
        "native color mode not enrolled": "native_color_mode_not_enrolled",
        "incomplete LAN state": "incomplete_state",
        "invalid LAN state": "invalid_state",
        "LAN request rejected or response uncorrelated": "lan_request_rejected_or_uncorrelated",
        "LAN transaction unavailable or invalid": "lan_transaction_unavailable",
        "session response unavailable or invalid": "chroma_response_unavailable",
        "peer rejected session request": "chroma_peer_rejected",
        "invalid correlated session response": "chroma_invalid_response",
        "acquisition response arrived after validity window": "acquisition_expired",
    }

    def __init__(self, phase, failures):
        self.failures = tuple({"device_id": device, "phase": phase,
                               "reason": self._REASONS.get(str(exc), "io_unavailable")}
                              for device, exc in failures)


@dataclass(frozen=True, slots=True)
class ChromaProfile:
    device_id: str
    ha_registry_id: str
    model: str
    firmware: str
    host: str
    interval: float
    port: int = 55444
    transport: str = "chroma_v2"
    white_kelvin: int | None = None
    ct_min_kelvin: int | None = None
    ct_max_kelvin: int | None = None

    def __post_init__(self):
        if any(not isinstance(x, str) or not x.strip() for x in
               (self.device_id, self.ha_registry_id, self.model, self.firmware)):
            raise ValueError("explicit stable identities, model and firmware required")
        if (isinstance(self.interval, bool) or not isinstance(self.interval, (int, float))
                or not isfinite(self.interval) or self.interval < 0):
            raise ValueError("invalid device cadence")
        if not isinstance(self.host, str) or self.transport not in ("chroma_v2", "yeelight_tcp", "tuya_v35"):
            raise ValueError("explicit supported local transport required")
        if self.transport == "yeelight_tcp" and self.interval < 1.0:
            raise ValueError("normal Yeelight TCP requires at least one second between frame attempts")
        lo, hi = self.ct_min_kelvin, self.ct_max_kelvin
        if lo is not None or hi is not None or self.white_kelvin is not None:
            if (self.transport not in ("yeelight_tcp", "chroma_v2")
                    or type(lo) is not int or type(hi) is not int
                    or not 1700 <= lo <= hi <= 6500):
                raise ValueError("explicit Yeelight CT range required")
            if self.white_kelvin is not None and (
                    self.transport != "yeelight_tcp" or type(self.white_kelvin) is not int
                    or not lo <= self.white_kelvin <= hi):
                raise ValueError("fixed white output requires normal TCP and in-range Kelvin")
        # Reuse original endpoint validation; constructing an adapter opens no socket.
        ChromaV2Adapter(self.device_id, self.host, self.port)

    @property
    def dual_mode(self):
        return self.white_kelvin is None and self.ct_min_kelvin is not None

    @property
    def yeelight_hsv_snapshot(self):
        # Narrow to the already enrolled Color4 Chroma profiles. This is
        # original-state fidelity, not a new Chroma HSV streaming capability.
        return self.model == "color4" and self.transport == "chroma_v2" and self.dual_mode

    def snapshot_mode(self, state):
        if state.kelvin is not None:
            return "ct"
        if self.yeelight_hsv_snapshot and state.native_hsv is not None:
            return "hsv"
        # Tuya retains its existing rgb observation contract.
        return "rgb"


@dataclass(frozen=True, slots=True)
class Observation:
    device_id: str
    ha_registry_id: str
    model: str
    firmware: str
    mode: str
    state: DeviceState


class StatePort(Protocol):
    async def read(self, profile: ChromaProfile) -> Observation:
        """Return a fresh identity-bound state from the cooperating authority."""

    async def write(self, profile: ChromaProfile, state: DeviceState) -> bool:
        """Await the entire operation; True is an acknowledgment, not readback."""


class ProfiledChroma:
    def __init__(self, profile, state_port, clock, transport_factory=None):
        self.profile = profile
        self.state_port = state_port
        self.state_allowed = None
        self._off_original = None
        self._off_attempted = False
        self._off_confirmed = False
        self._stop_basis = None
        self._external_recovery_state = False
        if transport_factory is None:
            if profile.transport != "chroma_v2":
                raise ValueError("explicit transport composition required")
            self.transport = ChromaV2Adapter(profile.device_id, profile.host, profile.port, clock=clock)
        else:
            self.transport = transport_factory(profile, clock)

    async def observe(self):
        p = self.profile
        return self.validate_observation(await self.state_port.read(p))

    def validate_observation(self, value):
        p = self.profile
        if (not isinstance(value, Observation)
                or (value.device_id, value.ha_registry_id, value.model, value.firmware)
                != (p.device_id, p.ha_registry_id, p.model, p.firmware)
                or not isinstance(value.state, DeviceState)
                or value.mode != p.snapshot_mode(value.state)
                or not self.supports_state(value.state)):
            raise SessionError("state identity or supported complete snapshot unavailable")
        return value.state

    def supports_state(self, state):
        p = self.profile
        if p.transport == "tuya_v35":
            return state.kelvin is None
        if state.native_hsv is not None:
            if not p.yeelight_hsv_snapshot:
                return False
            # Validate the canonical stored native state before admitting an
            # injected snapshot or accepting a recovery/manual target.
            from .yeelight_lan import _state_parameters
            try:
                _state_parameters(state,p)
            except (ValueError,OSError):
                return False
            return True
        if state.kelvin is None:
            return p.white_kelvin is None
        return (p.ct_min_kelvin is not None
                and p.ct_min_kelvin <= state.kelvin <= p.ct_max_kelvin)

    async def acquire(self, original):
        if self.profile.transport=="tuya_v35":
            # Use the status transaction already required by Tuya acquisition
            # to fence a stale restoration snapshot. No additional read.
            await self.transport.acquire(expected_original=original)
        else:
            await self.transport.acquire()

    def prepare_off(self, original):
        if not callable(getattr(self.state_port,"power_off",None)):
            raise SessionError("explicit power-only path unavailable")
        self._off_original = original
        self._off_attempted = self._off_confirmed = False

    def release(self):
        self.transport.close()
        self._off_original = None
        self._off_attempted = self._off_confirmed = False
        self._stop_basis = None
        self._external_recovery_state = False

    async def maintain(self):
        if self._off_original is None:
            await self.transport.maintain()

    async def send_frame(self, frame):
        if isinstance(frame.target,PowerOffTarget):
            if self._off_original is None or frame.device_id != self.profile.device_id:
                raise SessionError("power-only frame outside explicit admission")
            if self._off_confirmed:
                return False
            if self._off_attempted:
                raise SessionError("power-off outcome uncertain; explicit stop required")
            self._off_attempted = True
            expected = replace(self._off_original,power=False)
            if await self.state_port.power_off(self.profile,self._off_original) is not True or await self.observe() != expected:
                raise SessionError("power-only readback unconfirmed")
            self._off_confirmed = True
            return self._off_original.power
        if self._off_original is not None:
            raise SessionError("power-only lease cannot emit color frames")
        return await self.transport.send_frame(frame)

    async def _checked_restore(self, intent, expected, *, require_checked=False):
        checked=getattr(self.state_port,"write_checked",None)
        if callable(checked):
            def validate(value):
                return self.validate_observation(value) == expected
            if await checked(self.profile,intent.state,validate) is not True:
                return False
        elif require_checked:
            # Injected authorities with no conditional transaction cannot
            # support deliberate re-try after uncertain native completion.
            return False
        elif await self.state_port.write(self.profile,intent.state) is not True:
            return False
        return await self.verify_stop(intent)

    async def verify_stop(self,intent):
        """Fresh independent complete readback only; never issue a restore."""
        if intent.device_id != self.profile.device_id:
            return False
        return await self.observe() == intent.state

    async def apply_stop(self, intent):
        if intent.device_id != self.profile.device_id:
            return False
        external_state = getattr(self.transport,"external_state",False) or self._external_recovery_state
        self._external_recovery_state = external_state
        self.transport.close()
        if self.state_allowed is not None and not self.state_allowed(intent.device_id, intent.state):
            return False
        current = await self.observe()
        if current == intent.state:
            return True
        if external_state:
            # Positive evidence of an outside state change is not permission
            # for automatic restoration. Retain the unresolved original.
            return False
        # Keep the actual pre-write basis across an uncertain response. An
        # ordinary follow-up Stop is read-only; only explicit isolated retry
        # may perform a conditional transaction against this exact basis.
        self._stop_basis=(intent.session_id,intent.state,current)
        return await self._checked_restore(intent,current)

    async def retry_stop(self,intent):
        if (intent.device_id != self.profile.device_id or self._stop_basis is None
                or self._stop_basis[:2] != (intent.session_id,intent.state)
                or self.state_allowed is not None and not self.state_allowed(intent.device_id,intent.state)):
            return False
        current=await self.observe()
        if current == intent.state:
            return True
        if current != self._stop_basis[2]:
            # Another client may have changed the lamp. Do not overwrite it.
            return False
        return await self._checked_restore(intent,current,require_checked=True)

    def terminal_failure(self):
        if self._off_original is not None:
            return self._off_attempted and not self._off_confirmed
        check=getattr(self.transport,"terminal_failure",None)
        return callable(check) and check() is True

    def recovery_deadline(self):
        deadline=getattr(self.transport,"recovery_deadline",None)
        if self._off_original is None and callable(deadline):
            return deadline()
        return None

    async def recover(self,current):
        method=getattr(self.transport,"recover",None)
        if self._off_original is not None or not callable(method):
            return False
        return await method(current)

    def maintenance_deadline(self):
        if self._off_original is not None:
            return None
        return self.transport.maintenance_deadline()

    def output_profile(self, release=None):
        deadline = getattr(self.transport, "maintenance_deadline", None)
        return DeviceOutput(self, self.profile.interval,
                            prepare=self.maintain, release=release or self.release,
                            terminal=self.terminal_failure,
                            maintenance_deadline=self.maintenance_deadline if callable(deadline) else None)


class PhysicalSessions:
    """Opt-in transaction around the existing manager and output coordinator.

    The caller owns this object on one event loop; never bypass its start,
    detach or stop paths. Reservations cover the asynchronous admission stage.
    A failed batch publishes no session and closes all acquired local sockets.
    External clients and process crashes are not covered by these reservations.
    """
    def __init__(self, profiles, state_port: StatePort, *, enabled=False, clock=monotonic, journal=None,
                 transport_factory=None, ha_authority=None):
        if enabled is not True:
            raise ValueError("physical enrollment requires explicit opt-in")
        profiles = tuple(profiles)
        if any(not isinstance(p, (ChromaProfile,HAReportedDimmer)) for p in profiles):
            raise ValueError("invalid device profile")
        for key in (lambda p: p.device_id, lambda p: p.ha_registry_id):
            if len({key(p) for p in profiles}) != len(profiles):
                raise ValueError("duplicate device identity or HA reference")
        native=tuple(p for p in profiles if isinstance(p,ChromaProfile))
        if len({(p.host,p.port) for p in native})!=len(native):
            raise ValueError("duplicate endpoint")
        reported=tuple(p for p in profiles if isinstance(p,HAReportedDimmer))
        if reported and (journal is None or
                not all(p.device_id in journal.keys for p in reported)
                or not all(callable(getattr(ha_authority,name,None)) for name in ("read","apply"))):
            raise ValueError("HA dimmer requires explicit authority and durable recovery binding")
        self.manager = SessionManager(clock)
        self._adapters = {p.device_id: ProfiledChroma(p, state_port, clock, transport_factory) for p in native}
        self._adapters.update({p.device_id:HAReportedDimmerAdapter(p,ha_authority,self.ha_lease)
                               for p in reported})
        self.journal = journal
        self.output = OutputCoordinator(self.manager, {
            d: a.output_profile(lambda d=d: self._release(d)) for d, a in self._adapters.items()}, clock)
        self._reserved = set()
        self._pending = set()
        self._requests = {}
        self._dj_requests = {}
        # Test-only effective output profiles, never persistent device bindings.
        self._trial_previous = {}
        self.trial_rates = {}
        self._trial_evidence = {}
        self._trial_traces = {}
        self._trial_results = {}
        self.output.submission_observer = self._record_trial_submission
        self.output.maintenance_observer = self._record_trial_maintenance
        self.white_preflight = None
        self.effect_preflight = None
        self.dj_members_preflight = None
        self.state_allowed = None

    def ha_lease(self,device):
        if not isinstance(self._adapters.get(device),HAReportedDimmerAdapter):
            return None
        return self.manager.owner(device) or ("admission" if device in self._reserved else None)

    def _release(self, device):
        self._adapters[device].release()
        if self.journal is not None:
            self.journal.remove((device,))
        previous = self._trial_previous.pop(device, None)
        if previous is not None:
            self.output.devices[device] = previous

    def _check_recovery(self, devices):
        if self.journal is not None:
            self.journal.require_healthy()
            maintenance = self.journal.maintenance_conflicts(devices)
            if maintenance:
                raise Conflict(maintenance)
            recovery = self.journal.recovery_conflicts(devices)
            if recovery:
                raise Conflict(recovery)

    async def review_admission(self, devices):
        """One explicitly selected state read per device, no acquisition or write.

        Share the existing reservation, recovery and budget fences. Return only
        sanitized findings; a readable snapshot is not a successful show.
        """
        if (not isinstance(devices, (list, tuple)) or not devices
                or any(not isinstance(d, str) or d not in self._adapters for d in devices)
                or len(set(devices)) != len(devices)):
            raise SessionError("select unique enrolled devices")
        selected = tuple(devices)
        conflicts = {d: self.manager.owner(d) or "operation_pending" for d in selected
                     if self.manager.owner(d) is not None or d in self._reserved}
        if conflicts:
            raise Conflict(conflicts)
        self._check_recovery(selected)
        self._reserved.update(selected)
        rows = []
        try:
            for d in selected:
                adapter = self._adapters[d]
                phase = "capacity"
                try:
                    check = getattr(adapter.state_port, "check_capacity", None)
                    if callable(check):
                        check(adapter.profile, "start")
                    phase = "state_read"
                    original = await adapter.observe()
                except OSError as exc:
                    rows.extend(AdmissionFailureDetails(phase, [(d, exc)]).failures)
                except SessionError:
                    rows.append({"device_id":d,"phase":phase,"reason":"unsupported_snapshot"})
                else:
                    rows.append({"device_id":d,"phase":"state_read","reason":"snapshot_readable",
                                 "power":original.power,
                                 "mode":adapter.profile.snapshot_mode(original)})
            return rows
        finally:
            self._reserved.difference_update(selected)

    def _record_trial_submission(self, frame, started):
        trace = self._trial_traces.get(frame.session_id)
        if trace is None:
            return
        transport = self._adapters[frame.device_id].transport
        try:
            trace.record(frame,started,getattr(transport,"last_wire",None),None)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            # Diagnostics must not interrupt or retry the actual submission.
            trace.invalid = True

    def _record_trial_maintenance(self, device, session_id, generation, observed_at):
        trace = self._trial_traces.get(session_id)
        if trace is None:
            return
        try:
            transport = self._adapters[device].transport
            trace.record_renewal(device,generation,getattr(transport,"last_renewal",None),observed_at)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            trace.invalid = True

    def bind_trial_provenance(self, session_id, provenance):
        trace = self._trial_traces.get(session_id)
        if trace is not None and trace.provenance is None:
            trace.provenance = provenance

    def _finish_trial(self, session):
        if session.phase is not Phase.STOPPED:
            return
        trace = self._trial_traces.pop(session.id,None)
        if trace is None:
            return
        if self._trial_evidence[session.id]["stop_reason"] is None:
            self.note_trial_stop(session.id,self.output.clock(),"detached")
        self._trial_results[session.id] = trace.report(
            session,self._trial_evidence[session.id],self.output.metrics())
        # Keep a bounded diagnostic working set, not a limit on product
        # sessions. Explicit saved results remain in the existing library.
        while len(self._trial_results)>8:
            del self._trial_results[next(iter(self._trial_results))]

    def trial_result(self, session_id):
        from copy import deepcopy
        result = self._trial_results.get(session_id)
        if result is None:
            raise SessionError("completed test evidence unavailable")
        return deepcopy(result)

    def trial_evidence(self):
        return {sid:{**row,"positions":dict(row["positions"])}
                for sid,row in self._trial_evidence.items()}

    def note_trial_stop(self, session_id, at, cause):
        row = self._trial_evidence.get(session_id)
        if row is not None and row["stop_reason"] is None:
            elapsed = at - self.manager.snapshot(session_id).started_at
            row["stop_reason"] = cause
            row["active_seconds"] = elapsed if isfinite(elapsed) and elapsed >= 0 else None

    def maintenance_supported(self, device):
        adapter = self._adapters.get(device)
        return (self.journal is not None and adapter is not None
                and adapter.profile.transport in ("yeelight_tcp","chroma_v2")
                and callable(getattr(adapter.state_port,"maintenance_did_matches",None)))

    def reserve_maintenance(self, device):
        """One durable local reservation, no await, device I/O or reboot right."""
        if not isinstance(device,str) or not self.maintenance_supported(device):
            raise SessionError("maintenance requires an enrolled Yeelight and durable journal")
        self.journal.require_healthy()
        if self.journal.maintenance:
            raise Conflict({device:"maintenance_already_reserved"})
        if self._reserved or any(self.manager.owner(d) is not None for d in self._adapters):
            raise Conflict({device:"local_show_or_operation_active"})
        if self.journal.records:
            raise Conflict({device:"recovery_required"})
        return self.journal.reserve_maintenance(device)

    def cancel_unused_maintenance(self, device, record_id, no_restart_attempted):
        if (not isinstance(device,str) or not isinstance(record_id,str)
                or not self.maintenance_supported(device)):
            raise SessionError("invalid maintenance cancellation")
        if device in self._reserved:
            raise Conflict({device:"maintenance_operation_pending"})
        self.journal.cancel_unused_maintenance(device,record_id,no_restart_attempted)

    async def execute_preventive_maintenance(self, device, record_id, authority, local_clock):
        """Internal transaction; no production provider or HTTP dispatch is wired."""
        from .quota_maintenance import execute_preventive
        return await execute_preventive(self,device,record_id,authority,local_clock)

    async def reconcile_preventive_maintenance(self, device, record_id, authority, local_clock):
        """Independent readback only, never replays a restart."""
        from .quota_maintenance import reconcile_preventive
        return await reconcile_preventive(self,device,record_id,authority,local_clock)

    async def start(self, request_id, zone_id, devices, effect, policy=StopPolicy.RESTORE,
                    positions=None, *, comparison=None, reference=None, comparison_alt=None, timeline_start=None,
                    trial_fps=None):
        if any(not isinstance(v, str) or not v.strip() for v in (request_id, zone_id)):
            raise SessionError("stable request and zone identity required")
        selected = tuple(devices)
        if (not selected or any(not isinstance(d, str) for d in selected)
                or len(set(selected)) != len(selected)
                or any(d not in self._adapters for d in selected)):
            raise SessionError("select unique enrolled devices")
        if not isinstance(effect, Effect) or not isinstance(policy, StopPolicy):
            raise SessionError("invalid effect or stop policy")
        effect.validate_targets(selected)
        if any(isinstance(self._adapters[d],HAReportedDimmerAdapter) for d in selected):
            if (effect.kind is not EffectKind.STATIC or effect.color!=(1.,1.,1.)
                    or round(effect.brightness*255)<1 or policy is not StopPolicy.RESTORE
                    or comparison is not None or comparison_alt is not None or timeline_start is not None
                    or trial_fps is not None):
                raise SessionError("HA dimmer currently supports positive static white restore sessions only")
        # An explicit bounded Color4 trial, not a new default or a TCP override.
        # Profiles enrolled at a slower cadence retain that restriction.
        trial_outputs = {}
        if trial_fps is not None:
            if (type(trial_fps) is not int or trial_fps not in (10, 15, 20, 25)
                    or effect.kind is not EffectKind.TIMELINE or not effect.auto_end
                    or effect.loop or not 0 < effect.duration <= 60
                    or policy is not StopPolicy.RESTORE or comparison is not None
                    or timeline_start is not None or effect.audio_source is not None):
                raise SessionError("invalid bounded Chroma rate trial")
            for d in selected:
                p = self._adapters[d].profile
                out = self.output.devices[d]
                if (p.model != "color4" or p.transport != "chroma_v2"
                        or not 0 < p.interval <= .1 or out.maintenance_deadline is None):
                    raise SessionError("rate trial requires explicitly enrolled Color4 Chroma")
                trial_outputs[d] = replace(out, interval=1 / trial_fps)
        coordinates = None if positions is None else dict(positions)
        if coordinates is not None and (coordinates.keys() != set(selected)
                or not all(type(v) in (int, float) and isfinite(v) and 0 <= v <= 1
                           for v in coordinates.values())):
            raise SessionError("invalid device positions")
        if comparison_alt is not None and (comparison is None or reference is not None or set(comparison_alt) != set(selected) or not all(isinstance(t,LightTarget) for t in comparison_alt.values())):
            raise SessionError("invalid scene comparison variants")
        if comparison is not None and (set(comparison) != set(selected) or (comparison_alt is None and (reference not in selected or len(selected) < 2)) or policy is not StopPolicy.RESTORE):
            raise SessionError("invalid comparison selection")
        off = {d for d,t in (comparison or {}).items() if isinstance(t,PowerOffTarget)}
        if effect.kind is EffectKind.MIXED_STATIC:
            if comparison is not None or policy is not StopPolicy.RESTORE or self.effect_preflight is None:
                raise SessionError("fixed scene requires ordinary restore lease and native preflight")
            off = effect.power_off_devices()
        elif off != {d for d,t in (comparison_alt or {}).items() if isinstance(t,PowerOffTarget)}:
            raise SessionError("explicit power-only path required for both variants")
        if any(not callable(getattr(self._adapters[d].state_port,"power_off",None)) for d in off):
            raise SessionError("explicit power-only path unavailable")
        if timeline_start is not None and (not isinstance(timeline_start, TimelineStart) or comparison is not None):
            raise SessionError("invalid timed launch")
        fingerprint = (zone_id, selected, effect, policy, timeline_start, trial_fps,
                       None if coordinates is None else tuple(sorted(coordinates.items())), None if comparison is None else tuple(sorted(comparison.items())), reference,
                       None if comparison_alt is None else tuple(sorted(comparison_alt.items())))
        previous = self._requests.get(request_id)
        if previous is not None:
            if previous[0] != fingerprint:
                raise SessionError("request ID reused with different content")
            return self.manager.snapshot(previous[1])
        if request_id in self._pending:
            raise SessionError("request admission in progress")
        if self.manager.audio_start_check is not None:
            self.manager.audio_start_check(effect)
        conflicts = {d: self.manager.owner(d) or "admission_pending" for d in selected
                     if self.manager.owner(d) is not None or d in self._reserved}
        if conflicts:
            raise Conflict(conflicts)
        self._check_recovery(selected)
        if timeline_start is not None:
            timeline_start.validate(effect, self.output.clock())
        if comparison is None and effect.kind is not EffectKind.MIXED_STATIC and effect.white_goals(selected):
            if self.white_preflight is None:
                raise SessionError("explicit white goals require capability and calibration preflight")
            self.white_preflight(effect, selected)
        if comparison is None and self.effect_preflight is not None:
            self.effect_preflight(effect, selected)
        for d in selected:
            adapter = self._adapters[d]
            check = getattr(adapter.state_port,"check_capacity",None)
            if callable(check):
                try:
                    check(adapter.profile,"off_start" if d in off else "start")
                except OSError as exc:
                    exc.admission_details = AdmissionFailureDetails("capacity", [(d, exc)])
                    raise
        self._reserved.update(selected)
        self._pending.add(request_id)
        attempted = []
        recorded = False
        try:
            # Complete all snapshot reads before opening any UDP session.
            # Independent devices run concurrently; a failed child never
            # escapes the batch while its siblings are still executing.
            captured = await self._settle(
                [self._adapters[d].observe() for d in selected],
                selected, "state_read")
            originals = dict(zip(selected, captured, strict=True))
            # A source may have expired during capture. Do not acquire a new
            # output session; the manager also checks at final publication.
            if self.manager.audio_start_check is not None:
                self.manager.audio_start_check(effect)
            if self.journal is not None:
                self.journal.add(originals, policy)
                recorded = True
            attempted = [self._adapters[d] for d in selected]
            for d in off:
                self._adapters[d].prepare_off(originals[d])
            acquiring = tuple(d for d in selected if d not in off)
            await self._settle([self._adapters[d].acquire(originals[d]) for d in acquiring],
                               acquiring, "transport_acquire")
            # Individual acquisitions may expire while their peers settle.
            # No await or hidden reacquisition before session publication.
            if any(self._adapters[d].terminal_failure() for d in selected if d not in off):
                raise SessionError("acquired transport unavailable at batch admission")
            # Static light and explicit reference-lamp calibration targets
            # change only through owner gestures. Verify each changed positive
            # Tuya target once; scene A/B and dynamic output remain unchanged.
            if effect.kind is EffectKind.STATIC and (comparison is None or reference is not None):
                for d in acquiring:
                    adapter=self._adapters[d]
                    if adapter.profile.transport=="tuya_v35":
                        verify=getattr(adapter.transport,"enable_static_readback",None)
                        if callable(verify):
                            verify()
            session = self.manager.start(request_id, zone_id, originals, effect, policy, coordinates, comparison=comparison, reference=reference, comparison_alt=comparison_alt, timeline_start=timeline_start)
            # No await between successful admission and installing the
            # effective cadence. A rejected or cancelled start never changes it.
            if trial_fps is not None:
                self._trial_previous.update({d: self.output.devices[d] for d in selected})
                self.output.devices.update(trial_outputs)
                self.trial_rates[session.id] = trial_fps
                self._trial_evidence[session.id] = {
                    "positions": dict(coordinates) if coordinates is not None else ordered_positions(selected),
                    "stop_reason": None, "active_seconds": None}
                self._trial_traces[session.id] = TrialTrace(session,trial_fps,
                    self._trial_evidence[session.id]["positions"],self.output.metrics())
            self._requests[request_id] = (fingerprint, session.id)
            return session
        except BaseException:
            for adapter in attempted:
                adapter.release()
            if recorded:
                self.journal.remove(selected)
            raise
        finally:
            self._reserved.difference_update(selected)
            self._pending.discard(request_id)

    def dj_editable(self, snapshot):
        return (self.journal is not None and not self.journal.fault
                and snapshot.id not in self.trial_rates and self.manager.dj_editable(snapshot))

    async def dj_edit(self, request_id, session_id, revision, source, devices, action):
        if (not isinstance(devices,list) or not devices
                or any(not isinstance(d,str) or d not in self._adapters for d in devices)
                or len(set(devices))!=len(devices) or action not in ("add","remove")):
            raise SessionError("select unique enrolled DJ members")
        selected=tuple(devices)
        fingerprint=(session_id,revision,source,selected,action)
        previous=self._dj_requests.get(request_id)
        if previous is not None:
            if previous[0]!=fingerprint or previous[1]!="complete":
                raise SessionError("DJ edit request conflict or unsettled; refresh members")
            return self.manager.snapshot(session_id)
        current=self.manager.dj_members(session_id,revision,source)
        if not self.dj_editable(current):
            raise SessionError("DJ membership edit requires healthy durable recovery")
        self.journal.require_healthy()
        if any(isinstance(self._adapters[d],HAReportedDimmerAdapter)
                or self._adapters[d].profile.white_kelvin is not None for d in selected):
            raise SessionError("select enrolled color lamps only")
        if action=="remove":
            self._dj_requests[request_id]=(fingerprint,"pending")
            try:
                session=await self.output.dj_detach(session_id,revision,source,selected)
            except BaseException:
                self._dj_requests[request_id]=(fingerprint,"failed")
                raise
            self._dj_requests[request_id]=(fingerprint,"complete")
            return session
        # Admission only for selected new, currently free lamps. Existing
        # session members keep rendering and retain their original snapshots.
        conflicts={d:self.manager.owner(d) or "admission_pending" for d in selected
                   if self.manager.owner(d) is not None or d in self._reserved}
        if conflicts:
            raise Conflict(conflicts)
        self._check_recovery(selected)
        # A failed existing member retains its lease and restore journal but
        # must not veto admission of an unrelated healthy room. Fence the
        # existing output without asking for reacquisition or writing to it.
        for d in current.devices:
            self.output._fence_terminal(d,session_id,self.output.devices[d])
        if self.manager.audio_start_check is not None:
            self.manager.audio_start_check(current.effect)
        if self.effect_preflight is not None:
            self.effect_preflight(current.effect,(*current.devices,*selected))
        for d in selected:
            adapter=self._adapters[d]
            check=getattr(adapter.state_port,"check_capacity",None)
            if callable(check):
                try:check(adapter.profile,"start")
                except OSError as exc:
                    exc.admission_details=AdmissionFailureDetails("capacity",[(d,exc)])
                    raise
        self._reserved.update(selected)
        self._dj_requests[request_id]=(fingerprint,"pending")
        attempted=[];recorded=False
        try:
            captured=await self._settle([self._adapters[d].observe() for d in selected],selected,"state_read")
            originals=dict(zip(selected,captured,strict=True))
            self.manager.dj_members(session_id,revision,source)
            if self.manager.audio_start_check is not None:
                self.manager.audio_start_check(current.effect)
            self.journal.add(originals,StopPolicy.RESTORE)
            recorded=True
            attempted=[self._adapters[d] for d in selected]
            await self._settle([self._adapters[d].acquire(originals[d]) for d in selected],selected,"transport_acquire")
            self.manager.dj_members(session_id,revision,source)
            for d in current.devices:
                self.output._fence_terminal(d,session_id,self.output.devices[d])
            # Admission remains atomic for the *new* devices. An old failure
            # is isolated; never publish a newly acquired dead transport.
            if not self.dj_editable(current) or any(self._adapters[d].terminal_failure()
                                          for d in selected):
                raise SessionError("DJ transport or recovery unavailable at publication")
            # Calibration/related selection might have changed while awaiting.
            if self.dj_members_preflight is not None:
                self.dj_members_preflight((*current.devices,*selected))
            if self.effect_preflight is not None:
                self.effect_preflight(current.effect,(*current.devices,*selected))
            session=self.manager.dj_attach(session_id,revision,source,originals)
            self._dj_requests[request_id]=(fingerprint,"complete")
            return session
        except BaseException:
            self._dj_requests[request_id]=(fingerprint,"failed")
            cleanup_ok=True
            for adapter in attempted:
                try:adapter.release()
                except Exception:cleanup_ok=False
            if recorded:
                if cleanup_ok:self.journal.remove(selected)
                else:self.journal.recovery.update(selected)
            raise
        finally:
            self._reserved.difference_update(selected)

    @staticmethod
    async def _settle(operations, devices, phase):
        results = await asyncio.gather(*operations, return_exceptions=True)
        # Never turn a child cancellation into an ordinary HTTP failure.
        for result in results:
            if isinstance(result, BaseException) and not isinstance(result, Exception):
                raise result
        for result in results:
            if isinstance(result, Exception):
                # Preserve the original first-failure status for mixed ordinary errors.
                if isinstance(result, OSError):
                    failures = [(device, value) for device, value in
                                zip(devices, results, strict=True)
                                if isinstance(value, OSError)]
                    result.admission_details = AdmissionFailureDetails(phase, failures)
                    raise result
                raise result
        return results

    @asynccontextmanager
    async def manual_handover(self, device_id):
        """Reserve a device for one cooperating manual operation.

        The caller must await all its I/O inside the context, including
        cancellation cleanup. Admission/other manual writers are refused
        until exit. This is not a lock on HA or other external LAN clients.
        A stale revision or failed transport release never grants permission.
        """
        if device_id not in self._adapters:
            raise SessionError("device not enrolled")
        if isinstance(self._adapters[device_id],HAReportedDimmerAdapter):
            raise SessionError("HA dimmer manual handover not yet supported")
        if device_id in self._reserved:
            raise Conflict({device_id: "operation_pending"})
        self._check_recovery((device_id,))
        adapter = self._adapters[device_id]
        check = getattr(adapter.state_port,"check_capacity",None)
        if callable(check):
            check(adapter.profile,"manual")
        self._reserved.add(device_id)
        try:
            owner = self.manager.owner(device_id)
            if owner is not None:
                current = self.manager.snapshot(owner)
                await self.output.detach(owner, current.revision, device_id)
            if self.manager.owner(device_id) is not None:
                raise SessionError("manual operation not granted")
            yield
        finally:
            self._reserved.discard(device_id)

    async def manual_recheck(self, device_id, op, state):
        """Read a fresh complete native state without acquiring or changing a lamp.

        The runtime verifies the exact completed request before this call.
        Never detach a lease, retry a write, or infer what happened earlier.
        """
        adapter = self._adapters.get(device_id)
        if adapter is None or isinstance(adapter, HAReportedDimmerAdapter):
            raise SessionError("manual readback requires an enrolled native light")
        owner = self.manager.owner(device_id)
        if owner is not None or device_id in self._reserved:
            raise Conflict({device_id: owner or "operation_pending"})
        self._check_recovery((device_id,))
        self._reserved.add(device_id)
        try:
            check = getattr(adapter.state_port, "check_capacity", None)
            if callable(check):
                check(adapter.profile, "manual")
            observed = await adapter.observe()
            if op == "manual_set":
                target = (adapter.state_port.normalize(adapter.profile, state)
                          if adapter.profile.transport == "tuya_v35" else state)
                matches = observed == target
            elif op == "manual_brightness":
                matches = observed.power and round(observed.target.brightness * 100) == state
            elif op in ("manual_on", "manual_off"):
                matches = observed.power == (op == "manual_on")
            else:
                raise ValueError("invalid manual readback operation")
            return matches, observed
        finally:
            self._reserved.discard(device_id)

    async def manual_set(self, device_id, state):
        """One cooperating manual write, confirmed by independent observation."""
        if not isinstance(state, DeviceState):
            raise SessionError("invalid manual state")
        adapter = self._adapters.get(device_id)
        if adapter is None or not adapter.supports_state(state):
            raise SessionError("manual state not supported by enrolled profile")
        if adapter.profile.transport == "tuya_v35":
            # Quantize requested RGB once, before detaching the existing owner.
            state = adapter.state_port.normalize(adapter.profile, state)
        if self.state_allowed is not None and not self.state_allowed(device_id, state):
            raise SessionError("manual state in excluded native CT range")
        async with self.manual_handover(device_id):
            # For an absolute ON target the Yeelight write already observes the
            # current state. Validate it in place; keep a fresh separate readback.
            checked = getattr(adapter.state_port, "write_checked", None)
            if state.power and adapter.profile.transport in ("yeelight_tcp", "chroma_v2") and callable(checked):
                def validate(value):
                    adapter.validate_observation(value)
                    return self.state_allowed is None or self.state_allowed(device_id, state)
                if await checked(adapter.profile, state, validate) is not True:
                    return "unconfirmed"
                return "confirmed" if await adapter.observe() == state else "unconfirmed"
            await adapter.observe()
            return await self._confirmed_write(adapter, state)

    async def _confirmed_write(self, adapter, state):
        if self.state_allowed is not None and not self.state_allowed(adapter.profile.device_id, state):
            return "unconfirmed"
        if await adapter.state_port.write(adapter.profile, state) is not True:
            return "unconfirmed"
        return "confirmed" if await adapter.observe() == state else "unconfirmed"

    async def manual_brightness(self, device_id, brightness_pct):
        """One absolute brightness gesture, preserving the fresh native mode."""
        if type(brightness_pct) is not int or not 1<=brightness_pct<=100:
            raise ValueError("invalid manual brightness")
        async with self.manual_handover(device_id):
            adapter=self._adapters[device_id]
            current=await adapter.observe()
            if current.native_hsv is not None:
                if adapter.profile.transport=="tuya_v35":
                    from .tuya_lan import decode_state
                    target=decode_state(True,current.native_hsv[:8]+f"{brightness_pct*10:04x}")
                else:
                    from .yeelight_lan import _decode_hsv
                    hue,sat=(int(current.native_hsv[i:i+4],16) for i in (0,4))
                    if sat%10:
                        raise ValueError("native saturation not exactly representable")
                    target=_decode_hsv("on",brightness_pct,hue,sat//10)
            else:
                target=replace(current,power=True,target=replace(current.target,brightness=brightness_pct/100))
            if not adapter.supports_state(target):
                raise SessionError("brightness target not supported")
            result=await self._confirmed_write(adapter,target)
            return result,target if result=="confirmed" else None

    async def manual_power(self, device_id, power):
        """Detach and change power while retaining the fresh complete RGB target."""
        if type(power) is not bool:
            raise SessionError("invalid manual power")
        async with self.manual_handover(device_id):
            adapter = self._adapters[device_id]
            current = await adapter.observe()
            return await self._confirmed_write(adapter, replace(current, power=power))

    async def manual_off(self, device_id):
        return await self.manual_power(device_id, False)

    async def recover(self, device, record_id, decision):
        if self.journal is None or decision not in ("keep", "restore") or device not in self._adapters:
            raise SessionError("invalid recovery request")
        if device in self._reserved or self.manager.owner(device) is not None:
            raise Conflict({device: "operation_pending"})
        if isinstance(self._adapters[device],HAReportedDimmerAdapter):
            raise SessionError("HA dimmer recovery requires separate reconciliation")
        self.journal.require_healthy()
        maintenance = self.journal.maintenance_conflicts((device,))
        if maintenance:
            raise Conflict(maintenance)
        self._reserved.add(device)
        try:
            original = self.journal.prepare_recovery(device, record_id)
            adapter = self._adapters[device]
            current = await adapter.observe()
            if decision == "restore" and current != original:
                if await self._confirmed_write(adapter, original) != "confirmed":
                    return "unconfirmed"
            self.journal.remove((device,))
            return "confirmed"
        finally:
            self._reserved.discard(device)

    async def close(self):
        """Called after command admission and rendering have stopped."""
        self.output.cancel_recovery()
        try:
            await self.output.drain()
            await self.output.drain_stops()
        finally:
            try:
                for adapter in self._adapters.values():
                    adapter.release()
            finally:
                if self.journal is not None:
                    self.journal.close()

    def tick(self):
        # A manual handover may finish a trial outside the normal stop/detach
        # wrapper. Retain its evidence, but visit pending traces only.
        for sid in tuple(self._trial_traces):
            if self.manager.phase(sid) is Phase.STOPPED:
                self._finish_trial(self.manager.snapshot(sid))
        for sid in self.manager.running_ids():
            self.manager.render(sid)
        self.output.pump()

    async def detach(self, session_id, revision, device_id):
        if isinstance(self._adapters.get(device_id),HAReportedDimmerAdapter):
            raise SessionError("HA dimmer requires restore stop, not detach")
        session = await self.output.detach(session_id, revision, device_id)
        self._finish_trial(session)
        return session

    async def stop(self, session_id, revision, *, response_timeout=None, retry_devices=()):
        if session_id in self.trial_rates:
            current = self.manager.snapshot(session_id)
            if (current.phase is Phase.RUNNING and type(revision) is int
                    and current.revision == revision):
                self.note_trial_stop(session_id, self.output.clock(), "manual")
        session = await self.output.stop(session_id, revision,response_timeout=response_timeout,
                                         retry_devices=retry_devices)
        self._finish_trial(session)
        return session
