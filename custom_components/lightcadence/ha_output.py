"""Capability-aware HA-reported light state and single-entity service intents.

Pure contract: no network, service calls, credentials or physical confirmation.
A later cooperating authority must fence identity, lease, event freshness and
actual dispatch. Exact comparison of reported attributes is not optical/native
readback. Never use a cached snapshot as proof of exclusive control.
"""
from dataclasses import dataclass
from math import isfinite

MODES = ("onoff","brightness","white","color_temp","hs","xy","rgb","rgbw","rgbww")
_COLOR_FIELDS = {
    "hs": ("hs_color", ((0,360),(0,100)), False),
    "xy": ("xy_color", ((0,1),(0,1)), False),
    "rgb": ("rgb_color", ((0,255),)*3, True),
    "rgbw": ("rgbw_color", ((0,255),)*4, True),
    "rgbww": ("rgbww_color", ((0,255),)*5, True),
}


@dataclass(frozen=True, slots=True)
class ReportedLight:
    power: bool
    mode: str
    brightness: int | None = None
    color: tuple | int | None = None


def _integer(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def _number(value, lo, hi):
    return type(value) in (int,float) and lo <= value <= hi and isfinite(value)


def _color(mode, value):
    if mode == "color_temp":
        if not _integer(value,1700,6500):
            raise ValueError("incomplete_color")
        return value
    field,ranges,integer=_COLOR_FIELDS[mode]
    check=_integer if integer else _number
    if (not isinstance(value,(tuple,list)) or len(value)!=len(ranges)
            or not all(check(v,*bounds) for v,bounds in zip(value,ranges,strict=True))):
        raise ValueError("incomplete_color")
    return tuple(value)


def capture_reported_light(state, modes):
    """Only supported, restorable HA-visible attributes, not physical state.

    Off dimmers/colour lights have potentially hidden last-on attributes.
    Turning them on to restore those attributes is not an implicit permission.
    Refuse them for now, rather than invent brightness/colour or power-cycle.
    """
    if state is None or state.state not in ("on","off"):
        raise ValueError("unavailable")
    if (not isinstance(modes,(list,tuple)) or not modes
            or not all(isinstance(m,str) and m in MODES for m in modes)):
        raise ValueError("capabilities_unknown")
    attrs=state.attributes
    if attrs.get("effect") not in (None,"off"):
        raise ValueError("effect_active")
    power=state.state=="on"
    mode=attrs.get("color_mode")
    if set(modes)=={"onoff"} and mode in (None,"onoff"):
        return ReportedLight(power,"onoff")
    if not power:
        raise ValueError("off_latent_state_unknown")
    if not isinstance(mode,str) or mode not in modes or mode=="onoff":
        raise ValueError("mode_unknown")
    brightness=attrs.get("brightness")
    if not _integer(brightness,1,255):
        raise ValueError("incomplete_brightness")
    color=None
    if mode=="color_temp":
        color=_color(mode,attrs.get("color_temp_kelvin"))
        lo,hi=attrs.get("min_color_temp_kelvin"),attrs.get("max_color_temp_kelvin")
        if ((lo is not None and (type(lo) is not int or color<lo))
                or (hi is not None and (type(hi) is not int or color>hi))):
            raise ValueError("incomplete_color")
    elif mode in _COLOR_FIELDS:
        color=_color(mode,attrs.get(_COLOR_FIELDS[mode][0]))
    return ReportedLight(True,mode,brightness,color)


def reported_restore_intent(snapshot):
    """Return a service and attributes only, never dispatch or expand targets.

    The caller must add a currently verified, explicitly enrolled single
    entity, not an area/group, under the original engine's exclusive lease.
    """
    if not isinstance(snapshot,ReportedLight) or type(snapshot.power) is not bool:
        raise ValueError("invalid_snapshot")
    mode=snapshot.mode
    if mode=="onoff":
        if snapshot.brightness is not None or snapshot.color is not None:
            raise ValueError("invalid_snapshot")
        return ("turn_on" if snapshot.power else "turn_off"),{}
    if (not snapshot.power or mode not in MODES
            or not _integer(snapshot.brightness,1,255)):
        raise ValueError("invalid_snapshot")
    if mode in ("brightness","white"):
        if snapshot.color is not None:
            raise ValueError("invalid_snapshot")
        return "turn_on",{"white" if mode=="white" else "brightness":snapshot.brightness}
    value=_color(mode,snapshot.color)
    field="color_temp_kelvin" if mode=="color_temp" else _COLOR_FIELDS[mode][0]
    return "turn_on",{"brightness":snapshot.brightness,field:value}


def matches_reported_light(snapshot, state, modes):
    """Exact comparison only; no acknowledgement/freshness/physical claim."""
    try:
        reported_restore_intent(snapshot)
        return capture_reported_light(state,modes)==snapshot
    except ValueError:
        return False


def reported_setup_review(state,modes):
    """Allowlisted capability diagnostic for the existing HA catalog."""
    try:
        snapshot=capture_reported_light(state,modes)
        reported_restore_intent(snapshot)
    except ValueError as exc:
        return {"status":"blocked","reason":str(exc)}
    return {"status":"reported_snapshot","reason":None}
