"""R30 mixed-fleet real engine path, synthetic native authority only."""
import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from engine.lightcadence_engine.audio import FRAME_BYTES
from engine.lightcadence_engine.effects import LightTarget
from engine.lightcadence_engine.enrollment import ChromaProfile, Observation
from engine.lightcadence_engine.recovery import RecoveryJournal
from engine.lightcadence_engine.runtime import PhysicalRuntime
from engine.lightcadence_engine.sessions import DeviceState, Phase, Conflict, StaleRevision
from engine.lightcadence_engine.tuya_lan import decode_state

ORIGINAL = DeviceState(True, LightTarget(.2,.3,.4,.6))
CHANGED = DeviceState(True, LightTarget(.8,.3,.1,.7))
FOREIGN = DeviceState(True, LightTarget(.1,.8,.2,.3))
TUYA_ORIGINAL=decode_state(True,"007803e801f4")
TUYA_CHANGED=decode_state(True,"00f003e80320")

class Authority:
    def __init__(self,profiles):
        self.originals={p.device_id:TUYA_ORIGINAL if p.transport=="tuya_v35" else ORIGINAL for p in profiles}
        self.states=dict(self.originals)
        self.writes=[]
        self.reads=[]
        self.mode={}
        self.gates={}
        self.entered=asyncio.Event()
        self.stale_reads={}
        self.wrong_identity=set()
        self.raced=set()
    def observation(self,p):
        d=p.device_id;s=self.states[d]
        return Observation("wrong" if d in self.wrong_identity else d,
            p.ha_registry_id,p.model,p.firmware,p.snapshot_mode(s),s)
    async def read(self,p):
        d=p.device_id;self.reads.append(d)
        if self.stale_reads.get(d,0)>0:
            self.stale_reads[d]-=1
            old=TUYA_CHANGED if p.transport=="tuya_v35" else CHANGED
            return Observation(d,p.ha_registry_id,p.model,p.firmware,p.snapshot_mode(old),old)
        return self.observation(p)
    async def write_checked(self,p,state,validate):
        d=p.device_id
        if d in self.raced:self.states[d]=FOREIGN
        if validate is not None and validate(self.observation(p)) is not True:
            return False
        return await self.write(p,state)
    async def write(self,p,state):
        d=p.device_id;self.writes.append(d)
        if d in self.gates:
            self.entered.set()
            await self.gates[d].wait()
        mode=self.mode.get(d,"ok")
        if mode=="not_applied":return True
        self.states[d]=state
        if mode=="late_readback":self.stale_reads[d]=2
        if mode=="lost_ack":raise OSError("synthetic response lost after device applied")
        return mode!="false_ack"

class Transport:
    def __init__(self,p):
        self.open=False; self.frames=[];self.closes=0;self.close_fail=False
    async def acquire(self,*args,**kwargs):self.open=True
    async def maintain(self):pass
    async def send_frame(self,f):self.frames.append(f);return True
    def close(self):
        self.closes+=1
        if self.close_fail:raise OSError("synthetic close failure")
        self.open=False
    def terminal_failure(self):return False
    def maintenance_deadline(self):return None

