"""Synthetic state/transport tests of real PhysicalRuntime / durable journal / render path."""
import asyncio,tempfile,unittest
from pathlib import Path
from dataclasses import replace
from aiohttp import ClientSession
from aiohttp.test_utils import TestServer
from engine.lightcadence_engine.audio import FRAME_BYTES
from engine.lightcadence_engine.effects import LightTarget
from engine.lightcadence_engine.enrollment import ChromaProfile,Observation
from engine.lightcadence_engine.recovery import RecoveryJournal
from engine.lightcadence_engine.runtime import PhysicalRuntime
from engine.lightcadence_engine.server import create_app
from engine.lightcadence_engine.sessions import DeviceState,Conflict,SessionError,StaleRevision,Phase
A=DeviceState(True,LightTarget(.1,.2,.3,.5));B=DeviceState(True,LightTarget(.3,.2,.1,.7));C=DeviceState(False,LightTarget(.5,.2,.1,.4));CHANGED=DeviceState(True,LightTarget(1,0,0,.8))
class Authority:
    def __init__(self):self.states={'a':A,'b':B,'c':C,'d':A,'white':A};self.reads=[];self.writes=[];self.gates={};self.entered=asyncio.Event();self.fail=set()
    async def read(self,p):
        d=p.device_id;self.reads.append(d)
        if d in self.gates:self.entered.set();await self.gates[d].wait()
        if d in self.fail:raise OSError('synthetic read refusal')
        return Observation(d,p.ha_registry_id,p.model,p.firmware,p.snapshot_mode(self.states[d]),self.states[d])
    async def write(self,p,state):self.writes.append((p.device_id,state));self.states[p.device_id]=state;return True
class Transport:
    def __init__(self,p):self.id=p.device_id;self.acquires=0;self.closes=0;self.frames=[];self.fail=False;self.dead=False;self.gate=None;self.entered=asyncio.Event();self.close_fail=False
    async def acquire(self,*args,**kwargs):
        self.acquires+=1;self.entered.set()
        if self.gate is not None:await self.gate.wait()
        if self.fail:raise OSError('synthetic acquire refusal')
    def close(self):
        self.closes+=1
        if self.close_fail:raise OSError('synthetic close refusal')
    async def send_frame(self,frame):self.frames.append(frame);return True
    async def maintain(self):pass
    def terminal_failure(self):return self.dead
    def maintenance_deadline(self):return None
