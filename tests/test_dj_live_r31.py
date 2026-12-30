"""R31 actual session/render and native synthetic runtime contracts."""
import asyncio,unittest,math
from aiohttp import ClientSession
from aiohttp.test_utils import TestServer
from engine.lightcadence_engine.sessions import SessionManager,DeviceState,SessionError,StaleRevision,Phase
from engine.lightcadence_engine.effects import Effect,EffectKind,LightTarget,decode_effect,SpectrumPaletteEffect
from engine.lightcadence_engine.audio import AudioSignal,FRAME_BYTES
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.server import create_app
from tests import test_dj_membership_r28 as fixture
ORIG=DeviceState(True,LightTarget(.1,.2,.3,.5));TUNE={'response_gain':2.5,'base_light':.08,'beat_emphasis':.35,'variation_seconds':0}
class Core(unittest.TestCase):
 def test_initial_ceiling_and_absolute_live_intensity_on_pulse(self):
  m=SessionManager(lambda:10.);m.audio_provider=lambda *_:AudioSignal((.2,.3,.4),1.);e=Effect(EffectKind.AUDIO_BEAT,audio_source='line',brightness=.5,color=(1,0,0));s=m.start('id','DJ',{'a':ORIG,'b':ORIG},e);m.render(s.id);old=m.peek_latest('a');self.assertEqual(old.target.brightness,.5);self.assertEqual(m.mix_state(s.id)['master'],1.)
  s=m.mix_control(s.id,s.revision,'master',.4);m.render(s.id);self.assertEqual(m.peek_latest('a').target.brightness,.2)
  t=m.dj_intensity(s.id,s.revision,.8,lambda e,ds:e.validate_targets(ds));m.render(t.id);self.assertEqual(m.peek_latest('a').target.brightness,.8);self.assertEqual(t.started_at,s.started_at);self.assertEqual(t.devices,s.devices);self.assertEqual(m.mix_state(t.id)['master'],1.);self.assertFalse(m.frame_is_current(old));self.assertEqual(m.owner('a'),s.id)
  self.assertEqual({i.device_id:i.state for i in m.begin_stop(t.id,t.revision)},{'a':ORIG,'b':ORIG})
 def test_plain_spectrum_promotion_only_explicit_same_session(self):
  m=SessionManager(lambda:10.);m.audio_provider=lambda *_:AudioSignal((.2,.3,.4),.6);e=Effect(EffectKind.AUDIO_SPECTRUM,audio_source='line',brightness=.5);s=m.start('s','DJ',{'a':ORIG},e);m.render(s.id);before=m.peek_latest('a');t=m.dj_spectrum_control(s.id,s.revision,'neon_rave',TUNE,lambda effect,ds:effect.validate_targets(ds));self.assertIsInstance(t.effect,SpectrumPaletteEffect);self.assertIs(type(e),Effect);self.assertEqual(t.id,s.id);self.assertEqual(t.started_at,s.started_at);m.render(t.id);self.assertNotEqual(m.peek_latest('a').target,before.target);self.assertEqual(t.effect.brightness,.5)
  p=m.dj_intensity(t.id,t.revision,.7,lambda e,ds:e.validate_targets(ds));self.assertEqual(p.effect.spectrum_palette,'neon_rave');self.assertEqual(p.effect.response_gain,2.5);self.assertEqual(p.effect.brightness,.7)
 def test_invalid_non_dj_stale_and_noop(self):
  m=SessionManager(lambda:10.);v=lambda e,ds:e.validate_targets(ds);s=m.start('s','DJ',{'a':ORIG},Effect(EffectKind.AUDIO_BEAT,audio_source='line'));other=m.start('o','Other',{'b':ORIG},Effect(EffectKind.STATIC))
  for val in (True,math.nan,-.1,1.1,'1'):
   with self.assertRaises(SessionError):m.dj_intensity(s.id,s.revision,val,v)
  with self.assertRaises(SessionError):m.dj_intensity(other.id,other.revision,.5,v)
  with self.assertRaises(StaleRevision):m.dj_intensity(s.id,s.revision-1,.5,v)
  self.assertEqual(m.dj_intensity(s.id,s.revision,1,v),s)
  m.begin_stop(s.id,s.revision)
  with self.assertRaises(SessionError):m.dj_intensity(s.id,m.snapshot(s.id).revision,.5,v)