class Mixed(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.profiles=[ChromaProfile(f"lamp-{i:02}",f"ha-{i:02}","synthetic","test",
                        f"127.0.0.{i+1}",1.0,transport=("chroma_v2","yeelight_tcp","tuya_v35")[i%3])
                       for i in range(16)]
        self.keys={p.device_id:"binding-"+p.device_id for p in self.profiles}
        self.journal=RecoveryJournal(Path(self.directory.name),self.keys)
        self.authority=Authority(self.profiles);self.transports={}
        def factory(p,clock):
            t=Transport(p);self.transports[p.device_id]=t;return t
        self.runtime=PhysicalRuntime(self.profiles,self.authority,enabled=True,
            journal=self.journal,transport_factory=factory)
        self.source=self.runtime.audio.open("Synthetic zero PCM")
        self.runtime.audio.push(self.source,0,bytes(FRAME_BYTES))
        self.manager=self.runtime.manager;self.output=self.runtime.physical.output
        self.ids=[p.device_id for p in self.profiles]
        self.closed=False
    async def asyncTearDown(self):
        for gate in self.authority.gates.values():gate.set()
        for t in self.transports.values():t.close_fail=False
        if not self.closed:await self.runtime.close()
        self.directory.cleanup()
    async def start(self,devices=None,policy="restore",rid="show"):
        devices=self.ids if devices is None else devices
        state=await self.runtime.command({"op":"start","request_id":rid,"zone_id":"Musik · Direktauswahl",
            "devices":devices,"effect":{"kind":"audio_beat","audio_source":self.source},"stop_policy":policy})
        await self.output.drain()
        for p in self.profiles:
            if p.device_id in devices:self.authority.states[p.device_id]=TUYA_CHANGED if p.transport=="tuya_v35" else CHANGED
        return self.manager.snapshot(state["sessions"][-1]["id"])
    def row(self,sid):
        return next(r for r in self.runtime.state()["sessions"] if r["id"]==sid)
    async def click(self,sid,**extra):
        return await self.runtime.command({"op":"stop","session_id":sid,
                        "revision":self.manager.snapshot(sid).revision,**extra})
    async def test_one_click_lost_ack_delayed_readback_and_source_stopped(self):
        s=await self.start()
        self.authority.mode[self.ids[0]]="lost_ack"
        self.authority.mode[self.ids[1]]="false_ack"
        self.authority.mode[self.ids[2]]="late_readback"
        self.runtime.audio.close(self.source)
        await self.click(s.id)
        self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPED)
        self.assertCountEqual(self.authority.writes,self.ids)
        self.assertEqual(self.authority.states,self.authority.originals)
        self.assertEqual(self.journal.records,{})
        self.assertTrue(all(not t.open for t in self.transports.values()))
        self.assertTrue(all(self.manager.owner(d) is None for d in self.ids))
    async def test_show_stop_does_not_close_independent_pcm_source(self):
        s=await self.start(self.ids[:1])
        await self.click(s.id)
        self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPED)
        self.runtime.audio.push(self.source,1,bytes(FRAME_BYTES))
        self.assertTrue(any(row["id"]==self.source for row in self.runtime.audio.snapshot()))

    async def test_one_pending_not_sixteen_active_and_recheck_no_write(self):
        s=await self.start()
        bad=self.ids[7]
        self.authority.mode[bad]="not_applied"
        self.runtime.audio.close(self.source)
        await self.click(s.id)
        row=self.row(s.id)
        self.assertEqual(row["phase"],Phase.STOPPING)
        self.assertEqual(row["stop_progress"]["pending_devices"],[bad])
        self.assertEqual(row["stop_progress"]["device_status"][bad],"unverified")
        self.assertEqual(len(row["stop_progress"]["confirmed_devices"]),15)
        self.assertFalse(row["stop_progress"]["in_progress"])
        self.assertEqual(self.runtime.state()["targets"],{})
        self.assertEqual(set(self.journal.records),{bad})
        writes=list(self.authority.writes)
        closes={d:t.closes for d,t in self.transports.items()}
        await self.click(s.id)
        self.assertEqual(self.authority.writes,writes)
        self.assertEqual({d:t.closes for d,t in self.transports.items()},closes)
        self.authority.states[bad]=self.authority.originals[bad]
        await self.click(s.id)
        self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPED)
        self.assertEqual(self.authority.writes,writes)
        self.assertEqual(self.journal.records,{})
    async def test_deliberate_isolated_retry_only_unchanged_prewrite_state(self):
        s=await self.start()
        bad,other=self.ids[1],self.ids[3]
        self.authority.mode[bad]=self.authority.mode[other]="not_applied"
        await self.click(s.id)
        self.authority.mode[bad]=self.authority.mode[other]="ok"
        self.authority.states[other]=FOREIGN
        with self.assertRaises(ValueError):await self.click(s.id,retry_devices=[bad])
        with self.assertRaises(ValueError):await self.click(s.id,retry_devices=[bad],confirm_restore_retry=1)
        with self.assertRaises(ValueError):await self.click(s.id,retry_devices=[self.ids[0]],confirm_restore_retry=True)
        before=list(self.authority.writes)
        await self.click(s.id,retry_devices=[bad,other],confirm_restore_retry=True)
        self.assertEqual(self.authority.writes,before+[bad])
        self.assertEqual(self.authority.states[other],FOREIGN)
        self.assertEqual(self.row(s.id)["stop_progress"]["pending_devices"],[other])
    async def test_raced_checked_restore_never_overwrites_foreign_state(self):
        s=await self.start(self.ids[:1]);d=self.ids[0]
        self.authority.raced.add(d)
        await self.click(s.id)
        self.assertEqual(self.authority.writes,[])
        self.assertEqual(self.authority.states[d],FOREIGN)
        self.assertEqual(self.row(s.id)["stop_progress"]["pending_devices"],[d])
        await self.click(s.id,retry_devices=[d],confirm_restore_retry=True)
        self.assertEqual(self.authority.writes,[])
        self.assertEqual(self.authority.states[d],FOREIGN)
    async def test_api_response_bounded_and_other_lamps_settle_while_one_slow(self):
        s=await self.start()
        slow=self.ids[9]
        self.authority.gates[slow]=asyncio.Event()
        before=time.monotonic()
        await asyncio.wait_for(self.click(s.id),5.)
        self.assertLess(time.monotonic()-before,3.0)
        self.assertFalse(self.authority.gates[slow].is_set())
        row=self.row(s.id)
        self.assertTrue(row["stop_progress"]["in_progress"])
        self.assertEqual(row["stop_progress"]["pending_devices"],[slow])
        self.assertEqual(len(row["stop_progress"]["confirmed_devices"]),15)
        self.assertEqual(self.manager.running_ids(),())
        # Renew the synthetic source so this specifically tests lease/owner
        # conflict rather than unrelated audio-source freshness.
        self.runtime.audio.push(self.source,1,bytes(FRAME_BYTES))
        with self.assertRaises(Conflict):await self.start([slow],rid="foreign")
        original_count=sum(d==slow for d in self.authority.writes)
        join=asyncio.create_task(self.click(s.id))
        self.authority.gates[slow].set()
        await join
        await self.output.drain_stops()
        self.assertEqual(sum(d==slow for d in self.authority.writes),original_count)
        self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPED)
    async def test_real_loopback_http_five_second_client_deadline(self):
        from aiohttp import ClientSession, ClientTimeout
        from aiohttp.test_utils import TestServer
        from engine.lightcadence_engine.server import create_app
        s=await self.start()
        slow=self.ids[11]
        self.authority.gates[slow]=asyncio.Event()
        token="x"*40
        try:
            async with TestServer(create_app(token,self.runtime)) as server, ClientSession(timeout=ClientTimeout(total=5)) as client:
                try:
                    headers={"Authorization":"Bearer "+token}
                    body={"op":"stop","instance_id":self.runtime.instance_id,"session_id":s.id,"revision":s.revision}
                    before=time.monotonic()
                    # Exact same engine HTTP route and total timeout budget as HA EngineClient.
                    async with client.post(server.make_url("/v1/physical"),headers=headers,json=body) as response:
                        self.assertEqual(response.status,200)
                        state=await response.json()
                    self.assertLess(time.monotonic()-before,3.)
                    self.assertEqual(state["sessions"][0]["phase"],Phase.STOPPING)
                    progress=state["sessions"][0]["stop_progress"]
                    self.assertEqual(progress["pending_devices"],[slow])
                    self.assertTrue(progress["in_progress"])
                    self.assertEqual(len(progress["confirmed_devices"]),15)
                    self.authority.gates[slow].set()
                    await self.output.drain_stops()
                    async with client.get(server.make_url("/v1/state"),headers=headers) as response:
                        self.assertEqual(response.status,200)
                        self.assertEqual((await response.json())["sessions"][0]["phase"],Phase.STOPPED)
                finally:
                    self.authority.gates[slow].set()
        finally:
            self.authority.gates[slow].set()
            self.closed=True

    async def test_cancelled_http_wait_does_not_cancel_restore(self):
        s=await self.start(self.ids[:2]);slow=self.ids[0]
        self.authority.gates[slow]=asyncio.Event()
        click=asyncio.create_task(self.click(s.id))
        await self.authority.entered.wait()
        click.cancel()
        with self.assertRaises(asyncio.CancelledError):await click
        self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPING)
        self.assertTrue(self.row(s.id)["stop_progress"]["in_progress"])
        self.authority.gates[slow].set()
        await self.output.drain_stops()
        self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPED)
        self.assertCountEqual(self.authority.writes,self.ids[:2])
    async def test_shutdown_drains_active_stop_before_journal_and_never_replays(self):
        s=await self.start(self.ids[:1]);d=self.ids[0]
        self.authority.gates[d]=asyncio.Event()
        task=asyncio.create_task(self.output.stop(s.id,s.revision,response_timeout=.01))
        await self.authority.entered.wait()
        await task
        close=asyncio.create_task(self.runtime.close())
        await asyncio.sleep(.02)
        self.assertFalse(close.done())
        self.assertIn(d,self.journal.records)
        self.authority.gates[d].set()
        await close;self.closed=True
        self.assertEqual(self.journal.records,{})
        self.assertEqual(self.authority.writes,[d])
    async def test_shutdown_retains_unverified_journal_for_recovery(self):
        s=await self.start(self.ids[:1]);d=self.ids[0]
        self.authority.mode[d]="not_applied"
        await self.click(s.id)
        await self.runtime.close();self.closed=True
        recovered=RecoveryJournal(Path(self.directory.name),self.keys)
        try:
            self.assertIn(d,recovered.records)
            self.assertIn(d,recovered.recovery_conflicts((d,)))
        finally:recovered.close()
        self.assertEqual(self.authority.writes,[d])
    async def test_held_policy_is_not_reported_as_restored(self):
        s=await self.start(self.ids[:2],policy="hold")
        bad=self.ids[1]
        self.transports[bad].close_fail=True
        await self.click(s.id)
        progress=self.row(s.id)["stop_progress"]
        self.assertEqual(progress["device_status"][self.ids[0]],"held")
        self.assertEqual(progress["device_status"][bad],"cleanup_error")
        self.assertEqual(self.authority.writes,[])
        self.transports[bad].close_fail=False
        await self.click(s.id)
        self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPED)
        self.assertEqual(self.authority.writes,[])
    async def test_wrong_identity_readback_unverified_no_write(self):
        s=await self.start(self.ids[:1]);d=self.ids[0]
        self.authority.wrong_identity.add(d)
        await self.click(s.id)
        self.assertEqual(self.authority.writes,[])
        self.assertEqual(self.row(s.id)["stop_progress"]["pending_devices"],[d])
        self.assertIn(d,self.journal.records)
    async def test_stale_revision_cannot_replay_or_affect_other_session(self):
        s=await self.start(self.ids[:1]);other=await self.start(self.ids[1:2],rid="other")
        await self.click(s.id)
        with self.assertRaises(StaleRevision):
            await self.runtime.command({"op":"stop","session_id":s.id,"revision":s.revision})
        self.assertEqual(self.manager.owner(self.ids[1]),other.id)
        self.assertEqual(self.authority.writes,self.ids[:1])

