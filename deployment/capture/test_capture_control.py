"""No ALSA device, HA server, lamp, audio file or credentials involved."""
import asyncio
import base64
import importlib
import importlib.util
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch,AsyncMock

import capture_broker as host


# Exercise exact R23 EngineClient admission, ownership and frame handling,
# replacing only its HTTP transport with a local synthetic engine.
SRC=Path(__file__).resolve().parents[2]/"custom_components"/"lightcadence"
pkg=types.ModuleType("review_r23")
pkg.__path__=[str(SRC.resolve())]
sys.modules[pkg.__name__]=pkg
CaptureController=importlib.import_module("review_r23.capture_controller").CaptureController
EngineClient=importlib.import_module("review_r23.client").EngineClient
EngineError=importlib.import_module("review_r23.client").EngineError
SID="9e56bdde-07b8-4893-9bc5-36863168cfc3"
INSTANCE="native_r23"
class FakeEngine(EngineClient):
    def __init__(self):
        # Only the existing EngineClient credential constructor is exercised
        # with a synthetic placeholder. It is never transmitted.
        super().__init__(None,17842,"synthetic_test_value_abcdefghijklmnopqrstuvwxyz",physical=True)
        self.workspace_ready=True
        self.open_calls=0;self.close_calls=0;self.frames=[];self.fail_open=False
        self.fail_frames=False;self.fail_close=False;self.open_gate=None;self.open_started=asyncio.Event()
        self.frame_delay=0
        self.frame_faults=[];self.attempted_frames=[]
        self.expire_on_failure=False;self.recovery_gate=None;self.replace_owner_on_failure=None
        self.recovery_entered=asyncio.Event();self._fault_seen=False
    async def state(self):
        return {"instance_id":INSTANCE}
    async def _audio_request(self,path,*,payload=None,data=None,params=None):
        if path=="/audio/source" and payload["op"]=="open":
            self.open_calls+=1;self.open_started.set()
            if self.open_gate: await self.open_gate.wait()
            if self.fail_open: raise EngineError("audio_unavailable")
            return {"source_id":SID,"sample_rate":48000,"frame_samples":2048,"format":"s16le_mono"}
        if path=="/audio/source" and payload["op"]=="close":
            self.close_calls+=1
            if self.fail_close:raise EngineError("audio_unavailable")
            return {"closed":True}
        if self.fail_frames: raise EngineError("audio_unavailable")
        if self.frame_delay: await asyncio.sleep(self.frame_delay)
        assert path=="/audio/frame/"+SID and len(data)==4096 and data==bytes(4096)
        seq=int(params["sequence"]);self.attempted_frames.append(seq)
        if self.frame_faults:
            fault=self.frame_faults.pop(0)
            if fault:
                self._fault_seen=True
                if self.expire_on_failure:
                    old=self.browser_audio
                    self.browser_audio=(*old[:3],time.monotonic()-5.1)
                if self.replace_owner_on_failure is not None:
                    self.browser_audio=(self.replace_owner_on_failure,*self.browser_audio[1:])
                raise EngineError(fault)
        if self._fault_seen and self.recovery_gate:
            self.recovery_entered.set()
            await self.recovery_gate.wait()
        self.frames.append(seq)
        return {"accepted":True}

def child_argv(mode):
    # Synthetic all-zero PCM, not a real audio source. No protected files.
    if mode=="stall": code="import time;time.sleep(30)"
    elif mode=="fail": code="raise SystemExit(7)"
    else: code="import sys,time\nwhile True:\n sys.stdout.buffer.write(bytes(4096));sys.stdout.buffer.flush();time.sleep(.042666)"
    return [sys.executable,"-u","-c",code]

async def until(check, timeout=5.0):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if check():return
        await asyncio.sleep(.02)
    raise AssertionError("condition not reached")

class MemoryWriter:
    def __init__(self,reader,peer):
        self.reader=reader;self.peer=peer;self.closed=False;self.other=None
    def write(self,data):
        if self.closed or self.other.closed:raise BrokenPipeError()
        self.peer.feed_data(data)
    async def drain(self):
        await asyncio.sleep(0)
    def close(self):
        if not self.closed:
            self.closed=True
            self.reader.feed_eof();self.peer.feed_eof()
    async def wait_closed(self):
        await asyncio.sleep(0)

def duplex():
    a=asyncio.StreamReader(limit=64)
    b=asyncio.StreamReader(limit=65536)
    wa=MemoryWriter(a,b);wb=MemoryWriter(b,a)
    wa.other=wb;wb.other=wa
    return (a,wa),(b,wb)

