"""Actual local engine HTTP, exact HA EngineClient and capture controller; zero PCM only."""
import asyncio
from collections import Counter
import tempfile
import unittest
from pathlib import Path
from aiohttp import web,ClientSession
from aiohttp.test_utils import TestServer
from test_capture_control import host, MemoryBroker, child_argv, until, EngineClient, CaptureController
from engine.lightcadence_engine.runtime import PhysicalRuntime
from engine.lightcadence_engine.server import create_app
from engine.lightcadence_engine.enrollment import ChromaProfile,Observation
from engine.lightcadence_engine.sessions import DeviceState,Phase
from engine.lightcadence_engine.effects import LightTarget

class Authority:
    def __init__(self):self.current=DeviceState(True,LightTarget(.2,.3,.4,.5));self.writes=[]
    async def read(self,p):return Observation(p.device_id,p.ha_registry_id,p.model,p.firmware,p.snapshot_mode(self.current),self.current)
    async def write(self,p,state):self.writes.append(state);self.current=state;return True
class Transport:
    def __init__(self):self.acquires=0;self.frames=[]
    async def acquire(self):self.acquires+=1
    async def maintain(self):pass
    async def send_frame(self,f):self.frames.append(f);return True
    def close(self):pass
    def terminal_failure(self):return False
    def maintenance_deadline(self):return None

