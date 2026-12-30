"""Local PCM ingestion and analysis; no recording, playback, or synthetic beats."""
from collections import deque
from dataclasses import dataclass
from math import isfinite, sqrt
from statistics import median
from time import monotonic
from uuid import uuid4

SAMPLE_RATE = 48000
FRAME_SAMPLES = 2048
FRAME_BYTES = FRAME_SAMPLES * 2
FRESH_SECONDS = .25
FADE_SECONDS = .5
BROWSER_SOURCE_IDLE_SECONDS = 5.
HA_AUDIO_KINDS = ("browser_file", "ha_line_input")
AMBIENT = (.06, .06, .06)
BEAT_DECAY_SECONDS = .22


@dataclass(frozen=True, slots=True)
class AudioSignal:
    """Immutable spectrum plus a decaying, observed onset. Iteration retains
    the existing three-band renderer contract. No predicted beat clock."""
    bands: tuple[float, float, float]
    beat_pulse: float = 0.
    visual_weight: float = 1.  # fades to zero as real PCM goes stale

    def __iter__(self):
        return iter(self.bands)

    def without_beat(self):
        return AudioSignal(self.bands, visual_weight=self.visual_weight)


@dataclass(frozen=True, slots=True)
class Features:
    rms: float
    bands: tuple[float, float, float]
    beat: bool
    bpm: float | None


class Analyzer:
    """Windowed real FFT, RMS bands and conservative bass onset estimate."""
    def __init__(self, *, dj=False):
        import numpy as np
        self.dj = dj
        self.previous_bands = None
        self.dj_flux = tuple(deque(maxlen=32) for _ in range(3))
        self.last_dj_bass_onset = None
        self.last_dj_candidate = None
        self.dj_candidate_intervals = deque(maxlen=4)
        self.np = np
        self.window = np.hanning(FRAME_SAMPLES)
        frequencies = np.fft.rfftfreq(FRAME_SAMPLES, 1 / SAMPLE_RATE)
        self.masks = [(frequencies >= lo) & (frequencies < hi)
                      for lo, hi in ((20, 250), (250, 2500), (2500, 24001))]
        self.norm = 2 / (FRAME_SAMPLES * float(np.sum(self.window ** 2)))
        self.previous = None
        self.flux = deque(maxlen=32)
        self.intervals = deque(maxlen=8)
        self.last_beat = None

    def analyze(self, pcm, at):
        if not isinstance(pcm, bytes) or len(pcm) != FRAME_BYTES or not isfinite(at):
            raise ValueError("invalid PCM frame")
        np = self.np
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float64) / 32768
        samples -= np.mean(samples)
        rms = float(np.sqrt(np.mean(samples ** 2)))
        power = np.abs(np.fft.rfft(samples * self.window)) ** 2 * self.norm
        power[-1] *= .5
        bands = tuple(min(1., float(np.sqrt(np.sum(power[m])))) for m in self.masks)
        delta = max(0., bands[0] - self.previous) if self.previous is not None else 0.
        threshold = max(.025, 2.5 * median(self.flux)) if self.flux else .025
        beat = (self.previous is not None and rms > .015 and delta > threshold
                and (self.last_beat is None or at - self.last_beat >= .25))
        if self.dj:
            # DJ input often has a steady bass bed and quieter kick, mids and
            # treble. Use separate measured band envelopes, not a BPM clock.
            # Recent measured bass onsets anchor the beat; off-beat hats
            # must not manufacture additional kick pulses. When no bass
            # onset has been observed recently, measured mid/high rises
            # can establish a beat even over a steady low-frequency bed.
            previous = self.previous_bands
            rises = tuple(max(0., v - old) for v, old in zip(bands, previous)) if previous else (0.,)*3
            thresholds = tuple(max(floor, 3 * median(history)) if history else floor
                               for floor, history in zip((.006, .012, .012), self.dj_flux))
            strong = tuple(previous is not None and d > t and d > .10 * old
                           for d, t, old in zip(rises, thresholds, previous or (0.,)*3))
            # Favor a recent measured bass rise, not a steady bass bed.
            # An observed low-band rise may count even when the absolute
            # bass energy is small. A steady bed alone does not veto mids.
            if strong[0] and rms > .008:self.last_dj_bass_onset = at
            recent_bass = self.last_dj_bass_onset is not None and at-self.last_dj_bass_onset < 1.35
            onset = strong[0] or (not recent_bass and (strong[1] or strong[2]))
            # A short refractory interval is permitted only after at least
            # three actual coherent fast onsets. A lone short tail never
            # relaxes the guard in a slower track. No predicted beat.
            observed = bool(previous is not None and rms > .008 and onset)
            if observed and (self.last_dj_candidate is None or at-self.last_dj_candidate >= .12):
                if self.last_dj_candidate is not None:
                    dt = at-self.last_dj_candidate
                    if .16 <= dt <= .29:self.dj_candidate_intervals.append(dt)
                    else:self.dj_candidate_intervals.clear()
                self.last_dj_candidate = at
            coherent_fast = (len(self.dj_candidate_intervals)>=3 and
                self.last_dj_candidate is not None and at-self.last_dj_candidate<=.29 and
                max(self.dj_candidate_intervals)-min(self.dj_candidate_intervals)<=FRAME_SAMPLES/SAMPLE_RATE+1e-8)
            min_interval = .16 if coherent_fast else .25
            beat = bool(observed and (self.last_beat is None or at-self.last_beat>=min_interval))
            for history, rise in zip(self.dj_flux, rises):
                history.append(rise)
            self.previous_bands = bands
        if beat:
            if self.last_beat is not None:
                interval = at - self.last_beat
                if (.16 if self.dj else .25) <= interval <= (2.1 if self.dj else 2.):
                    self.intervals.append(interval)
                else:
                    self.intervals.clear()
            self.last_beat = at
        if self.last_beat is not None and at - self.last_beat > (2.1 if self.dj else 2.):
            self.intervals.clear()
            self.last_beat = None
        self.previous = bands[0]
        self.flux.append(delta)
        bpm = None
        if len(self.intervals) >= 3:
            typical = median(self.intervals)
            if all(abs(i - typical) <= (max(.15 * typical, FRAME_SAMPLES/SAMPLE_RATE+1e-8) if self.dj else .15 * typical) for i in self.intervals):
                # Median is the stability gate, not a quantised beat clock.
                # Summing consecutive intervals cancels intermediate rounding errors.
                bpm = round(60 * len(self.intervals) / sum(self.intervals), 1)
            elif len(self.intervals) >= 6:
                # A predominantly regular measured pulse train may contain
                # one or two missed onsets. Accept only integer double
                # intervals with a clear majority of observed single beats.
                # This estimates display tempo only; it creates no beat event.
                singles = [i for i in self.intervals if abs(i - typical) <= .15 * typical]
                doubles = [i for i in self.intervals if abs(i - 2*typical) <= .15 * 2*typical]
                if (len(singles) >= 5 and 1 <= len(doubles) <= 2 and
                        len(singles) + len(doubles) == len(self.intervals)):
                    bpm = round(60 * (len(singles) + 2*len(doubles)) / sum(self.intervals), 1)
        return Features(rms, bands, beat, bpm)


