"""Full Auto-DJ actual renderer and server clock; synthetic PCM only."""
from collections import Counter
from dataclasses import replace
import math
import unittest
from engine.lightcadence_engine.audio import AudioSignal,FRAME_BYTES
from engine.lightcadence_engine.effects import (DJ_AUTO_CYCLE,DJ_PALETTES,LightTarget,decode_effect,dj_auto_phase,palette_rgb)
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.sessions import StaleRevision,SessionManager,DeviceState,StopPolicy

BASE={"kind":"audio_spectrum","audio_source":"line","brightness":.63}
TUNE={"response_gain":2.5,"base_light":.08,"beat_emphasis":.35,"variation_seconds":15,
      "motion_style":"scanner","motion_period":4.,"custom_colors":[[1.,0.,0.],[0.,.4,1.],[.2,1.,0.]]}
SIG=AudioSignal((.2,.3,.4),0,1)
COLORS=("neon_rave","golden_groove","midnight_galaxy")

def effect(**options):
    return decode_effect({**BASE,"spectrum_palette":"custom","dj_visual":{**TUNE,**options}})
def rgba(t):return t.red,t.green,t.blue,t.brightness

class AutoRenderer(unittest.TestCase):
    def test_cycle_is_balanced_every_palette_motion_and_focus(self):
        self.assertEqual(len(DJ_AUTO_CYCLE),9)
        self.assertEqual(set(x.palette for x in DJ_AUTO_CYCLE),set(COLORS))
        self.assertEqual(Counter(x.palette for x in DJ_AUTO_CYCLE),dict.fromkeys(COLORS,3))
        self.assertEqual(Counter(x.motion for x in DJ_AUTO_CYCLE),dict.fromkeys(("spectrum","scanner","beat_glow"),3))
        self.assertEqual(Counter(x.focus for x in DJ_AUTO_CYCLE),dict.fromkeys(("bass","mid","high"),3))
        for keys in (("palette","motion"),("palette","focus"),("motion","focus")):
            self.assertEqual(len(set(tuple(getattr(s,k) for k in keys) for s in DJ_AUTO_CYCLE)),9)
        for i,s in enumerate(DJ_AUTO_CYCLE):
            following=DJ_AUTO_CYCLE[(i+1)%9]
            self.assertNotEqual(s.palette,following.palette)
            self.assertNotEqual(s.motion,following.motion)

    def test_real_rendered_palette_changes_not_only_metadata(self):
        e=effect();pure=AudioSignal((.4,0.,0.),0,1)
        got=[]
        for i,s in enumerate(DJ_AUTO_CYCLE):
            t=e.render(i*15+4,0,pure)
            expected=palette_rgb(s.palette,(.4,0.,0.))
            self.assertTrue(all(abs(a-b)<1e-12 for a,b in zip(rgba(t)[:3],expected)))
            self.assertLessEqual(t.brightness,e.brightness)
            got.append(tuple(round(v,10) for v in rgba(t)[:3]))
        self.assertEqual(len(set(got)),3)
        self.assertEqual(e.render(0,0,pure),replace(e,variation_seconds=0).render(0,0,pure))
        self.assertEqual(e.spectrum_palette,"custom") # auto never mutates manual

    def test_real_scanner_and_beat_glow_are_actually_different_motion(self):
        e=effect();at=20. # phase 2, scanner, stable after 3s fade
        l1=e.render(at,0,SIG);l2=e.render(at+2,0,SIG)
        r1=e.render(at,1,SIG);r2=e.render(at+2,1,SIG)
        self.assertGreater(l1.brightness,l2.brightness)
        self.assertLess(r1.brightness,r2.brightness)
        # Third phase: beat glow. With stable PCM and no observed pulse the
        # motion is steady, not a periodic beat generator.
        self.assertEqual(e.render(34,.5,SIG),e.render(39,.5,SIG))
        self.assertGreater(e.render(34,.5,SIG.without_beat()).brightness,0)
        self.assertGreater(e.render(34,.5,AudioSignal(SIG.bands,1,1)).brightness,e.render(34,.5,SIG).brightness)
        # Spectrum phase stays stable regardless of manual stored movement.
        self.assertEqual(e.render(4,.25,SIG),e.render(9,.25,SIG))
        alternative=replace(e,motion_style="beat_glow",spectrum_palette="golden_groove")
        for i in range(9):
            self.assertEqual(e.render(15*i+4,.25,SIG),alternative.render(15*i+4,.25,SIG))

    def test_smooth_all_phase_transitions_repeat_and_brightness_fences(self):
        for interval in (15,30,57,600):
            e=effect(variation_seconds=interval)
            for i in range(1,19):
                at=i*interval
                for pos in (0.,.25,.5,.75,1.):
                    left=e.render(at-1e-6,pos,SIG);right=e.render(at+1e-6,pos,SIG)
                    self.assertLess(max(abs(a-b) for a,b in zip(rgba(left),rgba(right))),1e-5,(interval,i,pos,left,right))
                    for shift in (0.,.5,1.5,3.,interval-.01):
                        frame=e.render(at+shift,pos,SIG)
                        self.assertTrue(all(0<=x<=1 for x in rgba(frame)))
                        self.assertLessEqual(frame.brightness,e.brightness)
            self.assertEqual(dj_auto_phase(9*interval+4,interval).current,DJ_AUTO_CYCLE[0])

    def test_silence_stale_and_manual_selection_untouched(self):
        auto=effect();manual=replace(auto,variation_seconds=0)
        for at in (0.,4.,18.,33.,66.,100.,1800.):
            for pos in (0.,.5,1.):
                self.assertEqual(auto.render(at,pos,AudioSignal((0.,0.,0.),1)),LightTarget(0,0,0,0))
                self.assertEqual(auto.render(at,pos,AudioSignal((.06,.06,.06),0,0)),manual.render(at,pos,AudioSignal((.06,.06,.06),0,0)))
                self.assertEqual(auto.render(at,pos,None),manual.render(at,pos,None))
        self.assertEqual(manual.motion_style,"scanner")
        self.assertEqual(manual.spectrum_palette,"custom")

