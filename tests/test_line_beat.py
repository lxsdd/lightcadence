from unittest import TestCase
from math import sin,pi
from struct import pack
from engine.lightcadence_engine.audio import AudioHub,FRAME_BYTES
class CombinedBeat(TestCase):
    def test_explicit_line_input_onset_and_loss(self):
        now=[10.];hub=AudioHub(lambda:now[0]);sid=hub.open('Line-In','ha_line_input','arrival_only')
        hub.push(sid,0,bytes(FRAME_BYTES));now[0]+=.05
        tone=b''.join(pack('<h',round(10000*sin(2*pi*94*i/48000))) for i in range(2048));hub.push(sid,1,tone)
        self.assertGreater(hub.signal(sid,now[0]).beat_pulse,0.)
        now[0]+=.3;self.assertEqual(hub.signal(sid,now[0]).beat_pulse,0.)
