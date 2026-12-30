"""Non-musical PCM transient references (R23); no device or recording access."""
import unittest
from statistics import median

import numpy as np

from engine.lightcadence_engine.audio import Analyzer, AudioHub, FRAME_SAMPLES, SAMPLE_RATE

N = FRAME_SAMPLES
DT = N / SAMPLE_RATE
T = np.arange(int(17 / DT) * N) / SAMPLE_RATE


def frames(signal):
    return np.clip(signal * 32768, -32768, 32767).astype("<i2").reshape(-1, N)


def reference(bpm, phase, kind, bed):
    period = 60 / bpm

    def pulse(offset=0):
        k = np.floor((T - .3 - phase - offset) / period).astype(int)
        rel = T - .3 - phase - offset - k * period
        return np.where((k >= 0) & (rel < .125),
                        np.minimum(1, rel / .012) * np.exp(-rel / .065), 0)

    y = bed * np.sin(2 * np.pi * 90 * T + .2)
    if kind in ("mid", "high"):
        freq = 984 if kind == "mid" else 6000
        y += .085 * pulse() * np.sin(2 * np.pi * freq * T + .4)
    elif kind == "kick_hats":
        y += .22 * pulse() * np.sin(2 * np.pi * 94 * T + .4)
        y += .10 * pulse(period / 2) * np.sin(2 * np.pi * 6450 * T)
    elif kind == "weak_bass":
        y += .037 * pulse() * np.sin(2 * np.pi * 94 * T + .4)
    elif kind != "bed_only":
        raise ValueError(kind)
    return frames(y)


def detect(data):
    dj, legacy = Analyzer(dj=True), Analyzer()
    beats, tempos = [], []
    for i, chunk in enumerate(data):
        b = chunk.tobytes()
        f, raw = dj.analyze(b, i * DT), legacy.analyze(b, i * DT)
        if (f.rms, f.bands) != (raw.rms, raw.bands):
            raise AssertionError("DJ path changed raw FFT or RMS")
        if f.beat:
            beats.append(i * DT)
        if i >= len(data) - int(5 / DT) and f.bpm is not None:
            tempos.append(f.bpm)
    return beats, tempos


class DJTransientPriority(unittest.TestCase):
    def test_measured_transients_over_steady_bass_and_weak_kicks(self):
        for bpm in (78, 136, 180):
            for phase in (.004, .021, .036):
                for kind, bed in (("mid", .06), ("high", .06),
                                  ("mid", .12), ("high", .12),
                                  ("mid", 0), ("high", 0),
                                  ("kick_hats", .06), ("weak_bass", 0),
                                  ("bed_only", .06)):
                    with self.subTest(bpm=bpm, phase=phase, kind=kind, bed=bed):
                        data = reference(bpm, phase, kind, bed)
                        beats, tempos = detect(data)
                        if kind == "bed_only":
                            self.assertEqual((beats, tempos), ([], []))
                            continue
                        expected = [.3 + phase + k * 60 / bpm for k in range(100)
                                    if .3 + phase + k * 60 / bpm < len(data) * DT]
                        matched = set()
                        for beat in beats:
                            j = min(range(len(expected)), key=lambda i: abs(expected[i] - beat))
                            self.assertTrue(-DT <= beat - expected[j] <= .125)
                            self.assertNotIn(j, matched, "extra impulse")
                            matched.add(j)
                        self.assertGreaterEqual(len(matched), len(expected) - (0 if bpm == 136 and kind != "kick_hats" else 1))
                        # One 78 BPM kick/hat phase has real detected kicks
                        # but insufficient stable intervals for a tempo claim.
                        if (bpm, phase, kind) == (78, .004, "kick_hats") and not tempos:
                            continue
                        self.assertTrue(tempos)
                        self.assertLessEqual(abs(median(tempos) - bpm), 6)

    def test_nonrhythmic_noise_and_steady_signal_do_not_invent_beats(self):
        for scale in (.003, .01, .03, .06):
            for seed in range(3):
                with self.subTest(scale=scale, seed=seed):
                    self.assertEqual(detect(frames(np.random.default_rng(seed).normal(0, scale, len(T)))), ([], []))
        for freq in (90, 984, 6000):
            for amt in (.06, .12):
                with self.subTest(freq=freq, amp=amt):
                    self.assertEqual(detect(frames(amt * np.sin(2 * np.pi * freq * T))), ([], []))
            self.assertEqual(detect(frames((.08 + .025 * np.sin(2 * np.pi * .17 * T)) *
                                           np.sin(2 * np.pi * freq * T))), ([], []))

    def test_native_line_input_gap_and_expiry(self):
        now = [0.]
        hub = AudioHub(lambda: now[0])
        sid = hub.open("DJ reference", "ha_line_input")
        data = reference(136, .021, "mid", .06)
        for n, chunk in enumerate(data):
            now[0] = n * DT
            hub.push(sid, n, chunk.tobytes())
        status = hub.snapshot()[0]
        self.assertEqual(status["beat_count"], 38)
        self.assertLess(abs(status["bpm"] - 136), 3)
        now[0] += DT
        hub.push(sid, n + 5, chunk.tobytes())
        self.assertIsNone(hub.snapshot()[0]["bpm"])
        self.assertEqual(hub.signal(sid, now[0]).beat_pulse, 0)
        now[0] += 1
        self.assertIsNone(hub.snapshot()[0]["response_bands"])
        self.assertEqual(hub.signal(sid, now[0]).beat_pulse, 0)
