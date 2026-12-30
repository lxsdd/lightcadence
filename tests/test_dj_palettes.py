"""Synthetic color-only qualification, no device/audio I/O."""
import unittest
from itertools import product
from engine.lightcadence_engine.effects import decode_effect, Effect, EffectKind, encode_preset, LightTarget
from engine.lightcadence_engine.sessions import SessionManager, DeviceState

BASE={'kind':'audio_spectrum','period_seconds':4,'brightness':.67,'color':[1,1,1],'width':.25,'audio_source':'test'}
PALETTES=('neon_rave','golden_groove','midnight_galaxy')
EXPECTED={
 'neon_rave':((.48,0.,1.),(0.,.86,1.),(1.,0.,.30)),
 'golden_groove':((1.,.015,0.),(1.,.32,0.),(.40,0.,1.)),
 'midnight_galaxy':((.015,0.,1.),(0.,1.,.46),(1.,.58,0.)),
}
class PaletteTests(unittest.TestCase):
 def test_band_specific_colors(self):
  for name in PALETTES:
   effect=decode_effect({**BASE,'spectrum_palette':name})
   for idx,pos in enumerate((0,.5,1)):
    bands=tuple(.8 if i==idx else 0 for i in range(3));target=effect.render(0,pos,bands)
    self.assertTupleEqual(tuple(round(x,6) for x in (target.red,target.green,target.blue)),EXPECTED[name][idx]);self.assertAlmostEqual(target.brightness,.67*.8)
 def test_brightness_parity_and_saturation_matrix(self):
  old=decode_effect(BASE);cases=0
  for name,position,compact,bands in product(PALETTES,(0,.125,.25,.5,.75,.875,1),(0,1,2),product((0,.08,.33,.7,1),repeat=3)):
   # product iterator is consumed once and materialized by itertools.product
   new=decode_effect({**BASE,'spectrum_palette':name});a=old.render(12,position,bands,compact_bands=compact);b=new.render(12,position,bands,compact_bands=compact)
   self.assertEqual(a.brightness,b.brightness);self.assertLessEqual(b.brightness,BASE['brightness'])
   if b.brightness:
    self.assertAlmostEqual(max(b.red,b.green,b.blue),1);self.assertAlmostEqual(min(b.red,b.green,b.blue),0)
   else:self.assertEqual((b.red,b.green,b.blue),(0.,0.,0.))
   cases+=1
  self.assertEqual(cases,7875)
 def test_silence_no_invented_impulse(self):
  for name in PALETTES:
   effect=decode_effect({**BASE,'spectrum_palette':name})
   for t in (0,.05,.1,.25,.5,1,2,60):self.assertEqual(effect.render(t,.5,(0,0,0)),LightTarget(0,0,0,0))
 def test_unknown_and_inapplicable_names_rejected(self):
  for value in (None,True,0,'classic','garbage',{},[]):
   with self.subTest(value=value),self.assertRaises(ValueError):decode_effect({**BASE,'spectrum_palette':value})
  for kind in ('static','audio_beat','rainbow','timeline','layered','white'):
   with self.subTest(kind=kind),self.assertRaises(ValueError):decode_effect({**BASE,'kind':kind,'spectrum_palette':PALETTES[0]})
 def test_no_persistence_of_live_palette(self):
  for name in PALETTES:
   live=decode_effect({**BASE,'spectrum_palette':name})
   with self.assertRaises(ValueError):encode_preset(live)
   template={k:v for k,v in BASE.items() if k!='audio_source'}
   with self.assertRaises(ValueError):decode_effect({**template,'spectrum_palette':name},template=True)
  self.assertEqual(encode_preset(decode_effect(BASE)),{k:v for k,v in BASE.items() if k!='audio_source'})
 def test_original_classic_result_and_schema(self):
  old=decode_effect(BASE);self.assertIs(type(old),Effect)
  self.assertNotIn('spectrum_palette',encode_preset(old))
  for pos,bands in ((0,(.8,.5,.2)),(.5,(.2,.7,.3)),(1,(.2,.5,.9))):
   t=old.render(0,pos,bands);idx=int(pos*2);expected=tuple(1. if i==idx else 0. for i in range(3));self.assertEqual((t.red,t.green,t.blue),expected);self.assertAlmostEqual(t.brightness,.67*bands[idx])
 def test_session_ownership_and_compact_mapping(self):
  for name in PALETTES:
   effect=decode_effect({**BASE,'spectrum_palette':name})
   for n in (1,2,3,14):
    manager=SessionManager(lambda:0.);manager.audio_provider=lambda *_:(.35,.7,.9)
    devices={str(i):DeviceState(True,LightTarget(.1,.2,.3,.5)) for i in range(n)}
    s=manager.start('request','DJ',devices,effect);manager.render(s.id,0)
    self.assertEqual(s.effect.spectrum_palette,name)
    for key in devices:
     t=manager.peek_latest(key).target;self.assertGreater(t.brightness,0);self.assertLessEqual(t.brightness,.67)
    self.assertEqual(set(s.devices),set(devices))
