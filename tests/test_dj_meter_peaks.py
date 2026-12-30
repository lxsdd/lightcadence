"""Measured display peak history must not alter raw DSP, effect signal, or state fences."""
import asyncio,math,struct,unittest
from aiohttp.test_utils import TestClient,TestServer
from engine.lightcadence_engine.audio import AudioHub,FRAME_BYTES,FRAME_SAMPLES,SAMPLE_RATE
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.server import create_app
SILENCE=bytes(FRAME_BYTES)
def tone(hz,amp):return b''.join(struct.pack("<h",round(amp*32767*math.sin(2*math.pi*hz*i/SAMPLE_RATE))) for i in range(FRAME_SAMPLES))
class Peaks(unittest.IsolatedAsyncioTestCase):
    async def test_real_recent_high_peak_survives_latest_silent_frame_but_no_signal_invention(self):
        now=[10.];h=AudioHub(lambda:now[0]);s=h.open("test",kind="ha_line_input")
        h.push(s,0,SILENCE)
        now[0]+=.043;h.push(s,1,tone(6000,.10));loud=h.snapshot()[0];beats=loud['beat_count']
        now[0]+=.043;h.push(s,2,SILENCE);row=h.snapshot()[0]
        self.assertEqual(row['bands'],[0.,0.,0.]);self.assertEqual(row['rms'],0.)
        self.assertEqual(row['meter_peak_bands'][2],loud['bands'][2])
        self.assertGreater(row['meter_peak_response_bands'][2],.1)
        self.assertEqual(row['beat_count'],beats)
        self.assertEqual(tuple(h.signal(s,now[0]).bands),(0.,0.,0.))
        # Fresh silence updates, so the 250ms observation window expires
        # without closing the source or creating another beat/visual input.
        for n in range(3,10):
            now[0]+=.043;h.push(s,n,SILENCE)
        row=h.snapshot()[0];self.assertEqual(row['status'],'live')
        self.assertEqual(row['meter_peak_bands'],[0.,0.,0.])
        self.assertEqual(row['beat_count'],beats)
    async def test_gap_clears_peak_history_and_stale_hides(self):
        now=[10.];h=AudioHub(lambda:now[0]);s=h.open("test",kind="ha_line_input")
        h.push(s,0,tone(94,.2));self.assertGreater(h.snapshot()[0]['meter_peak_rms'],.1)
        now[0]+=.043;h.push(s,4,SILENCE);self.assertEqual(h.snapshot()[0]['meter_peak_rms'],0.)
        now[0]+=.251;row=h.snapshot()[0];self.assertEqual(row['status'],'lost')
        self.assertIsNone(row['meter_peak_bands']);self.assertIsNone(row['meter_peak_rms'])
    async def test_read_clock_bounds_peak_window(self):
        now=[1.];h=AudioHub(lambda:now[0]);s=h.open("synthetic monitor",kind="pulse_monitor",clock_mapping="local_read_monotonic")
        h.push(s,0,tone(984,.2),read_time=.90)
        now[0]+=.15;h.push(s,1,SILENCE,read_time=1.149)
        now[0]+=.01;row=h.snapshot()[0]
        self.assertEqual(row['status'],'live');self.assertEqual(row['meter_peak_bands'],[0.,0.,0.])
    async def test_authenticated_meter_returns_peak_and_instant_distinct(self):
        now=[10.];r=PreviewRuntime(clock=lambda:now[0]);sid=r.audio.open("synthetic",kind="ha_line_input")
        r.audio.push(sid,0,tone(984,.12));now[0]+=.043;r.audio.push(sid,1,SILENCE)
        headers={'Authorization':'Bearer '+'x'*32}
        async with TestClient(TestServer(create_app('x'*32,r))) as c:
            out=await (await c.get('/v1/audio/meter',headers=headers)).json()
            row=out['audio_sources'][0]
            self.assertEqual(row['bands'],[0.,0.,0.]);self.assertGreater(row['meter_peak_bands'][1],.05)
            self.assertEqual(row['observed_pulse'],0.)
            self.assertEqual(r.manager.snapshots(),())
if __name__=='__main__':unittest.main()