class TuyaNative(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_lost_ack_independent_readback_no_second_write(self):
        from tests.test_tuya_lan import binding,SdkPeer,start_body
        from engine.lightcadence_engine.tuya_lan import compose_mixed_candidate
        peer=SdkPeer()
        original=dict(peer.dps)
        runtime=compose_mixed_candidate([], [binding()],enabled=True,factory=peer)
        try:
            start=(await runtime.command(start_body()))["sessions"][0]
            await runtime.physical.output.drain()
            before=len(peer.writes)
            # SDK indicates correlated error but device state actually changed.
            peer.fail=True
            result=await runtime.command({"op":"stop","session_id":start["id"],"revision":start["revision"]})
            self.assertEqual(result["sessions"][0]["phase"],Phase.STOPPED)
            self.assertEqual(peer.dps,original)
            self.assertEqual(len(peer.writes),before+1)
        finally:await runtime.close()

class HADimmer(unittest.IsolatedAsyncioTestCase):
    async def test_failed_ha_ack_can_only_be_reconciled_by_correlated_read(self):
        from engine.lightcadence_engine.ha_reported import HAReportedDimmer,HAReportedDimmerAdapter,dimmer_state
        from engine.lightcadence_engine.sessions import StopIntent
        profile=HAReportedDimmer("dimmer","dimmer")
        target=dimmer_state(100)
        class Bridge:
            calls=0
            value=target
            async def read(self,p,lease):
                self.calls+=1
                self.assert_lease=lease
                return self.value
            async def apply(self,*args):raise AssertionError("readback must never issue apply")
        bridge=Bridge()
        adapter=HAReportedDimmerAdapter(profile,bridge,lambda d:"session")
        adapter.last=dimmer_state(140);adapter.failed=True
        intent=StopIntent("session",2,"dimmer",target)
        self.assertTrue(await adapter.verify_stop(intent))
        bridge.value=dimmer_state(120)
        self.assertFalse(await adapter.verify_stop(intent))
        self.assertFalse(await adapter.verify_stop(StopIntent("foreign",2,"dimmer",target)))
        self.assertEqual(bridge.calls,2)

if __name__=="__main__":unittest.main(verbosity=2)
