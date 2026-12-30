"""Actual pinned AudioHub/Effect/SessionManager. Synthetic frames, no I/O."""
import math, struct, unittest
from engine.lightcadence_engine.audio import AudioHub,Analyzer,FRAME_SAMPLES,SAMPLE_RATE,FRAME_BYTES,AMBIENT
from engine.lightcadence_engine.effects import Effect,EffectKind,LightTarget,decode_effect,encode_preset
from engine.lightcadence_engine.sessions import SessionManager,DeviceState,StopPolicy,SessionError
SILENCE=bytes(FRAME_BYTES)
TONE=struct.pack("<"+"h"*FRAME_SAMPLES,*(round(19000*math.sin(2*math.pi*94*i/SAMPLE_RATE)) for i in range(FRAME_SAMPLES)))
STEP=FRAME_SAMPLES/SAMPLE_RATE
def beat_effect(source):
    return decode_effect(dict(kind="audio_beat",period_seconds=4,brightness=.5,color=[.1,.4,.7],width=.25,audio_source=source))
class BeatReview(unittest.TestCase):
    def setUp(self):
        self.now=[10.];self.hub=AudioHub(lambda:self.now[0]);self.src=self.hub.open("synthetic")
    def push(self,seq,pcm,dt=STEP,source=None,stamp=None):
        self.now[0]+=dt
        self.hub.push(source or self.src,seq,pcm,stamp)
    def onset(self):
        self.push(0,SILENCE);self.push(1,TONE)
        self.assertEqual(self.hub.snapshot()[0]["beat_count"],1)
        return self.now[0]
    def test_existing_spectrum_ignores_beats(self):
        self.onset();e=Effect(EffectKind.AUDIO_SPECTRUM,audio_source=self.src,brightness=.4)
        self.assertEqual(e.render(0,.1,self.hub.levels(self.src,self.now[0])),e.render(0,.1,self.hub.signal(self.src,self.now[0])))
    def test_explicit_beat_effect(self):
        t=self.onset();e=beat_effect(self.src)
        current=e.render(0,0,self.hub.signal(self.src,t))
        self.assertEqual(current,LightTarget(.1,.4,.7,.5))
        self.assertAlmostEqual(e.render(0,0,self.hub.signal(self.src,t+.25)).brightness,.04)
    def test_no_periodic_prediction(self):
        self.push(0,SILENCE);e=beat_effect(self.src)
        for i in range(1,50):
            self.push(i,SILENCE);self.assertEqual(self.hub.signal(self.src,self.now[0]).beat_pulse,0)
            self.assertAlmostEqual(e.render(i*STEP,0,self.hub.signal(self.src,self.now[0])).brightness,.04)
    def test_smooth_decay_within_brightness_cap(self):
        t=self.onset();e=beat_effect(self.src);last=1.0
        for offset in (0,.03,.07,.11,.15,.19,.22,.25):
            target=e.render(0,0,self.hub.signal(self.src,t+offset))
            self.assertLessEqual(target.brightness,last);self.assertLessEqual(target.brightness,.5);last=target.brightness
        self.assertAlmostEqual(last,.04)
    def test_source_discontinuity_clears_beat(self):
        self.onset();self.push(5,TONE)
        self.assertEqual(self.hub.signal(self.src,self.now[0]).beat_pulse,0)
    def test_source_loss_and_close_never_pulse(self):
        t=self.onset();self.assertEqual(self.hub.signal(self.src,t+.26).beat_pulse,0)
        self.hub.close(self.src);self.assertEqual(self.hub.signal(self.src,t).beat_pulse,0)
        self.assertEqual(self.hub.signal(self.src,t).bands,AMBIENT)
    def test_future_render_and_read_timestamp(self):
        t=self.onset();self.assertEqual(self.hub.signal(self.src,t-.001).beat_pulse,0)
        src=self.hub.open("monitor","pulse_monitor","local_read_monotonic")
        self.push(0,SILENCE,source=src,stamp=self.now[0]+STEP-.03)
        self.push(1,TONE,source=src,stamp=self.now[0]+STEP-.03)
        p=self.hub.signal(src,self.now[0]).beat_pulse
        self.assertGreater(p,0);self.assertLess(p,1)
    def test_two_independent_sources(self):
        other=self.hub.open("other");t=self.onset()
        self.assertEqual(self.hub.signal(other,t).beat_pulse,0)
        self.assertEqual(self.hub.signal(self.src,t).beat_pulse,1)
    def test_invalid_source_rejected_and_preset_roundtrip(self):
        e=beat_effect(self.src);preset=encode_preset(e)
        self.assertEqual(preset["kind"],"audio_beat");self.assertNotIn("audio_source",preset)
        self.assertEqual(decode_effect(preset,template=True).audio_source,"selection-required")
        with self.assertRaises(ValueError):decode_effect(preset)
    def test_nested_layer_roundtrip(self):
        leaf=encode_preset(beat_effect(self.src))
        layered=dict(kind="layered",period_seconds=4,brightness=.7,color=[1,1,1],width=.25,audio_source=self.src,
                     layers=[dict(effect=leaf,opacity=.5,blend="add")])
        e=decode_effect(layered);t=self.onset()
        self.assertEqual(e.layers[0].effect.kind.value,"audio_beat")
        self.assertGreater(e.render(0,.3,self.hub.signal(self.src,t)).brightness,.04)
        self.assertEqual(decode_effect(encode_preset(e),template=True).audio_source,"selection-required")
    def test_session_real_render_and_existing_restore(self):
        self.push(0,SILENCE);m=SessionManager(lambda:self.now[0]);m.audio_provider=self.hub.signal
        def admitted(effect):
            if effect.audio_source and not self.hub.is_live(effect.audio_source):raise ValueError("audio source not live")
        m.audio_start_check=admitted
        original=DeviceState(True,LightTarget(.7,.1,.2,.3))
        session=m.start("req","zone",{"lamp":original},beat_effect(self.src),stop_policy=StopPolicy.RESTORE)
        m.render(session.id,self.now[0]);self.assertAlmostEqual(m.peek_latest("lamp").target.brightness,.04)
        self.push(1,TONE);m.render(session.id,self.now[0]);self.assertEqual(m.peek_latest("lamp").target.brightness,.5)
        self.now[0]+=.3;m.render(session.id,self.now[0]);self.assertAlmostEqual(m.peek_latest("lamp").target.brightness,.04)
        # Exact pre-existing admission callbacks reject a new show when source expired.
        with self.assertRaises(ValueError):m.start("req2","zone2",{"newlamp":original},beat_effect(self.src))
        self.assertEqual(m.snapshot(session.id).stop_policy,StopPolicy.RESTORE)
        prior=m.peek_latest("lamp");stops=m.begin_stop(session.id,m.snapshot(session.id).revision)
        self.assertFalse(m.frame_is_current(prior));self.assertIsNone(m.peek_latest("lamp"))
        self.assertEqual(len(stops),1);self.assertEqual(stops[0].state,original)
        m.acknowledge_stop(stops[0],success=False)
        with self.assertRaises(SessionError):m.finish_stop(session.id,m.snapshot(session.id).revision)
        m.acknowledge_stop(stops[0],success=True)
        self.assertEqual(m.finish_stop(session.id,m.snapshot(session.id).revision).phase.value,"stopped")
    def test_no_lost_beat_retention_in_pause(self):
        t=self.onset();signal=self.hub.signal(self.src,t)
        self.assertEqual(signal.without_beat().beat_pulse,0)
        self.assertEqual(tuple(signal.without_beat()),tuple(signal))
    def test_freshness_boundary_with_zero_amp(self):
        self.onset();self.push(2,SILENCE)
        self.assertEqual(self.hub.snapshot()[0]["status"],"live")
        self.assertGreater(self.hub.signal(self.src,self.now[0]).beat_pulse,0)
        self.assertEqual(self.hub.signal(self.src,self.now[0]+.3).beat_pulse,0)
    def test_native_preview_entrypoint_start_tick_stop(self):
        from engine.lightcadence_engine.runtime import PreviewRuntime
        t=[50.];r=PreviewRuntime(clock=lambda:t[0]);source=r.audio.open("synthetic")
        body=dict(op="start",request_id="beat",zone_id="party",devices=["a","b"],effect={"kind":"audio_beat","audio_source":source,"brightness":.5,"color":[.4,.1,.7]})
        with self.assertRaisesRegex(ValueError,"audio source not live"):r.command(body)
        self.assertEqual(r.manager.snapshots(),())
        r.audio.push(source,0,SILENCE);state=r.command(body)
        self.assertAlmostEqual(state["targets"]["a"]["target"]["brightness"],.04)
        t[0]+=STEP;r.audio.push(source,1,TONE);r.tick();state=r.state()
        self.assertEqual(state["targets"]["a"]["target"]["brightness"],.5)
        self.assertEqual(state["targets"]["b"]["target"]["brightness"],.5)
        t[0]+=.3;r.tick();state=r.state()
        self.assertAlmostEqual(state["targets"]["a"]["target"]["brightness"],.04)
        ss=state["sessions"][0]
        self.assertEqual(r.command(dict(op="stop",session_id=ss["id"],revision=ss["revision"]))["targets"],{})
    def test_native_timeline_with_beat_pause_clears_accent(self):
        from engine.lightcadence_engine.runtime import PreviewRuntime
        t=[50.];r=PreviewRuntime(clock=lambda:t[0]);source=r.audio.open("synthetic")
        r.audio.push(source,0,SILENCE);t[0]+=STEP;r.audio.push(source,1,TONE)
        raw={"kind":"timeline","audio_source":source,"tracks":[{"name":"Beat","clips":[{"start":0,"duration":2,"fade_in":0,"fade_out":0,"keyframes":[],"layer":{"effect":{"kind":"audio_beat","brightness":.5,"period_seconds":4,"width":.25,"color":[1,0,0]},"opacity":1,"blend":"over"}}]}]}
        state=r.command(dict(op="start",request_id="timeline",zone_id="z",devices=["a"],effect=raw))
        self.assertEqual(state["targets"]["a"]["target"]["brightness"],.5)
        session=r.manager.snapshots()[0]
        r.manager.timeline_control(session.id,session.revision,"pause");r.tick()
        self.assertAlmostEqual(r.state()["targets"]["a"]["target"]["brightness"],.04)
    def test_invalid_signal_cannot_exceed_ceiling(self):
        from engine.lightcadence_engine.audio import AudioSignal
        for x in (-1,1.1,float("nan"),True):
            with self.assertRaises(ValueError):beat_effect(self.src).render(0,0,AudioSignal(AMBIENT,x))
if __name__=="__main__":unittest.main(verbosity=2)
