"""Original coordinator and SessionManager regressions; no device or network I/O."""
import asyncio
import unittest
from unittest.mock import patch

from engine.lightcadence_engine.effects import Effect, EffectKind, LightTarget
from engine.lightcadence_engine.output import DeviceOutput, OutputCoordinator, TransportMetrics
from engine.lightcadence_engine.sessions import (
    Conflict, DeviceState, Phase, SessionManager, StopPolicy,
)


class RecordingAdapter:
    def __init__(self):
        self.frames = []
        self.stops = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.confirm = True
        self.fail = False

    async def send_frame(self, frame):
        self.entered.set()
        await self.release.wait()
        if self.fail:
            raise OSError("synthetic transport error")
        self.frames.append(frame)

    async def apply_stop(self, intent):
        self.stops.append(intent)
        return self.confirm

    async def verify_stop(self,intent):
        return self.confirm


class OutputTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.at = 100.0
        self.manager = SessionManager(lambda: self.at)
        self.a, self.b = RecordingAdapter(), RecordingAdapter()
        self.output = OutputCoordinator(self.manager, {
            "a": DeviceOutput(self.a, 0.04),
            "b": DeviceOutput(self.b, 0),
        }, lambda: self.at)

    def start(self, name, devices, policy=StopPolicy.RESTORE):
        return self.manager.start(name, name,
            {d: DeviceState(True, LightTarget(.1, .2, .3, .4)) for d in devices},
            Effect(EffectKind.RAINBOW), policy)

    def tick(self, session, at):
        self.at = at
        self.manager.render(session.id, at)
        self.output.pump()

    async def test_slow_device_never_blocks_other_or_replays_backlog(self):
        s = self.start("show", ["a", "b"])
        self.a.release.clear()
        self.tick(s, 101)
        await self.a.entered.wait()
        await asyncio.sleep(0)
        for at in (102, 103, 104):
            self.tick(s, at)
            await asyncio.sleep(0)
            await asyncio.sleep(0)
        self.assertEqual([f.target_time for f in self.b.frames], [101, 102, 103, 104])
        self.assertEqual(self.a.frames, [])
        self.a.release.set()
        await self.output.drain()
        self.output.pump()
        await self.output.drain()
        self.assertEqual([f.target_time for f in self.a.frames], [101, 104])
        self.assertEqual(self.output.status["a"].outcome, "submitted_unverified")

    async def test_scaled_fleet_hot_path_avoids_full_session_snapshots(self):
        for n in (15,32,64,128):
            with self.subTest(devices=n):
                self.manager = SessionManager(lambda:self.at)
                ids = [f"virtual-{i}" for i in range(n)]
                adapters = {d:RecordingAdapter() for d in ids}
                self.output = OutputCoordinator(self.manager,{
                    d:DeviceOutput(adapter,0) for d,adapter in adapters.items()},lambda:self.at)
                session = self.start("fleet",ids,StopPolicy.HOLD)
                # Instrument the actual public snapshot function, without
                # replacing the real manager, renderer or coordinator.
                with patch.object(self.manager,"snapshot",wraps=self.manager.snapshot) as snapshots:
                    for tick in range(3):
                        self.tick(session,self.at+1)
                        await self.output.drain()
                    self.assertEqual(snapshots.call_count,0)
                for d in ids:
                    self.assertEqual(len(adapters[d].frames),3)
                    self.assertEqual(self.output.metrics()[d]["submitted"],3)
                current = await self.output.stop(session.id,session.revision)
                self.assertEqual(current.phase,Phase.STOPPED)
                self.assertTrue(all(self.manager.running_output_epoch(d) is None for d in ids))
                self.assertTrue(all(self.manager.owner(d) is None for d in ids))

    async def test_preparation_generation_change_never_submits_stale_frame(self):
        entered,release = asyncio.Event(),asyncio.Event()
        async def prepare():
            entered.set()
            await release.wait()
        self.output.devices["a"] = DeviceOutput(self.a,0,prepare=prepare)
        session = self.start("show",["a"],StopPolicy.HOLD)
        self.tick(session,101)
        await entered.wait()
        stopped = asyncio.create_task(self.output.stop(session.id,session.revision))
        await asyncio.sleep(0)
        self.assertIsNone(self.manager.running_output_epoch("a"))
        release.set()
        self.assertEqual((await stopped).phase,Phase.STOPPED)
        await self.output.drain()
        self.assertEqual(self.a.frames,[])
        self.assertIsNone(self.manager.owner("a"))
        self.assertIsNone(self.manager.peek_latest("a"))

    async def test_preparation_does_not_shorten_actual_submission_interval(self):
        async def prepare():
            self.at+=.125
        self.output.devices["a"]=DeviceOutput(self.a,.25,prepare=prepare)
        session=self.start("show",["a"])
        self.tick(session,101)
        await self.output.drain()
        self.assertEqual(len(self.a.frames),1)
        self.tick(session,101.25)
        await self.output.drain()
        self.assertEqual(len(self.a.frames),1)
        self.tick(session,101.374)
        await self.output.drain()
        self.assertEqual(len(self.a.frames),1)
        self.tick(session,101.375)
        await self.output.drain()
        self.assertEqual(len(self.a.frames),2)
        self.assertEqual(self.a.frames[-1].target_time,101.375)

    async def test_recovery_cancel_on_stop_detach_or_unload(self):
        for action in ("stop","detach","unload","before_due"):
            with self.subTest(action=action):
                self.setUp()
                broken=[False]
                entered,release=asyncio.Event(),asyncio.Event()
                observations=[]
                async def recover(current):
                    entered.set()
                    await release.wait()
                    observations.append(current())
                    return current()
                self.a.recovery_deadline=lambda:self.at+15.
                self.a.recover=recover
                self.output.devices["a"]=DeviceOutput(self.a,0,terminal=lambda:broken[0])
                session=self.start("show",["a","b"],StopPolicy.HOLD)
                broken[0]=self.a.fail=True
                self.tick(session,101)
                await self.output.drain()
                self.assertTrue(self.output.metrics()["a"]["recovery_pending"])
                if action=="before_due":
                    await self.output.stop(session.id,session.revision)
                    self.assertFalse(self.output.metrics()["a"]["recovery_pending"])
                    self.assertFalse(entered.is_set())
                    continue
                self.tick(session,116)
                await entered.wait()
                self.assertTrue(self.output.metrics()["a"]["recovery_checking"])
                if action=="stop":
                    task=asyncio.create_task(self.output.stop(session.id,session.revision))
                elif action=="detach":
                    task=asyncio.create_task(self.output.detach(session.id,session.revision,"a"))
                else:
                    self.output.cancel_recovery()
                    task=asyncio.create_task(self.output.drain())
                await asyncio.sleep(0)
                release.set()
                await task
                await self.output.drain()
                self.assertEqual(observations,[False])
                self.assertEqual(self.output.metrics()["a"]["recovery_successes"],0)
                self.assertFalse(self.output.metrics()["a"]["recovery_pending"])
                self.assertEqual(self.a.frames,[])

    async def test_live_revision_before_read_rebinds_but_inflight_proof_is_never_reused(self):
        for during in (False,True):
            with self.subTest(during=during):
                self.setUp()
                entered,release=asyncio.Event(),asyncio.Event()
                observations=[]
                async def recover(current):
                    entered.set()
                    await release.wait()
                    observations.append(current())
                    return current()
                self.a.recovery_deadline=lambda:self.at+15.
                self.a.recover=recover
                self.a.fail=True
                self.output.devices["a"]=DeviceOutput(self.a,0,terminal=lambda:True)
                session=self.manager.start("show","zone",{"a":DeviceState(True,LightTarget(1,0,0,.4))},
                    Effect(EffectKind.AUDIO_BEAT,audio_source="line",brightness=.5),StopPolicy.HOLD)
                self.tick(session,101)
                await self.output.drain()
                if during:
                    self.tick(session,116)
                    await entered.wait()
                changed=self.manager.dj_intensity(session.id,session.revision,.7,lambda *_:None)
                self.assertNotEqual(changed.generation,session.generation)
                if not during:
                    self.assertTrue(self.output.metrics()["a"]["recovery_pending"])
                    self.tick(changed,116)
                    await entered.wait()
                release.set()
                await self.output.drain()
                self.assertEqual(observations,[not during])
                self.assertEqual(self.output.metrics()["a"]["recovery_successes"],int(not during))
                self.assertEqual(self.output.metrics()["a"]["terminal_fenced"],during)
                self.assertEqual(self.a.frames,[])
                await self.output.stop(changed.id,changed.revision)

    async def test_recovery_budget_two_actual_attempts_same_owner(self):
        broken=[True]
        async def recover(current):
            self.assertTrue(current())
            return True
        self.a.recovery_deadline=lambda:self.at+15.
        self.a.recover=recover
        self.a.fail=True
        self.output.devices["a"]=DeviceOutput(self.a,0,terminal=lambda:broken[0])
        session=self.start("show",["a","b"],StopPolicy.HOLD)
        for t in (101,116,117,132,133,148,165):
            self.tick(session,t)
            await self.output.drain()
        metrics=self.output.metrics()["a"]
        self.assertEqual(metrics["recovery_attempts"],2)
        self.assertEqual(metrics["recovery_successes"],2)
        self.assertTrue(metrics["terminal_fenced"])
        self.assertFalse(metrics["recovery_pending"])
        self.assertEqual(metrics["recovery_attempts_remaining"],0)
        self.assertEqual(len(self.b.frames),7)

    async def test_terminal_failure_fences_one_of_fifteen_until_explicit_release(self):
        ids=[f"lamp-{i}" for i in range(15)]
        devices={d:RecordingAdapter() for d in ids}
        broken=ids[0]
        terminal=[False]
        calls=[0]
        async def prepare():
            calls[0]+=1
            if terminal[0]:
                raise OSError("closed acquired transport")
        self.output=OutputCoordinator(self.manager,{
            d:DeviceOutput(adapter,0,prepare=prepare if d==broken else None,
                           terminal=(lambda:terminal[0]) if d==broken else None)
            for d,adapter in devices.items()},lambda:self.at)
        session=self.start("fleet",ids,StopPolicy.HOLD)
        self.tick(session,101)
        await self.output.drain()
        terminal[0]=True
        self.tick(session,102)
        await self.output.drain()
        for i in range(100):
            self.tick(session,103+i)
            await self.output.drain()
        metrics=self.output.metrics()
        self.assertEqual(calls[0],2)
        self.assertEqual(len(devices[broken].frames),1)
        self.assertEqual(metrics[broken]["prepare_errors"],1)
        self.assertTrue(metrics[broken]["terminal_fenced"])
        self.assertEqual(metrics[broken]["queued"],0)
        self.assertEqual(self.manager.owner(broken),session.id)
        self.assertEqual(self.output.status[broken].outcome,"transport_error")
        for d in ids[1:]:
            self.assertEqual(len(devices[d].frames),102)
            self.assertFalse(metrics[d]["terminal_fenced"])
        # A transport becoming available by itself does not grant ownership.
        terminal[0]=False
        self.tick(session,203)
        await self.output.drain()
        self.assertEqual(calls[0],2)
        self.assertEqual((await self.output.stop(session.id,session.revision)).phase,Phase.STOPPED)
        self.assertFalse(self.output.metrics()[broken]["terminal_fenced"])
        new=self.start("explicit-new",[broken])
        self.tick(new,204)
        await self.output.drain()
        self.assertEqual(calls[0],3)
        self.assertEqual(len(devices[broken].frames),2)

    async def test_precise_wake_preserves_minimum_interval_and_other_transport(self):
        async def prepare():
            pass
        self.output.devices["a"] = DeviceOutput(self.a, .1, prepare=prepare,
                                                  maintenance_deadline=lambda: None)
        self.output.devices["b"] = DeviceOutput(self.b, .1)
        s = self.start("show", ["a", "b"])
        self.tick(s, 101)
        await self.output.drain()
        self.assertIsNone(self.output.next_frame_delay())
        self.tick(s, 101.09)
        await self.output.drain()
        self.assertAlmostEqual(self.output.next_frame_delay(), .01)
        self.at = 101.099
        self.output.pump(precise_only=True)
        await self.output.drain()
        self.assertEqual(len(self.a.frames), 1)
        self.at = 101.101
        self.output.pump(precise_only=True)
        await self.output.drain()
        self.assertEqual([f.target_time for f in self.a.frames], [101, 101.09])
        self.assertEqual(len(self.b.frames), 1)
        self.assertIsNone(self.output.next_frame_delay())
        self.tick(s, 101.12)
        await self.output.drain()
        self.assertEqual(len(self.b.frames), 2)
        self.assertEqual(len(self.a.frames), 2)
        # A long stall has one newest frame, not a catch-up burst.
        self.at = 104.
        self.manager.render(s.id, self.at)
        self.output.pump(precise_only=True)
        await self.output.drain()
        self.output.pump(precise_only=True)
        await self.output.drain()
        self.assertEqual(len(self.a.frames), 3)
        self.assertEqual(self.a.frames[-1].target_time, 104.)
        self.manager.begin_stop(s.id, s.revision)
        self.assertIsNone(self.output.next_frame_delay())
        self.output.pump(precise_only=True)
        await self.output.drain()
        self.assertEqual(len(self.a.frames), 3)

    async def test_precise_wake_skips_busy_and_terminal_devices(self):
        async def prepare():
            pass
        terminal = False
        self.output.devices["a"] = DeviceOutput(self.a, .1, prepare=prepare,
            terminal=lambda: terminal, maintenance_deadline=lambda: None)
        s = self.start("show", ["a"])
        self.a.release.clear()
        self.tick(s, 101)
        await self.a.entered.wait()
        self.tick(s, 101.2)
        self.assertIsNone(self.output.next_frame_delay())
        self.a.release.set()
        await self.output.drain()
        terminal = True
        self.a.fail = True
        self.output.pump(precise_only=True)
        await self.output.drain()
        self.manager.render(s.id, 101.3)
        self.assertIsNone(self.output.next_frame_delay())
        self.output.pump(precise_only=True)
        await self.output.drain()
        self.assertEqual(self.output.metrics()["a"]["errors"], 1)

    async def test_device_specific_cadence_preserves_latest(self):
        s = self.start("show", ["a", "b"])
        self.tick(s, 101)
        await self.output.drain()
        self.tick(s, 101.01)
        await self.output.drain()
        self.tick(s, 101.02)
        await self.output.drain()
        self.assertEqual(len(self.a.frames), 1)
        self.assertEqual(len(self.b.frames), 3)
        self.at = 101.05
        self.output.pump()
        await self.output.drain()
        self.assertEqual(self.a.frames[-1].target_time, 101.02)

    async def test_handover_waits_for_inflight_and_excludes_restore(self):
        s = self.start("show", ["a", "b"])
        self.a.release.clear()
        self.tick(s, 101)
        await self.a.entered.wait()
        handover = asyncio.create_task(self.output.detach(s.id, s.revision, "a"))
        await asyncio.sleep(0)
        self.assertFalse(handover.done())
        self.tick(s, 102)
        with self.assertRaises(Conflict):
            self.start("other", ["a"])
        self.a.release.set()
        detached = await handover
        await self.output.drain()
        self.assertEqual(len(self.a.frames), 1)
        self.assertIsNone(self.manager.owner("a"))
        other = self.start("other", ["a"])
        result = await self.output.stop(s.id, detached.revision)
        self.assertEqual(result.phase, Phase.STOPPED)
        self.assertEqual(self.a.stops, [])
        self.assertEqual(len(self.b.stops), 1)
        self.assertEqual(self.manager.owner("a"), other.id)

    async def test_stop_fences_queued_frames_and_rechecks_unconfirmed_restore(self):
        s = self.start("show", ["a", "b"])
        self.a.release.clear()
        self.a.confirm = False
        self.tick(s, 101)
        await self.a.entered.wait()
        self.tick(s, 102)
        stop = asyncio.create_task(self.output.stop(s.id, s.revision))
        await asyncio.sleep(0)
        self.assertEqual(self.manager.snapshot(s.id).phase, Phase.STOPPING)
        self.assertFalse(stop.done())
        self.a.release.set()
        pending = await stop
        self.assertEqual(len(self.a.frames), 1)
        self.assertEqual(pending.phase, Phase.STOPPING)
        self.assertEqual(self.output.status["a"].outcome, "stop_unconfirmed")
        with self.assertRaises(Conflict):
            self.start("other", ["a"])
        self.a.confirm = True
        result = await self.output.stop(s.id, pending.revision)
        self.assertEqual(result.phase, Phase.STOPPED)
        self.assertEqual(len(self.a.stops), 1)
        self.assertEqual(len(self.b.stops), 1)
        self.assertIsNone(self.manager.owner("a"))

    async def test_hold_waits_for_inflight_before_new_owner(self):
        s = self.start("show", ["a"], StopPolicy.HOLD)
        self.a.release.clear()
        self.tick(s, 101)
        await self.a.entered.wait()
        stop = asyncio.create_task(self.output.stop(s.id, s.revision))
        await asyncio.sleep(0)
        with self.assertRaises(Conflict):
            self.start("other", ["a"])
        self.a.release.set()
        self.assertEqual((await stop).phase, Phase.STOPPED)
        self.assertEqual(self.a.stops, [])
        self.assertIsNotNone(self.start("other", ["a"]))

    async def test_missing_adapter_and_failed_send_are_not_success(self):
        s = self.start("show", ["a", "missing"])
        self.a.fail = True
        self.tick(s, 101)
        await self.output.drain()
        self.assertEqual(self.output.status["a"].outcome, "transport_error")
        result = await self.output.stop(s.id, s.revision)
        self.assertEqual(result.phase, Phase.STOPPING)
        self.assertEqual(self.manager.owner("missing"), s.id)
        self.assertNotIn("missing", self.output.status)

    async def test_stale_detach_never_closes_transport(self):
        calls = []
        self.output.devices["a"] = DeviceOutput(self.a, 0, release=lambda: calls.append("closed"))
        s = self.start("show", ["a"], StopPolicy.HOLD)
        with self.assertRaises(ValueError):
            await self.output.detach(s.id, s.revision + 1, "a")
        self.assertEqual(calls, [])
        self.assertEqual(self.manager.owner("a"), s.id)
        await self.output.detach(s.id, s.revision, "a")
        self.assertEqual(calls, ["closed"])
        self.assertIsNone(self.manager.owner("a"))

    async def test_failed_handover_cleanup_fences_frames_until_retry(self):
        calls = []
        def close():
            calls.append("close")
            if len(calls) == 1:
                raise OSError("synthetic cleanup failure")
        self.output.devices["a"] = DeviceOutput(self.a, 0, release=close)
        s = self.start("show", ["a", "b"], StopPolicy.HOLD)
        with self.assertRaises(ValueError):
            await self.output.detach(s.id, s.revision, "a")
        self.assertEqual(self.manager.owner("a"), s.id)
        self.assertEqual(self.output.status["a"].outcome, "cleanup_error")
        self.tick(s, 101)
        await self.output.drain()
        self.assertEqual(self.a.frames, [])
        self.assertEqual(len(self.b.frames), 1)
        with self.assertRaises(Conflict):
            self.start("other", ["a"])
        await self.output.detach(s.id, s.revision, "a")
        self.assertIsNone(self.manager.owner("a"))
        self.assertEqual(calls, ["close", "close"])

    async def test_confirmed_restore_is_not_repeated_after_cleanup_failure(self):
        calls = []
        def close():
            calls.append("close")
            if len(calls) == 1:
                raise OSError("synthetic cleanup failure")
        self.output.devices["a"] = DeviceOutput(self.a, 0, release=close)
        s = self.start("show", ["a"])
        pending = await self.output.stop(s.id, s.revision)
        self.assertEqual(pending.phase, Phase.STOPPING)
        self.assertEqual(self.output.status["a"].outcome, "cleanup_error")
        self.assertEqual(self.manager.owner("a"), s.id)
        stopped = await self.output.stop(s.id, pending.revision)
        self.assertEqual(stopped.phase, Phase.STOPPED)
        self.assertEqual(len(self.a.stops), 1)
        self.assertEqual(calls, ["close", "close"])
        self.assertIsNone(self.manager.owner("a"))

    async def test_hold_cleanup_failure_keeps_lease(self):
        calls = []
        def close():
            calls.append("close")
            if len(calls) == 1:
                raise OSError("synthetic cleanup failure")
        self.output.devices["a"] = DeviceOutput(self.a, 0, release=close)
        s = self.start("show", ["a"], StopPolicy.HOLD)
        pending = await self.output.stop(s.id, s.revision)
        self.assertEqual(pending.phase, Phase.STOPPING)
        self.assertEqual(self.manager.owner("a"), s.id)
        self.assertEqual(self.a.stops, [])
        self.assertEqual((await self.output.stop(s.id, pending.revision)).phase, Phase.STOPPED)
        self.assertIsNone(self.manager.owner("a"))

    async def test_mailbox_pressure_and_stop_invalidation_are_counted(self):
        s = self.start("show", ["a"])
        self.a.release.clear()
        self.tick(s, 101)
        await self.a.entered.wait()
        for at in (102, 103, 104):
            self.tick(s, at)
        m = self.output.metrics()["a"]
        self.assertEqual((m["queued"], m["discarded"], m["in_flight"]), (1, 2, 1))
        self.a.release.set()
        await self.output.drain()
        self.output.pump()
        await self.output.drain()
        self.assertEqual([f.target_time for f in self.a.frames], [101, 104])
        self.assertEqual(self.output.metrics()["a"]["submitted"], 2)
        self.assertEqual(self.output.metrics()["a"]["queued"], 0)
        self.manager.render(s.id, 105)
        self.manager.begin_stop(s.id, s.revision)
        self.assertEqual(self.output.metrics()["a"]["discarded"], 3)
        self.assertEqual(self.output.metrics()["a"]["queued"], 0)

    async def test_failed_preparation_discards_waiting_frame_before_recovery(self):
        failure = True
        async def prepare():
            if failure:
                raise OSError("synthetic disconnect")
        self.output.devices["a"] = DeviceOutput(self.a, 0, prepare=prepare)
        s = self.start("show", ["a"])
        self.tick(s, 101)
        await self.output.drain()
        self.assertEqual(self.output.metrics()["a"]["prepare_errors"], 1)
        self.assertEqual(self.output.metrics()["a"]["discarded"], 1)
        self.assertEqual(self.output.status["a"].outcome, "transport_error")
        failure = False
        self.output.pump()
        await self.output.drain()
        self.assertEqual(self.a.frames, [])
        self.tick(s, 102)
        await self.output.drain()
        self.assertEqual([f.target_time for f in self.a.frames], [102])
        self.assertEqual(self.output.status["a"].outcome, "submitted_unverified")

    async def test_latency_jitter_and_errors_are_not_device_confirmation(self):
        class TimedAdapter(RecordingAdapter):
            async def send_frame(adapter, frame):
                self.at += .125 if not adapter.frames else .25
                await super().send_frame(frame)
        adapter = TimedAdapter()
        self.output.devices["a"] = DeviceOutput(adapter, 0)
        s = self.start("show", ["a"])
        self.tick(s, 101)
        await self.output.drain()
        self.assertIsNone(self.output.metrics()["a"]["last_jitter_ms"])
        self.tick(s, 102)
        await self.output.drain()
        m = self.output.metrics()["a"]
        self.assertEqual(m["last_latency_ms"], 250)
        self.assertEqual(m["max_latency_ms"], 250)
        self.assertEqual(m["last_jitter_ms"], 125)
        self.assertEqual(m["last_queue_age_ms"], 0)
        adapter.fail = True
        self.tick(s, 103)
        await self.output.drain()
        self.assertEqual(self.output.metrics()["a"]["errors"], 1)
        self.assertEqual(self.output.metrics()["a"]["submitted"], 2)
        self.assertEqual(self.output.status["a"].outcome, "transport_error")

    async def test_native_deduplication_is_not_a_submission_or_latency_sample(self):
        class CoalescingAdapter(RecordingAdapter):
            async def send_frame(adapter, frame):
                if adapter.frames:
                    return False
                self.at += .125
                await super().send_frame(frame)
                return True
        self.output.devices["a"] = DeviceOutput(CoalescingAdapter(), 0)
        s = self.start("show", ["a"])
        self.tick(s, 101)
        await self.output.drain()
        self.tick(s, 102)
        await self.output.drain()
        m = self.output.metrics()["a"]
        self.assertEqual((m["submitted"], m["deduplicated"], m["errors"]), (1, 1, 0))
        self.assertEqual(m["last_latency_ms"], 125)
        self.assertIsNone(m["last_jitter_ms"])
        self.assertEqual(self.output.status["a"].outcome, "deduplicated_unverified")