class Membership(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.clock=[10.];self.authority=Authority();self.transports={}
        p=ChromaProfile('a','ha-a','synthetic','test','127.0.0.1',.1)
        profiles=[replace(p,device_id=d,ha_registry_id='ha-'+d,host=f'127.0.0.{i+1}') for i,d in enumerate('abcd')]
        profiles.append(replace(p,device_id='white',ha_registry_id='ha-white',host='127.0.0.5',transport='yeelight_tcp',interval=1.,white_kelvin=3000,ct_min_kelvin=2700,ct_max_kelvin=6500))
        self.journal=RecoveryJournal(Path(self.directory.name),{p.device_id:'binding-'+p.device_id for p in profiles})
        def factory(profile,clock):
            t=Transport(profile);self.transports[profile.device_id]=t;return t
        self.runtime=PhysicalRuntime(profiles,self.authority,clock=lambda:self.clock[0],enabled=True,journal=self.journal,transport_factory=factory)
        self.source=self.runtime.audio.open('Fixture');self.runtime.audio.push(self.source,0,bytes(FRAME_BYTES))
        self.physical=self.runtime.physical;self.manager=self.runtime.manager
    async def asyncTearDown(self):
        for t in self.transports.values():t.close_fail=False
        await self.runtime.close()
    async def start(self,devices=('a',),kind='audio_beat',zone='Musik · Direktauswahl',rid='start'):
        state=await self.runtime.command(dict(op='start',request_id=rid,zone_id=zone,devices=list(devices),effect=dict(kind=kind,audio_source=self.source),stop_policy='restore'))
        await self.physical.output.drain()
        return self.manager.snapshot(next(r['id'] for r in state['sessions'] if tuple(r['devices'])==devices))
    def command(self,s,devices,rid='edit',action='add',**overrides):
        return dict(op='dj_members',request_id=rid,session_id=s.id,revision=s.revision,audio_source=self.source,devices=list(devices),action=action,**overrides)
    async def edit(self,s,devices,rid='edit',action='add'):
        return await self.runtime.command(self.command(s,devices,rid,action))
    async def test_same_live_show_add_and_restore(self):
        s=await self.start();await self.runtime.command(dict(op='mix_control',session_id=s.id,revision=s.revision,action='master',value=.37));s=self.manager.snapshot(s.id)
        old_records=dict(self.journal.records);old_pos=dict(self.manager._get(s.id).positions);self.authority.reads.clear();self.clock[0]+=.05
        state=await self.edit(s,('b','c'));cur=self.manager.snapshot(s.id)
        self.assertEqual((cur.id,cur.generation,cur.started_at,cur.effect),(s.id,s.generation,s.started_at,s.effect));self.assertEqual(cur.revision,s.revision+1)
        self.assertEqual(cur.devices,('a','b','c'));self.assertEqual(self.manager.mix_state(s.id)['master'],.37)
        self.assertEqual(self.manager._get(s.id).positions['a'],old_pos['a']);self.assertEqual(self.authority.reads,['b','c']);self.assertEqual(self.transports['a'].acquires,1)
        self.assertEqual(self.journal.records['a'],old_records['a']);self.assertEqual(set(self.journal.records),{'a','b','c'});self.assertEqual(len(state['sessions']),1);self.assertTrue(state['sessions'][0]['dj_members_editable'])
        await self.physical.output.drain();self.assertTrue(all(self.transports[d].frames for d in 'bc'));self.assertTrue(all(f.session_id==s.id for d in 'abc' for f in self.transports[d].frames))
        self.authority.states.update(a=CHANGED,b=CHANGED,c=CHANGED)
        done=await self.runtime.command(dict(op='stop',session_id=s.id,revision=cur.revision));self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPED);self.assertEqual(self.journal.records,{})
        self.assertEqual({d:self.authority.states[d] for d in 'abc'},dict(a=A,b=B,c=C))
    async def test_combined_palette_motion_tuning_and_attach_same_show(self):
        tune={'response_gain':2.5,'base_light':.08,'beat_emphasis':.35,'variation_seconds':60,'motion_style':'scanner','motion_period':4.}
        state=await self.runtime.command(dict(op='start',request_id='combined',zone_id='Musik · Direktauswahl',devices=['a'],effect=dict(kind='audio_spectrum',audio_source=self.source,spectrum_palette='neon_rave',dj_visual=tune),stop_policy='restore'))
        s=self.manager.snapshot(state['sessions'][0]['id']); old_body=self.command(s,('b',));await self.runtime.command(old_body);s2=self.manager.snapshot(s.id)
        changed=await self.runtime.command(dict(op='dj_spectrum_control',session_id=s.id,revision=s2.revision,palette='golden_groove',tuning={**tune,'motion_style':'beat_glow','response_gain':3.5}));s3=self.manager.snapshot(s.id)
        self.assertEqual((s3.id,s3.started_at,s3.devices),(s.id,s.started_at,('a','b')));self.assertEqual(s3.effect.spectrum_palette,'golden_groove');self.assertEqual(s3.effect.response_gain,3.5);self.assertTrue(changed['sessions'][0]['dj_members_editable']);self.assertEqual(self.transports['a'].acquires,1)
        with self.assertRaises(StaleRevision):await self.runtime.command(self.command(s2,('c',),'stale'))
        await self.edit(s3,('c',),'new');s4=self.manager.snapshot(s.id);self.assertEqual(s4.devices,('a','b','c'));self.assertEqual(s4.effect,s3.effect);self.assertEqual(self.transports['a'].acquires,1);self.assertEqual(self.transports['b'].acquires,1)
        await self.runtime.command(dict(op='stop',session_id=s.id,revision=s4.revision));self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPED);self.assertEqual(self.journal.records,{})
    async def test_spectrum_existing_render_position_unchanged(self):
        s=await self.start(('a','b'),kind='audio_spectrum');before=dict(self.manager._get(s.id).positions);compact=self.manager._get(s.id).compact_bands
        await self.edit(s,('c',));cur=self.manager._get(s.id);self.assertEqual({d:cur.positions[d] for d in before},before);self.assertEqual(cur.compact_bands,compact)
    async def test_r34_existing_terminal_member_does_not_block_healthy_room(self):
        s=await self.start(('a','b'),kind='audio_spectrum')
        old_records=dict(self.journal.records);oldframes=len(self.transports['a'].frames)
        self.transports['a'].dead=True;self.authority.reads.clear()
        await self.edit(s,('c','d'),'healthy-room');cur=self.manager.snapshot(s.id)
        await self.physical.output.drain()
        self.assertEqual((cur.id,cur.generation,cur.started_at,cur.effect),(s.id,s.generation,s.started_at,s.effect))
        self.assertEqual(cur.devices,('a','b','c','d'));self.assertEqual(self.authority.reads,['c','d'])
        self.assertEqual(self.journal.records['a'],old_records['a']);self.assertEqual(self.transports['a'].acquires,1)
        self.assertEqual(self.transports['a'].closes,0);self.assertEqual(len(self.transports['a'].frames),oldframes)
        self.assertTrue(self.physical.output.metrics()['a']['terminal_fenced'])
        self.assertTrue(self.transports['c'].frames and self.transports['d'].frames)
    async def test_r34_existing_member_fails_during_room_admission(self):
        s=await self.start(('a','b'));self.transports['c'].gate=asyncio.Event()
        task=asyncio.create_task(self.edit(s,('c',),'new-room'));await self.transports['c'].entered.wait()
        self.transports['a'].dead=True;self.transports['c'].gate.set();await task
        await self.physical.output.drain();cur=self.manager.snapshot(s.id)
        self.assertEqual(cur.devices,('a','b','c'));self.assertEqual(cur.id,s.id)
        self.assertTrue(self.physical.output.metrics()['a']['terminal_fenced']);self.assertTrue(self.transports['c'].frames)
    async def test_r34_new_terminal_member_remains_rejected(self):
        s=await self.start(('a','b'));self.transports['a'].dead=True;self.transports['c'].dead=True
        with self.assertRaises(SessionError):await self.edit(s,('c','d'),'unsafe')
        self.assertEqual(self.manager.snapshot(s.id),s);self.assertEqual(set(self.journal.records),{'a','b'})
        self.assertIsNone(self.manager.owner('c'));self.assertFalse(self.transports['c'].frames)
        self.assertTrue(self.physical.output.metrics()['a']['terminal_fenced'])
    async def test_r34_membership_admission_diagnostic_crosses_http_bridge(self):
        import importlib,sys,types,json
        path=Path(__file__).resolve().parents[1]/"custom_components"/"lightcadence"
        pkg=types.ModuleType("r34_member_review");pkg.__path__=[str(path)];sys.modules[pkg.__name__]=pkg
        module=importlib.import_module("r34_member_review.client")
        s=await self.start();self.authority.fail.add('c');token='x'*40
        async with TestServer(create_app(token,self.runtime)) as server,ClientSession() as session:
            client=module.EngineClient(session,server.port,token,physical=True);client.workspace_ready=True
            body={**self.command(s,('b','c'),'room-refused'),'instance_id':self.runtime.instance_id}
            with self.assertRaises(module.EngineError) as err:await client.physical_command(body)
            self.assertEqual(err.exception.code,"admission_refused")
            self.assertEqual(json.loads(err.exception.diagnostic),{"admission_failures":[{"participant":1,"phase":"state_read","reason":"io_unavailable"}]})
            self.assertEqual(self.manager.snapshot(s.id),s)
        body={"error":"transport_unavailable","admission_failures":[{"device_id":"c","phase":"state_read","reason":"io_unavailable"}]}
        self.assertIsNone(module.admission_message(body,{"op":"dj_members","action":"remove","devices":["c"]}))
        self.assertIsNone(module.admission_message(body,{"op":"dj_members","action":"add","devices":["b"]}))
        self.assertIsNone(module.admission_message({"error":"transport_unavailable","admission_failures":[{"device_id":"c","phase":"state_read","reason":"secret peer text"}]},{"op":"dj_members","action":"add","devices":["c"]}))
        class ObserveTimeout:
            def request(self,*args,**kwargs):self.timeout=kwargs["timeout"].total;raise ValueError("synthetic refusal")
        fake=ObserveTimeout();client=module.EngineClient(fake,17842,token,physical=True);client.workspace_ready=True
        for command,expected in [("add",10),("remove",5)]:
            with self.assertRaises(module.EngineError):await client.physical_command({"op":"dj_members","action":command})
            self.assertEqual(fake.timeout,expected)
    async def test_duplicate_no_additional_acquisitions_or_reads(self):
        s=await self.start();body=self.command(s,('b',));await self.runtime.command(body);reads=list(self.authority.reads);await self.runtime.command(body)
        self.assertEqual(self.authority.reads,reads);self.assertEqual(self.transports['b'].acquires,1)
        with self.assertRaises(SessionError):await self.runtime.command({**body,'devices':['c']})
    async def test_conflict_stale_source_white_and_last_removal(self):
        s=await self.start();other=await self.start(('b',),zone='Other',rid='other');self.authority.reads.clear()
        for body,err in [(self.command(s,('b',)),Conflict),(self.command(s,('c',))|{'revision':0},StaleRevision),(self.command(s,('c',))|{'audio_source':'wrong'},SessionError),(self.command(s,('white',)),SessionError),(self.command(s,('a',),action='remove'),ValueError)]:
            with self.assertRaises(err):await self.runtime.command(body)
        self.assertEqual(self.authority.reads,[]);self.assertEqual(self.manager.snapshot(s.id),s);self.assertEqual(self.manager.snapshot(other.id),other)
    async def test_read_failure_rolls_back_no_new_acquisition(self):
        s=await self.start();self.authority.fail.add('c')
        with self.assertRaises(OSError):await self.edit(s,('b','c'))
        self.assertEqual(self.manager.snapshot(s.id),s);self.assertEqual(set(self.journal.records),{'a'});self.assertEqual(self.transports['b'].acquires,0);self.assertEqual(self.physical._reserved,set())
    async def test_acquire_failure_releases_only_new_and_rollback(self):
        s=await self.start();self.transports['c'].fail=True
        with self.assertRaises(OSError):await self.edit(s,('b','c'))
        self.assertEqual(self.manager.snapshot(s.id),s);self.assertEqual(set(self.journal.records),{'a'});self.assertEqual(self.transports['a'].closes,0);self.assertEqual(self.transports['b'].closes,1);self.assertEqual(self.transports['c'].closes,1);self.assertEqual(self.physical._reserved,set());self.assertEqual(self.transports['b'].frames,[])
    async def test_stop_race_during_new_acquire(self):
        s=await self.start();self.transports['b'].gate=asyncio.Event();task=asyncio.create_task(self.edit(s,('b',)));await self.transports['b'].entered.wait()
        self.assertEqual(set(self.journal.records),{'a','b'});await self.runtime.command(dict(op='stop',session_id=s.id,revision=s.revision));self.transports['b'].gate.set()
        with self.assertRaises(StaleRevision):await task
        self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPED);self.assertEqual(self.journal.records,{});self.assertEqual(self.transports['b'].closes,1);self.assertIsNone(self.manager.owner('b'));self.assertEqual(self.transports['b'].frames,[])
    async def test_source_loss_during_capture(self):
        s=await self.start();self.authority.gates['b']=asyncio.Event();task=asyncio.create_task(self.edit(s,('b',)));await self.authority.entered.wait();self.clock[0]+=10;self.authority.gates['b'].set()
        with self.assertRaises(ValueError):await task
        self.assertEqual(self.manager.snapshot(s.id),s);self.assertEqual(self.transports['b'].acquires,0);self.assertEqual(set(self.journal.records),{'a'})
    async def test_remove_room_restore_and_rejoin_fresh_snapshot(self):
        s=await self.start(('a','b','c'));self.authority.states.update(b=CHANGED,c=CHANGED);writes=list(self.authority.writes)
        await self.edit(s,('b','c'),'remove','remove');cur=self.manager.snapshot(s.id);self.assertEqual(cur.devices,('a',));self.assertEqual(cur.detached,('b','c'));self.assertEqual(self.authority.writes,writes+[('b',B),('c',C)]);self.assertEqual(set(self.journal.records),{'a'});self.assertEqual(self.manager.owner('b'),None);self.assertEqual(self.manager.owner('c'),None)
        await self.edit(cur,('b',),'rejoin');cur=self.manager.snapshot(s.id);self.assertEqual(cur.devices,('a','b'));self.assertEqual(cur.detached,('c',));self.authority.states['b']=B
        await self.runtime.command(dict(op='stop',session_id=s.id,revision=cur.revision));self.assertEqual(self.authority.states['b'],B);self.assertEqual(self.authority.states['c'],C)
    async def test_remove_cleanup_failure_blocks_failed_lamp_and_partial_truth(self):
        s=await self.start(('a','b','c'));self.transports['c'].close_fail=True
        with self.assertRaises(OSError):await self.edit(s,('b','c'),'remove','remove')
        self.assertEqual(self.manager.snapshot(s.id).devices,('a','c'));self.assertIsNone(self.manager.owner('b'));self.assertEqual(self.manager.owner('c'),s.id);self.assertEqual(set(self.journal.records),{'a','c'});self.assertEqual(self.physical.output._handover,set());self.assertIn('c',self.physical.output._terminal_owners)
    async def test_inflight_reservation_prevents_manual_or_start(self):
        s=await self.start();self.transports['b'].gate=asyncio.Event();task=asyncio.create_task(self.edit(s,('b',)));await self.transports['b'].entered.wait()
        with self.assertRaises(Conflict):await self.start(('b',),rid='collision')
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        self.assertEqual(self.manager.snapshot(s.id),s);self.assertEqual(set(self.journal.records),{'a'});self.assertEqual(self.physical._reserved,set())
    async def test_http_instance_revision_and_actual_route(self):
        s=await self.start();token='x'*40
        async with TestServer(create_app(token,self.runtime)) as server,ClientSession() as client:
            h={'Authorization':'Bearer '+token};url=server.make_url('/v1/physical');body=self.command(s,('b',));body['instance_id']='wrong'
            async with client.post(url,headers=h,json=body) as res:self.assertEqual(res.status,409)
            body['instance_id']=self.runtime.instance_id
            async with client.post(url,json=body) as res:self.assertEqual(res.status,401)
            async with client.post(url,headers=h,json=body) as res:
                self.assertEqual(res.status,200);state=await res.json();self.assertEqual(state['sessions'][0]['devices'],['a','b'])
            async with client.post(url,headers=h,json=body) as res:self.assertEqual(res.status,200)
        self.assertEqual(self.transports['b'].acquires,1)
if __name__=='__main__':unittest.main(verbosity=2)
