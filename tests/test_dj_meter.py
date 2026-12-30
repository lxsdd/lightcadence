"""Authenticated meter observation: real engine route, generated PCM only."""
import asyncio, json, math, struct, sys, types, unittest
from pathlib import Path
from unittest.mock import patch,AsyncMock,Mock
from aiohttp.test_utils import TestClient,TestServer
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.server import create_app
from engine.lightcadence_engine.audio import FRAME_BYTES,FRAME_SAMPLES,SAMPLE_RATE
# Load the exact HA client without running unrelated Home Assistant setup.
# Restore sys.modules afterwards, so broader test discovery is unaffected.
root=Path(__file__).resolve().parents[1]
modules={}
for name,path in [('custom_components',root/'custom_components'),('custom_components.lightcadence',root/'custom_components'/'lightcadence')]:
    module=types.ModuleType(name);module.__path__=[str(path)];modules[name]=module
with patch.dict(sys.modules,modules):
    from custom_components.lightcadence.client import EngineClient,EngineError

TOKEN="x"*32
SILENCE=bytes(FRAME_BYTES)
TONE=b''.join(struct.pack("<h",round(16000*math.sin(2*math.pi*94*i/SAMPLE_RATE))) for i in range(FRAME_SAMPLES))
class Meter(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now=[10.]
        self.r=PreviewRuntime(clock=lambda:self.now[0])
        self.client=TestClient(TestServer(create_app(TOKEN,self.r)))
        await self.client.start_server()
        self.headers={"Authorization":"Bearer "+TOKEN}
        self.sid=self.r.audio.open("Synthetic",kind="ha_line_input")
        self.r.audio.push(self.sid,0,SILENCE)
    async def asyncTearDown(self):
        await self.client.close()
    async def poll(self):
        response=await self.client.get('/v1/audio/meter',headers=self.headers)
        self.assertEqual(response.status,200);self.assertEqual(response.headers['Cache-Control'],'no-store')
        return await response.json()
    async def test_auth_and_origin(self):
        self.assertEqual((await self.client.get('/v1/audio/meter')).status,401)
        self.assertEqual((await self.client.get('/v1/audio/meter',headers={**self.headers,"Origin":"http://example.test"})).status,403)
        self.assertEqual((await self.client.post('/v1/audio/meter',headers=self.headers,json={"op":"start"})).status,405)
    async def test_no_full_state_device_io_or_fake_beats(self):
        with patch.object(self.r,'state',side_effect=AssertionError("full state must never be serialized")):
            before=self.r.audio.snapshot()
            for _ in range(10):
                out=await self.poll()
                self.assertEqual(set(out),{"schema_version","instance_id","audio_sources"})
                row=out["audio_sources"][0];self.assertEqual(row["rms"],0.)
                self.assertEqual(row['observed_pulse'],0.)
                self.assertEqual(row['beat_count'],0)
                self.assertNotIn("pcm",row)
                self.assertEqual(row["bands"],[0.,0.,0.])
            self.assertEqual(before,self.r.audio.snapshot())
            self.assertEqual(self.r.manager.snapshots(),())
    async def test_actual_measured_pulse_and_stale(self):
        self.now[0]+=.043
        self.r.audio.push(self.sid,1,TONE)
        out=await self.poll();row=out["audio_sources"][0]
        self.assertEqual(row["beat_count"],1);self.assertEqual(row["observed_pulse"],1.)
        self.now[0]+=.12
        out=await self.poll();row=out["audio_sources"][0]
        self.assertTrue(0<row["observed_pulse"]<1);self.assertEqual(row["beat_count"],1)
        self.now[0]+=.15
        out=await self.poll();row=out["audio_sources"][0]
        self.assertEqual(row["status"],"lost");self.assertEqual(row["observed_pulse"],0)
        self.assertIsNone(row["bands"]);self.assertEqual(row["beat_count"],1)
    async def test_capability_payload_small(self):
        out=await self.poll();full=self.r.state()
        self.assertTrue(full["audio_meter"]);self.assertEqual(out["instance_id"],full["instance_id"])
        self.assertLess(len(json.dumps(out)),len(json.dumps(full)))
        self.r.audio.close(self.sid);self.assertEqual((await self.poll())["audio_sources"],[])
    async def test_exact_engine_client_cache_and_no_capture_control(self):
        c=EngineClient(self.client.session,17842,TOKEN);c.workspace_ready=True
        c.base=str(self.client.make_url('/v1'))
        out=await c.audio_meter();self.assertEqual(out["instance_id"],self.r.instance_id)
        self.assertIs(await c.audio_meter(),out)
        self.assertIsNone(c.browser_audio);self.assertFalse(c.browser_audio_busy)
        c.audio_meter_cache=None;c.audio_meter_busy=True
        with self.assertRaisesRegex(EngineError,"audio_meter_busy"):await c.audio_meter()
        c.audio_meter_busy=False;c.workspace_ready=False
        with self.assertRaisesRegex(EngineError,"audio_unavailable"):await c.audio_meter()
if __name__=="__main__":unittest.main()
