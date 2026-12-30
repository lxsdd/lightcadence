"""Narrow injected HA dimmer adapter for the existing session coordinator.

No deployment/configuration entry point. This first mode only changes positive
brightness on already-on, explicitly bound dimmers and restores the exact
HA-reported brightness. HA reports are not independent physical observations.
"""
from dataclasses import dataclass
from math import isfinite
import re

from .effects import LightTarget, KelvinTarget, PowerOffTarget
from .output import DeviceOutput
from .sessions import DeviceState, SessionError


@dataclass(frozen=True, slots=True)
class HAReportedDimmer:
    device_id: str
    ha_registry_id: str
    interval: float = 1.0
    binding_sha256: str | None = None

    def __post_init__(self):
        if (not isinstance(self.device_id,str) or not self.device_id
                or self.device_id!=self.ha_registry_id
                or type(self.interval) not in (int,float)
                or not isfinite(self.interval) or self.interval<1
                or (self.binding_sha256 is not None and (not isinstance(self.binding_sha256,str)
                    or re.fullmatch(r"[a-f0-9]{64}",self.binding_sha256) is None))):
            raise ValueError("explicit HA dimmer identity and cadence required")

    @property
    def transport(self):
        return "ha_reported_dimmer"

    def snapshot_mode(self,state):
        return "ha_reported_brightness"


def dimmer_state(brightness):
    if type(brightness) is not int or not 1<=brightness<=255:
        raise ValueError("invalid reported brightness")
    return DeviceState(True,LightTarget(1,1,1,brightness/255))


def reported_brightness(state):
    if (not isinstance(state,DeviceState) or not state.power
            or state.kelvin is not None or state.native_hsv is not None
            or type(state.target) is not LightTarget
            or (state.target.red,state.target.green,state.target.blue)!=(1,1,1)):
        raise ValueError("unsupported HA dimmer snapshot")
    level=round(state.target.brightness*255)
    if state!=dimmer_state(level):
        raise ValueError("noncanonical HA dimmer snapshot")
    return level


class HAReportedDimmerAdapter:
    """Use the original output worker, owner and durable restore intent.

    The injected authority must implement read(profile,lease) and
    apply(profile,lease,expected,target). Only correlated HA reports count.
    A foreign or uncertain result latches failure and retains recovery.
    """
    state_port=None

    def __init__(self,profile,authority,lease_for):
        self.profile=profile
        self.authority=authority
        self.lease_for=lease_for
        self.last=None
        self.failed=False

    def supports_state(self,state):
        try:
            reported_brightness(state)
            return True
        except ValueError:
            return False

    async def observe(self):
        lease=self.lease_for(self.profile.device_id)
        if lease is None:
            raise SessionError("HA dimmer lease unavailable")
        state=await self.authority.read(self.profile,lease)
        if not self.supports_state(state):
            raise SessionError("complete HA-reported dimmer state unavailable")
        return state

    async def acquire(self,original):
        if self.last is not None or await self.observe()!=original:
            raise SessionError("HA dimmer snapshot changed during admission")
        self.last=original
        self.failed=False

    def release(self):
        self.last=None
        self.failed=False

    def terminal_failure(self):
        return self.last is None or self.failed

    async def maintain(self):
        if self.terminal_failure():
            raise OSError("HA dimmer output unavailable")

    async def send_frame(self,frame):
        await self.maintain()
        target=frame.target
        lease=self.lease_for(self.profile.device_id)
        if (frame.device_id!=self.profile.device_id or lease!=frame.session_id
                or isinstance(target,(KelvinTarget,PowerOffTarget))
                or (target.red,target.green,target.blue)!=(1,1,1)
                or round(target.brightness*255)<1):
            self.failed=True
            raise OSError("unsupported HA dimmer frame")
        desired=dimmer_state(round(target.brightness*255))
        if desired==self.last:
            return False
        try:
            outcome=await self.authority.apply(self.profile,lease,self.last,desired)
        except BaseException:
            self.failed=True
            raise
        if outcome!="ha_reported":
            self.failed=True
            raise OSError("HA dimmer output unconfirmed")
        self.last=desired
        return True

    async def apply_stop(self,intent):
        # Never overwrite a foreign/uncertain state on an automatic restore.
        if (self.terminal_failure() or intent.device_id!=self.profile.device_id
                or self.lease_for(intent.device_id)!=intent.session_id
                or not self.supports_state(intent.state)):
            return False
        try:
            current=await self.observe()
            if current!=self.last:
                self.failed=True
                return False
            if current==intent.state:
                return True
            outcome=await self.authority.apply(self.profile,intent.session_id,current,intent.state)
            if outcome=="ha_reported":
                self.last=intent.state
                return True
        except Exception:
            pass
        self.failed=True
        return False

    async def verify_stop(self,intent):
        # Even a failed write ACK may be reconciled by a fresh correlated
        # HA report for the exact existing lease; no apply is called.
        if (self.last is None or intent.device_id!=self.profile.device_id
                or self.lease_for(intent.device_id)!=intent.session_id
                or not self.supports_state(intent.state)):
            return False
        return await self.observe()==intent.state

    def output_profile(self,release):
        return DeviceOutput(self,self.profile.interval,prepare=self.maintain,
                            release=release,terminal=self.terminal_failure)
