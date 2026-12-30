"""Deterministic linear-light effect targets; transport conversion is separate."""
from dataclasses import dataclass, asdict
from enum import StrEnum
from math import cos, isfinite, pi, nextafter, inf
import colorsys
from .tempo import TempoMap, Marker, decode_tempo, decode_markers, number
from .audio import AudioSignal


def linear_channel(channel: int) -> float:
    """Canonical 8-bit sRGB to normalized linear-light conversion."""
    if type(channel) is not int or not 0 <= channel <= 255:
        raise ValueError("invalid sRGB channel")
    value = channel / 255
    return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4


class EffectKind(StrEnum):
    RAINBOW = "rainbow"
    SCANNER = "scanner"
    PULSE = "pulse"
    AUDIO_SPECTRUM = "audio_spectrum"
    AUDIO_BEAT = "audio_beat"
    STATIC = "static"
    MIXED_STATIC = "mixed_static"
    WHITE = "white"
    LAYERED = "layered"
    TIMELINE = "timeline"


AUDIO_KINDS = (EffectKind.AUDIO_SPECTRUM, EffectKind.AUDIO_BEAT)


@dataclass(frozen=True, slots=True)
class LightTarget:
    red: float
    green: float
    blue: float
    brightness: float

    def __post_init__(self):
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool)
                   and isfinite(x) and 0 <= x <= 1
                   for x in (self.red, self.green, self.blue, self.brightness)):
            raise ValueError("linear-light components must be finite and in [0, 1]")


@dataclass(frozen=True, slots=True)
class PowerOffTarget(LightTarget):
    """Explicit scene power-only intent, never a black RGB frame."""
    red: float = 0.
    green: float = 0.
    blue: float = 0.
    brightness: float = 0.
    power_off: bool = True

    def __post_init__(self):
        LightTarget.__post_init__(self)
        if self.power_off is not True or any((self.red,self.green,self.blue,self.brightness)):
            raise ValueError("invalid power-only target")


@dataclass(frozen=True, slots=True)
class KelvinTarget(LightTarget):
    """Explicit white target; never infer Kelvin from arbitrary RGB."""
    kelvin: int

    def __post_init__(self):
        LightTarget.__post_init__(self)
        if (type(self.kelvin) is not int or not 1700 <= self.kelvin <= 6500
                or (self.red, self.green, self.blue) != (1, 1, 1)):
            raise ValueError("invalid explicit white target")