class AutoState(unittest.TestCase):
    def _runtime(self,interval=0):
        self.now=[100.];r=PreviewRuntime(clock=lambda:self.now[0])
        source=r.audio.open("synthetic DJ",kind="ha_line_input");r.audio.push(source,0,bytes(FRAME_BYTES))
        r.manager.audio_provider=lambda *_:SIG
        initial=r.command({"op":"start","request_id":"initial","zone_id":"DJ","devices":["a","b"],
            "effect":{**BASE,"audio_source":source,"spectrum_palette":"custom","dj_visual":{**TUNE,"variation_seconds":interval}}})["sessions"][0]
        self.r=r;self.source=source
        return initial

    def update(self,s,interval,**settings):
        return self.r.command({"op":"dj_spectrum_control","session_id":s["id"],"revision":s["revision"],
             "palette":"custom","tuning":{**TUNE,"variation_seconds":interval,**settings}})["sessions"][0]

    def test_actual_engine_status_pending_then_current_and_next(self):
        s=self._runtime(0);self.assertNotIn("auto_dj",s)
        started=s["started_at"]
        self.now[0]+=20.;self.r.tick()
        updated=self.update(self.r.state()["sessions"][0],15)
        self.assertEqual(updated["id"],s["id"])
        self.assertEqual(updated["started_at"],started)
        self.assertEqual(updated["effect"]["spectrum_palette"],"custom")
        auto=updated["auto_dj"];self.assertTrue(auto["rendered"]);self.assertEqual(auto["phase_index"],1);self.assertEqual(auto["seconds_to_next"],15.)
        self.now[0]+=4.;self.r.tick()
        state=self.r.state()["sessions"][0]["auto_dj"]
        self.assertEqual(state["transition_progress"],1.)
        self.assertEqual(state["seconds_to_next"],11.)
        self.assertEqual(state["palette"],"neon_rave");self.assertEqual(state["next_palette"],"golden_groove")
        # Engine read after boundary without render cannot claim the next
        # palette is rendered yet; countdown reaches zero, then next tick.
        self.now[0]+=12
        before=self.r.state()["sessions"][0]["auto_dj"]
        self.assertEqual(before["phase_index"],1);self.assertEqual(before["seconds_to_next"],0.)
        self.r.tick();after=self.r.state()["sessions"][0]["auto_dj"]
        self.assertEqual(after["phase_index"],2);self.assertEqual(after["palette"],"golden_groove")
        self.assertEqual(after["seconds_to_next"],14.)
        self.assertNotEqual(before["transition_progress"],after["transition_progress"])

    def test_live_interval_change_preserves_phase_and_exact_crossfade(self):
        s=self._runtime(15)
        self.now[0]+=17;self.r.tick()
        before=self.r.state()
        active=before["sessions"][0]
        self.assertEqual(active["auto_dj"]["phase_index"],2)
        targets_before={d:x["target"] for d,x in before["targets"].items()}
        changed=self.update(active,60)
        self.assertEqual(changed["id"],s["id"]);self.assertEqual(changed["revision"],active["revision"]+1)
        self.assertEqual(changed["auto_dj"]["phase_index"],2)
        self.assertAlmostEqual(changed["auto_dj"]["transition_progress"],active["auto_dj"]["transition_progress"])
        self.assertEqual(changed["auto_dj"]["seconds_to_next"],58.)
        for d,row in self.r.state()["targets"].items():
            for component,v in row["target"].items():
                self.assertAlmostEqual(v,targets_before[d][component],places=9)
        # Intensity/response/tuning edits do not restart auto phase.
        later=self.update(changed,60,response_gain=3.)
        self.assertEqual(later["auto_dj"],changed["auto_dj"])
        self.assertEqual(later["effect"]["response_gain"],3.)

    def test_manual_restore_and_revisions_fenced(self):
        s=self._runtime(15)
        with self.assertRaises((ValueError,StaleRevision)):
            self.update({**s,"revision":0},0)
        self.assertEqual(self.r.state()["sessions"][0]["revision"],s["revision"])
        self.now[0]+=35;self.r.tick()
        current=self.r.state()["sessions"][0]
        manual=self.update(current,0)
        self.assertNotIn("auto_dj",manual);self.assertEqual(manual["id"],s["id"])
        self.assertEqual(manual["started_at"],s["started_at"]);self.assertEqual(manual["devices"],s["devices"])
        self.assertEqual(manual["effect"]["spectrum_palette"],"custom")
        self.assertEqual(manual["effect"]["motion_style"],"scanner")
        engine_effect=self.r.manager.snapshot(s["id"]).effect
        expected=engine_effect.render(35,0,SIG,compact_bands=2)
        self.assertEqual(self.r.state()["targets"]["a"]["target"],{"red":expected.red,"green":expected.green,"blue":expected.blue,"brightness":expected.brightness})
        stopped=self.r.command({"op":"stop","session_id":s["id"],"revision":manual["revision"]})["sessions"][0]
        self.assertEqual(stopped["phase"],"stopped");self.assertNotIn("auto_dj",stopped)
        self.assertEqual(stopped["stop_policy"],"hold") # Preview runtime policy; manager native restore separately tested

    def test_native_r31_audio_source_phase_name_equals_real_rendered_color(self):
        # The real AudioHub + PreviewRuntime render entry point, not just
        # a synthetic AudioSignal or independent metadata. The exactly
        # bin-aligned measured bass tone has no visible mid/high energy.
        import struct
        from engine.lightcadence_engine.audio import FRAME_SAMPLES,SAMPLE_RATE
        now=[10.];r=PreviewRuntime(clock=lambda:now[0]);source=r.audio.open("reference PCM",kind="ha_line_input")
        tone=b"".join(struct.pack("<h",round(10000*math.sin(2*math.pi*93.75*i/SAMPLE_RATE))) for i in range(FRAME_SAMPLES))
        r.audio.push(source,0,tone)
        s=r.command({"op":"start","request_id":"initial","zone_id":"DJ","devices":["lamp"],
            "effect":{**BASE,"audio_source":source,"dj_visual":TUNE,"spectrum_palette":"custom"}})["sessions"][0]
        self.assertEqual(s["auto_dj"]["phase_index"],1)
        seq=0
        def advance(to):
            nonlocal seq
            dt=FRAME_SAMPLES/SAMPLE_RATE
            while now[0]+dt<=to:
                now[0]+=dt;seq+=1;r.audio.push(source,seq,tone)
            now[0]=to;r.tick()
        for i,style in enumerate(DJ_AUTO_CYCLE):
            advance(10+i*15+4);state=r.state()
            phase=state["sessions"][0]["auto_dj"]
            self.assertTrue(phase["rendered"]);self.assertTrue(phase["source_live"])
            self.assertEqual(phase["phase_index"],i+1)
            self.assertEqual((phase["palette"],phase["motion"],phase["focus"]),(style.palette,style.motion,style.focus))
            self.assertAlmostEqual(phase["seconds_to_next"],11.)
            target=state["targets"]["lamp"]["target"]
            expected=palette_rgb(style.palette,(1.,0.,0.))
            self.assertTrue(all(abs(target[channel]-v)<1e-10 for channel,v in zip(("red","green","blue"),expected)),(style,target))
            self.assertLessEqual(target["brightness"],.63)
            self.assertEqual(state["audio_sources"][0]["beat_count"],0)
            if style.motion in ("scanner","beat_glow"):
                levels=[target["brightness"]]
                for _ in range(3):
                    advance(now[0]+1)
                    later=r.state()["targets"]["lamp"]["target"];levels.append(later["brightness"])
                    if style.motion=="beat_glow":self.assertEqual(target,later) # no fabricated pulse
                if style.motion=="scanner":self.assertGreater(max(levels)-min(levels),.01)
        self.assertEqual(r.state()["sessions"][0]["id"],s["id"])

    def test_manager_pending_before_first_render_and_stop_restore_intent(self):
        now=[10.];m=SessionManager(lambda:now[0]);m.audio_provider=lambda *_:SIG
        original=DeviceState(True,LightTarget(.1,.2,.3,.5))
        s=m.start("a","DJ",{"a":original},effect(),StopPolicy.RESTORE)
        self.assertFalse(m.dj_auto_state(s.id)["rendered"])
        m.render(s.id);self.assertTrue(m.dj_auto_state(s.id)["rendered"])
        intents=m.begin_stop(s.id,s.revision);self.assertEqual(len(intents),1)
        self.assertEqual(intents[0].state,original)
        self.assertIsNone(m.dj_auto_state(s.id))
        self.assertEqual(m.render(s.id),0)

if __name__=="__main__":unittest.main()