class TransportWindowTests(unittest.TestCase):
    def test_bounded_nearest_rank_window_and_empty_snapshot(self):
        import json
        m = TransportMetrics()
        empty = m.snapshot()
        self.assertEqual(empty['sample_count'], 0)
        self.assertIsNone(empty['latency_p99_ms'])
        m.record_submission(.125, .25)
        one = m.snapshot()
        self.assertEqual(one['latency_p50_ms'], 125)
        self.assertIsNone(one['jitter_p95_ms'])
        for _ in range(256):
            m.record_submission(.25, .5)
        s = m.snapshot()
        self.assertEqual((s['sample_count'], s['sample_capacity'], s['submitted']), (256, 256, 257))
        self.assertEqual([s[f'latency_p{p}_ms'] for p in (50,95,99)], [250]*3)
        self.assertEqual(s['queue_age_p99_ms'],500)
        self.assertEqual(s['jitter_p99_ms'],0)
        self.assertNotIn('_samples',s)
        json.dumps(s, allow_nan=False)

    def test_percentile_cache_only_invalidates_on_submission(self):
        import builtins
        m=TransportMetrics()
        with patch("engine.lightcadence_engine.output.sorted",wraps=builtins.sorted,create=True) as sort:
            for i in range(256):
                m.record_submission(i/1000,0.)
            first=m.snapshot()
            self.assertEqual(sort.call_count,3)
            first["latency_p95_ms"]=-1
            for _ in range(20):
                m.errors+=1
                current=m.snapshot()
                self.assertNotEqual(current["latency_p95_ms"],-1)
            self.assertEqual(sort.call_count,3)
            self.assertEqual(current["errors"],20)
            m.record_submission(1.,.5)
            latest=m.snapshot()
            self.assertEqual(sort.call_count,6)
            self.assertEqual(latest["sample_count"],256)
            self.assertEqual(latest["submitted"],257)
            self.assertEqual(latest["max_latency_ms"],1000.)
            self.assertNotIn("_percentiles",latest)

    def test_percentile_rank_not_lifetime_max(self):
        m=TransportMetrics()
        for _ in range(95): m.record_submission(.125,0)
        for _ in range(4): m.record_submission(.25,0)
        m.record_submission(.5,0)
        s=m.snapshot()
        self.assertEqual([s[f'latency_p{p}_ms'] for p in (50,95,99)], [125,125,250])
        self.assertEqual(s['max_latency_ms'],500)