@dataclass(frozen=True, slots=True)
class Effect:
    kind: EffectKind
    period_seconds: float = 4.0
    brightness: float = 1.0
    color: tuple[float, float, float] = (1.0, 0.0, 0.0)
    width: float = 0.25
    audio_source: str | None = None
    layers: tuple['Layer', ...] = ()
    tracks: tuple['Track', ...] = ()
    loop: bool = True
    auto_end: bool = False
    tempo_map: TempoMap | None = None
    markers: tuple[Marker, ...] = ()
    kelvin: int | None = None

    def __post_init__(self):
        if not isinstance(self.kind, EffectKind):
            raise ValueError("unknown effect")
        if self.kind is EffectKind.MIXED_STATIC and not isinstance(self, MixedStaticEffect):
            raise ValueError("fixed scene requires explicit targets")
        if (not isinstance(self.period_seconds, (int, float))
                or isinstance(self.period_seconds, bool)
                or not isfinite(self.period_seconds) or self.period_seconds <= 0):
            raise ValueError("period must be positive and finite")
        if (not isinstance(self.width, (int, float)) or isinstance(self.width, bool)
                or not isfinite(self.width) or not 0 < self.width <= 1):
            raise ValueError("width must be in (0, 1]")
        if not isinstance(self.color, tuple) or len(self.color) != 3:
            raise ValueError("color must be an immutable RGB triple")
        LightTarget(*self.color, self.brightness)
        if self.kind is EffectKind.WHITE:
            KelvinTarget(*self.color, self.brightness, self.kelvin)
        elif self.kelvin is not None:
            raise ValueError("Kelvin requires explicit white effect")
        if not isinstance(self.layers, tuple) or not all(isinstance(layer, Layer) for layer in self.layers):
            raise ValueError("invalid layers")
        if type(self.loop) is not bool or not isinstance(self.tracks, tuple) or not all(isinstance(t, Track) for t in self.tracks):
            raise ValueError("invalid timeline")
        if type(self.auto_end) is not bool or (self.auto_end and (self.kind is not EffectKind.TIMELINE or self.loop)):
            raise ValueError("automatic stop requires a one-shot timeline")
        if not isinstance(self.markers, tuple) or not all(
                isinstance(m, Marker) and number(m.time) and m.time >= 0
                and isinstance(m.name, str) and m.name.strip() for m in self.markers):
            raise ValueError("invalid markers")
        if any(a.time >= b.time for a,b in zip(self.markers,self.markers[1:])):
            raise ValueError("markers must be strictly ordered")
        if self.tempo_map is not None and not isinstance(self.tempo_map, TempoMap):
            raise ValueError("invalid tempo map")
        if self.kind is not EffectKind.TIMELINE and (self.tempo_map is not None or self.markers):
            raise ValueError("musical timing requires timeline")
        if self.kind is EffectKind.TIMELINE:
            if not self.tracks or not any(t.clips for t in self.tracks) or self.layers:
                raise ValueError("timeline requires clips, not layers")
            if any(c.layer.effect.audio_source is not None and c.layer.effect.audio_source != self.audio_source
                   for t in self.tracks for c in t.clips):
                raise ValueError("one audio source per show")
            if any(m.time > self.authored_duration for m in self.markers):
                raise ValueError("marker outside timeline")
            if self.tempo_map is not None:
                for t in self.tracks:
                    for c in t.clips:
                        if self.seconds(c.start+c.duration) <= self.seconds(c.start):
                            raise ValueError("unrepresentable clip duration")
                if self.tempo_map.points[-1].beat > self.authored_duration:
                    raise ValueError("tempo point outside timeline")
            needs_audio = any(c.layer.effect.kind in AUDIO_KINDS for t in self.tracks for c in t.clips)
        elif self.tracks or self.loop is not True:
            raise ValueError("timeline fields require timeline effect")
        elif self.kind is EffectKind.LAYERED:
            if not self.layers or any(layer.effect.kind in (EffectKind.LAYERED, EffectKind.TIMELINE) for layer in self.layers):
                raise ValueError("nonempty flat layer stack required")
            if any(layer.effect.audio_source is not None and layer.effect.audio_source != self.audio_source for layer in self.layers):
                raise ValueError("one audio source per show")
            needs_audio = any(layer.effect.kind in AUDIO_KINDS for layer in self.layers)
        else:
            if self.layers:
                raise ValueError("layers require layered effect")
            needs_audio = self.kind in AUDIO_KINDS
        if needs_audio:
            if not isinstance(self.audio_source, str) or not self.audio_source.strip():
                raise ValueError("select an audio source")
        elif self.audio_source is not None:
            raise ValueError("audio source is only valid for audio effects")

    @property
    def authored_duration(self):
        return max((c.start + c.duration for t in self.tracks for c in t.clips), default=0.)

    def seconds(self, at):
        return self.tempo_map.seconds(at) if self.tempo_map is not None else at

    def authored_time(self, seconds):
        return self.tempo_map.beat(seconds) if self.tempo_map is not None else seconds

    @property
    def duration(self):
        return self.seconds(self.authored_duration)

    def validate_targets(self, devices):
        selected = set(devices)
        groups = self.layers if self.kind is EffectKind.LAYERED else self.tracks if self.kind is EffectKind.TIMELINE else ()
        covered = set()
        for group in groups:
            mask = group.devices
            if mask is not None and not set(mask) <= selected:
                raise ValueError("effect targets outside selected zone")
            if not isinstance(group, Track) or group.clips:
                covered.update(selected if mask is None else mask)
        if groups and covered != selected:
            raise ValueError("every selected lamp must belong to a nonempty layer or track")
        self.white_goals(devices)

    def _target_spans(self, device):
        if self.kind is EffectKind.LAYERED:
            return [(0., 1., layer, layer.opacity) for layer in self.layers
                    if layer.devices is None or device in layer.devices]
        if self.kind is EffectKind.TIMELINE:
            return [(c.start, c.start+c.duration, c.layer,
                     upper_product(c.layer.opacity, min(1., nextafter(max(
                         (key.value for key in c.keyframes), default=1.), inf))))
                    for track in self.tracks if track.devices is None or device in track.devices
                    for c in track.clips]
        return []

    def white_goals(self, devices):
        """Enumerate every declared white goal; reject undefined cross-mode blends."""
        goals = []
        for device in devices:
            if self.kind is EffectKind.WHITE:
                goals.append((device, self.kelvin))
                continue
            spans = self._target_spans(device)
            for i, (start, end, layer, _maximum) in enumerate(spans):
                if layer.effect.kind is not EffectKind.WHITE:
                    continue
                if layer.blend is not Blend.OVER or any(
                        i != j and start < b and a < end
                        for j, (a, b, _, _maximum) in enumerate(spans)):
                    raise ValueError("white targets require exclusive nonoverlapping lamp spans and over blend")
                goals.append((device, layer.effect.kelvin))
        return tuple(goals)

    def output_envelopes(self, device):
        """Conservative bounds over all time, input audio and allowed mixer gains.

        White spans are exclusive (the original white_goals contract).
        RGB composites are bounded by the renderer's normalized peak and master
        brightness, not by a sampled waveform. Empty/dark gaps add no CT level.
        Time bounds for timeline white spans are in authored units.
        """
        self.white_goals((device,))
        if self.kind is EffectKind.WHITE:
            return ({"mode":"kelvin","kelvin":self.kelvin,
                     "upper":self.brightness,"start":None,"end":None},)
        spans = self._target_spans(device)
        result = []
        for start,end,layer,opacity in spans:
            if layer.effect.kind is EffectKind.WHITE:
                result.append({"mode":"kelvin","kelvin":layer.effect.kelvin,
                    "upper":upper_product(layer.effect.brightness,opacity,self.brightness),
                    "start":start if self.kind is EffectKind.TIMELINE else None,
                    "end":end if self.kind is EffectKind.TIMELINE else None})
        if self.kind not in (EffectKind.LAYERED,EffectKind.TIMELINE) or any(
                layer.effect.kind is not EffectKind.WHITE for _,_,layer,_ in spans):
            result.append({"mode":"rgb","upper":self.brightness,"start":None,"end":None})
        return tuple(result)

    def render(self, elapsed: float, position: float, audio=None, device_id=None, group_gains=None, *, compact_bands=0, auto_elapsed=None) -> LightTarget:
        if (not isfinite(elapsed) or elapsed < 0 or
                not isfinite(position) or not 0 <= position <= 1):
            raise ValueError("invalid elapsed time or position")
        if self.kind is EffectKind.TIMELINE:
            duration = self.duration
            # Non-looping shows retain their lease and go dark at the end.
            # Explicit Stop uses the existing confirmed stop/restore path.
            if not self.loop and elapsed >= duration:
                return LightTarget(0., 0., 0., 0.)
            seconds = elapsed % duration if self.loop else elapsed
            at = self.authored_time(seconds)
            rgb = (0., 0., 0.)
            for index, track in enumerate(self.tracks):
                gain = 1. if group_gains is None else group_gains[index]
                if gain == 0.:
                    continue
                if track.devices is not None and device_id not in track.devices:
                    continue
                for clip in track.clips:
                    local = at - clip.start
                    if 0 <= local < clip.duration:
                        target = clip.layer.effect.render(max(0., seconds - self.seconds(clip.start)), position, audio)
                        rgb = compose_target(rgb, target, clip.level(local) * gain, clip.layer.blend)
            return finish_composition(rgb, self.brightness)
        if self.kind is EffectKind.STATIC:
            return LightTarget(*self.color, self.brightness)
        if self.kind is EffectKind.WHITE:
            return KelvinTarget(1, 1, 1, self.brightness, self.kelvin)
        if self.kind is EffectKind.LAYERED:
            rgb = (0., 0., 0.)
            for index, layer in enumerate(self.layers):
                gain = 1. if group_gains is None else group_gains[index]
                if gain == 0.:
                    continue
                if layer.devices is not None and device_id not in layer.devices:
                    continue
                target = layer.effect.render(elapsed, position, audio)
                rgb = compose_target(rgb, target, layer.opacity * gain, layer.blend)
            return finish_composition(rgb, self.brightness)
        if self.kind is EffectKind.AUDIO_BEAT:
            pulse = audio.beat_pulse if isinstance(audio, AudioSignal) else 0.
            if type(pulse) not in (int,float) or not isfinite(pulse) or not 0 <= pulse <= 1:
                raise ValueError("invalid beat envelope")
            # User's existing brightness ceiling and chosen color are
            # preserved. Quiet background, smooth onset decay, no strobe
            # generator or periodic extrapolation from estimated BPM.
            level = .08 + .92 * pulse
            return LightTarget(*self.color, min(self.brightness, self.brightness * level))
        if self.kind is EffectKind.AUDIO_SPECTRUM:
            bands = audio if audio is not None else (.06, .06, .06)
            LightTarget(*bands, 1.)
            # Spatially distribute bass, mids and treble across the existing path.
            x = position * 2
            weights = (max(0., 1 - x), 1 - abs(x - 1), max(0., x - 1))
            # Only implicit one/two-light spectrum layouts get compact coverage.
            # Explicit paths and nested layers retain their original mapping.
            if compact_bands == 1:
                weights = (1., 1., 1.)
            elif compact_bands == 2:
                weights = (1. - position, .5, position)
            rgb = tuple(a * w for a, w in zip(bands, weights))
            accent_factor=1.;scanner_mix=0.;beat_mix=0.;auto=None
            weight=audio.visual_weight if isinstance(audio,AudioSignal) else (0. if audio is None else 1.)
            if isinstance(self,SpectrumPaletteEffect) and self.variation_seconds:
                if type(weight) not in (int,float) or not isfinite(weight) or not 0<=weight<=1:
                    raise ValueError("invalid DJ visual envelope")
                auto=dj_auto_phase(elapsed if auto_elapsed is None else auto_elapsed,self.variation_seconds,self.spectrum_palette,self.motion_style)
                focus,accent_factor,scanner_mix,beat_mix=auto.mix_parameters()
                rgb=tuple(a*(1.+(w-1.)*weight) for a,w in zip(rgb,focus))
            peak = max(rgb)
            if isinstance(self, SpectrumPaletteEffect) and peak:
                def mapped(palette):
                    return (palette_rgb(palette,rgb,self.custom_colors) if palette is not None
                            else tuple(v/peak for v in rgb))
                manual_color=mapped(self.spectrum_palette)
                if auto is None:
                    color=manual_color
                else:
                    # Crossfade actual saturated palette targets. The
                    # stored manual selection is never mutated. During audio
                    # loss the real visual weight returns to manual fallback.
                    previous=mapped(auto.previous.palette)
                    current=mapped(auto.current.palette)
                    blended=(previous if auto.blend==0 else current if auto.blend==1 else
                             tuple(a+(b-a)*auto.blend for a,b in zip(previous,current)))
                    color=(manual_color if weight==0 else blended if weight==1 else
                           tuple(a+(b-a)*weight for a,b in zip(manual_color,blended)))
                raw_level=peak
                # The actual measured envelope drives gain and a bounded beat
                # accent. Unavailable/fading PCM cannot amplify standby light.
                pulse=audio.beat_pulse if isinstance(audio,AudioSignal) else 0.
                if any(type(v) not in (int,float) or not isfinite(v) or not 0<=v<=1 for v in (weight,pulse)):
                    raise ValueError("invalid DJ visual envelope")
                scaled=min(1.,raw_level*self.response_gain)
                floor=self.base_light*min(1.,raw_level/.08)
                tuned=floor+(1.-floor)*scaled
                tuned+=(1.-tuned)*self.beat_emphasis*pulse*accent_factor
                level=raw_level+(tuned-raw_level)*weight
                # Explicit full Auto-DJ owns motion while enabled. The
                # stored manual motion remains unchanged and is resumed
                # immediately when switching back to manual control.
                if auto is None:
                    if self.motion_style=="scanner":scanner_mix=1.
                    elif self.motion_style=="beat_glow":beat_mix=1.
                if scanner_mix:
                    phase=(elapsed%self.motion_period)/self.motion_period
                    center=1.-abs(2.*phase-1.)
                    beam=max(0.,1.-abs(position-center)/self.width)
                    level*=1.-(.82*(1.-beam))*scanner_mix*weight
                if beat_mix:
                    level*=1.-(.75*(1.-pulse))*beat_mix*weight
                return LightTarget(*color, self.brightness * min(1.,max(0.,level)))
            return LightTarget(*(v / peak if peak else 0. for v in rgb),
                               self.brightness * peak)
        phase = (elapsed % self.period_seconds) / self.period_seconds
        if self.kind is EffectKind.RAINBOW:
            return LightTarget(*colorsys.hsv_to_rgb((position + phase) % 1, 1, 1),
                               self.brightness)
        if self.kind is EffectKind.SCANNER:
            center = 1 - abs(2 * phase - 1)
            level = max(0.0, 1 - abs(position - center) / self.width)
        else:
            level = (1 - cos(2 * pi * phase)) / 2
        return LightTarget(*self.color, self.brightness * level)


