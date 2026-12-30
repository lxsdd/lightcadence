"""Per-device asynchronous output coordination for the shared session engine.

Adapters are injected explicitly; this module never discovers devices or opens
network connections. The preview API does not enable it. Adapter methods must
complete all their own I/O before returning and must not enqueue future writes.
This is a cooperative in-process fence, not a lock on other LAN clients.
"""
import asyncio
from collections import deque
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, fields
from math import ceil, isfinite
from time import monotonic
from typing import Awaitable, Callable, Protocol

from .sessions import Frame, Phase, SessionManager, SessionSnapshot, StaleRevision, StopIntent


class CapacityDeferred(OSError):
    """Known local time-based refusal before any wire attempt.

    Not a peer failure, reconnect request or permission to replay a frame.
    Only adapters with a definite local capacity deadline may raise this.
    """
    def __init__(self, message, not_before):
        if type(not_before) not in (int,float) or not isfinite(not_before):
            raise ValueError("finite local capacity deadline required")
        super().__init__(message)
        self.not_before = not_before


class Adapter(Protocol):
    async def send_frame(self, frame: Frame) -> bool | None:
        """False for native duplicate suppression; True/None for submission.

        Neither outcome verifies physical light output. None preserves the
        existing adapter contract for transports that always submit.
        """

    async def apply_stop(self, intent: StopIntent) -> bool:
        """Return True only for a positively confirmed stop/restore operation."""


@dataclass(frozen=True, slots=True)
class DeviceOutput:
    adapter: Adapter
    interval: float
    prepare: Callable[[], Awaitable[None]] | None = None
    # Synchronous, idempotent cleanup; no deferred I/O or device writes.
    release: Callable[[], None] | None = None
    # True only when this acquired transport can no longer submit without
    # explicit re-admission; a temporary capacity denial is not terminal.
    terminal: Callable[[], bool] | None = None
    # Optional independent monotonic session-maintenance deadline. No I/O
    # in this hook; actual maintenance remains under the output worker lock.
    maintenance_deadline: Callable[[], float | None] | None = None

    def __post_init__(self):
        if (isinstance(self.interval, bool) or
                not isinstance(self.interval, (float, int)) or
                not isfinite(self.interval) or self.interval < 0):
            raise ValueError("device cadence must be finite and nonnegative")
        if self.prepare is not None and not callable(self.prepare):
            raise ValueError("invalid output preparation hook")
        if self.release is not None and not callable(self.release):
            raise ValueError("invalid output release hook")
        if self.terminal is not None and not callable(self.terminal):
            raise ValueError("invalid terminal transport hook")
        if self.maintenance_deadline is not None and (not callable(self.maintenance_deadline) or self.prepare is None):
            raise ValueError("maintenance deadline requires a preparation hook")


@dataclass(frozen=True, slots=True)
class OutputStatus:
    session_id: str
    generation: int
    outcome: str
    sequence: int | None = None


@dataclass(slots=True)
class TransportMetrics:
    submitted: int = 0
    deduplicated: int = 0
    safety_blocked: int = 0
    capacity_deferred: int = 0
    errors: int = 0
    prepare_errors: int = 0
    stop_unconfirmed: int = 0
    cleanup_errors: int = 0
    last_latency_ms: float | None = None
    max_latency_ms: float | None = None
    last_jitter_ms: float | None = None
    last_queue_age_ms: float | None = None
    _samples: deque = field(default_factory=lambda: deque(maxlen=256), repr=False)
    _percentiles: dict | None = field(default=None, init=False, repr=False)

    def snapshot(self):
        result = {f.name: getattr(self, f.name) for f in fields(self) if not f.name.startswith("_")}
        result["sample_count"] = len(self._samples)
        result["sample_capacity"] = self._samples.maxlen
        if self._percentiles is None:
            self._percentiles = {}
            for name, index in (("latency", 0), ("queue_age", 1), ("jitter", 2)):
                values = sorted(row[index] for row in self._samples if row[index] is not None)
                for percentile in (50, 95, 99):
                    self._percentiles[f"{name}_p{percentile}_ms"] = values[ceil(len(values) * percentile / 100) - 1] if values else None
        # Return a fresh public mapping. Only the sample-derived percentiles
        # are cached; errors, counters and mailbox state are always current.
        result.update(self._percentiles)
        return result

    def record_submission(self, elapsed, age):
        latency = elapsed * 1000
        if self.last_latency_ms is not None:
            self.last_jitter_ms = abs(latency - self.last_latency_ms)
        self.last_latency_ms = latency
        self.max_latency_ms = max(latency, self.max_latency_ms or 0.)
        self.last_queue_age_ms = age * 1000
        self._samples.append((latency, self.last_queue_age_ms, self.last_jitter_ms))
        self._percentiles = None
        self.submitted += 1


