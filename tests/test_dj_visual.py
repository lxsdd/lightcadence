"""R29 visual gain and smoothly varying actual-spectrum emphasis. No real device I/O."""
import asyncio, json, math, unittest
from aiohttp import ClientSession
from aiohttp.test_utils import TestServer
from engine.lightcadence_engine.effects import decode_effect, Effect, EffectKind, LightTarget, dj_focus
from engine.lightcadence_engine.audio import AudioHub, AudioSignal, FRAME_BYTES, AMBIENT
from engine.lightcadence_engine.sessions import SessionManager, DeviceState, StaleRevision, SessionError
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.server import create_app
from tests import test_physical_api as pf

BASE={'kind':'audio_spectrum','audio_source':'line','brightness':.5}
TUNE={'response_gain':2.5,'base_light':.08,'beat_emphasis':.35,'variation_seconds':0}
ORIG=DeviceState(True,LightTarget(.1,.2,.3,.5))

def effect(tune=None,palette=None):
 return decode_effect({**BASE,'dj_visual':TUNE if tune is None else tune,**({'spectrum_palette':palette} if palette else {})})

class VisualTests(unittest.TestCase):
 def test_weak_signal_dynamic_scale(self):
  base=decode_effect(BASE);new=effect();samples=[]
  for raw in (.0,.02,.1,.2,.3,.4,.7,1.):
   a=base.render(0,.5,(0,raw,0));b=new.render(0,.5,AudioSignal((0,raw,0)))
   self.assertGreaterEqual(b.brightness,a.brightness-1e-12);self.assertLessEqual(b.brightness,.5);samples.append(b.brightness)
  self.assertEqual(samples,sorted(samples));self.assertEqual(samples[0],0)
  a=base.render(0,.5,(0,.2,0));b=new.render(0,.5,AudioSignal((0,.2,0)));self.assertGreater(b.brightness,2*a.brightness)
 def test_measured_beat_not_fabricated_and_ceiling(self):
  target=effect();off=target.render(0,0,AudioSignal((.2,0,0),0));on=target.render(0,0,AudioSignal((.2,0,0),1))
  self.assertGreater(on.brightness,off.brightness);self.assertLessEqual(on.brightness,.5)
  self.assertEqual(target.render(2,0,AudioSignal((0,0,0),1)).brightness,0)
  self.assertEqual(target.render(32,0,AudioSignal((.2,0,0),0)),off)
  for pulse in (True,math.nan,1.1,-.1):
   with self.assertRaises(ValueError):target.render(0,0,AudioSignal((.2,0,0),pulse))
 def test_fade_weight_and_no_amplified_standby(self):
  now=[0.];hub=AudioHub(lambda:now[0]);sid=hub.open('Test','ha_line_input');hub.push(sid,0,bytes(FRAME_BYTES))
  self.assertEqual(hub.signal(sid,0).visual_weight,1);self.assertEqual(hub.signal(sid,.5).visual_weight,.5)
  self.assertEqual(hub.signal(sid,1).visual_weight,0)
  self.assertEqual(hub.signal(sid,1).without_beat().visual_weight,0)
  base=decode_effect(BASE);tuned=effect({**TUNE,'variation_seconds':15})
  for elapsed in (0,15,20,45,300):
   self.assertEqual(tuned.render(elapsed,.5,hub.signal(sid,1)),base.render(elapsed,.5,hub.signal(sid,1)))
   self.assertEqual(tuned.render(elapsed,.5,None),base.render(elapsed,.5,None))
 def test_focus_changes_continuously_and_stays_bounded(self):
  for boundary in (15,30,45,60,75,90):
   left=dj_focus(boundary-1e-5,15);right=dj_focus(boundary+1e-5,15)
   self.assertTrue(all(abs(a-b)<1e-7 for a,b in zip((*left[0],left[1]),(*right[0],right[1]))))
  tuned=effect({**TUNE,'variation_seconds':15})
  for pos in (0,.5,1):
   frames=[tuned.render(t,pos,AudioSignal((.2,.3,.4))) for t in (0,18,33,48,63)]
   self.assertGreater(len(set(frames)),1);self.assertTrue(all(f.brightness<=.5 for f in frames))
  for t in range(0,100):self.assertEqual(tuned.render(t,.5,AudioSignal((0,0,0),1)),LightTarget(0,0,0,0))
 def test_invalid_visual_controls(self):
  for k,v in (('response_gain',True),('response_gain',.9),('response_gain',4.01),('base_light',.3),('beat_emphasis',.7),('variation_seconds',1),('variation_seconds',15.5),('variation_seconds',601),('variation_seconds',True)):
   with self.subTest(k=k,v=v),self.assertRaises(ValueError):effect({**TUNE,k:v})
  with self.assertRaises(ValueError):effect({**TUNE,'extra':1})
  self.assertEqual(effect({**TUNE,'variation_seconds':57}).variation_seconds,57)
  for kind in ('static','audio_beat','layered','timeline'):
   with self.assertRaises(ValueError):decode_effect({**BASE,'kind':kind,'dj_visual':TUNE})
 def test_live_update_same_owner_original_restore_and_generation(self):
  m=SessionManager(lambda:10.);m.audio_provider=lambda *_:AudioSignal((.2,.3,.4));s=m.start('id','Music',{'a':ORIG,'b':ORIG},effect());other=m.start('other','Other',{'c':ORIG},Effect(EffectKind.STATIC));m.render(s.id);old=m.peek_latest('a');
  validate=lambda effect,devices:effect.validate_targets(devices)
  t=m.dj_spectrum_control(s.id,s.revision,'neon_rave',{**TUNE,'response_gain':3.,'variation_seconds':30},validate)
  self.assertEqual(t.id,s.id);self.assertEqual(t.started_at,s.started_at);self.assertEqual(t.devices,s.devices);self.assertEqual(m.owner('a'),s.id);self.assertEqual(m.owner('c'),other.id);self.assertEqual(t.effect.brightness,s.effect.brightness);self.assertEqual(t.effect.audio_source,s.effect.audio_source);self.assertFalse(m.frame_is_current(old));
  with self.assertRaises(StaleRevision):m.dj_spectrum_control(s.id,s.revision,None,TUNE,validate)
  with self.assertRaises(ValueError):m.dj_spectrum_control(t.id,t.revision,None,{**TUNE,'response_gain':20},validate)
  self.assertEqual(m.snapshot(s.id),t)
  with self.assertRaises(SessionError):m.dj_spectrum_control(other.id,other.revision,None,TUNE,validate)
  intents=m.begin_stop(t.id,t.revision);self.assertEqual({x.device_id:x.state for x in intents},{'a':ORIG,'b':ORIG})