# Fixed, bounded colour maps of bass/mids/highs. No change to measured bands,
# their spatial weighting, intensity envelope, or legacy renderer.
DJ_PALETTES = {
    "neon_rave": ((.48, 0., 1.), (0., .86, 1.), (1., 0., .30)),
    "golden_groove": ((1., .015, 0.), (1., .32, 0.), (.40, 0., 1.)),
    "midnight_galaxy": ((.015, 0., 1.), (0., 1., .46), (1., .58, 0.)),
}


def palette_rgb(name, contributions, custom=None):
    colors = custom if name=="custom" else DJ_PALETTES[name]
    mixed = tuple(sum(weight * color[channel] for weight, color in zip(contributions, colors))
                  for channel in range(3))
    low, high = min(mixed), max(mixed)
    if name=="custom":return tuple(value/high for value in mixed) if high else (0.,0.,0.)
    # Saturated themes: keep RGB chroma vivid rather than washing toward white.
    # On a near-neutral mixture, retain the strongest measured band colour;
    # no brightness or pulses are synthesized by a palette.
    if high - low <= high * .08:
        return colors[max(range(3), key=lambda index: contributions[index])]
    return tuple((value-low)/(high-low) for value in mixed)


# One continuous analyzer; only the rendering emphasis rotates. Smooth
# transition in the first fifth of each interval, capped at three seconds.
DJ_FOCUS_STYLES=(((1.,1.,1.),1.,0.,0.),((1.,.55,.45),.85,0.,0.),((.55,1.,.65),.55,0.,0.),((.45,.65,1.),.45,0.,0.),((1.,1.,1.),.8,1.,0.),((1.,1.,1.),1.,0.,1.))