@dataclass(slots=True)
class _Source:
    name: str
    analyzer: Analyzer
    kind: str = "stdin"
    clock_mapping: str = "arrival_only"
    read_time: float | None = None
    transit_seconds: float | None = None
    jitter_seconds: float | None = None
    sequence: int = -1
    source_time: float | None = None
    arrival: float | None = None
    features: Features | None = None
    beats: int = 0
    beat_at: float | None = None
    opened: float | None = None


class AudioHub:
    """Server-owned streams. One latest feature per source, no raw PCM retained.

    Sequence is the source sample clock (2048 samples per increment). Arrival
    uses engine monotonic time; neither is a measured playback clock mapping.
    """
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.sources = {}

    def _expire_browser(self, now):
        for sid, source in list(self.sources.items()):
            if source.kind in HA_AUDIO_KINDS and now - (source.arrival if source.arrival is not None else source.opened) >= BROWSER_SOURCE_IDLE_SECONDS:
                del self.sources[sid]

    def open(self, name, kind="stdin", clock_mapping="arrival_only"):
        if not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise ValueError("invalid audio source name")
        if (kind, clock_mapping) not in (("stdin", "arrival_only"), ("pulse_monitor", "local_read_monotonic"),
                                         ("pulse_microphone", "local_read_monotonic"), ("browser_file", "arrival_only"), ("ha_line_input", "arrival_only")):
            raise ValueError("unsupported source clock or kind")
        now = self.clock()
        self._expire_browser(now)
        if kind in HA_AUDIO_KINDS and any(s.kind in HA_AUDIO_KINDS for s in self.sources.values()):
            raise ValueError("browser source already active")
        source = str(uuid4())
        self.sources[source] = _Source(name.strip(), Analyzer(dj=kind == "ha_line_input"), kind, clock_mapping, opened=now)
        return source

    def close(self, source):
        if source not in self.sources:
            raise ValueError("unknown audio source")
        del self.sources[source]

    def push(self, source, sequence, pcm, read_time=None):
        now = self.clock()
        self._expire_browser(now)
        s = self.sources.get(source)
        if s is None or type(sequence) is not int or sequence < 0 or sequence <= s.sequence:
            raise ValueError("unknown source or stale audio sequence")
        if not isinstance(pcm, bytes) or len(pcm) != FRAME_BYTES:
            raise ValueError("invalid PCM frame length")
        if s.kind in HA_AUDIO_KINDS and s.arrival is not None and now - s.arrival < .01:
            raise ValueError("browser PCM frame rate exceeded")
        if s.arrival is not None and now < s.arrival:
            raise ValueError("nonmonotonic arrival")
        if s.clock_mapping == "local_read_monotonic":
            if (type(read_time) not in (int, float) or not isfinite(read_time) or
                    read_time < 0 or read_time > now or now - read_time > FRESH_SECONDS or
                    (s.read_time is not None and read_time < s.read_time)):
                raise ValueError("invalid or stale local read clock")
            transit = now - read_time
        elif read_time is not None:
            raise ValueError("unexpected local read clock")
        else:
            transit = None
        source_time = sequence * FRAME_SAMPLES / SAMPLE_RATE
        if not isfinite(source_time):
            raise ValueError("invalid source clock")
        if (sequence != s.sequence + 1 or (s.arrival is not None and now - s.arrival > FRESH_SECONDS)
                or (s.read_time is not None and read_time - s.read_time > FRESH_SECONDS)):
            s.analyzer = Analyzer(dj=s.kind == "ha_line_input")
            s.beat_at = None
        features = s.analyzer.analyze(pcm, source_time)
        if transit is not None:
            if s.transit_seconds is not None and sequence == s.sequence + 1 and now - s.arrival <= FRESH_SECONDS:
                delta = abs(transit - s.transit_seconds)
                s.jitter_seconds = delta if s.jitter_seconds is None else .875 * s.jitter_seconds + .125 * delta
            else:
                s.jitter_seconds = None
            s.transit_seconds = transit
            s.read_time = read_time
        s.sequence, s.source_time, s.arrival, s.features = sequence, source_time, now, features
        s.beats += int(features.beat)
        if features.beat:
            s.beat_at = read_time if s.clock_mapping == "local_read_monotonic" else now

    def is_live(self, source):
        """Admission uses the same freshness boundary as the status snapshot."""
        s = self.sources.get(source)
        if s is None or s.features is None:
            return False
        timestamp = s.read_time if s.read_time is not None else s.arrival
        return timestamp is not None and max(0., self.clock() - timestamp) <= FRESH_SECONDS

    @staticmethod
    def response_bands(bands):
        # Fixed, monotonic compression above a measured noise floor. No
        # automatic gain chasing, no cross-band copying or synthetic energy.
        return tuple(min(1., sqrt(max(0., v - .005) / .995)) for v in bands)

    def levels(self, source, at):
        s = self.sources.get(source)
        if s is None or s.arrival is None or s.features is None:
            return AMBIENT
        timestamp = s.read_time if s.read_time is not None else s.arrival
        fade = max(0., min(1., (at - timestamp - FRESH_SECONDS) / FADE_SECONDS))
        levels = self.response_bands(s.features.bands) if s.kind == "ha_line_input" else s.features.bands
        return tuple(v * (1 - fade) + base * fade for v, base in zip(levels, AMBIENT))

    def signal(self, source, at):
        # The source timestamp is arrival/read completion, not a measured
        # presentation clock. A discontinuity clears the onset; a missing,
        # stale or future sample can never generate a pulse.
        bands = self.levels(source, at)
        s = self.sources.get(source)
        pulse = 0.
        if s is not None and s.beat_at is not None and s.arrival is not None:
            timestamp = s.read_time if s.read_time is not None else s.arrival
            age = at - s.beat_at
            freshness = at - timestamp
            if (isfinite(age) and isfinite(freshness) and
                    0 <= age < BEAT_DECAY_SECONDS and 0 <= freshness <= FRESH_SECONDS):
                x = 1 - age / BEAT_DECAY_SECONDS
                pulse = x*x*(3-2*x)  # smooth bounded decay; no new onset.
        weight=0.
        if s is not None and s.features is not None and s.arrival is not None:
            timestamp=s.read_time if s.read_time is not None else s.arrival
            age=at-timestamp
            if isfinite(age) and age>=0:
                weight=1.-max(0.,min(1.,(age-FRESH_SECONDS)/FADE_SECONDS))
        return AudioSignal(bands, pulse, weight)

    def snapshot(self):
        now = self.clock()
        self._expire_browser(now)
        result = []
        for source, s in self.sources.items():
            timestamp = s.read_time if s.read_time is not None else s.arrival
            age = None if timestamp is None else max(0., now - timestamp)
            live = age is not None and age <= FRESH_SECONDS
            f = s.features if live else None
            result.append({"id": source, "name": s.name, "status": "live" if live else
                           "waiting" if age is None else "lost", "sequence": s.sequence,
                           "source_time": s.source_time, "age_seconds": age,
                           "rms": f.rms if f else None, "bands": list(f.bands) if f else None,
                           "beat_count": s.beats, "bpm": f.bpm if f else None,
                           **({"response_bands": list(self.response_bands(f.bands)) if f else None} if s.kind == "ha_line_input" else {}),
                           "kind": s.kind, "clock_mapping": s.clock_mapping,
                           "read_to_engine_seconds": s.transit_seconds if live else None,
                           "transport_jitter_seconds": s.jitter_seconds if live else None,
                           "playback_clock_verified": False})
        return result