class VisualApiTests(unittest.IsolatedAsyncioTestCase):
 async def test_preview_http_instance_revision_and_non_mutating_invalid(self):
  rt=PreviewRuntime();token='x'*40;sid=rt.audio.open('Test','ha_line_input');rt.audio.push(sid,0,bytes(FRAME_BYTES))
  async with TestServer(create_app(token,rt)) as server,ClientSession() as client:
   url=server.make_url('/v1/preview');headers={'Authorization':'Bearer '+token}
   async def call(body,auth=headers):
    async with client.post(url,headers=auth,json=body) as r:return r.status,await r.json()
   status,state=await call({'op':'start','request_id':'show','zone_id':'DJ','devices':['a'],'effect':{**BASE,'audio_source':sid,'dj_visual':TUNE}});self.assertEqual(status,200);s=state['sessions'][0]
   body={'op':'dj_spectrum_control','instance_id':rt.instance_id,'session_id':s['id'],'revision':s['revision'],'palette':'golden_groove','tuning':{**TUNE,'variation_seconds':60}}
   self.assertEqual((await call(body,{}))[0],401);self.assertEqual((await call({**body,'instance_id':'bad'}))[0],409)
   self.assertEqual((await call({**body,'tuning':{**TUNE,'base_light':.8}}))[0],400)
   status,state=await call(body);self.assertEqual(status,200);updated=state['sessions'][0];self.assertEqual(updated['id'],s['id']);self.assertEqual(updated['effect']['spectrum_palette'],'golden_groove');self.assertEqual(updated['effect']['variation_seconds'],60)
   self.assertEqual((await call(body))[0],409)

class VisualPhysicalTests(unittest.IsolatedAsyncioTestCase):
 asyncSetUp=pf.PhysicalApiTests.asyncSetUp
 asyncTearDown=pf.PhysicalApiTests.asyncTearDown
 request=pf.PhysicalApiTests.request
 receive=pf.PhysicalApiTests.receive
 async def test_synthetic_native_transport_same_session_and_restore(self):
  rt=self.runtime;sid=rt.audio.open('Test','ha_line_input');rt.audio.push(sid,0,bytes(FRAME_BYTES));
  start={'op':'start','request_id':'dj','zone_id':'DJ','devices':['lamp'],'effect':{**BASE,'audio_source':sid,'dj_visual':TUNE}}
  pending=asyncio.create_task(self.request(start));message,addr=await self.receive();self.assertEqual(message['method'],'udp_sess_new')
  self.peer.sendto(json.dumps({'id':message['id'],'method':'udp_sess_token','params':{'token':'a'*32}}).encode(),addr)
  code,state=await pending;self.assertEqual(code,200);s=state['sessions'][0];writes=len(self.authority.writes)
  body={'op':'dj_spectrum_control','session_id':s['id'],'revision':s['revision'],'palette':'midnight_galaxy','tuning':{**TUNE,'response_gain':3.5,'variation_seconds':60}}
  code,state=await self.request(body);self.assertEqual(code,200);t=state['sessions'][0];self.assertEqual(t['id'],s['id']);self.assertEqual(t['devices'],s['devices']);self.assertEqual(t['effect']['response_gain'],3.5);self.assertEqual(len(self.authority.writes),writes);self.assertEqual((await self.request(body))[0],409)
  code,state=await self.request({'op':'stop','session_id':t['id'],'revision':t['revision']});self.assertEqual(code,200);self.assertEqual(state['sessions'][0]['phase'],'stopped');self.assertEqual(self.authority.value,pf.ORIGINAL)
