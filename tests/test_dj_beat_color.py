import asyncio,json,unittest,math
from engine.lightcadence_engine.effects import Effect,EffectKind,LightTarget
from engine.lightcadence_engine.audio import AudioSignal,FRAME_BYTES
from engine.lightcadence_engine.sessions import SessionManager,DeviceState,StaleRevision,SessionError
from tests import test_physical_api as pf
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.server import create_app
from aiohttp import ClientSession
from aiohttp.test_utils import TestServer
ORIGINAL=DeviceState(True,LightTarget(.1,.2,.3,.5))
class BeatColorTests(unittest.TestCase):
 def test_live_color_revision_same_session_and_restore(self):
  m=SessionManager(lambda:10.);m.audio_provider=lambda *_:AudioSignal((.2,.3,.4),1.);e=Effect(EffectKind.AUDIO_BEAT,audio_source='line',brightness=.5,color=(.45,.02,.9));s=m.start('id','Musik · Direktauswahl',{'a':ORIGINAL,'b':ORIGINAL},e);m.render(s.id);old=m.peek_latest('a');validate=lambda e,ds:e.validate_targets(ds)
  t=m.dj_beat_color(s.id,s.revision,[0,1,1],validate);self.assertEqual(t.id,s.id);self.assertEqual(t.started_at,s.started_at);self.assertEqual(t.devices,s.devices);self.assertEqual(t.effect.audio_source,s.effect.audio_source);self.assertEqual(t.effect.brightness,s.effect.brightness);self.assertFalse(m.frame_is_current(old));m.render(t.id);self.assertEqual(m.peek_latest('a').target,LightTarget(0,1,1,.5));self.assertEqual(m.owner('a'),s.id)
  with self.assertRaises(StaleRevision):m.dj_beat_color(s.id,s.revision,[1,0,0],validate)
  for color in ([0,0,0],[1,1,2],[True,0,1],[math.nan,0,1],'cyan',[1,1]):
   with self.assertRaises(SessionError):m.dj_beat_color(t.id,t.revision,color,validate)
  self.assertEqual(m.snapshot(t.id),t);intents=m.begin_stop(t.id,t.revision);self.assertEqual({i.device_id:i.state for i in intents},{'a':ORIGINAL,'b':ORIGINAL})
 def test_nonbeat_and_stop_reject(self):
  m=SessionManager(lambda:10.);s=m.start('s','Other',{'a':ORIGINAL},Effect(EffectKind.STATIC));validate=lambda e,ds:e.validate_targets(ds)
  with self.assertRaises(SessionError):m.dj_beat_color(s.id,s.revision,[1,0,0],validate)
  m.begin_stop(s.id,s.revision)
  with self.assertRaises(SessionError):m.dj_beat_color(s.id,m.snapshot(s.id).revision,[1,0,0],validate)
class BeatColorApiTests(unittest.IsolatedAsyncioTestCase):
 async def test_preview_http_validation(self):
  rt=PreviewRuntime();token='x'*40;sid=rt.audio.open('Test','ha_line_input');rt.audio.push(sid,0,bytes(FRAME_BYTES))
  async with TestServer(create_app(token,rt)) as server,ClientSession() as client:
   url=server.make_url('/v1/preview');headers={'Authorization':'Bearer '+token}
   async def call(body,auth=headers):
    async with client.post(url,headers=auth,json=body) as r:return r.status,await r.json()
   code,state=await call({'op':'start','request_id':'show','zone_id':'DJ','devices':['a'],'effect':{'kind':'audio_beat','audio_source':sid,'brightness':.5}});self.assertEqual(code,200);s=state['sessions'][0];body={'op':'dj_beat_color','instance_id':rt.instance_id,'session_id':s['id'],'revision':s['revision'],'color':[0,1,1]}
   self.assertEqual((await call(body,{}))[0],401);self.assertEqual((await call({**body,'instance_id':'old'}))[0],409);self.assertEqual((await call({**body,'color':[0,0,0]}))[0],400)
   code,state=await call(body);self.assertEqual(code,200);self.assertEqual(state['sessions'][0]['effect']['color'],[0,1,1]);self.assertEqual(state['sessions'][0]['id'],s['id']);self.assertEqual((await call(body))[0],409)
class BeatColorPhysicalTests(unittest.IsolatedAsyncioTestCase):
 asyncSetUp=pf.PhysicalApiTests.asyncSetUp
 asyncTearDown=pf.PhysicalApiTests.asyncTearDown
 request=pf.PhysicalApiTests.request
 receive=pf.PhysicalApiTests.receive
 async def test_same_synthetic_native_transport_and_confirmed_restore(self):
  rt=self.runtime;sid=rt.audio.open('Test','ha_line_input');rt.audio.push(sid,0,bytes(FRAME_BYTES));start={'op':'start','request_id':'dj','zone_id':'DJ','devices':['lamp'],'effect':{'kind':'audio_beat','audio_source':sid,'brightness':.5}}
  pending=asyncio.create_task(self.request(start));message,addr=await self.receive();self.assertEqual(message['method'],'udp_sess_new');self.peer.sendto(json.dumps({'id':message['id'],'method':'udp_sess_token','params':{'token':'a'*32}}).encode(),addr)
  code,state=await pending;self.assertEqual(code,200);s=state['sessions'][0];writes=len(self.authority.writes);body={'op':'dj_beat_color','session_id':s['id'],'revision':s['revision'],'color':[1,0,.4]};code,state=await self.request(body);self.assertEqual(code,200);t=state['sessions'][0];self.assertEqual(t['id'],s['id']);self.assertEqual(t['effect']['color'],[1,0,.4]);self.assertEqual(t['devices'],s['devices']);self.assertEqual(len(self.authority.writes),writes);self.assertEqual((await self.request(body))[0],409);code,state=await self.request({'op':'stop','session_id':t['id'],'revision':t['revision']});self.assertEqual(code,200);self.assertEqual(state['sessions'][0]['phase'],'stopped');self.assertEqual(self.authority.value,pf.ORIGINAL)