class Physical(unittest.IsolatedAsyncioTestCase):
 asyncSetUp=fixture.Membership.asyncSetUp
 asyncTearDown=fixture.Membership.asyncTearDown
 start=fixture.Membership.start
 async def test_terminal_member_fenced_before_update_other_healthy_receives_new_frame(self):
  s=await self.start(('a','b'));a,b=self.transports['a'],self.transports['b'];old_count=len(a.frames);old_records=dict(self.journal.records);a.dead=True;self.clock[0]+=.2
  state=await self.runtime.command(dict(op='dj_beat_color',session_id=s.id,revision=s.revision,color=[0,1,1]));cur=self.manager.snapshot(s.id);await self.physical.output.drain();self.assertEqual(state['sessions'][0]['dj_blocked_devices'],['a']);self.assertEqual(self.physical.output._terminal_owners['a'],s.id);self.assertEqual(len(a.frames),old_count);self.assertEqual(b.frames[-1].target.green,1);self.assertEqual(b.frames[-1].target.blue,1)
  # Even if the adapter later stops reporting the terminal condition, old ownership fence remains.
  a.dead=False;self.clock[0]+=.2;state=await self.runtime.command(dict(op='dj_intensity',session_id=s.id,revision=cur.revision,brightness=.7));await self.physical.output.drain();cur=self.manager.snapshot(s.id);self.assertEqual(len(a.frames),old_count);self.assertEqual(state['sessions'][0]['dj_blocked_devices'],['a']);self.assertEqual(b.frames[-1].target.brightness,.7*.08);self.assertEqual(self.journal.records,old_records);self.assertEqual(a.acquires,1);self.assertEqual(b.acquires,1)
  await self.runtime.command(dict(op='stop',session_id=s.id,revision=cur.revision));self.assertEqual(self.manager.snapshot(s.id).phase,Phase.STOPPED);self.assertEqual(self.journal.records,{})
 async def test_all_terminal_refuses_and_preserves_state(self):
  s=await self.start(('a','b'));self.transports['a'].dead=True;self.transports['b'].dead=True
  for payload in (dict(op='dj_beat_color',color=[0,1,1]),dict(op='dj_intensity',brightness=.2)):
   with self.assertRaises(ValueError):await self.runtime.command(dict(session_id=s.id,revision=s.revision,**payload))
  self.assertEqual(self.manager.snapshot(s.id),s);self.assertEqual(set(self.journal.records),{'a','b'})
 async def test_http_absolute_brightness_and_spectrum_palette_next_targets(self):
  s=await self.start(('a',),kind='audio_spectrum');self.manager.audio_provider=lambda *_:AudioSignal((.2,.3,.4),1.);token='x'*40
  async with TestServer(create_app(token,self.runtime)) as server,ClientSession() as client:
   url=server.make_url('/v1/physical');headers={'Authorization':'Bearer '+token};base={'instance_id':self.runtime.instance_id,'session_id':s.id,'revision':s.revision}
   async def call(body,auth=headers):
    async with client.post(url,headers=auth,json=body) as res:return res.status,await res.json()
   body={**base,'op':'dj_intensity','brightness':.75};self.assertEqual((await call(body,{}))[0],401);self.assertEqual((await call({**body,'instance_id':'bad'}))[0],409)
   code,state=await call(body);self.assertEqual(code,200);cur=state['sessions'][0];self.assertEqual(cur['effect']['brightness'],.75);self.assertEqual(cur['mix']['master'],1.);self.assertEqual(cur['id'],s.id);self.assertEqual((await call(body))[0],409);before=state['targets']['a']['target']
   code,state=await call({**base,'revision':cur['revision'],'op':'dj_spectrum_control','palette':'neon_rave','tuning':TUNE});self.assertEqual(code,200);self.assertNotEqual(state['targets']['a']['target'],before);self.assertEqual(state['sessions'][0]['effect']['brightness'],.75)
if __name__=='__main__':unittest.main(verbosity=2)
