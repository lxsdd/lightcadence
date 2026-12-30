import unittest
from engine.lightcadence_engine.audio import AudioSignal
from engine.lightcadence_engine.effects import decode_effect,LightTarget,dj_focus
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.audio import FRAME_BYTES
BASE={'kind':'audio_spectrum','audio_source':'a','brightness':.5}
TUNE={'response_gain':2.5,'base_light':.08,'beat_emphasis':.35,'variation_seconds':0}
COLORS=[[1.,0.,0.],[0.,.4,1.],[.2,1.,0.]]
class MotionTests(unittest.TestCase):
 def test_custom_independent_measured_bands(self):
  e=decode_effect({**BASE,'spectrum_palette':'custom','dj_visual':{**TUNE,'custom_colors':COLORS}})
  for i,pos in enumerate((0,.5,1)):
   t=e.render(0,pos,AudioSignal(tuple(.2 if j==i else 0 for j in range(3))))
   self.assertEqual(tuple(round(x,8) for x in (t.red,t.green,t.blue)),tuple(COLORS[i]));self.assertLessEqual(t.brightness,.5)
 def test_scanner_moves_left_right_on_measured_signal(self):
  e=decode_effect({**BASE,'dj_visual':{**TUNE,'motion_style':'scanner','motion_period':4.}})
  sig=AudioSignal((.4,.4,.4));left0=e.render(0,0,sig);right0=e.render(0,1,sig);left2=e.render(2,0,sig);right2=e.render(2,1,sig)
  self.assertGreater(left0.brightness,right0.brightness);self.assertGreater(right2.brightness,left2.brightness);self.assertEqual(left0.brightness,right2.brightness)
  for t in (0,1,2,3,4,10):self.assertEqual(e.render(t,.5,AudioSignal((0,0,0))),LightTarget(0,0,0,0))
  standby=AudioSignal((.06,.06,.06),0,0);self.assertEqual(e.render(0,0,standby),e.render(2,0,standby))
 def test_beat_glow_uses_observed_pulse(self):
  e=decode_effect({**BASE,'dj_visual':{**TUNE,'motion_style':'beat_glow'}})
  self.assertGreater(e.render(0,.5,AudioSignal((.2,.2,.2),1)).brightness,e.render(0,.5,AudioSignal((.2,.2,.2),0)).brightness)
  self.assertEqual(e.render(0,.5,AudioSignal((.2,.2,.2),0)),e.render(10,.5,AudioSignal((.2,.2,.2),0)))
 def test_auto_includes_scanner_and_beat_glow_with_continuous_transitions(self):
  self.assertEqual(dj_focus(63,15)[2],1.);self.assertEqual(dj_focus(78,15)[3],1.)
  for b in (15,30,45,60,75,90):
   l,r=dj_focus(b-1e-5,15),dj_focus(b+1e-5,15);self.assertTrue(all(abs(a-z)<1e-7 for a,z in zip((*l[0],*l[1:]),(*r[0],*r[1:]))))
  e=decode_effect({**BASE,'dj_visual':{**TUNE,'variation_seconds':15}});silent=AudioSignal((0,0,0))
  for t in range(0,100):self.assertEqual(e.render(t,.5,silent),LightTarget(0,0,0,0))
 def test_invalid_motion_and_colors(self):
  for raw in ({**TUNE,'motion_style':'unknown'},{**TUNE,'motion_period':.5},{**TUNE,'motion_period':13},{**TUNE,'custom_colors':[[1,0,0],[0,0,0],[1,1,0]]},{**TUNE,'custom_colors':[[1,0,0],[0,True,0],[1,1,0]]}):
   with self.assertRaises(ValueError):decode_effect({**BASE,'dj_visual':raw})
  with self.assertRaises(ValueError):decode_effect({**BASE,'spectrum_palette':'custom','dj_visual':TUNE})
 def test_custom_palette_and_motion_live_without_restart(self):
  r=PreviewRuntime();source=r.audio.open('Silent','ha_line_input');r.audio.push(source,0,bytes(FRAME_BYTES));s=r.command({'op':'start','request_id':'s','zone_id':'DJ','devices':['a'],'effect':{**BASE,'audio_source':source,'dj_visual':TUNE}})['sessions'][0]
  t=r.command({'op':'dj_spectrum_control','session_id':s['id'],'revision':s['revision'],'palette':'custom','tuning':{**TUNE,'custom_colors':COLORS,'motion_style':'scanner','motion_period':6.}})['sessions'][0]
  self.assertEqual(t['id'],s['id']);self.assertEqual(t['devices'],s['devices']);self.assertEqual(t['effect']['motion_style'],'scanner');self.assertEqual(t['effect']['motion_period'],6.);self.assertEqual(t['effect']['spectrum_palette'],'custom')