def dj_focus(elapsed,seconds):
    if not seconds:return DJ_FOCUS_STYLES[0]
    phase=int(elapsed//seconds);local=elapsed%seconds
    current=DJ_FOCUS_STYLES[phase%len(DJ_FOCUS_STYLES)]
    if phase==0:return current
    previous=DJ_FOCUS_STYLES[(phase-1)%len(DJ_FOCUS_STYLES)]
    x=min(1.,local/min(3.,.2*seconds));x=x*x*(3.-2.*x)
    return (tuple(a+(b-a)*x for a,b in zip(previous[0],current[0])),*(a+(b-a)*x for a,b in zip(previous[1:],current[1:])))


# Full Auto-DJ is an opt-in render cycle, not an analyzer or a beat clock.
# All three built-in palettes pair exactly once with each motion and focus.
# Custom/classic manual choices are preserved and intentionally excluded
# from automatic rotation. This stable order can be audited and reproduced.
_DJ_FOCUS={"balanced":((1.,1.,1.),1.),
           "bass":((1.,.55,.45),.85),
           "mid":((.55,1.,.65),.55),
           "high":((.45,.65,1.),.45)}


@dataclass(frozen=True,slots=True)
class DJAutoStyle:
    palette: str | None
    focus: str
    motion: str

    def parameters(self):
        weights,accent=_DJ_FOCUS[self.focus]
        return weights,accent,float(self.motion=="scanner"),float(self.motion=="beat_glow")


DJ_AUTO_CYCLE=tuple(DJAutoStyle(*row) for row in (
    ("neon_rave","bass","spectrum"),
    ("golden_groove","mid","scanner"),
    ("midnight_galaxy","high","beat_glow"),
    ("neon_rave","high","scanner"),
    ("golden_groove","bass","beat_glow"),
    ("midnight_galaxy","mid","spectrum"),
    ("neon_rave","mid","beat_glow"),
    ("golden_groove","high","spectrum"),
    ("midnight_galaxy","bass","scanner"),
))


@dataclass(frozen=True,slots=True)
class DJAutoPhase:
    phase: int
    current: DJAutoStyle
    previous: DJAutoStyle
    blend: float
    remaining: float

    def mix_parameters(self):
        p,c=self.previous.parameters(),self.current.parameters()
        x=self.blend
        return (tuple(a+(b-a)*x for a,b in zip(p[0],c[0])),*(a+(b-a)*x for a,b in zip(p[1:],c[1:])))


def dj_auto_phase(elapsed,seconds,manual_palette=None,manual_motion="spectrum"):
    """Same bounded server clock for rendering and read-only phase status."""
    if type(seconds) is not int or not 15<=seconds<=600 or not isfinite(elapsed) or elapsed<0:
        raise ValueError("invalid Auto-DJ clock")
    phase=int(elapsed//seconds);local=elapsed%seconds
    current=DJ_AUTO_CYCLE[phase%len(DJ_AUTO_CYCLE)]
    previous=(DJ_AUTO_CYCLE[(phase-1)%len(DJ_AUTO_CYCLE)] if phase else
              DJAutoStyle(manual_palette,"balanced",manual_motion))
    x=min(1.,local/min(3.,.2*seconds));x=x*x*(3.-2.*x)
    return DJAutoPhase(phase,current,previous,x,seconds-local)


@dataclass(frozen=True, slots=True)
class SpectrumPaletteEffect(Effect):
    """Explicit live-only DJ colour palette. Default Effect/schema remains unchanged."""
    spectrum_palette: str | None = None
    response_gain: float = 1.
    base_light: float = 0.
    beat_emphasis: float = 0.
    variation_seconds: int = 0
    motion_style: str = "spectrum"
    motion_period: float = 4.
    custom_colors: tuple[tuple[float,float,float],...] | None = None

    def __post_init__(self):
        Effect.__post_init__(self)
        if (self.kind is not EffectKind.AUDIO_SPECTRUM or self.spectrum_palette is not None and
                (type(self.spectrum_palette) is not str or self.spectrum_palette not in (*DJ_PALETTES,"custom"))):
            raise ValueError("invalid DJ spectrum palette")
        if any(type(v) not in (int,float) or not isfinite(v) or not lo<=v<=hi for v,lo,hi in
               ((self.response_gain,1.,4.),(self.base_light,0.,.25),(self.beat_emphasis,0.,.65))):
            raise ValueError("invalid DJ visual adjustment")
        if type(self.variation_seconds) is not int or (self.variation_seconds!=0 and not 15<=self.variation_seconds<=600):
            raise ValueError("invalid DJ variation time")
        if type(self.motion_style) is not str or self.motion_style not in ("spectrum","scanner","beat_glow") or type(self.motion_period) not in (int,float) or not isfinite(self.motion_period) or not 1.5<=self.motion_period<=12.:
            raise ValueError("invalid DJ motion style")
        if self.custom_colors is not None:
            if not isinstance(self.custom_colors,tuple) or len(self.custom_colors)!=3 or any(not isinstance(c,tuple) or len(c)!=3 for c in self.custom_colors):
                raise ValueError("invalid DJ custom palette")
            for color in self.custom_colors:
                LightTarget(*color,1.)
                if not any(color):raise ValueError("invalid black palette band")
        if self.spectrum_palette=="custom" and self.custom_colors is None:
            raise ValueError("custom DJ colours required")


def decode_dj_visual(raw):
    required={"response_gain","base_light","beat_emphasis","variation_seconds"}
    if not isinstance(raw,dict) or not required<=raw.keys() or not raw.keys()<=required|{"motion_style","motion_period","custom_colors"}:
        raise ValueError("invalid DJ visual fields")
    if any(type(raw[k]) not in (int,float) or not isfinite(raw[k]) or not lo<=raw[k]<=hi for k,lo,hi in
           (("response_gain",1.,4.),("base_light",0.,.25),("beat_emphasis",0.,.65))):
        raise ValueError("invalid DJ visual adjustment")
    if type(raw["variation_seconds"]) is not int or (raw["variation_seconds"]!=0 and not 15<=raw["variation_seconds"]<=600):
        raise ValueError("invalid DJ variation time")
    values=raw.copy()
    if "custom_colors" in raw:
        colors=raw["custom_colors"]
        if not isinstance(colors,list) or len(colors)!=3 or any(not isinstance(c,list) or len(c)!=3 for c in colors):
            raise ValueError("invalid DJ custom palette")
        values["custom_colors"]=tuple(tuple(c) for c in colors)
    return values


@dataclass(frozen=True, slots=True)
class GroupStaticEffect(Effect):
    """Live-only shared colour/brightness with explicit neutral-only members.

    The physical runtime verifies the exact mask against configured profiles.
    The original session owns every member; there is no secondary writer.
    """
    neutral_devices: tuple[str, ...] = ()

    def __post_init__(self):
        Effect.__post_init__(self)
        if (self.kind is not EffectKind.STATIC or not isinstance(self.neutral_devices,tuple)
                or not all(isinstance(d,str) and d.strip() for d in self.neutral_devices)
                or len(set(self.neutral_devices))!=len(self.neutral_devices)
                or not .01<=self.brightness<=1 or not any(self.color)):
            raise ValueError("invalid adaptive group target")

    def validate_targets(self, devices):
        Effect.validate_targets(self,devices)
        if not set(self.neutral_devices)<=set(devices):
            raise ValueError("neutral group members outside selection")

    def render(self,elapsed,position,audio=None,device_id=None,group_gains=None):
        target=Effect.render(self,elapsed,position,audio,device_id,group_gains)
        return LightTarget(1.,1.,1.,target.brightness) if device_id in self.neutral_devices else target


@dataclass(frozen=True, slots=True)
class MixedStaticEffect(Effect):
    """Fixed nominal intent; unchanged (None) never becomes a lease member."""
    mixed_targets: tuple[tuple[str, LightTarget | None], ...] = ()

    def __post_init__(self):
        Effect.__post_init__(self)
        if (self.kind is not EffectKind.MIXED_STATIC or self.brightness != 1
                or self.color != (1.,0.,0.) or self.period_seconds != 4.
                or self.width != .25 or not isinstance(self.mixed_targets,tuple)
                or not self.mixed_targets):
            raise ValueError("invalid fixed scene")
        ids = []
        active = False
        for row in self.mixed_targets:
            if (not isinstance(row,tuple) or len(row)!=2 or not isinstance(row[0],str)
                    or not row[0].strip()):
                raise ValueError("invalid fixed scene identity")
            device,target = row
            ids.append(device)
            if target is None:
                continue
            active = True
            if (not isinstance(target,LightTarget) or
                    (not isinstance(target,PowerOffTarget) and
                     (target.brightness<=0 or max(target.red,target.green,target.blue)<=0))):
                raise ValueError("fixed scene ON target must be positive and nonblack")
        if not active or len(set(ids))!=len(ids):
            raise ValueError("fixed scene requires unique identities and explicit output")

    def validate_targets(self, devices):
        if set(devices)!={d for d,t in self.mixed_targets if t is not None}:
            raise ValueError("fixed scene membership must exactly match explicit output")

    def white_goals(self, devices):
        selected=set(devices)
        return tuple((d,t.kelvin) for d,t in self.mixed_targets
                     if d in selected and isinstance(t,KelvinTarget))

    def power_off_devices(self):
        return {d for d,t in self.mixed_targets if isinstance(t,PowerOffTarget)}

    def render(self,elapsed,position,audio=None,device_id=None,group_gains=None):
        if not isfinite(elapsed) or elapsed<0 or not isfinite(position) or not 0<=position<=1:
            raise ValueError("invalid elapsed time or position")
        for d,target in self.mixed_targets:
            if d==device_id and target is not None:
                return target
        raise ValueError("unchanged or unknown fixed scene participant")

    def output_envelopes(self,device):
        target=self.render(0.,0.,device_id=device)
        if isinstance(target,PowerOffTarget):
            return ()
        return ({"mode":"kelvin" if isinstance(target,KelvinTarget) else "rgb",
                 **({"kelvin":target.kelvin} if isinstance(target,KelvinTarget) else {}),
                 "upper":target.brightness,"start":None,"end":None},)


def decode_mixed_static(value):
    expected={"kind","period_seconds","brightness","color","width","mixed_targets"}
    if (set(value)!=expected or value["period_seconds"]!=4.
            or value["brightness"]!=1. or value["color"]!=[1.,0.,0.]
            or value["width"]!=.25
            or any(type(value[k]) not in (int,float) for k in ("period_seconds","brightness","width"))
            or not isinstance(value["mixed_targets"],dict)):
        raise ValueError("invalid fixed scene preset")
    targets=[]
    base={"red","green","blue","brightness"}
    for device,raw in sorted(value["mixed_targets"].items(),key=lambda row:str(row[0])):
        if raw is None:
            target=None
        elif not isinstance(raw,dict):
            raise ValueError("invalid fixed scene target")
        elif set(raw)==base:
            target=LightTarget(**raw)
        elif set(raw)==base|{"kelvin"}:
            target=KelvinTarget(**raw)
        elif set(raw)==base|{"power_off"}:
            target=PowerOffTarget(**raw)
        else:
            raise ValueError("invalid fixed scene target fields")
        targets.append((device,target))
    return MixedStaticEffect(EffectKind.MIXED_STATIC,mixed_targets=tuple(targets))


def upper_product(*values):
    # All factors are in [0,1]. Outward rounding also covers underflow of a
    # positive authored value before the positive calibration floor is applied.
    if not all(values):
        return 0.
    result = 1.
    for value in values:
        result = min(1., nextafter(result * value, inf))
    return result


class Blend(StrEnum):
    OVER = "over"
    ADD = "add"
    MAX = "max"


@dataclass(frozen=True, slots=True)
class Layer:
    effect: Effect
    opacity: float = 1.
    blend: Blend = Blend.OVER
    devices: tuple[str, ...] | None = None

    def __post_init__(self):
        validate_mask(self.devices)
        if not isinstance(self.effect, Effect) or isinstance(self.effect,GroupStaticEffect) or self.effect.kind in (EffectKind.LAYERED, EffectKind.TIMELINE, EffectKind.MIXED_STATIC):
            raise ValueError("invalid layer effect")
        if type(self.opacity) not in (int, float) or not isfinite(self.opacity) or not 0 <= self.opacity <= 1:
            raise ValueError("invalid layer opacity")
        if not isinstance(self.blend, Blend):
            raise ValueError("invalid blend")


@dataclass(frozen=True, slots=True)
class Keyframe:
    time: float
    value: float
    curve: str = "linear"

    def __post_init__(self):
        if (type(self.time) not in (int, float) or not isfinite(self.time) or self.time < 0
                or type(self.value) not in (int, float) or not isfinite(self.value) or not 0 <= self.value <= 1
                or self.curve not in ("linear", "hold", "smooth")):
            raise ValueError("invalid opacity keyframe")


@dataclass(frozen=True, slots=True)
class Clip:
    start: float
    duration: float
    layer: Layer
    fade_in: float = 0.
    fade_out: float = 0.
    keyframes: tuple[Keyframe, ...] = ()

    def __post_init__(self):
        if (not all(type(v) in (int, float) and isfinite(v) and v >= 0
                    for v in (self.start, self.duration, self.fade_in, self.fade_out))
                or self.duration <= 0 or not isfinite(self.start + self.duration)
                or self.start + self.duration <= self.start
                or self.fade_in + self.fade_out > self.duration or not isinstance(self.layer, Layer)
                or self.layer.devices is not None
                or not isinstance(self.keyframes, tuple)
                or not all(isinstance(k, Keyframe) and k.time <= self.duration for k in self.keyframes)
                or any(a.time >= b.time for a, b in zip(self.keyframes, self.keyframes[1:]))):
            raise ValueError("invalid clip timing")

    def level(self, local):
        level = 1.
        if self.keyframes:
            level = self.keyframes[0].value
            for a, b in zip(self.keyframes, self.keyframes[1:]):
                if local < b.time:
                    x = max(0., (local - a.time) / (b.time - a.time))
                    if a.curve == "hold":
                        x = 0.
                    elif a.curve == "smooth":
                        x = x * x * (3 - 2 * x)
                    level = a.value + (b.value - a.value) * x
                    break
                level = b.value
        fade = min(1., local / self.fade_in if self.fade_in else 1.,
                   (self.duration - local) / self.fade_out if self.fade_out else 1.)
        return self.layer.opacity * level * max(0., fade)


@dataclass(frozen=True, slots=True)
class Track:
    name: str
    clips: tuple[Clip, ...]
    devices: tuple[str, ...] | None = None

    def __post_init__(self):
        validate_mask(self.devices)
        if (not isinstance(self.name, str) or not self.name.strip()
                or not isinstance(self.clips, tuple) or not all(isinstance(c, Clip) for c in self.clips)):
            raise ValueError("invalid track")


def validate_mask(mask):
    if mask is not None and (not isinstance(mask, tuple) or not mask
            or not all(isinstance(d, str) and d.strip() for d in mask)
            or len(set(mask)) != len(mask)):
        raise ValueError("invalid device mask")


def decode_mask(obj):
    if "devices" not in obj:
        return None
    if not isinstance(obj["devices"], list):
        raise ValueError("device mask must be a list")
    result = tuple(obj["devices"])
    validate_mask(result)
    return result


def compose_target(base, target, opacity, blend):
    if isinstance(base, KelvinTarget):
        raise ValueError("overlapping explicit white targets are undefined")
    if isinstance(target, KelvinTarget):
        if max(base) or blend is not Blend.OVER:
            raise ValueError("overlapping explicit white targets are undefined")
        return KelvinTarget(1, 1, 1, target.brightness * opacity, target.kelvin)
    return blend_linear(base, target, opacity, blend)


def finish_composition(base, brightness):
    if isinstance(base, KelvinTarget):
        return KelvinTarget(1, 1, 1, base.brightness * brightness, base.kelvin)
    peak = max(base)
    return LightTarget(*(v / peak if peak else 0. for v in base), peak * brightness)


def blend_linear(base, target, opacity, blend):
    """Combine premultiplied linear-light energy; normalize once at the output."""
    if isinstance(target, KelvinTarget):
        raise ValueError("explicit white target cannot use RGB blending")
    rgb = (target.red, target.green, target.blue)
    # Effect brightness determines coverage for OVER, so a scanner's dark
    # region reveals the underlying ambient layer rather than erasing it.
    alpha = opacity * target.brightness
    if blend is Blend.OVER:
        return tuple(a * (1 - alpha) + b * alpha for a, b in zip(base, rgb))
    if blend is Blend.ADD:
        return tuple(min(1., a + b * alpha) for a, b in zip(base, rgb))
    return tuple(max(a, b * alpha) for a, b in zip(base, rgb))


def decode_effect(value, *, template=False):
    """Shared API/preset parser. Persisted presets never contain live source IDs."""
    if isinstance(value, dict) and ({"spectrum_palette","dj_visual"} & value.keys()):
        if template or value.get("kind") != "audio_spectrum":
            raise ValueError("DJ spectrum customization is live-only")
        name = value.get("spectrum_palette")
        if "spectrum_palette" in value and (type(name) is not str or name not in (*DJ_PALETTES,"custom")):
            raise ValueError("invalid DJ spectrum palette")
        tuning=decode_dj_visual(value["dj_visual"]) if "dj_visual" in value else {}
        common = decode_effect({k:v for k,v in value.items() if k not in ("spectrum_palette","dj_visual")})
        return SpectrumPaletteEffect(common.kind, period_seconds=common.period_seconds,
            brightness=common.brightness, color=common.color, width=common.width,
            audio_source=common.audio_source, spectrum_palette=name, **tuning)
    if isinstance(value,dict) and value.get("kind") == "mixed_static":
        return decode_mixed_static(value)
    if isinstance(value,dict) and "neutral_devices" in value:
        raw=value["neutral_devices"]
        if (template or value.get("kind")!="static" or not isinstance(raw,list) or not raw):
            raise ValueError("neutral group mask is live-only")
        common=decode_effect({k:v for k,v in value.items() if k!="neutral_devices"})
        return GroupStaticEffect(common.kind,period_seconds=common.period_seconds,
            brightness=common.brightness,color=common.color,width=common.width,
            neutral_devices=tuple(raw))
    base = {"kind", "period_seconds", "brightness", "color", "width"}
    if not isinstance(value, dict) or "kind" not in value or not value.keys() <= base | {"kelvin", "layers", "tracks", "loop", "auto_end", "tempo_map", "markers"} | (set() if template else {"audio_source"}):
        raise ValueError("invalid effect fields")
    if template and not base <= value.keys():
        raise ValueError("incomplete preset")
    params = dict(value)
    kind = EffectKind(params.pop("kind"))
    if ("kelvin" in params) != (kind is EffectKind.WHITE):
        raise ValueError("explicit Kelvin required only for white effect")
    if kind is EffectKind.WHITE and "color" not in params:
        params["color"] = [1, 1, 1]
    raw_layers = params.pop("layers", None)
    raw_tracks = params.pop("tracks", None)
    loop = params.pop("loop", True)
    auto_end = params.pop("auto_end", False)
    tempo_map = decode_tempo(params.pop("tempo_map")) if "tempo_map" in params else None
    markers = decode_markers(params.pop("markers")) if "markers" in params else ()
    if kind is not EffectKind.TIMELINE and any(k in value for k in ("tracks", "loop", "auto_end", "tempo_map", "markers")):
        raise ValueError("timeline fields require timeline effect")
    if "color" in params:
        if not isinstance(params["color"], list):
            raise ValueError("invalid color")
        params["color"] = tuple(params["color"])
    if kind is EffectKind.TIMELINE:
        if raw_layers is not None or not isinstance(raw_tracks, list):
            raise ValueError("select timeline tracks")
        source = params.get("audio_source")
        tracks = []
        for track in raw_tracks:
            if not isinstance(track, dict) or not {"name", "clips"} <= track.keys() or not track.keys() <= {"name", "clips", "devices"} or not isinstance(track["clips"], list):
                raise ValueError("invalid timeline track")
            clips = []
            for raw in track["clips"]:
                if not isinstance(raw, dict) or set(raw) != {"start", "duration", "layer", "fade_in", "fade_out", "keyframes"}:
                    raise ValueError("invalid clip fields")
                layer = raw["layer"]
                if not isinstance(layer, dict) or set(layer) != {"effect", "opacity", "blend"}:
                    raise ValueError("invalid clip layer")
                child = layer["effect"]
                if not isinstance(child, dict) or not base <= child.keys() or not child.keys() <= base | {"kelvin"} or child["kind"] in ("layered", "timeline", "mixed_static"):
                    raise ValueError("invalid clip effect")
                if child["kind"] in ("audio_spectrum", "audio_beat"):
                    if template:
                        source = "selection-required"
                    child = {**child, "audio_source": source}
                if not isinstance(raw["keyframes"], list):
                    raise ValueError("invalid keyframes")
                keys = []
                for key in raw["keyframes"]:
                    if not isinstance(key, dict) or set(key) != {"time", "value", "curve"}:
                        raise ValueError("invalid keyframe fields")
                    keys.append(Keyframe(**key))
                clips.append(Clip(raw["start"], raw["duration"], Layer(decode_effect(child), layer["opacity"], Blend(layer["blend"])),
                                  raw["fade_in"], raw["fade_out"], tuple(keys)))
            tracks.append(Track(track["name"], tuple(clips), decode_mask(track)))
        params.update(tracks=tuple(tracks), loop=loop, auto_end=auto_end, audio_source=source, tempo_map=tempo_map, markers=markers)
    elif kind is EffectKind.LAYERED:
        if not isinstance(raw_layers, list) or not raw_layers:
            raise ValueError("select layers")
        source = params.get("audio_source")
        layers = []
        for raw in raw_layers:
            if not isinstance(raw, dict) or not {"effect", "opacity", "blend"} <= raw.keys() or not raw.keys() <= {"effect", "opacity", "blend", "devices"}:
                raise ValueError("invalid layer fields")
            child = raw["effect"]
            if not isinstance(child, dict) or not base <= child.keys() or not child.keys() <= base | {"kelvin"} or child["kind"] in ("layered", "timeline", "mixed_static"):
                raise ValueError("invalid nested effect")
            if child["kind"] in ("audio_spectrum", "audio_beat"):
                if template:
                    source = "selection-required"
                child = {**child, "audio_source": source}
            layers.append(Layer(decode_effect(child), raw["opacity"], Blend(raw["blend"]), decode_mask(raw)))
        params.update(layers=tuple(layers), audio_source=source)
    elif raw_layers is not None:
        raise ValueError("layers require layered effect")
    elif template and kind in AUDIO_KINDS:
        params["audio_source"] = "selection-required"
    return Effect(kind, **params)


def encode_preset(spec):
    if isinstance(spec,SpectrumPaletteEffect):
        raise ValueError("DJ spectrum palette is live-only")
    if isinstance(spec,GroupStaticEffect):
        raise ValueError("live group must be authored as a scene before saving")
    result = {"kind": spec.kind.value, "period_seconds": spec.period_seconds,
              "brightness": spec.brightness, "color": list(spec.color), "width": spec.width}
    if isinstance(spec,MixedStaticEffect):
        result["mixed_targets"]={d:None if t is None else asdict(t) for d,t in spec.mixed_targets}
    if spec.kind is EffectKind.WHITE:
        result["kelvin"] = spec.kelvin
    if spec.kind is EffectKind.LAYERED:
        result["layers"] = [{"effect": encode_preset(layer.effect), "opacity": layer.opacity,
                             "blend": layer.blend.value, **({"devices": list(layer.devices)} if layer.devices is not None else {})} for layer in spec.layers]
    if spec.kind is EffectKind.TIMELINE:
        result["loop"] = spec.loop
        if spec.tempo_map is not None:
            result["tempo_map"] = [p._asdict() for p in spec.tempo_map.points]
        if spec.markers:
            result["markers"] = [m._asdict() for m in spec.markers]
        if spec.auto_end:
            result["auto_end"] = True
        result["tracks"] = [{"name": t.name, **({"devices": list(t.devices)} if t.devices is not None else {}), "clips": [{"start": c.start, "duration": c.duration,
            "fade_in": c.fade_in, "fade_out": c.fade_out, "layer": {"effect": encode_preset(c.layer.effect),
            "opacity": c.layer.opacity, "blend": c.layer.blend.value},
            "keyframes": [{"time": k.time, "value": k.value, "curve": k.curve} for k in c.keyframes]}
            for c in t.clips]} for t in spec.tracks]
    return result