class NativeHTTP(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.spawned=[]
        async def spawn(*args,**kwargs):
            p=await asyncio.create_subprocess_exec(*args,**kwargs);self.spawned.append(p);return p
        self.broker=host.Broker(lambda:child_argv("silent"),spawn)
        self.sock=str(Path(self.temp.name)/"capture.sock")
        self.transport=MemoryBroker(self.broker,self.sock)
        self.authority=Authority();self.lamp=Transport()
        profile=ChromaProfile("synthetic","ha-synthetic","synthetic","test","127.0.0.1",.1)
        self.runtime=PhysicalRuntime([profile],self.authority,enabled=True,transport_factory=lambda p,c:self.lamp)
        self.sent=[];self.opens=0;self.drop=False;self.drop_seen=asyncio.Event()
        @web.middleware
        async def simulate(request,handler):
            is_frame=request.path.startswith("/v1/audio/frame/")
            if is_frame:self.sent.append((request.match_info["source"],int(request.query["sequence"])))
            elif request.path=="/v1/audio/source":
                if (await request.json()).get("op")=="open":self.opens+=1
            reply=await handler(request)
            if is_frame and self.drop and reply.status==200:
                self.drop=False;self.drop_seen.set()
                # Engine already accepted the block, client receives no ACK
                # inside its real 2-second request budget.
                await asyncio.sleep(2.2)
            return reply
        token="x"*40
        app=create_app(token,self.runtime);app.middlewares.append(simulate)
        self.server=TestServer(app);await self.server.start_server()
        self.session=ClientSession()
        self.engine=EngineClient(self.session,self.server.port,token,physical=True)
        self.engine.workspace_ready=True
        self.ctrl=CaptureController(self.engine,self.sock,self.transport.connect)
    async def asyncTearDown(self):
        await self.ctrl.unload()
        self.transport.close();await self.transport.wait_closed()
        await self.session.close();await self.server.close()
        for p in self.spawned:
            if p.returncode is None:p.kill();await p.wait()
        self.temp.cleanup()
    async def running(self):
        await self.ctrl.request({"op":"start","profile":"dj_usb","consent":True})
        await until(lambda:self.ctrl.phase=="running")
    async def test_real_http_accepted_then_timeout_same_show_source_no_replay(self):
        await self.running()
        source=self.ctrl.source_id
        response=await self.runtime.command({"op":"start","request_id":"review","zone_id":"Music",
           "devices":["synthetic"],"effect":{"kind":"audio_beat","audio_source":source}})
        session=response["sessions"][0]
        self.drop=True
        await self.drop_seen.wait()
        # On loopback the next block may acknowledge before a polling UI
        # can observe the brief degraded phase. The retained recovery receipt
        # proves the intervention even when no transient UI frame was seen.
        await until(lambda:self.ctrl.recoveries==1,timeout=4.5)
        self.assertEqual(self.ctrl.phase,"running")
        self.assertEqual(self.ctrl.source_id,source)
        self.assertEqual(self.engine.browser_audio[2],source)
        self.assertEqual(self.opens,1)
        self.assertEqual(len(self.spawned),1)
        self.assertEqual(len(set(self.sent)),len(self.sent))
        self.assertTrue(all(s==source for s,_ in self.sent))
        self.assertEqual(self.ctrl.last_error,"audio_frame_timeout")
        self.assertEqual(self.ctrl.frames_unconfirmed,1)
        current=self.runtime.manager.snapshot(session["id"])
        self.assertEqual((current.id,current.generation,current.revision,current.phase,current.effect.audio_source),
           (session["id"],session["generation"],session["revision"],Phase.RUNNING,source))
        self.assertEqual(self.lamp.acquires,1)
        self.assertEqual(self.authority.writes,[])
        actual=self.runtime.audio.snapshot()
        self.assertEqual(len(actual),1)
        self.assertEqual(actual[0]["id"],source)
        self.assertEqual(actual[0]["rms"],0.)
        self.assertEqual(self.runtime.audio.signal(source,self.runtime.audio.clock()).beat_pulse,0.)
    async def test_source_disappears_fatal_no_rebind_and_truthful_cleanup(self):
        await self.running()
        source=self.ctrl.source_id
        self.runtime.audio.close(source)
        await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"engine_source_lost")
        self.assertEqual(self.opens,1)
        self.assertEqual(len(self.spawned),1)
        self.assertTrue(self.ctrl.capture_stopped)
        self.assertTrue(self.ctrl.engine_source_closed)
        self.assertIsNone(self.engine.browser_audio)
        self.assertEqual(self.runtime.audio.snapshot(),[])
    async def test_instance_changes_fatal_no_source_open(self):
        await self.running()
        self.runtime.instance_id="new-engine-instance"
        await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"engine_instance_changed")
        self.assertEqual(self.opens,1)
        self.assertEqual(len(self.spawned),1)
        self.assertTrue(self.ctrl.capture_stopped)
        self.assertFalse(self.ctrl.engine_source_closed)
    async def test_http_reason_rate_limit_is_classified_separately(self):
        # Direct real endpoint request with same owned source rapidly after a
        # confirmed frame. Use a known timestamp to exercise precise native
        # rate rejection rather than depend on scheduler sub-10ms timing.
        await self.running()
        source=self.ctrl.source_id
        from engine.lightcadence_engine.audio import FRAME_BYTES
        from test_capture_control import EngineError
        # Stop concurrent producer before constructing independent fixture is
        # unnecessary: actual endpoint uses identical ownership+sequence
        # guard; pause only the synthetic stream via separate source test.
        await self.ctrl.stop()
        response=await self.engine._audio_request("/audio/source",payload={"op":"open","instance_id":self.runtime.instance_id,"name":"fixture","kind":"ha_line_input","clock_mapping":"arrival_only"})
        source=response["source_id"]
        await self.engine._audio_request("/audio/frame/"+source,data=bytes(FRAME_BYTES),params={"instance_id":self.runtime.instance_id,"sequence":"0"})
        self.runtime.audio.sources[source].arrival=self.runtime.audio.clock()+.01
        with self.assertRaisesRegex(EngineError,"audio_frame_rate_limited"):
            await self.engine._audio_request("/audio/frame/"+source,data=bytes(FRAME_BYTES),params={"instance_id":self.runtime.instance_id,"sequence":"1"})
        await self.engine._audio_request("/audio/source",payload={"op":"close","instance_id":self.runtime.instance_id,"source_id":source})

if __name__=="__main__":unittest.main(verbosity=2)