class OutputCoordinator:
    """One in-flight write per device; newest mailbox wins while a device is busy.

    All calls belong to the manager's event loop. Once output is enabled,
    detach and stop must go through this coordinator, not directly through
    the manager. Starts may use the manager only with validated profiles and
    captured originals. No physical adapter is enabled by the preview API.
    """

    def __init__(self, manager: SessionManager, devices: dict[str, DeviceOutput],
                 clock=monotonic):
        self.manager = manager
        self.devices = dict(devices)
        self.clock = clock
        self._locks = {device: asyncio.Lock() for device in self.devices}
        self._workers: dict[str, asyncio.Task] = {}
        self._next_due: dict[str, float] = {}
        self._capacity_until: dict[str, float] = {}
        self._handover: set[str] = set()
        self._release_failed: set[str] = set()
        self._terminal_owners: dict[str,str] = {}
        self.status: dict[str, OutputStatus] = {}
        self._metrics = {device: TransportMetrics() for device in self.devices}
        # Runtime-owned stop transactions survive cancellation/timeouts of the
        # requesting HTTP/HA client. All wire writes remain per-device fenced.
        self._stop_tasks: dict[str, asyncio.Task] = {}
        self._stop_states: dict[str, dict[str, str]] = {}
        self._restore_attempted: dict[str, str] = {}
        self.frame_allowed = None
        self.submission_observer = None
        self.maintenance_observer = None

    def metrics(self):
        """Bounded process-local transport counters, not optical feedback."""
        now = self.clock()
        return {device: {**metrics.snapshot(), **self.manager.mailbox_metrics(device),
                         "local_capacity_wait_seconds": max(0., self._capacity_until.get(device,now)-now),
                         "in_flight": int(device in self._workers),
                         "terminal_fenced": (device in self._terminal_owners and
                             self._terminal_owners[device]==self.manager.owner(device))}
                for device, metrics in self._metrics.items()}

    def next_frame_delay(self) -> float | None:
        """Next pending Chroma-style frame deadline, without starting I/O.

        Only transports with independent maintenance participate in early
        wakes. Normal TCP/Tuya keep the original render-driven cadence.
        A busy, fenced or empty mailbox cannot create a wake loop.
        """
        now = self.clock()
        due = None
        for device, profile in self.devices.items():
            if (profile.maintenance_deadline is None or profile.interval <= 0
                    or device in self._handover or device in self._release_failed
                    or device in self._workers or self._locks[device].locked()):
                continue
            epoch = self.manager.running_output_epoch(device)
            if (epoch is None or self._terminal_owners.get(device) == epoch[0]
                    or self.manager.peek_latest(device) is None):
                continue
            candidate = max(0., self._next_due.get(device, now) - now)
            if due is None or candidate < due:
                due = candidate
        return due

    def pump(self, *, precise_only=False) -> None:
        """Schedule eligible outputs without waiting for any slow adapter."""
        now = self.clock()
        for device, profile in self.devices.items():
            if precise_only and (profile.maintenance_deadline is None or profile.interval <= 0):
                continue
            if (device in self._handover or device in self._release_failed
                    or device in self._workers or self._locks[device].locked()):
                continue
            epoch = self.manager.running_output_epoch(device)
            if epoch is None:
                continue
            owner, _generation = epoch
            if self._terminal_owners.get(device)==owner:
                # The same failed acquisition cannot be recovered by render
                # ticks, seek, new generation, or a fresh mailbox value.
                self.manager.discard_latest(device)
                continue
            frame_due = now >= self._next_due.get(device, float("-inf"))
            has_frame = self.manager.peek_latest(device) is not None
            if profile.maintenance_deadline is not None:
                deadline = profile.maintenance_deadline()
                maintenance_due = deadline is not None and now >= deadline
                if not maintenance_due and not (frame_due and has_frame):
                    continue
            elif not frame_due or (profile.prepare is None and not has_frame):
                continue
            task = asyncio.create_task(self._send(device))
            self._workers[device] = task
            task.add_done_callback(lambda done, d=device: self._worker_done(d, done))

    def _worker_done(self, device, task):
        if self._workers.get(device) is task:
            del self._workers[device]
        # Consume exceptions even if a caller does not await drain().
        if not task.cancelled():
            task.exception()

    def _fence_terminal(self,device,owner,profile):
        if (profile.terminal is not None and profile.terminal() is True
                and self.manager.owner(device)==owner):
            self._terminal_owners[device]=owner
            self.manager.discard_latest(device)

    async def _send(self, device):
        async with self._locks[device]:
            if device in self._handover or device in self._release_failed:
                return
            before = self.manager.running_output_epoch(device)
            if before is None:
                return
            owner, generation = before
            profile = self.devices[device]
            frame_deadline = self._next_due.get(device, float("-inf"))
            # A maintenance-only operation does not move the color cadence.
            if profile.maintenance_deadline is None:
                self._next_due[device] = self.clock() + profile.interval
            if profile.prepare is not None:
                try:
                    await profile.prepare()
                except Exception:
                    self._metrics[device].prepare_errors += 1
                    self._fence_terminal(device,owner,profile)
                    if self.manager.running_output_epoch(device) == before:
                        # A failed handshake cannot authorize replay of its waiting frame.
                        self.manager.discard_latest(device)
                        self.status[device] = OutputStatus(
                            owner, generation, "transport_error")
                    return
            # Preparation may await network I/O. Revalidate ownership, phase
            # and handover before consuming the newest frame, never replay
            # a frame captured before the handshake.
            if device in self._handover or self.manager.running_output_epoch(device) != before:
                return
            if (profile.prepare is not None and profile.maintenance_deadline is not None
                    and self.maintenance_observer is not None):
                self.maintenance_observer(device,owner,generation,self.clock())
            if profile.maintenance_deadline is not None and self.clock() < frame_deadline:
                return
            frame = self.manager.take_latest(device)
            if frame is None or not self.manager.frame_is_current(frame):
                return
            if profile.maintenance_deadline is not None:
                self._next_due[device] = self.clock() + profile.interval
            if self.frame_allowed is not None and not self.frame_allowed(device, frame.target):
                self._metrics[device].safety_blocked += 1
                self.status[device] = OutputStatus(frame.session_id, frame.generation,
                                                   "safety_blocked", frame.sequence)
                return
            self._capacity_until.pop(device,None)
            started = self.clock()
            # Preparation may have consumed the entire interval (e.g. UDP
            # renewal). Pace from the actual submission, not the preflight.
            self._next_due[device] = started + profile.interval
            try:
                submitted = await profile.adapter.send_frame(frame)
            except CapacityDeferred as exc:
                # The attempted frame was consumed but no wire write occurred.
                # No sleeping worker, retry queue, or automatic reconnect.
                # Subsequent renders may replace the mailbox until capacity
                # is next possible. All original budget checks run again.
                self._metrics[device].capacity_deferred += 1
                self._capacity_until[device] = exc.not_before
                self._next_due[device] = max(self._next_due[device],exc.not_before)
                outcome = "capacity_deferred"
            except Exception:
                self._metrics[device].errors += 1
                self._fence_terminal(device,owner,profile)
                outcome = "transport_error"
            else:
                if submitted is False:
                    self._metrics[device].deduplicated += 1
                    outcome = "deduplicated_unverified"
                else:
                    self._metrics[device].record_submission(
                        max(0., self.clock() - started), max(0., started - frame.target_time))
                    outcome = "submitted_unverified"
            # An old completed send must not become current-session telemetry.
            if self.manager.running_output_epoch(device) == (frame.session_id, frame.generation):
                if outcome == "submitted_unverified" and self.submission_observer is not None:
                    self.submission_observer(frame,started)
                self.status[device] = OutputStatus(
                    frame.session_id, frame.generation, outcome, frame.sequence)

    async def drain(self) -> None:
        """Wait for currently scheduled work, without cancelling device I/O."""
        tasks = tuple(self._workers.values())
        if tasks:
            await asyncio.gather(*(asyncio.shield(task) for task in tasks))

    async def detach(self, session_id: str, revision: int, device: str) -> SessionSnapshot:
        """Drain in-flight output before releasing the device to a manual writer."""
        if device not in self.devices:
            raise ValueError("device has no configured output")
        if device in self._handover:
            raise ValueError("device handover already pending")
        self._handover.add(device)
        try:
            async with self._locks[device]:
                # Reject stale requests before any irreversible cleanup. No
                # await between validation, synchronous close and lease release.
                current = self.manager.snapshot(session_id)
                if type(revision) is not int or revision != current.revision:
                    raise StaleRevision("refresh the server snapshot")
                if self.manager.owner(device) != session_id:
                    raise ValueError("device is not owned by session")
                if not self._release_device(device, session_id, current.generation):
                    raise ValueError("transport cleanup failed; device remains owned")
                result = self.manager.detach(session_id, revision, device)
                if result.phase is Phase.STOPPED:
                    self._stop_states.pop(session_id,None)
                self.status.pop(device, None)
                self._next_due.pop(device, None)
                return result
        finally:
            self._handover.discard(device)

    async def dj_detach(self, session_id, revision, source, devices):
        # Restore each selected member before releasing its lease/journal.
        # Establish all fences before awaiting any per-device worker lock.
        current = self.manager.dj_members(session_id, revision, source)
        selected = tuple(devices)
        if (not selected or len(set(selected)) != len(selected)
                or not set(selected) < set(current.devices)
                or any(d not in self.devices or d in self._handover for d in selected)):
            raise ValueError("select owned DJ members; use normal Stop for the last lamp")
        self._handover.update(selected)
        try:
            async with AsyncExitStack() as stack:
                for d in sorted(selected):
                    await stack.enter_async_context(self._locks[d])
                current = self.manager.dj_members(session_id, revision, source)
                for d in selected:
                    intent = self.manager.dj_restore_intent(session_id,current.revision,source,d)
                    self.manager.discard_latest(d)
                    # Fence even if transport.close succeeds but the readback or
                    # restore write fails. A full Stop remains available.
                    self._terminal_owners[d]=session_id
                    try:
                        # An uncertain restore during DJ detach must not be
                        # replayed by a subsequent whole-show stop.
                        if self._restore_attempted.get(d) == session_id:
                            verify = getattr(self.devices[d].adapter, "verify_stop", None)
                            confirmed = callable(verify) and await verify(intent) is True
                        else:
                            self._restore_attempted[d] = session_id
                            confirmed = await self.devices[d].adapter.apply_stop(intent)
                    except Exception:
                        confirmed = False
                    if confirmed is not True:
                        self.status[d]=OutputStatus(session_id,intent.generation,"stop_unconfirmed")
                        raise OSError("DJ member restore unconfirmed; original lease retained")
                    current=self.manager.snapshot(session_id)
                    # Concurrent whole-show Stop owns restoration now; it
                    # waits on these same locks and verifies native readback.
                    if current.phase is not Phase.RUNNING:
                        raise StaleRevision("show stopping; refresh actual members")
                    self.manager.dj_members(session_id,current.revision,source)
                    if not self._release_device(d,session_id,current.generation):
                        raise OSError("DJ detach cleanup failure; refresh actual members")
                    current=self.manager.detach(session_id,current.revision,d)
                    self.status.pop(d,None)
                    self._next_due.pop(d,None)
                return current
        finally:
            self._handover.difference_update(selected)

    def stop_progress(self, session_id, devices):
        """Actual per-device stop progress, not the retained logical lease list."""
        states = self._stop_states.get(session_id, {})
        rows = {d: states.get(d, "waiting") for d in devices}
        confirmed = [d for d, status in rows.items() if status in ("restored", "held")]
        pending = [d for d in rows if d not in confirmed]
        task = self._stop_tasks.get(session_id)
        return {"in_progress": task is not None and not task.done(),
                "device_status": rows, "confirmed_devices": confirmed,
                "pending_devices": pending}

    async def drain_stops(self):
        # Shutdown does not cancel uncertain native I/O or release its journal
        # early. The adapter contract requires its awaited I/O to settle.
        tasks = tuple(self._stop_tasks.values())
        if tasks:
            await asyncio.gather(*(asyncio.shield(t) for t in tasks), return_exceptions=True)

    def _stop_done(self, sid, task):
        if self._stop_tasks.get(sid) is task:
            del self._stop_tasks[sid]
        if not task.cancelled():
            task.exception()
        try:
            if self.manager.phase(sid) is Phase.STOPPED:
                self._stop_states.pop(sid, None)
        except ValueError:
            pass

    async def stop(self, session_id: str, revision: int, *, response_timeout=None,
                   retry_devices=()) -> SessionSnapshot:
        """Fence immediately and start or join one background transaction.

        A second ordinary Stop on an unresolved session is read-only
        reconciliation plus pending cleanup, never a repeated native write.
        Optional isolated retries are a separate explicit confirmation path;
        adapters must prove unchanged pre-write state inside a checked write.
        The response timeout only bounds the wait, not the native operation.
        """
        before = self.manager.snapshot(session_id)
        if type(revision) is not int or before.revision != revision:
            raise StaleRevision("refresh the server snapshot")
        requested = tuple(retry_devices)
        task = self._stop_tasks.get(session_id)
        if requested:
            if (before.phase is not Phase.STOPPING or task is not None and not task.done()
                    or len(set(requested)) != len(requested)
                    or any(d not in before.devices
                           or self._restore_attempted.get(d) != session_id
                           or self._stop_states.get(session_id, {}).get(d) != "unverified"
                           or d not in self.devices
                           or not callable(getattr(self.devices[d].adapter, "retry_stop", None))
                           for d in requested)):
                raise ValueError("isolated retry requires unresolved attempted restore devices")
        intents = self.manager.begin_stop(session_id, revision)
        if before.phase is Phase.STOPPED:
            return before
        if task is None or task.done():
            rows = self._stop_states.setdefault(session_id, {})
            for d in before.devices:
                rows.setdefault(d, "waiting")
            task = asyncio.create_task(self._stop_batch(session_id, before.devices,
                                                        {i.device_id:i for i in intents},
                                                        set(requested), rows))
            self._stop_tasks[session_id] = task
            task.add_done_callback(lambda done, sid=session_id: self._stop_done(sid,done))
        if response_timeout is None:
            return await asyncio.shield(task)
        # Native readback may take longer than the 5s HA HTTP timeout. Do not
        # leave stop work dependent on the request socket or browser tab.
        try:
            return await asyncio.wait_for(asyncio.shield(task), response_timeout)
        except asyncio.TimeoutError:
            return self.manager.snapshot(session_id)

    async def _stop_batch(self, sid, devices, by_device, retry_devices, rows):
        async def one(d):
            if d not in self.devices:
                rows[d] = "unavailable"
                return False
            try:
                return await self._stop_device(sid,d,by_device.get(d),d in retry_devices,rows)
            except Exception:
                rows[d] = "unverified"
                return False
        cleanup = await asyncio.gather(*(one(d) for d in devices))
        current = self.manager.snapshot(sid)
        if current.phase is Phase.STOPPED or not all(cleanup):
            return current
        try:
            return self.manager.finish_stop(sid, current.revision)
        except ValueError:
            return self.manager.snapshot(sid)

    async def _verify_restore(self, adapter, intent, attempts):
        verify = getattr(adapter, "verify_stop", None)
        if not callable(verify):
            return False
        # Two short paced checks in the original Stop; explicit recheck gets
        # one. Adapters keep their existing native identity/time/quota guards.
        for delay in ((.15, .45) if attempts == 2 else (0.,)):
            if delay:
                await asyncio.sleep(delay)
            if not self.manager.stop_intent_is_current(intent):
                return False
            try:
                async with asyncio.timeout(3.0):
                    if await verify(intent) is True:
                        return True
            except Exception:
                pass
        return False

    def _release_device(self, device, session_id, generation):
        """Close only the current owner's transport; a failure blocks frames."""
        hook = self.devices[device].release
        try:
            if hook is not None:
                hook()
        except Exception:
            self._metrics[device].cleanup_errors += 1
            self._release_failed.add(device)
            self.status[device] = OutputStatus(session_id, generation, "cleanup_error")
            return False
        self._release_failed.discard(device)
        self._terminal_owners.pop(device,None)
        self._restore_attempted.pop(device,None)
        self._next_due.pop(device, None)
        self._capacity_until.pop(device,None)
        return True

    async def _stop_device(self, session_id, device, intent, retry, rows):
        async with self._locks[device]:
            if self.manager.owner(device) != session_id:
                # Explicit handover released it; never inspect a foreign owner.
                rows.pop(device, None)
                return True
            current = self.manager.snapshot(session_id)
            if current.phase is not Phase.STOPPING:
                return True
            if rows.get(device) in ("restored", "held"):
                # Already verified and transport/journal cleanup completed.
                # Other pending members must not trigger repeated cleanup.
                return True
            if intent is not None and self.manager.stop_intent_is_current(intent):
                adapter=self.devices[device].adapter
                first = self._restore_attempted.get(device) != session_id
                confirmed = False
                if first or retry:
                    rows[device] = "restoring"
                    self._restore_attempted[device] = session_id
                    try:
                        operation = adapter.apply_stop if first else adapter.retry_stop
                        confirmed = await operation(intent) is True
                    except Exception:
                        pass
                if not confirmed:
                    rows[device] = "checking"
                    confirmed = await self._verify_restore(adapter,intent,2 if first or retry else 1)
                if not self.manager.stop_intent_is_current(intent):
                    return False
                self.manager.acknowledge_stop(intent, success=confirmed)
                self.status[device] = OutputStatus(
                    intent.session_id, intent.generation,
                    "stop_confirmed" if confirmed else "stop_unconfirmed")
                if not confirmed:
                    rows[device] = "unverified"
                    self._metrics[device].stop_unconfirmed += 1
                    return False
            # HOLD or verified restore. A failure only retries cleanup, never
            # a confirmed restore write. Retain every unresolved lease/journal.
            if not self._release_device(device, session_id, current.generation):
                rows[device] = "cleanup_error"
                return False
            rows[device] = "held" if current.stop_policy.value == "hold" else "restored"
            return True
