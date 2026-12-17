"""Production PCM/DSP/render path, generated tones only; no actual capture."""
import math
import struct
import unittest

from aiohttp import ClientSession
from aiohttp.test_utils import TestServer

from engine.lightcadence_engine.audio import Analyzer, AudioHub, FRAME_BYTES, FRAME_SAMPLES, SAMPLE_RATE
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.server import create_app

TOKEN = "synthetic_" + "x" * 32
SILENCE = bytes(FRAME_BYTES)


def tone(hz):
    return struct.pack("<" + "h" * FRAME_SAMPLES,
                       *(round(16000 * math.sin(2 * math.pi * hz * i / SAMPLE_RATE))
                         for i in range(FRAME_SAMPLES)))


class DspTests(unittest.TestCase):
    def test_fft_separates_three_bands_and_silence(self):
        for band, hz in enumerate((94, 984, 6000)):
            f = Analyzer().analyze(tone(hz), 0.)
            self.assertGreater(f.bands[band], .25)
            self.assertTrue(all(v < .03 for i, v in enumerate(f.bands) if i != band))
            self.assertFalse(f.beat)
        a = Analyzer()
        for i in range(50):
            f = a.analyze(SILENCE, i * .05)
            self.assertEqual(f.bands, (0., 0., 0.))
            self.assertFalse(f.beat)
            self.assertIsNone(f.bpm)

    def test_onsets_and_tempo_not_invented(self):
        a = Analyzer()
        for i in range(5):
            a.analyze(SILENCE, i * .5)
            f = a.analyze(tone(94), i * .5 + .04)
            self.assertTrue(f.beat)
        self.assertAlmostEqual(f.bpm, 120., places=1)
        f = a.analyze(SILENCE, 5.)
        self.assertFalse(f.beat)
        self.assertIsNone(f.bpm)

    def test_quantised_pcm_tempo_uses_multiple_intervals(self):
        # The source clock is quantised to PCM blocks, not ideal beat times.
        pulse = tone(94)
        for bpm in (90, 120, 128, 150):
            analyzer = Analyzer()
            impulses = {round(i * SAMPLE_RATE * 60 / (FRAME_SAMPLES * bpm)) for i in range(1, 21)}
            for n in range(max(impulses) + 1):
                f = analyzer.analyze(pulse if n in impulses else SILENCE,
                                     n * FRAME_SAMPLES / SAMPLE_RATE)
            self.assertIsNotNone(f.bpm)
            self.assertLessEqual(abs(f.bpm - bpm), 2., (bpm, f.bpm))

    def test_compact_layout_preserves_explicit_path_and_remaining_lamps(self):
        from engine.lightcadence_engine.effects import Effect, EffectKind, LightTarget
        from engine.lightcadence_engine.sessions import SessionManager, DeviceState, SessionError
        effect = Effect(EffectKind.AUDIO_SPECTRUM, audio_source="test", brightness=.5)
        original = DeviceState(True, LightTarget(1., 0., 0., .5))
        for count in (1, 2, 3, 14):
            devices = {str(n): original for n in range(count)}
            for explicit in (False, True):
                manager = SessionManager(lambda: 0.)
                manager.audio_provider = lambda *_: (0., .5, 0.)
                positions = {d: i / max(1, count - 1) for i, d in enumerate(devices)} if explicit else None
                s = manager.start("music", "zone", devices, effect, positions=positions)
                manager.render(s.id, 0.)
                values = {d: manager.peek_latest(d).target for d in devices}
                self.assertTrue(all(v.brightness <= .25 for v in values.values()))
                if not explicit and count in (1, 2):
                    self.assertTrue(all(v.green == 1. and v.brightness == (.25 if count == 1 else .125) for v in values.values()))
                elif explicit and count <= 2:
                    self.assertTrue(all(v.brightness == 0. for v in values.values()))
                if count == 2 and not explicit:
                    with self.assertRaises(SessionError):
                        manager.start("music", "zone", devices, effect, positions={"0": 0., "1": 1.})
                    manager.detach(s.id, s.revision, "0")
                    manager.render(s.id, 1.)
                    self.assertEqual(manager.peek_latest("1").target, values["1"])
                if count >= 3:
                    for d, v in values.items():
                        pos = (positions or {k: i / (count-1) for i,k in enumerate(devices)})[d]
                        self.assertEqual(v, effect.render(0., pos, (0., .5, 0.)))

    def test_browser_file_expiry_and_existing_sources(self):
        now=[0.]
        hub=AudioHub(lambda:now[0])
        external=hub.open("External")
        sid=hub.open("Browser","browser_file")
        with self.assertRaises(ValueError):
            hub.open("Duplicate","browser_file")
        hub.push(sid,0,tone(94))
        with self.assertRaises(ValueError):
            hub.push(sid,1,tone(94))
        now[0]=.05
        hub.push(sid,1,tone(94))
        self.assertEqual(hub.snapshot()[1]["status"],"live")
        now[0]=6.
        self.assertEqual(hub.levels(sid,now[0]),(.06,.06,.06))
        self.assertEqual([s["id"] for s in hub.snapshot()],[external])
        with self.assertRaises(ValueError):
            hub.push(sid,2,tone(94))
        replacement=hub.open("Replacement","browser_file")
        self.assertNotEqual(replacement,sid)
        now[0]=12.
        self.assertEqual([s["id"] for s in hub.snapshot()],[external])

    def test_sequence_gap_and_loss_reset_analysis(self):
        now = [0.]
        h = AudioHub(lambda: now[0])
        a, b = h.open("A"), h.open("B")
        h.push(a, 0, SILENCE)
        h.push(b, 0, tone(6000))
        now[0] = .04
        h.push(a, 1, tone(94))
        self.assertEqual(h.snapshot()[0]["beat_count"], 1)
        for seq, pcm in ((1, SILENCE), (2, b"x")):
            with self.assertRaises(ValueError):
                h.push(a, seq, pcm)
        self.assertEqual(h.snapshot()[0]["sequence"], 1)
        h.push(a, 9, tone(94))
        self.assertEqual(h.snapshot()[0]["beat_count"], 1)
        self.assertGreater(h.levels(a, now[0])[0], .25)
        self.assertGreater(h.levels(b, now[0])[2], .25)
        now[0] = 2.
        self.assertEqual(h.snapshot()[0]["status"], "lost")
        self.assertEqual(h.levels(a, now[0]), (.06, .06, .06))
        h.close(a)
        self.assertEqual(len(h.snapshot()), 1)


class AudioApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_http_pcm_reaches_original_session_targets(self):
        now = [0.]
        runtime = PreviewRuntime(lambda: now[0])
        headers = {"Authorization": "Bearer " + TOKEN}
        async with TestServer(create_app(TOKEN, runtime)) as server, ClientSession() as client:
            async def post(path, **kwargs):
                async with client.post(server.make_url(path), **kwargs) as r:
                    return r.status, await r.json()
            payload = {"op": "open", "instance_id": runtime.instance_id, "name": "Synthetic PCM"}
            self.assertEqual((await post("/v1/audio/source", json=payload))[0], 401)
            self.assertEqual((await post("/v1/audio/source", headers=headers,
                                        json={**payload, "instance_id": "old"}))[0], 409)
            status, source = await post("/v1/audio/source", headers=headers, json=payload)
            self.assertEqual(status, 200)
            sid = source["source_id"]
            cmd = {"op": "start", "request_id": "music", "zone_id": "zone", "devices": ["bass", "treble"],
                   "effect": {"kind": "audio_spectrum", "audio_source": sid}}
            self.assertEqual((await post("/v1/preview", headers=headers,
                                        json={**cmd, "effect": {**cmd["effect"], "audio_source": "missing"}}))[0], 400)
            self.assertEqual((await post("/v1/preview", headers=headers, json=cmd))[0], 400)
            self.assertEqual(runtime.manager.snapshots(), ())
            frame_headers = {**headers, "Content-Type": "application/octet-stream"}
            async def frame(seq, data, instance=runtime.instance_id):
                return await post("/v1/audio/frame/" + sid, headers=frame_headers,
                                  params={"instance_id": instance, "sequence": str(seq)}, data=data)
            self.assertEqual((await frame(0, tone(94), "old"))[0], 409)
            self.assertEqual((await frame(0, b"bad"))[0], 400)
            self.assertEqual((await frame(0, tone(94)))[0], 200)
            status, admitted = await post("/v1/preview", headers=headers, json=cmd)
            self.assertEqual(status, 200)
            original_id = admitted["sessions"][0]["id"]
            self.assertEqual((await frame(0, tone(6000)))[0], 400)
            runtime.tick()
            self.assertGreater(runtime.targets["bass"]["target"]["brightness"], .25)
            self.assertLess(runtime.targets["treble"]["target"]["brightness"], .03)
            now[0] = .05
            self.assertEqual((await frame(1, tone(6000)))[0], 200)
            runtime.tick()
            self.assertGreater(runtime.targets["treble"]["target"]["brightness"], .25)
            self.assertLess(runtime.targets["bass"]["target"]["brightness"], .03)
            now[0] = 2.
            runtime.tick()
            self.assertEqual(runtime.state()["audio_sources"][0]["status"], "lost")
            self.assertAlmostEqual(runtime.targets["bass"]["target"]["brightness"], .06)
            # New start must fail while lost; exact replay returns the original
            # session without acquiring a new lease or reviving stopped output.
            new = {**cmd, "request_id": "new", "devices": ["other"]}
            self.assertEqual((await post("/v1/preview", headers=headers, json=new))[0], 400)
            status, replay = await post("/v1/preview", headers=headers, json=cmd)
            self.assertEqual(status, 200)
            self.assertEqual([s["id"] for s in replay["sessions"]], [original_id])
            self.assertIsNone(runtime.manager.owner("other"))
            self.assertEqual((await post("/v1/audio/source", headers=headers,
                         json={"op":"close", "instance_id":runtime.instance_id, "source_id":sid}))[0], 200)
            self.assertEqual((await frame(2, SILENCE))[0], 400)
            self.assertEqual(runtime.state()["audio_sources"], [])
            status, replay = await post("/v1/preview", headers=headers, json=cmd)
            self.assertEqual(status, 200)
            self.assertEqual([s["id"] for s in replay["sessions"]], [original_id])
            self.assertEqual((await post("/v1/preview", headers=headers, json=new))[0], 400)