class MemoryBroker:
    def __init__(self,broker,path):
        self.broker=broker;self.path=str(path);self.tasks=[]
    async def connect(self,path):
        if str(path)!=self.path:raise OSError("missing_review_socket")
        (host_r,host_w),(client_r,client_w)=duplex()
        self.tasks.append(asyncio.create_task(self.broker.handle(host_r,host_w)))
        return client_r,client_w
    def close(self):pass
    async def wait_closed(self):
        await asyncio.gather(*self.tasks,return_exceptions=True)

class Lifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"capture.sock"
        self.spawned=[];self.mode="silent";self.spawn_gate=None
        async def spawn(*args,**kwargs):
            if self.spawn_gate: await self.spawn_gate.wait()
            p=await asyncio.create_subprocess_exec(*args,**kwargs);self.spawned.append(p);return p
        self.broker=host.Broker(lambda:child_argv(self.mode),spawn)
        if os.environ.get("LC_NATIVE_UNIX")=="1":
            self.server=await host.listen(self.path,self.broker)
            self.connect=asyncio.open_unix_connection
        else:
            self.server=MemoryBroker(self.broker,self.path)
            self.connect=self.server.connect
        self.engine=FakeEngine()
        self.ctrl=CaptureController(self.engine,str(self.path),self.connect)
    async def asyncTearDown(self):
        await self.ctrl.unload()
        self.server.close();await self.server.wait_closed()
        for p in self.spawned:
            if p.returncode is None:p.kill();await p.wait()
        self.temp.cleanup()
    async def start(self):
        return await self.ctrl.request({"op":"start","profile":"dj_usb","consent":True})
    async def running(self):
        await self.start()
        await until(lambda:self.ctrl.phase=="running")
    async def test_idle_service_and_ha_restart_never_capture(self):
        self.assertEqual(await self.ctrl.request({"op":"status"}),{
            "phase":"idle","error":None,"profile":"dj_usb","frames_confirmed":0,"skipped":0,
            "source_id":None,"cleanup":"confirmed","capture_stopped":True,"engine_source_closed":True,"broker_state":"idle",
            "frames_unconfirmed":0,"recoveries":0,"last_error":None,"last_attempted_sequence":None})
        await asyncio.sleep(.08)
        self.assertEqual(self.spawned,[])
        new=CaptureController(FakeEngine(),str(self.path),self.connect)
        self.assertEqual(new.status()["phase"],"idle")
        self.assertEqual(self.spawned,[])
    async def test_start_silent_source_and_stop_release_both(self):
        await self.running();await until(lambda:self.ctrl.frames_confirmed>=6)
        self.assertEqual(self.ctrl.skipped,0)
        self.assertEqual(self.engine.frames,list(range(len(self.engine.frames))))
        self.assertEqual(len(self.spawned),1)
        result=await self.ctrl.request({"op":"stop"})
        self.assertEqual(result["phase"],"idle")
        self.assertEqual(result["cleanup"],"confirmed")
        self.assertEqual(self.engine.close_calls,1)
        self.assertIsNone(self.engine.browser_audio)
        self.assertIsNotNone(self.spawned[0].returncode)
        self.assertEqual(self.broker.status(),"IDLE")
    async def test_fresh_same_source_after_transient_never_replay(self):
        await self.running()
        sid=self.ctrl.source_id;before=self.ctrl.frames_confirmed
        self.engine.frame_faults=["audio_ack_unconfirmed"]
        await until(lambda:self.ctrl.recoveries==1)
        self.assertEqual(self.ctrl.phase,"running")
        self.assertEqual(self.ctrl.source_id,sid)
        self.assertEqual(self.engine.browser_audio[2],sid)
        self.assertEqual(self.engine.open_calls,1)
        self.assertEqual(len(self.spawned),1)
        self.assertEqual(self.ctrl.frames_unconfirmed,1)
        self.assertEqual(self.ctrl.last_error,"audio_ack_unconfirmed")
        self.assertIsNone(self.ctrl.error)
        self.assertGreater(self.ctrl.frames_confirmed,before)
        self.assertEqual(sorted(set(self.engine.attempted_frames)),self.engine.attempted_frames)
        self.assertGreaterEqual(self.ctrl.skipped,1)
    async def test_rate_limit_recovery_without_restart(self):
        await self.running()
        self.engine.frame_faults=["audio_frame_rate_limited"]
        await until(lambda:self.ctrl.recoveries==1)
        self.assertEqual(self.ctrl.source_id,SID)
        self.assertEqual(self.engine.open_calls,1)
    async def test_repeated_transient_failure_has_bounded_attempts(self):
        await self.running()
        before=len(self.engine.attempted_frames)
        self.engine.frame_faults=["audio_transport_unconfirmed"]*10
        await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"engine_recovery_exhausted")
        self.assertEqual(self.ctrl.frames_unconfirmed,3)
        self.assertEqual(len(self.engine.attempted_frames)-before,3)
        self.assertEqual(self.engine.open_calls,1)
        self.assertEqual(self.engine.close_calls,1)
        self.assertEqual(self.broker.status(),"IDLE")
    async def test_hard_missing_or_identity_failure_does_not_retry(self):
        await self.running()
        before=len(self.engine.attempted_frames)
        self.engine.frame_faults=["stale_instance"]
        await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"engine_instance_changed")
        self.assertEqual(len(self.engine.attempted_frames)-before,1)
        self.assertEqual(self.engine.open_calls,1)
    async def test_foreign_owner_is_fatal_and_never_closed_or_rebound(self):
        await self.running()
        old=self.engine.browser_audio
        foreign=object()
        self.engine.browser_audio=(foreign,*old[1:])
        before=len(self.engine.attempted_frames)
        await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"engine_source_ownership_lost")
        self.assertEqual(len(self.engine.attempted_frames),before)
        self.assertEqual(self.engine.open_calls,1)
        self.assertEqual(self.engine.close_calls,0)
        self.assertIs(self.engine.browser_audio[0],foreign)
        self.assertFalse(self.ctrl.engine_source_closed)
        self.assertTrue(self.ctrl.capture_stopped)
    async def test_ownership_switch_during_recovery_never_sends_new_block(self):
        await self.running()
        foreign=object()
        self.engine.replace_owner_on_failure=foreign
        before=len(self.engine.attempted_frames)
        self.engine.frame_faults=["audio_ack_unconfirmed"]
        await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"engine_source_ownership_lost")
        self.assertEqual(len(self.engine.attempted_frames)-before,1)
        self.assertEqual(self.engine.open_calls,1)
        self.assertEqual(self.engine.close_calls,0)
        self.assertIs(self.engine.browser_audio[0],foreign)
    async def test_lost_lease_never_reopens_source(self):
        await self.running()
        before=len(self.engine.attempted_frames)
        self.engine.expire_on_failure=True
        self.engine.frame_faults=["audio_ack_unconfirmed"]
        await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"engine_source_lease_expired")
        self.assertEqual(len(self.engine.attempted_frames)-before,1)
        self.assertEqual(self.engine.open_calls,1)
        self.assertIs(self.ctrl.capture_stopped,True)
        self.assertIs(self.ctrl.engine_source_closed,False)
    async def test_stop_during_recovery_ends_process_and_never_resumes(self):
        await self.running()
        self.engine.recovery_gate=asyncio.Event()
        self.engine.frame_faults=["audio_ack_unconfirmed"]
        try:
            await asyncio.wait_for(self.engine.recovery_entered.wait(),3.0)
            self.assertEqual(self.ctrl.phase,"degraded")
            before=len(self.engine.attempted_frames)
            stop=asyncio.create_task(self.ctrl.stop())
            await until(lambda:self.ctrl.phase=="stopping")
            self.engine.recovery_gate.set()
            result=await stop
            self.assertEqual(result["phase"],"idle")
            self.assertEqual(len(self.engine.attempted_frames),before)
            self.assertEqual(self.engine.open_calls,1)
            self.assertEqual(self.broker.status(),"IDLE")
        finally:self.engine.recovery_gate.set()

    async def test_duplicate_start_single_process_and_source(self):
        results=await asyncio.gather(*[self.start() for _ in range(12)])
        await until(lambda:self.ctrl.phase=="running")
        self.assertEqual(self.engine.open_calls,1)
        self.assertEqual(len(self.spawned),1)
        self.assertTrue(all(x["phase"]=="starting" for x in results))
        self.assertEqual((await self.start())["phase"],"running")
    async def test_repeated_stop_safe_and_explicit_restart(self):
        await self.running()
        await asyncio.gather(self.ctrl.stop(),self.ctrl.stop())
        self.assertEqual(self.engine.close_calls,1)
        self.assertEqual(len(self.spawned),1)
        await self.running()
        self.assertEqual(len(self.spawned),2)
        self.assertEqual(self.engine.open_calls,2)
    async def test_browser_status_does_not_own_source(self):
        await self.running()
        # A browser page reload/status query uses same HA backend controller,
        # not a new websocket owner. Only explicit stop/unload closes capture.
        frame=self.ctrl.frames_confirmed
        self.assertEqual((await self.ctrl.request({"op":"status"}))["phase"],"running")
        await until(lambda:self.ctrl.frames_confirmed>frame)
        self.assertEqual(self.engine.open_calls,1)
    async def test_conflicting_existing_R24_or_browser_source_rejected(self):
        other=object()
        await self.engine.browser_audio_command(other,{"op":"open","instance_id":INSTANCE,"kind":"line_input"})
        await self.start();await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(len(self.spawned),0)
        self.assertEqual(self.ctrl.error,"engine_source_unavailable")
        self.assertIs(self.engine.browser_audio[0],other)
        self.assertEqual(self.engine.close_calls,0)
    async def test_stop_during_start_source_open(self):
        self.engine.open_gate=asyncio.Event()
        await self.start();await self.engine.open_started.wait()
        stopping=asyncio.create_task(self.ctrl.stop())
        await until(lambda:self.ctrl.phase=="stopping")
        self.engine.open_gate.set()
        result=await stopping
        self.assertEqual(result["cleanup"],"confirmed")
        self.assertEqual(self.spawned,[])
        self.assertEqual(self.engine.close_calls,1)
    async def test_stop_during_host_spawn(self):
        self.spawn_gate=asyncio.Event()
        await self.start();await until(lambda:self.broker.status()=="BUSY")
        stopping=asyncio.create_task(self.ctrl.stop())
        await until(lambda:self.ctrl.phase=="stopping")
        self.spawn_gate.set()
        result=await stopping
        self.assertEqual(result["phase"],"idle")
        self.assertEqual(result["cleanup"],"confirmed")
        self.assertEqual(len(self.spawned),1)
        self.assertIsNotNone(self.spawned[0].returncode)
    async def test_incomplete_capture_start_closes_owned_engine_source(self):
        self.broker.argv=lambda: ["/nonexistent/ffmpeg"]
        await self.start();await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"capture_start_failed")
        self.assertEqual(self.spawned,[])
        self.assertEqual(self.engine.close_calls,1)
        self.assertEqual(self.broker.status(),"IDLE")
    async def test_capture_eof_stops_source(self):
        self.mode="fail"
        await self.start();await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"capture_eof")
        self.assertEqual(self.engine.close_calls,1)
        self.assertEqual(self.broker.status(),"IDLE")
    async def test_engine_frame_failure_stops_host_capture(self):
        self.engine.fail_frames=True
        await self.start();await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"engine_frame_unconfirmed")
        self.assertEqual(self.engine.close_calls,1)
        self.assertIsNotNone(self.spawned[0].returncode)
        self.assertEqual(self.broker.status(),"IDLE")
    async def test_engine_close_failure_never_claims_full_cleanup(self):
        await self.running()
        self.engine.fail_close=True
        result=await self.ctrl.stop()
        self.assertEqual(result["phase"],"failed")
        self.assertEqual(result["cleanup"],"unconfirmed")
        self.assertIs(result["capture_stopped"],True)
        self.assertIs(result["engine_source_closed"],False)
        self.assertEqual(self.broker.status(),"IDLE")
        self.assertIsNotNone(self.spawned[0].returncode)
    async def test_stalled_child_explicit_stop_works_without_first_pcm(self):
        self.mode="stall"
        await self.start();await until(lambda:len(self.spawned)==1)
        self.assertEqual(self.ctrl.frames_confirmed,0)
        result=await self.ctrl.stop()
        self.assertEqual(result["phase"],"idle")
        self.assertIsNotNone(self.spawned[0].returncode)
    async def test_broker_unavailable_no_capture_engine_closed(self):
        self.ctrl.socket_path=str(self.path)+"missing"
        await self.start();await until(lambda:self.ctrl.phase=="failed")
        self.assertEqual(self.ctrl.error,"capture_broker_unavailable")
        self.assertEqual(self.engine.close_calls,1)
        self.assertEqual(self.spawned,[])
    async def test_broker_busy_never_starts_second_proc(self):
        reader,writer=await self.connect(str(self.path))
        try:
            writer.write(host.START);await writer.drain();self.assertEqual(await reader.readline(),b"OK\n")
            await self.start();await until(lambda:self.ctrl.phase=="failed")
            self.assertEqual(self.ctrl.error,"capture_busy")
            self.assertEqual(len(self.spawned),1)
            self.assertIsNone(self.spawned[0].returncode)
        finally:
            writer.close();await writer.wait_closed()
            await until(lambda:self.broker.status()=="IDLE")
    async def test_ha_unload_stops_and_restart_is_idle(self):
        await self.running()
        result=await self.ctrl.unload()
        self.assertEqual(result["phase"],"idle")
        self.assertEqual(self.broker.status(),"IDLE")
        with self.assertRaises(ValueError):await self.start()
        new=CaptureController(FakeEngine(),str(self.path),self.connect)
        self.assertEqual(new.status()["phase"],"idle")
        await asyncio.sleep(.08);self.assertEqual(len(self.spawned),1)
    async def test_failed_ha_unload_can_restore_admission_but_no_auto_capture(self):
        await self.running();await self.ctrl.unload()
        self.ctrl.restore_admission_after_failed_unload()
        await asyncio.sleep(.08);self.assertEqual(len(self.spawned),1)
        await self.running();self.assertEqual(len(self.spawned),2)
    async def test_protocol_rejects_commands_and_arbitrary_device(self):
        for cmd in (b"LC1 START /dev/snd\n",b"ffmpeg -i anything\n",b"LC1 STOP\n"):
            r,w=await self.connect(str(self.path))
            w.write(cmd);await w.drain();self.assertEqual(await r.readline(),b"DENIED\n")
            w.close();await w.wait_closed()
        for payload in ({"op":"start","profile":"dj_usb","consent":False},
                        {"op":"start","profile":"other","consent":True},
                        {"op":"start","profile":"dj_usb","consent":1},
                        {"op":"start","profile":"dj_usb","consent":True,"argv":["sh"]}):
            with self.assertRaises(ValueError):await self.ctrl.request(payload)
        self.assertEqual(len(self.spawned),0)
    async def test_unavailable_primary_entry(self):
        self.engine.workspace_ready=False
        with self.assertRaises(ValueError):await self.start()
        self.assertEqual(self.spawned,[])
    async def test_slow_engine_drops_stale_backlog(self):
        self.engine.frame_delay=.12
        await self.running();await until(lambda:self.ctrl.frames_confirmed>=8)
        self.assertGreater(self.ctrl.skipped,0)
        self.assertEqual(sorted(set(self.engine.frames)),self.engine.frames)
        self.assertGreater(max(self.engine.frames),len(self.engine.frames))
        await self.ctrl.stop()
    async def test_host_service_shutdown_reaps_capture(self):
        await self.running()
        self.assertTrue(await self.broker.shutdown())
        await until(lambda:self.ctrl.phase=="failed")
        self.assertIsNotNone(self.spawned[0].returncode)
        self.assertEqual(self.broker.status(),"IDLE")
    async def test_wire_disconnection_without_explicit_stop_reaps_process(self):
        r,w=await self.connect(str(self.path))
        w.write(host.START);await w.drain();self.assertEqual(await r.readline(),b"OK\n")
        await r.readexactly(host.PACKET)
        w.close();await w.wait_closed()
        await until(lambda:self.broker.status()=="IDLE")
        self.assertIsNotNone(self.spawned[0].returncode)

