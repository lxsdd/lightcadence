"""Original enrollment, lease, UDP and restore paths with synthetic authority."""
import asyncio
import json
import socket
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from dataclasses import replace

from engine.lightcadence_engine.effects import Effect, EffectKind, LightTarget, Clip, Layer, Track
from engine.lightcadence_engine.chroma import ChromaError
from engine.lightcadence_engine.enrollment import ChromaProfile, Observation, PhysicalSessions
from engine.lightcadence_engine.sessions import Conflict, DeviceState, Phase, SessionError, StopPolicy
from engine.lightcadence_engine.recovery import RecoveryJournal

ORIGINAL = DeviceState(True, LightTarget(.5, .2, .1, .6))
CHANGED = DeviceState(True, LightTarget(0, 1, 0, .8))
EFFECT = Effect(EffectKind.RAINBOW)


class SyntheticState:
    def __init__(self):
        self.states = {}
        self.writes = []
        self.reads = []
        self.confirm = True
        self.apply = True
        self.mode = "rgb"
        self.wrong_identity = False
        self.gate = asyncio.Event()
        self.gate.set()
        self.entered = asyncio.Event()

    async def read(self, p):
        self.reads.append(p.device_id)
        self.entered.set()
        await self.gate.wait()
        return Observation("wrong" if self.wrong_identity else p.device_id,
                           p.ha_registry_id, p.model, p.firmware, self.mode,
                           self.states.get(p.device_id, ORIGINAL))

    async def write_checked(self,p,state,validate):
        if validate is not None and validate(await self.read(p)) is not True:
            return False
        return await self.write(p,state)

    async def write(self, p, state):
        self.writes.append((p.device_id, state))
        if self.apply:
            self.states[p.device_id] = state
        return self.confirm


class EnrollmentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.peer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.peer.bind(("127.0.0.1", 0))
        self.peer.setblocking(False)
        self.addCleanup(self.peer.close)
        self.p = ChromaProfile("lamp", "ha-id", "synthetic", "test",
                               self.peer.getsockname()[0], 0, self.peer.getsockname()[1])
        self.state = SyntheticState()
        self.runtime = PhysicalSessions([self.p], self.state, enabled=True)
        self.addCleanup(self.runtime._adapters["lamp"].transport.close)

    async def receive(self):
        async with asyncio.timeout(1):
            data, address = await asyncio.get_running_loop().sock_recvfrom(self.peer, 4096)
        return json.loads(data), address

    async def start(self, request="request"):
        pending = asyncio.create_task(self.runtime.start(request, "zone", ["lamp"], EFFECT))
        msg, address = await self.receive()
        self.assertEqual(msg["method"], "udp_sess_new")
        self.peer.sendto(json.dumps({"id": msg["id"], "method": "udp_sess_token",
                                      "params": {"token": "a" * 32}}).encode(), address)
        return await pending

    async def test_scoped_admission_review_no_acquisition_or_writes(self):
        profiles = [self.p, replace(self.p,device_id="other",ha_registry_id="ha-other",
                                   host="127.0.0.2"),
                    replace(self.p,device_id="third",ha_registry_id="ha-third",host="127.0.0.3")]
        self.runtime = PhysicalSessions(profiles,self.state,enabled=True)
        original_read = self.state.read
        async def read(p):
            if p.device_id == "other":
                self.state.reads.append(p.device_id)
                raise OSError("native HSV state not supported")
            return await original_read(p)
        self.state.read = read
        for invalid in ([],["lamp","lamp"],["unbound"]):
            with self.assertRaises(SessionError):
                await self.runtime.review_admission(invalid)
        self.assertEqual(self.state.reads,[])
        result = await self.runtime.review_admission(["lamp","other","third"])
        self.assertEqual([x["reason"] for x in result],
                         ["snapshot_readable","native_hsv_unsupported","snapshot_readable"])
        self.assertEqual(self.state.reads,["lamp","other","third"])
        self.assertEqual(self.state.writes,[])
        self.assertEqual(self.runtime.manager.snapshots(),())
        self.assertEqual(self.runtime._reserved,set())
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(.02):
                await self.receive()
        def capacity(p,op):
            if p.device_id == "other":
                raise OSError("local aggregate TCP command budget exhausted")
        self.state.check_capacity = capacity
        self.state.reads.clear()
        result = await self.runtime.review_admission(["other","lamp"])
        self.assertEqual(result[0]["reason"],"local_budget_exhausted")
        self.assertEqual(self.state.reads,["lamp"])
        self.state.gate.clear()
        self.state.entered.clear()
        pending = asyncio.create_task(self.runtime.review_admission(["lamp"]))
        await self.state.entered.wait()
        with self.assertRaises(Conflict):
            await self.runtime.start("r","z",["lamp"],EFFECT)
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertEqual(self.runtime._reserved,set())

    async def test_rate_trials_are_session_local_and_restore_profile(self):
        at = [100.]
        profile = replace(self.p, model="color4", interval=.1)
        self.runtime = PhysicalSessions([profile], self.state, enabled=True, clock=lambda: at[0])
        self.addCleanup(self.runtime._adapters["lamp"].transport.close)
        effect = Effect(EffectKind.TIMELINE, tracks=(Track("trial", (Clip(0, 24, Layer(EFFECT)),)),),
                        loop=False, auto_end=True)
        base = self.runtime.output.devices["lamp"]
        for fps in (10, 15, 20, 25):
            request = f"trial-{fps}"
            pending = asyncio.create_task(self.runtime.start(request, "zone", ["lamp"], effect,
                                                              trial_fps=fps))
            msg, address = await self.receive()
            self.assertEqual(msg["method"], "udp_sess_new")
            self.peer.sendto(json.dumps({"id":msg["id"], "method":"udp_sess_token",
                "params":{"token":"a"*32}}).encode(), address)
            session = await pending
            self.assertEqual(self.runtime.output.devices["lamp"].interval, 1/fps)
            self.assertEqual(self.runtime.trial_rates[session.id], fps)
            self.assertEqual(self.runtime._adapters["lamp"].profile, profile)
            replay = await self.runtime.start(request, "zone", ["lamp"], effect, trial_fps=fps)
            self.assertEqual(replay.id, session.id)
            with self.assertRaises(SessionError):
                await self.runtime.start(request, "zone", ["lamp"], effect, trial_fps=15 if fps != 15 else 20)
            self.runtime.tick()
            await self.runtime.output.drain()
            msg, _ = await self.receive()
            self.assertEqual(msg["method"], "set_scene")
            at[0] += .5 / fps
            self.runtime.tick()
            await self.runtime.output.drain()
            self.assertEqual(self.runtime.output.metrics()["lamp"]["submitted"], (10,15,20,25).index(fps)+1)
            self.state.states["lamp"] = CHANGED
            self.assertEqual((await self.runtime.stop(session.id, session.revision)).phase, Phase.STOPPED)
            self.assertIs(self.runtime.output.devices["lamp"], base)
            self.assertEqual(self.runtime._trial_previous, {})
            self.assertEqual(self.state.states["lamp"], ORIGINAL)
            at[0] += 1.
        self.assertEqual(self.state.writes, [("lamp", ORIGINAL)]*4)

    async def test_trial_retains_real_renewals_even_without_following_colour_frame(self):
        at=[100.]
        profile=replace(self.p,model="color4",interval=.1)
        self.runtime=PhysicalSessions([profile],self.state,enabled=True,clock=lambda:at[0])
        self.addCleanup(self.runtime._adapters["lamp"].transport.close)
        effect=Effect(EffectKind.TIMELINE,tracks=(Track("trial",(Clip(0,24,Layer(EFFECT)),)),),
                      loop=False,auto_end=True)
        pending=asyncio.create_task(self.runtime.start("renewal-trace","zone",["lamp"],effect,trial_fps=25))
        msg,addr=await self.receive()
        self.assertEqual(msg["method"],"udp_sess_new")
        self.peer.sendto(json.dumps({"id":msg["id"],"method":"udp_sess_token",
            "params":{"token":"a"*32}}).encode(),addr)
        session=await pending
        self.runtime.tick()
        await self.runtime.output.drain()
        self.assertEqual((await self.receive())[0]["method"],"set_scene")
        # Suppress only the next colour deadline in this isolated scheduler
        # fixture; the original maintenance scheduler and UDP remain active.
        self.runtime.output._next_due["lamp"]=124.
        for now in (108.,116.):
            at[0]=now
            self.runtime.tick()
            keep,addr=await self.receive()
            self.assertEqual(keep["method"],"udp_sess_keep_alive")
            self.peer.sendto(json.dumps({"id":keep["id"],"token":"a"*32}).encode(),addr)
            await self.runtime.output.drain()
            self.assertEqual(self.runtime.output.metrics()["lamp"]["submitted"],1)
        self.state.states["lamp"]=CHANGED
        self.assertEqual((await self.runtime.stop(session.id,session.revision)).phase,Phase.STOPPED)
        result=self.runtime.trial_result(session.id)
        self.assertEqual(result["devices"]["lamp"]["captured"],1)
        self.assertEqual(result["devices"]["lamp"]["renewals"],[
            {"start_seconds":8.,"end_seconds":8.},{"start_seconds":16.,"end_seconds":16.}])
        self.assertTrue(result["restore_confirmed_by_engine"])
        self.assertFalse(result["hardware_qualified"])
        self.assertFalse(result["trace_invalid"])

    async def test_manual_handover_finalizes_last_trial_without_history_scan(self):
        at=[100.]
        profile=replace(self.p,model="color4",interval=.1)
        self.runtime=PhysicalSessions([profile],self.state,enabled=True,clock=lambda:at[0])
        self.addCleanup(self.runtime._adapters["lamp"].transport.close)
        effect=Effect(EffectKind.TIMELINE,tracks=(Track("trial",(Clip(0,24,Layer(EFFECT)),)),),
                      loop=False,auto_end=True)
        base=self.runtime.output.devices["lamp"]
        pending=asyncio.create_task(self.runtime.start("trial-detach","zone",["lamp"],effect,trial_fps=20))
        msg,addr=await self.receive()
        self.assertEqual(msg["method"],"udp_sess_new")
        self.peer.sendto(json.dumps({"id":msg["id"],"method":"udp_sess_token",
            "params":{"token":"a"*32}}).encode(),addr)
        session=await pending
        self.runtime.tick()
        await self.runtime.output.drain()
        self.assertEqual((await self.receive())[0]["method"],"set_scene")
        at[0]+=1.
        async with self.runtime.manual_handover("lamp"):
            self.assertIsNone(self.runtime.manager.owner("lamp"))
        self.assertEqual(self.runtime.manager.running_ids(),())
        self.runtime.tick()
        result=self.runtime.trial_result(session.id)
        self.assertEqual(result["stop_reason"],"detached")
        self.assertFalse(result["restore_confirmed_by_engine"])
        self.assertFalse(result["measurement_complete"])
        self.assertFalse(result["hardware_qualified"])
        self.assertIs(self.runtime.output.devices["lamp"],base)
        self.assertEqual(self.runtime._trial_traces,{})
        self.assertEqual(self.state.writes,[])
        self.runtime.tick()
        self.assertEqual(self.runtime.trial_result(session.id),result)

    async def test_rate_trial_invalid_or_failed_admission_never_changes_cadence(self):
        effect = Effect(EffectKind.TIMELINE, tracks=(Track("trial", (Clip(0,24,Layer(EFFECT)),)),),
                        loop=False, auto_end=True)
        profile = replace(self.p, model="color4", interval=.1)
        self.runtime = PhysicalSessions([profile], self.state, enabled=True)
        self.addCleanup(self.runtime._adapters["lamp"].transport.close)
        base = self.runtime.output.devices["lamp"]
        for value in (True, 0, 26, 15., "20"):
            with self.assertRaises(SessionError):
                await self.runtime.start("trial","zone",["lamp"],effect,trial_fps=value)
        with self.assertRaises(SessionError):
            await self.runtime.start("trial","zone",["lamp"],EFFECT,trial_fps=20)
        with self.assertRaises(SessionError):
            await self.runtime.start("trial","zone",["lamp"],effect,StopPolicy.HOLD,trial_fps=20)
        self.assertEqual(self.state.reads, [])
        self.state.wrong_identity = True
        with self.assertRaises(SessionError):
            await self.runtime.start("trial","zone",["lamp"],effect,trial_fps=20)
        self.assertIs(self.runtime.output.devices["lamp"],base)
        self.assertEqual(self.runtime.trial_rates,{})
        self.assertEqual(self.runtime.manager.snapshots(),())
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(.02):
                await self.receive()

    async def test_profile_identity_opt_in_and_duplicate_endpoints(self):
        with self.assertRaises(ValueError):
            PhysicalSessions([self.p], self.state)
        with self.assertRaises(ValueError):
            PhysicalSessions([self.p, replace(self.p, device_id="other", ha_registry_id="other")],
                             self.state, enabled=True)
        with self.assertRaises(ValueError):
            PhysicalSessions([self.p, replace(self.p, device_id="other", port=1234)],
                             self.state, enabled=True)
        self.assertEqual(self.state.reads, [])

    async def test_profiled_renewal_preserves_slow_color_cadence_and_restore(self):
        at=[100.]
        self.runtime=PhysicalSessions([replace(self.p,interval=20.)],self.state,
                                      enabled=True,clock=lambda:at[0])
        self.addCleanup(self.runtime._adapters["lamp"].transport.close)
        session=await self.start()
        self.runtime.tick()
        await self.runtime.output.drain()
        msg,_=await self.receive()
        self.assertEqual(msg["method"],"set_scene")
        for now in (108.,116.):
            at[0]=now
            self.runtime.tick()
            keep,addr=await self.receive()
            self.assertEqual(keep["method"],"udp_sess_keep_alive")
            self.peer.sendto(json.dumps({"id":keep["id"],"token":"a"*32}).encode(),addr)
            await self.runtime.output.drain()
            self.assertEqual(self.runtime.output.metrics()["lamp"]["submitted"],1)
            with self.assertRaises(TimeoutError):
                async with asyncio.timeout(.02):
                    await self.receive()
        at[0]=120.
        self.runtime.tick()
        await self.runtime.output.drain()
        msg,_=await self.receive()
        self.assertEqual(msg["method"],"set_scene")
        self.assertEqual(self.runtime.output.metrics()["lamp"]["submitted"],2)
        self.state.states["lamp"]=CHANGED
        self.assertEqual((await self.runtime.stop(session.id,session.revision)).phase,Phase.STOPPED)
        self.assertEqual(self.state.writes,[("lamp",ORIGINAL)])
        self.assertFalse(self.runtime._adapters["lamp"].transport.ready)
        at[0]=124.
        self.runtime.tick()
        await self.runtime.output.drain()
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(.02):
                await self.receive()

    async def test_capture_then_real_udp_and_confirmed_restore(self):
        session = await self.start()
        self.assertEqual(self.state.reads, ["lamp"])
        self.runtime.tick()
        await self.runtime.output.drain()
        msg, _ = await self.receive()
        self.assertEqual(msg["method"], "set_scene")
        self.assertEqual(self.runtime.output.status["lamp"].outcome, "submitted_unverified")
        self.state.states["lamp"] = CHANGED
        result = await self.runtime.stop(session.id, session.revision)
        self.assertEqual(result.phase, Phase.STOPPED)
        self.assertEqual(self.state.writes, [("lamp", ORIGINAL)])
        self.assertEqual(self.state.states["lamp"], ORIGINAL)
        self.assertFalse(self.runtime._adapters["lamp"].transport.ready)

    async def test_stop_already_restored_after_uncertain_ack_is_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            journal=self.durable(directory)
            session=await self.start()
            self.state.states["lamp"]=CHANGED
            self.state.confirm=False
            stopped=await self.runtime.stop(session.id,session.revision)
            # The first click performs a positively matching independent
            # readback after the lost ACK. There must be exactly one write.
            self.assertEqual(stopped.phase,Phase.STOPPED)
            self.assertEqual(self.state.states["lamp"],ORIGINAL)
            self.assertEqual(self.state.writes,[("lamp",ORIGINAL)])
            self.assertEqual(journal.records,{})
            await self.runtime.close()

    async def test_unconfirmed_readback_keeps_lease_and_explicit_retry(self):
        session = await self.start()
        self.state.states["lamp"] = CHANGED
        self.state.apply = False
        pending = await self.runtime.stop(session.id, session.revision)
        self.assertEqual(pending.phase, Phase.STOPPING)
        self.assertEqual(self.runtime.manager.owner("lamp"), session.id)
        self.assertEqual(self.runtime.output.status["lamp"].outcome, "stop_unconfirmed")
        with self.assertRaises(Conflict):
            await self.runtime.start("other", "other", ["lamp"], EFFECT)
        self.state.apply = True
        rechecked = await self.runtime.stop(session.id,pending.revision)
        self.assertEqual(rechecked.phase,Phase.STOPPING)
        self.assertEqual(self.state.writes,[("lamp",ORIGINAL)])
        stopped = await self.runtime.stop(session.id, rechecked.revision, retry_devices=("lamp",))
        self.assertEqual(stopped.phase, Phase.STOPPED)

    async def test_invalid_state_never_acquires_and_can_retry(self):
        for mode, wrong in (("ct", False), ("rgb", True)):
            self.state.mode = mode
            self.state.wrong_identity = wrong
            with self.assertRaises(SessionError):
                await self.runtime.start("request", "zone", ["lamp"], EFFECT)
            self.assertEqual(self.runtime.manager.snapshots(), ())
            with self.assertRaises(TimeoutError):
                async with asyncio.timeout(.02):
                    await asyncio.get_running_loop().sock_recvfrom(self.peer, 4096)
        self.state.mode = "rgb"
        self.state.wrong_identity = False
        self.assertEqual((await self.start()).phase, Phase.RUNNING)

    async def test_reservation_during_read_and_idempotent_reconnect(self):
        self.state.gate.clear()
        task = asyncio.create_task(self.start())
        await self.state.entered.wait()
        with self.assertRaises(Conflict):
            await self.runtime.start("other", "other", ["lamp"], EFFECT)
        with self.assertRaises(SessionError):
            await self.runtime.start("request", "zone", ["lamp"], EFFECT)
        self.state.gate.set()
        session = await task
        replay = await self.runtime.start("request", "zone", ["lamp"], EFFECT)
        self.assertEqual(replay.id, session.id)
        self.assertEqual(self.state.reads, ["lamp"])

    async def test_detached_manual_state_never_restored(self):
        session = await self.start()
        detached = await self.runtime.detach(session.id, session.revision, "lamp")
        self.state.states["lamp"] = CHANGED
        self.assertEqual((await self.runtime.stop(session.id, detached.revision)).phase,
                         Phase.STOPPED)
        self.assertEqual(self.state.writes, [])
        self.assertEqual(self.state.states["lamp"], CHANGED)

    async def test_changed_identity_blocks_restore_before_write(self):
        session = await self.start()
        self.state.wrong_identity = True
        pending = await self.runtime.stop(session.id, session.revision)
        self.assertEqual(pending.phase, Phase.STOPPING)
        self.assertEqual(self.state.writes, [])
        self.assertEqual(self.runtime.manager.owner("lamp"), session.id)

    async def test_cancelled_admission_closes_socket_and_clears_reservation(self):
        pending = asyncio.create_task(self.runtime.start("request", "zone", ["lamp"], EFFECT))
        msg, _ = await self.receive()
        self.assertEqual(msg["method"], "udp_sess_new")
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertEqual(self.runtime.manager.snapshots(), ())
        self.assertFalse(self.runtime._adapters["lamp"].transport.ready)
        self.assertEqual((await self.start()).phase, Phase.RUNNING)


    async def test_manual_context_holds_reservation_and_never_restores(self):
        session = await self.start()
        async with self.runtime.manual_handover("lamp"):
            self.assertIsNone(self.runtime.manager.owner("lamp"))
            self.assertFalse(self.runtime._adapters["lamp"].transport.ready)
            with self.assertRaises(Conflict):
                await self.runtime.start("new", "zone", ["lamp"], EFFECT)
            with self.assertRaises(Conflict):
                async with self.runtime.manual_handover("lamp"):
                    self.fail("concurrent manual writer granted")
            self.state.states["lamp"] = CHANGED
        stopped = await self.runtime.stop(session.id, self.runtime.manager.snapshot(session.id).revision)
        self.assertEqual(stopped.phase, Phase.STOPPED)
        self.assertEqual(self.state.writes, [])
        self.assertEqual(self.state.states["lamp"], CHANGED)
        self.assertEqual((await self.start("new")).phase, Phase.RUNNING)

    async def test_manual_context_releases_on_exception_but_not_during_admission(self):
        self.state.gate.clear()
        task = asyncio.create_task(self.start())
        await self.state.entered.wait()
        with self.assertRaises(Conflict):
            async with self.runtime.manual_handover("lamp"):
                self.fail("admission was interrupted")
        self.state.gate.set()
        await task
        with self.assertRaisesRegex(RuntimeError, "manual failure"):
            async with self.runtime.manual_handover("lamp"):
                raise RuntimeError("manual failure")
        self.assertEqual((await self.start("new")).phase, Phase.RUNNING)

    async def test_admission_diagnostics_collect_multiple_io_errors_and_preserve_cancel(self):
        async def fail(exc):
            raise exc
        original = OSError("private detail")
        with self.assertRaises(OSError) as failure:
            await self.runtime._settle([fail(original), fail(OSError("invalid LAN state"))],
                                       ("lamp", "other"), "state_read")
        self.assertIs(failure.exception, original)
        self.assertEqual(failure.exception.admission_details.failures, (
            {"device_id": "lamp", "phase": "state_read", "reason": "io_unavailable"},
            {"device_id": "other", "phase": "state_read", "reason": "invalid_state"}))
        with self.assertRaises(asyncio.CancelledError):
            await self.runtime._settle([fail(OSError("private detail")), fail(asyncio.CancelledError())],
                                       ("lamp", "other"), "state_read")

    async def test_parallel_acquisition_and_atomic_failure(self):
        second = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        second.bind(("127.0.0.1", 0))
        second.setblocking(False)
        self.addCleanup(second.close)
        p2 = replace(self.p, device_id="other", ha_registry_id="other-ha",
                     port=second.getsockname()[1])
        batch = PhysicalSessions([self.p, p2], self.state, enabled=True)
        for adapter in batch._adapters.values():
            self.addCleanup(adapter.transport.close)
        loop = asyncio.get_running_loop()
        async def receive_both():
            async with asyncio.timeout(.8):
                return await asyncio.gather(loop.sock_recvfrom(self.peer, 4096),
                                            loop.sock_recvfrom(second, 4096))
        pending = asyncio.create_task(batch.start("batch", "zone", ["lamp", "other"], EFFECT))
        first, other = await receive_both()
        # Both requests arrived before either peer responded.
        for peer, (data, addr), success in ((self.peer, first, True), (second, other, False)):
            msg = json.loads(data)
            self.assertEqual(msg["method"], "udp_sess_new")
            reply = {"id": msg["id"], "method": "udp_sess_token",
                     "params": {"token": "a" * 32}} if success else {"id": msg["id"], "error": {"code": -1}}
            peer.sendto(json.dumps(reply).encode(), addr)
        with self.assertRaises(ChromaError) as failure:
            await pending
        self.assertEqual(failure.exception.admission_details.failures, ({"device_id": "other",
            "phase": "transport_acquire", "reason": "chroma_peer_rejected"},))
        self.assertEqual(batch.manager.snapshots(), ())
        self.assertFalse(batch._reserved or batch._pending)
        self.assertEqual(self.state.writes, [])
        self.assertTrue(all(not a.transport.ready for a in batch._adapters.values()))
        pending = asyncio.create_task(batch.start("batch", "zone", ["lamp", "other"], EFFECT))
        first, other = await receive_both()
        for peer, (data, addr) in ((self.peer, first), (second, other)):
            msg = json.loads(data)
            peer.sendto(json.dumps({"id": msg["id"], "method": "udp_sess_token",
                                     "params": {"token": "b" * 32}}).encode(), addr)
        self.assertEqual((await pending).devices, ("lamp", "other"))

    async def test_expired_acquisition_refuses_entire_batch_before_publication(self):
        second=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        self.addCleanup(second.close)
        second.bind(("127.0.0.1",0))
        second.setblocking(False)
        profiles=[self.p,replace(self.p,device_id="other",ha_registry_id="other-ha",
                                 port=second.getsockname()[1])]
        at=[100.]
        with tempfile.TemporaryDirectory() as directory:
            journal=RecoveryJournal(directory,{"lamp":"binding1","other":"binding2"})
            batch=PhysicalSessions(profiles,self.state,enabled=True,clock=lambda:at[0],journal=journal)
            first,other=(batch._adapters[d].transport for d in ("lamp","other"))
            ready=asyncio.Event()
            acquire_first,acquire_other=first.acquire,other.acquire
            async def earlier():
                await acquire_first()
                ready.set()
            async def later():
                await ready.wait()
                at[0]=110.
                await acquire_other()
            async def answer(peer):
                async with asyncio.timeout(.8):
                    raw,addr=await asyncio.get_running_loop().sock_recvfrom(peer,4096)
                msg=json.loads(raw)
                self.assertEqual(msg["method"],"udp_sess_new")
                peer.sendto(json.dumps({"id":msg["id"],"method":"udp_sess_token",
                                       "params":{"token":"a"*32}}).encode(),addr)
            try:
                with patch.object(first,"acquire",earlier),patch.object(other,"acquire",later):
                    pending=asyncio.create_task(batch.start("batch","zone",["lamp","other"],EFFECT))
                    await answer(self.peer)
                    await answer(second)
                    with self.assertRaisesRegex(SessionError,"unavailable at batch admission"):
                        await pending
                self.assertEqual(batch.manager.snapshots(),())
                self.assertFalse(batch._reserved or batch._pending or journal.records)
                self.assertEqual(self.state.writes,[])
                self.assertTrue(all(a.transport._socket is None for a in batch._adapters.values()))
                pending=asyncio.create_task(batch.start("batch","zone",["lamp","other"],EFFECT))
                await asyncio.gather(answer(self.peer),answer(second))
                session=await pending
                self.assertEqual(session.devices,("lamp","other"))
                self.assertEqual(set(journal.records),{"lamp","other"})
                self.assertEqual((await batch.stop(session.id,session.revision)).phase,Phase.STOPPED)
                self.assertEqual(journal.records,{})
            finally:
                await batch.close()

    async def test_fifteen_chroma_loopback_sessions_isolate_failed_renewal_and_restore(self):
        from engine.lightcadence_engine.chroma import scene_parameters
        from engine.lightcadence_engine.sessions import ordered_positions
        peers={}
        for i in range(15):
            peer=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
            self.addCleanup(peer.close)
            peer.bind(("127.0.0.1",0))
            peer.setblocking(False)
            peers[f"virtual-{i}"]=peer
        ids=list(peers)
        broken=ids[0]
        profiles=[replace(self.p,device_id=d,ha_registry_id="ha-"+d,
                          port=peer.getsockname()[1],interval=.04)
                  for d,peer in peers.items()]
        at=[100.]
        with tempfile.TemporaryDirectory() as directory:
            journal=RecoveryJournal(directory,{d:"binding-"+d for d in ids})
            batch=PhysicalSessions(profiles,self.state,enabled=True,clock=lambda:at[0],journal=journal)
            loop=asyncio.get_running_loop()
            async def receive(d):
                async with asyncio.timeout(.8):
                    data,addr=await loop.sock_recvfrom(peers[d],4096)
                return json.loads(data),addr
            async def messages(devices):
                return dict(zip(devices,await asyncio.gather(*(receive(d) for d in devices)),strict=True))
            def reply(d,addr,obj):
                peers[d].sendto(json.dumps(obj).encode(),addr)
            def absent(d):
                with self.assertRaises(BlockingIOError):
                    peers[d].recvfrom(4096)
            try:
                pending=asyncio.create_task(batch.start("fleet","zone",ids,EFFECT))
                acquired=await messages(ids)
                self.assertCountEqual(self.state.reads,ids)
                self.assertEqual(set(journal.records),set(ids))
                self.assertEqual(batch.manager.snapshots(),())
                for d,(msg,addr) in acquired.items():
                    self.assertEqual(msg["method"],"udp_sess_new")
                    reply(d,addr,{"id":msg["id"],"method":"udp_sess_token",
                                  "params":{"token":f"{ids.index(d)+1:032x}"}})
                session=await pending
                self.assertEqual(session.devices,tuple(ids))
                batch.tick()
                await batch.output.drain()
                for d,(msg,_) in (await messages(ids)).items():
                    self.assertEqual(msg["method"],"set_scene")
                    self.assertEqual(msg["token"],f"{ids.index(d)+1:032x}")
                at[0]=108.
                batch.tick()
                renewals=await messages(ids)
                self.assertTrue(all(msg["method"]=="udp_sess_keep_alive" for msg,_ in renewals.values()))
                at[0]=108.5
                batch.tick()
                for d,(msg,addr) in renewals.items():
                    reply(d,addr,{"id":msg["id"],"token":msg["token"]} if d!=broken else
                          {"id":msg["id"],"error":{"code":-1}})
                await batch.output.drain()
                survivors=ids[1:]
                positions=ordered_positions(ids)
                for d,(msg,_) in (await messages(survivors)).items():
                    self.assertEqual(msg["method"],"set_scene")
                    self.assertEqual(msg["params"],scene_parameters(EFFECT.render(8.5,positions[d],None,d)))
                    self.assertEqual(batch.output.status[d].sequence,3)
                absent(broken)
                self.assertTrue(batch.output.metrics()[broken]["terminal_fenced"])
                self.assertEqual(batch.manager.owner(broken),session.id)
                at[0]=109.
                batch.tick()
                await batch.output.drain()
                await messages(survivors)
                absent(broken)
                m=batch.output.metrics()
                self.assertEqual(m[broken]["submitted"],1)
                self.assertEqual(m[broken]["prepare_errors"],1)
                self.assertTrue(all(m[d]["submitted"]==3 for d in survivors))
                self.state.states.update({d:CHANGED for d in ids})
                stopped=await batch.stop(session.id,session.revision)
                self.assertEqual(stopped.phase,Phase.STOPPED)
                self.assertCountEqual(self.state.writes,[(d,ORIGINAL) for d in ids])
                self.assertEqual(journal.records,{})
                self.assertTrue(all(batch.manager.owner(d) is None for d in ids))
                self.assertTrue(all(a.transport._socket is None for a in batch._adapters.values()))
                at[0]=116.
                batch.tick()
                await batch.output.drain()
                for d in ids:
                    absent(d)
            finally:
                await batch.close()

    async def test_parallel_reads_finish_before_any_acquisition(self):
        p2 = replace(self.p, device_id="other", ha_registry_id="other-ha",
                     port=12345 if self.p.port != 12345 else 12346)
        batch = PhysicalSessions([self.p, p2], self.state, enabled=True)
        self.state.gate.clear()
        self.state.mode = "ct"
        pending = asyncio.create_task(batch.start("batch", "zone", ["lamp", "other"], EFFECT))
        await self.state.entered.wait()
        await asyncio.sleep(0)
        self.assertCountEqual(self.state.reads, ["lamp", "other"])
        self.state.gate.set()
        with self.assertRaises(SessionError):
            await pending
        self.assertTrue(all(a.transport._socket is None for a in batch._adapters.values()))
        self.assertEqual(batch.manager.snapshots(), ())

    def durable(self, directory, binding="binding"):
        journal = RecoveryJournal(directory, {"lamp": binding})
        self.addCleanup(journal.close)
        self.runtime = PhysicalSessions([self.p], self.state, enabled=True, journal=journal)
        self.addCleanup(self.runtime._adapters["lamp"].transport.close)
        return journal

    async def test_separate_authority_bridge_auth_sequence_and_disconnect(self):
        from aiohttp import ClientSession
        from aiohttp.test_utils import TestServer
        from datetime import datetime,timezone,timedelta
        from engine.lightcadence_engine.runtime import PhysicalRuntime
        from engine.lightcadence_engine.server import create_app
        token="synthetic_general_"+"x"*32
        secret="synthetic_authority_"+"y"*32
        profile=replace(self.p,model="color4",firmware="2.1.7_0039")
        now=datetime(2026,1,1,4,0,tzinfo=timezone.utc)
        self.state.maintenance_did_matches=lambda p,did:did==0x1234
        self.state.states["lamp"]=replace(ORIGINAL,power=False)
        with tempfile.TemporaryDirectory() as directory:
            journal=RecoveryJournal(directory,{"lamp":"binding"})
            runtime=PhysicalRuntime([profile],self.state,enabled=True,journal=journal)
            record=runtime.physical.reserve_maintenance("lamp")
            self.assertNotIn("/v1/maintenance/authority", {r.resource.canonical for r in create_app(token,runtime).router.routes()})
            with self.assertRaises(ValueError):
                create_app(token,runtime,maintenance_authority_token=token,maintenance_clock=lambda:now)
            async with TestServer(create_app(token,runtime,maintenance_authority_token=secret,
                                             maintenance_clock=lambda:now)) as server, ClientSession() as client:
                url=server.make_url("/v1/maintenance/authority")
                headers={"Authorization":"Bearer "+token}
                from aiohttp import WSServerHandshakeError
                with self.assertRaises(WSServerHandshakeError):
                    await client.ws_connect(url)
                with self.assertRaises(WSServerHandshakeError):
                    await client.ws_connect(url,headers={**headers,"Origin":"http://example.invalid"})
                hello={"secret":secret,"instance_id":runtime.instance_id,"device_id":"lamp",
                       "record_id":record,"op":"execute"}
                async with client.ws_connect(url,headers=headers) as ws:
                    await ws.send_json({**hello,"secret":token})
                    assert (await ws.receive()).type.name=="CLOSE"
                async with client.ws_connect(url,headers=headers) as ws:
                    await ws.send_json({**hello,"instance_id":"old"})
                    assert (await ws.receive()).type.name=="CLOSE"
                self.assertEqual(self.state.reads,[])
                async with client.ws_connect(url,headers=headers) as ws:
                    await ws.send_json(hello)
                    acquire=await ws.receive_json()
                    self.assertEqual(acquire["op"],"acquire")
                    await ws.send_json({"seq":True,"op":"acquire","result":True})
                    self.assertEqual((await ws.receive_json())["outcome"],"blocked_or_uncertain")
                self.assertEqual(self.state.reads,[])
                async with client.ws_connect(url,headers=headers) as ws:
                    await ws.send_json(hello)
                    msg=await ws.receive_json()
                    await ws.send_json({"seq":msg["seq"],"op":"acquire","result":True})
                    msg=await ws.receive_json()
                    self.assertEqual(msg["op"],"read_uptime")
                    sample={"ha_registry_id":profile.ha_registry_id,"model":profile.model,
                            "firmware":profile.firmware,"miio_did":0x1234,"power":False,
                            "observed_at":int(now.timestamp()),"uptime_seconds":45*86400}
                    await ws.send_json({"seq":msg["seq"],"op":"read_uptime","result":sample})
                    msg=await ws.receive_json()
                    self.assertEqual(msg["op"],"restart")
                    self.assertEqual(journal.maintenance_snapshot()[0]["phase"],"dispatch_uncertain")
                    # Lose the transport after dispatch; no reply and no retry.
                for _ in range(50):
                    if not runtime.physical._reserved:
                        break
                    await asyncio.sleep(.01)
                self.assertFalse(runtime.physical._reserved)
                self.assertEqual(journal.maintenance_history["lamp"]["outcome"],"uncertain")
                async with client.ws_connect(url,headers=headers) as ws:
                    await ws.send_json(hello)
                    self.assertEqual((await ws.receive_json())["outcome"],"blocked_or_uncertain")
                self.assertEqual(self.state.writes,[])
            self.assertEqual(journal.maintenance_snapshot()[0]["phase"],"dispatch_uncertain")

    async def test_preventive_attempt_persisted_before_dispatch_and_reconcile(self):
        from contextlib import asynccontextmanager
        from datetime import datetime,timezone,timedelta
        from engine.lightcadence_engine.quota_maintenance import PREVENTIVE_SECONDS
        now=[datetime(2026,1,1,4,0,tzinfo=timezone.utc)]
        profile=replace(self.p,model="color4",firmware="2.1.7_0039")
        self.state.maintenance_did_matches=lambda p,did:did==0x1234
        self.state.states["lamp"]=replace(ORIGINAL,power=False)
        owner=self
        class Authority:
            calls=0
            life=PREVENTIVE_SECONDS
            fail=True
            in_lease=False
            @asynccontextmanager
            async def exclusive(self,p):
                assert not self.in_lease
                self.in_lease=True
                try:
                    yield self
                finally:
                    self.in_lease=False
            async def read_uptime(self,p):
                assert self.in_lease
                return {"miio_did":0x1234,"model":p.model,"firmware":p.firmware,
                        "ha_registry_id":p.ha_registry_id,"power":False,
                        "observed_at":int(now[0].timestamp()),"uptime_seconds":self.life}
            async def restart(self,p):
                assert self.in_lease
                self.calls+=1
                disk=json.loads((Path(directory)/"recovery-v1.json").read_text())
                assert disk["schema_version"]==3
                assert disk["maintenance"]["lamp"]["phase"]=="dispatch_uncertain"
                assert disk["maintenance_history"]["lamp"]["outcome"]=="uncertain"
                if self.fail:
                    raise TimeoutError("synthetic lost reply")
                now[0]+=timedelta(seconds=10)
                self.life=5
        a=Authority()
        with tempfile.TemporaryDirectory() as directory:
            journal=RecoveryJournal(directory,{"lamp":"binding"})
            self.runtime=PhysicalSessions([profile],self.state,enabled=True,journal=journal)
            record=self.runtime.reserve_maintenance("lamp")
            with self.assertRaises(ValueError):
                await self.runtime.execute_preventive_maintenance("lamp",record,a,lambda:now[0]+timedelta(hours=3))
            self.assertEqual(a.calls,0)
            with self.assertRaises(TimeoutError):
                await self.runtime.execute_preventive_maintenance("lamp",record,a,lambda:now[0])
            self.assertEqual(a.calls,1)
            await self.runtime.close()
            journal=RecoveryJournal(directory,{"lamp":"binding"})
            self.runtime=PhysicalSessions([profile],self.state,enabled=True,journal=journal)
            with self.assertRaises(ValueError):
                self.runtime.cancel_unused_maintenance("lamp",record,True)
            with self.assertRaises(ValueError):
                await self.runtime.execute_preventive_maintenance("lamp",record,a,lambda:now[0])
            with self.assertRaises(Conflict):
                await self.runtime.manual_off("lamp")
            now[0]+=timedelta(seconds=20)
            a.life=0
            reads=len(self.state.reads)
            self.assertEqual(await self.runtime.reconcile_preventive_maintenance("lamp",record,a,lambda:now[0]),"unconfirmed")
            self.assertEqual(len(self.state.reads),reads)
            a.life=5
            self.state.states["lamp"]=CHANGED
            self.assertEqual(await self.runtime.reconcile_preventive_maintenance("lamp",record,a,lambda:now[0]),"unconfirmed")
            self.state.states["lamp"]=replace(ORIGINAL,power=False)
            # Recover after a realistic two-hour HA outage. A new boot just
            # before this review cannot stand in for the recorded attempt.
            now[0]+=timedelta(hours=2)
            reads=len(self.state.reads)
            self.assertEqual(await self.runtime.reconcile_preventive_maintenance("lamp",record,a,lambda:now[0]),"unconfirmed")
            self.assertEqual(len(self.state.reads),reads)
            a.life=7205
            self.assertEqual(await self.runtime.reconcile_preventive_maintenance("lamp",record,a,lambda:now[0]),"verified")
            self.assertEqual(a.calls,1)
            self.assertEqual(journal.maintenance_snapshot(),[])
            self.assertEqual(journal.maintenance_history["lamp"]["outcome"],"verified")
            await self.runtime.close()
            journal=RecoveryJournal(directory,{"lamp":"binding"})
            self.runtime=PhysicalSessions([profile],self.state,enabled=True,journal=journal)
            record=self.runtime.reserve_maintenance("lamp")
            a.life=PREVENTIVE_SECONDS
            with self.assertRaises(ValueError):
                await self.runtime.execute_preventive_maintenance("lamp",record,a,lambda:now[0])
            self.assertEqual(a.calls,1)
            self.runtime.cancel_unused_maintenance("lamp",record,True)
            self.assertEqual(self.state.writes,[])
            await self.runtime.close()

    async def test_maintenance_reservation_durable_exclusion(self):
        with tempfile.TemporaryDirectory() as directory:
            self.state.maintenance_did_matches=lambda p,did:True
            other=replace(self.p,device_id="other",ha_registry_id="other-ha",port=12345)
            keys={"lamp":"binding","other":"other-binding"}
            journal=RecoveryJournal(directory,keys)
            self.runtime=PhysicalSessions([self.p,other],self.state,enabled=True,journal=journal)
            async with self.runtime.manual_handover("lamp"):
                with self.assertRaises(Conflict):
                    self.runtime.reserve_maintenance("lamp")
            record=self.runtime.reserve_maintenance("lamp")
            with self.assertRaises(Conflict):
                self.runtime.reserve_maintenance("other")
            with self.assertRaises(Conflict):
                await self.runtime.start("new","zone",["lamp","other"],EFFECT)
            with self.assertRaises(Conflict):
                await self.runtime.manual_off("lamp")
            self.assertEqual(self.state.reads,[])
            self.assertEqual(self.state.writes,[])
            self.assertEqual(await self.runtime.manual_off("other"),"confirmed")
            disk=Path(directory)/"recovery-v1.json"
            self.assertEqual(json.loads(disk.read_text())["schema_version"],2)
            with self.assertRaises(ValueError):
                RecoveryJournal.read_records(disk)
            await self.runtime.close()
            journal=RecoveryJournal(directory,keys)
            self.runtime=PhysicalSessions([self.p,other],self.state,enabled=True,journal=journal)
            self.assertEqual(journal.maintenance_snapshot(),[{"device_id":"lamp","record_id":record,
                "phase":"reserved_no_dispatch","binding_matches":True}])
            with self.assertRaises(Conflict):
                await self.runtime.manual_off("lamp")
            for rid,ack in (("stale",True),(record,False),(record,1)):
                with self.assertRaises(ValueError):
                    self.runtime.cancel_unused_maintenance("lamp",rid,ack)
            self.runtime.cancel_unused_maintenance("lamp",record,True)
            self.assertEqual(json.loads(disk.read_text())["schema_version"],1)
            self.assertEqual(journal.maintenance_snapshot(),[])
            with self.assertRaises(ValueError):
                self.runtime.cancel_unused_maintenance("lamp",record,True)
            self.assertEqual(await self.runtime.manual_off("lamp"),"confirmed")
            await self.runtime.close()

    async def test_maintenance_rebinding_and_disk_fault_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            self.state.maintenance_did_matches=lambda p,did:True
            journal=self.durable(directory)
            record=self.runtime.reserve_maintenance("lamp")
            await self.runtime.close()
            journal=self.durable(directory,"different-binding")
            self.assertFalse(journal.maintenance_snapshot()[0]["binding_matches"])
            with self.assertRaises(Conflict):
                await self.runtime.manual_off("lamp")
            with self.assertRaises(ValueError):
                self.runtime.cancel_unused_maintenance("lamp",record,True)
            self.assertEqual(self.state.reads,[])
            self.assertEqual(self.state.writes,[])
            await self.runtime.close()
            journal=self.durable(directory)
            with patch("os.replace",side_effect=OSError("disk fault")):
                with self.assertRaises(OSError):
                    self.runtime.cancel_unused_maintenance("lamp",record,True)
            self.assertTrue(journal.fault)
            with self.assertRaises(OSError):
                await self.runtime.manual_off("lamp")
            await self.runtime.close()
            journal=self.durable(directory)
            self.assertEqual(journal.maintenance_snapshot()[0]["record_id"],record)
            self.runtime.cancel_unused_maintenance("lamp",record,True)
            await self.runtime.close()

    async def test_journal_before_udp_restart_and_explicit_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = self.durable(directory)
            task = asyncio.create_task(self.runtime.start("r", "zone", ["lamp"], EFFECT))
            msg, address = await self.receive()
            disk = json.loads((Path(directory) / "recovery-v1.json").read_text())
            self.assertEqual(disk["records"]["lamp"]["original"]["power"], True)
            self.peer.sendto(json.dumps({"id": msg["id"], "method": "udp_sess_token",
                                         "params": {"token": "a" * 32}}).encode(), address)
            await task
            await self.runtime.close()
            self.state.states["lamp"] = CHANGED
            journal = self.durable(directory)
            self.assertEqual(self.runtime.manager.snapshots(), ())
            self.assertEqual(self.state.writes, [])
            self.assertEqual(journal.recovery, {"lamp"})
            with self.assertRaises(Conflict):
                await self.runtime.start("new", "zone", ["lamp"], EFFECT)
            with self.assertRaises(Conflict):
                await self.runtime.manual_off("lamp")
            record = journal.snapshot()[0]["record_id"]
            self.assertEqual(await self.runtime.recover("lamp", record, "restore"), "confirmed")
            self.assertEqual(self.state.writes, [("lamp", ORIGINAL)])
            self.assertEqual(journal.snapshot(), [])
            with self.assertRaises(ValueError):
                await self.runtime.recover("lamp", record, "restore")
            self.assertEqual(len(self.state.writes), 1)
            await self.runtime.close()

    async def test_recovery_identity_mismatch_and_uncertain_attempt_fence(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = self.durable(directory)
            journal.add({"lamp": ORIGINAL}, StopPolicy.RESTORE)
            await self.runtime.close()
            journal = self.durable(directory, "changed-binding")
            record = journal.snapshot()[0]["record_id"]
            self.assertFalse(journal.snapshot()[0]["binding_matches"])
            with self.assertRaises(ValueError):
                await self.runtime.recover("lamp", record, "restore")
            self.assertEqual(self.state.writes, [])
            await self.runtime.close()
            journal = self.durable(directory)
            self.state.states["lamp"] = CHANGED
            self.state.apply = False
            self.assertEqual(await self.runtime.recover("lamp", record, "restore"), "unconfirmed")
            with self.assertRaises(ValueError):
                await self.runtime.recover("lamp", record, "restore")
            self.assertEqual(len(self.state.writes), 1)
            current = journal.snapshot()[0]["record_id"]
            self.state.wrong_identity = True
            with self.assertRaises(SessionError):
                await self.runtime.recover("lamp", current, "keep")
            self.state.wrong_identity = False
            current = journal.snapshot()[0]["record_id"]
            self.assertEqual(await self.runtime.recover("lamp", current, "keep"), "confirmed")
            self.assertEqual(self.state.states["lamp"], CHANGED)
            self.assertEqual(len(self.state.writes), 1)
            await self.runtime.close()

    async def test_unmatched_old_recovery_blocks_new_registry_identity_before_io(self):
        with tempfile.TemporaryDirectory() as directory:
            journal=self.durable(directory)
            journal.add({"lamp":ORIGINAL},StopPolicy.RESTORE)
            await self.runtime.close()
            # Same endpoint, different registry key: this is not proof of
            # a different physical lamp. The old durable record must survive.
            replacement=replace(self.p,device_id="renamed",ha_registry_id="new-ha")
            journal=RecoveryJournal(directory,{"renamed":"new-binding"})
            self.runtime=PhysicalSessions([replacement],self.state,enabled=True,journal=journal)
            row=journal.snapshot()[0]
            self.assertFalse(row["binding_matches"])
            self.assertEqual(journal.recovery_conflicts(("renamed",)),{"renamed":"recovery_binding_unresolved"})
            with self.assertRaises(Conflict):
                await self.runtime.start("new","zone",["renamed"],EFFECT)
            with self.assertRaises(Conflict):
                await self.runtime.manual_off("renamed")
            with self.assertRaises(ValueError):
                journal.add({"renamed":ORIGINAL},StopPolicy.RESTORE)
            self.assertEqual(self.state.reads,[])
            self.assertEqual(self.state.writes,[])
            self.assertEqual(journal.snapshot(),[row])
            await self.runtime.close()
            # Restoring the original binding makes explicit recovery possible.
            journal=self.durable(directory)
            self.assertTrue(journal.snapshot()[0]["binding_matches"])
            self.assertEqual(await self.runtime.recover("lamp",row["record_id"],"keep"),"confirmed")
            self.assertEqual(journal.snapshot(),[])
            self.assertEqual(self.state.writes,[])
            await self.runtime.close()

    async def test_manual_detach_clears_durable_intent_before_write(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = self.durable(directory)
            await self.start()
            async with self.runtime.manual_handover("lamp"):
                self.assertEqual(journal.records, {})
                self.assertIsNone(self.runtime.manager.owner("lamp"))
                self.state.states["lamp"] = CHANGED
            await self.runtime.close()
            journal = self.durable(directory)
            self.assertEqual(journal.snapshot(), [])
            self.assertEqual(self.state.writes, [])
            await self.runtime.close()

    async def test_failed_journal_write_prevents_udp_admission(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = self.durable(directory)
            with patch("engine.lightcadence_engine.recovery.os.replace", side_effect=OSError("synthetic disk fault")):
                with self.assertRaises(OSError):
                    await self.runtime.start("r", "zone", ["lamp"], EFFECT)
            self.assertTrue(journal.fault)
            self.assertEqual(self.runtime.manager.snapshots(), ())
            with self.assertRaises(OSError):
                await self.runtime.manual_off("lamp")
            with self.assertRaises(TimeoutError):
                async with asyncio.timeout(.02):
                    await asyncio.get_running_loop().sock_recvfrom(self.peer, 4096)
            await self.runtime.close()

    async def test_journal_lock_and_corrupt_restart_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            self.durable(directory)
            with self.assertRaises(OSError):
                RecoveryJournal(directory, {"lamp": "binding"})
            await self.runtime.close()
            (Path(directory) / "recovery-v1.json").write_text('{"schema_version":99}', encoding="utf-8")
            with self.assertRaises(ValueError):
                RecoveryJournal(directory, {"lamp": "binding"})
