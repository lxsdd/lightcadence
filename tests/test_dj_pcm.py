"""Generated independent band/tempo reference, no recording or device I/O."""
import math
import unittest
import numpy as np
from engine.lightcadence_engine.audio import Analyzer, AudioHub, FRAME_SAMPLES, SAMPLE_RATE

DT = FRAME_SAMPLES/SAMPLE_RATE

def pcm(t, bpm, *, mode="mix", skip=0):
    x = t + np.arange(FRAME_SAMPLES)/SAMPLE_RATE
    period = 60/bpm
    beat = np.floor(x/period).astype(int)
    phase = x - beat*period
    pulse = np.exp(-phase/.045)
    if skip:
        pulse = np.where(beat % skip == 0, 0., pulse)
    if mode == "mix":
        # Bass bed, low kick, quieter middle and syncopated high components.
        v = (.12 + .085*pulse)*np.sin(2*np.pi*94*x)
        v += (.025 + .04*pulse)*np.sin(2*np.pi*980*x)
        hat = np.exp(-((x+period/2)%period)/.025)
        v += (.009+.022*hat)*np.sin(2*np.pi*6100*x)
    elif mode == "mid":
        v=(.01+.10*pulse)*np.sin(2*np.pi*980*x)
    elif mode == "steady":
        v=.15*np.sin(2*np.pi*94*x)+.025*np.sin(2*np.pi*980*x)+.012*np.sin(2*np.pi*6100*x)
    else:
        v=np.zeros_like(x)
    return np.round(v*32767).astype("<i2").tobytes()

def replay(bpm, mode, skip=0, enhanced=True):
    a=Analyzer(dj=enhanced)
    frames=[a.analyze(pcm(n*DT,bpm,mode=mode,skip=skip),n*DT)
            for n in range(round(35*60/bpm/DT))]
    return frames

class DjReference(unittest.TestCase):
    def test_136_dense_loop_detects_quieter_kicks(self):
        for bpm in (106,128,136,150):
            with self.subTest(bpm=bpm):
                f=replay(bpm,"mix")
                hits=sum(x.beat for x in f)
                print("DJ_REFERENCE",bpm,"hits",hits,"BPM",f[-1].bpm,flush=True)
                self.assertGreaterEqual(hits,29)
                self.assertLessEqual(hits,35)
                self.assertIsNotNone(f[-1].bpm)
                self.assertLessEqual(abs(f[-1].bpm-bpm),3)
    def test_missed_kick_display_only(self):
        f=replay(136,"mix",skip=7)
        self.assertIsNotNone(f[-1].bpm)
        self.assertLessEqual(abs(f[-1].bpm-136),3)
        self.assertLessEqual(sum(x.beat for x in f),30)
    def test_bass_poor_and_steady_and_silence(self):
        f=replay(136,"mid")
        self.assertIsNotNone(f[-1].bpm)
        self.assertLessEqual(abs(f[-1].bpm-136),3)
        for mode in ("steady","silence"):
            f=replay(136,mode)
            self.assertEqual(sum(x.beat for x in f),0)
            self.assertIsNone(f[-1].bpm)
    def test_irregular_onsets_not_forced_onto_clock(self):
        for intervals in ((.3,.7)*18,(.3,.4,.7,.9)*9,(.3,.6)*18):
            hits=[];t=0.
            for interval in intervals:
                t+=interval;hits.append(round(t/DT))
            a=Analyzer(dj=True)
            tone=(np.sin(np.arange(FRAME_SAMPLES)*2*np.pi*94/SAMPLE_RATE)*12000).astype("<i2").tobytes()
            for n in range(hits[-1]+1):
                f=a.analyze(tone if n in hits else bytes(FRAME_SAMPLES*2),n*DT)
            self.assertIsNone(f.bpm)
        # Tempo must expire after genuinely silent frames; no synthetic beat.
        a=Analyzer(dj=True)
        for n in range(120):
            a.analyze(pcm(n*DT,136),n*DT)
        for n in range(120,200):
            f=a.analyze(bytes(FRAME_SAMPLES*2),n*DT)
            self.assertFalse(f.beat)
        self.assertIsNone(f.bpm)

    def test_raw_fft_and_response_boundaries(self):
        a,b=Analyzer(),Analyzer(dj=True)
        for n in range(90):
            data=pcm(n*DT,136)
            u,v=a.analyze(data,n*DT),b.analyze(data,n*DT)
            self.assertEqual(u.bands,v.bands)
            self.assertEqual(u.rms,v.rms)
            r=AudioHub.response_bands(v.bands)
            self.assertTrue(all(0<=x<=1 for x in r))
            self.assertGreater(r[1],v.bands[1])
            self.assertGreater(r[2],v.bands[2])
        self.assertEqual(AudioHub.response_bands((0.,.001,.005)),(0.,0.,0.))
        self.assertEqual(AudioHub.response_bands((1.,1.,1.)),(1.,1.,1.))
    def test_line_hub_gap_clears_onset_and_response(self):
        now=[0.];hub=AudioHub(lambda:now[0]);sid=hub.open("DJ reference","ha_line_input")
        for n in range(200):
            now[0]=n*DT;hub.push(sid,n,pcm(n*DT,136))
        self.assertIsNotNone(hub.snapshot()[0]["bpm"])
        now[0]+=DT;hub.push(sid,204,pcm(now[0],136))
        self.assertIsNone(hub.snapshot()[0]["bpm"])
        self.assertEqual(hub.signal(sid,now[0]).beat_pulse,0.)
        now[0]+=1
        self.assertIsNone(hub.snapshot()[0]["response_bands"])
        self.assertEqual(hub.signal(sid,now[0]).beat_pulse,0.)

if __name__=="__main__":unittest.main()