class Identity(unittest.TestCase):
    def test_pinned_usb_identity(self):
        row=types.SimpleNamespace(label="USB Audio (ALSA 02-00)",selector="plughw:CARD=CODEC,DEV=0")
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);proc=p/"proc";proc.mkdir();card=proc/"card1";card.mkdir();(card/"id").write_text("CODEC\n")
            sys=p/"sys";sys.mkdir();syscard=sys/"card1";syscard.mkdir()
            usb=p/"1-4";usb.mkdir();(usb/"idVendor").write_text("abcd");(usb/"idProduct").write_text("1234")
            interface=usb/"1-4:1.0";interface.mkdir();(syscard/"device").symlink_to(interface,target_is_directory=True)
            profile=host.ApprovedProfile(row.selector,"abcd","1234","1-4","USB Audio (ALSA 01-00)")
            with patch.object(host.r24,"list_alsa_devices",return_value=[row]),patch.object(host.r24,"alsa_capture_args",return_value=["/usr/bin/ffmpeg","-i",row.selector]) as argv:
                self.assertEqual(profile.argv(proc=proc,sys_sound=sys),["/usr/bin/ffmpeg","-i",row.selector])
                argv.assert_called_once_with("/usr/bin/ffmpeg",[row],row.selector)
                (usb/"idProduct").write_text("9999")
                with self.assertRaisesRegex(ValueError,"approved_usb_changed"):profile.argv(proc=proc,sys_sound=sys)

if __name__=="__main__":unittest.main(verbosity=2)
