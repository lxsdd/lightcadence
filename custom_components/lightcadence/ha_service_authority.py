"""Lease-fenced HA service execution for explicitly mapped single lights.

Not registered as an API or a runtime writer. The existing engine must supply
the lease authority and settle the result before releasing ownership. This
module does not infer a lease from a HA registry entry or a service response.
"""
import asyncio
import hashlib
import json
from dataclasses import dataclass
from math import isfinite

from homeassistant.core import Context, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event

from .ha_output import capture_reported_light, reported_restore_intent, matches_reported_light


@dataclass(frozen=True, slots=True)
class HABinding:
    registry_id: str
    entity_id: str
    device_id: str
    platform: str
    unique_id: str
    modes: tuple[str, ...]

    def __post_init__(self):
        if (not all(isinstance(v,str) and v for v in
                    (self.registry_id,self.entity_id,self.device_id,self.platform,self.unique_id))
                or not self.entity_id.startswith("light.") or self.platform=="group"
                or not isinstance(self.modes,tuple) or not self.modes
                or len(set(self.modes))!=len(self.modes)):
            raise ValueError("explicit single-light binding required")
        from .ha_output import MODES
        if not all(isinstance(v,str) and v in MODES for v in self.modes):
            raise ValueError("explicit supported modes required")


    @property
    def binding_sha256(self):
        """Versioned exact registry binding; never includes credentials."""
        return hashlib.sha256(json.dumps([1,self.registry_id,self.entity_id,self.device_id,
            self.platform,self.unique_id,list(self.modes)],separators=(",",":"),
            ensure_ascii=True).encode("ascii")).hexdigest()


class HAServiceAuthority:
    """One bounded HA transaction per bound device; no retry or fallback.

    owns(binding, lease) is an injected synchronous engine authority. It is
    checked before dispatch and after it settles. A matching HA state event
    with the unique service context is evidence of HA-reported convergence,
    not physical confirmation. Integrations that do not propagate context
    remain unconfirmed. No listener remains installed between operations.
    """
    def __init__(self,hass,owns,*,confirmation_timeout=2.0):
        if (not callable(owns) or type(confirmation_timeout) not in (int,float)
                or not isfinite(confirmation_timeout) or confirmation_timeout<=0):
            raise ValueError("explicit lease authority and finite timeout required")
        self.hass=hass
        self._owns=owns
        self._timeout=confirmation_timeout
        self._busy=set()

    def _identity(self,binding,lease):
        if not isinstance(binding,HABinding) or self._owns(binding,lease) is not True:
            return False
        registry=er.async_get(self.hass)
        entry=registry.async_get(binding.entity_id)
        if (entry is None or entry.disabled or entry.hidden or entry.domain!="light"
                or (entry.id,entry.device_id,entry.platform,entry.unique_id)!=
                   (binding.registry_id,binding.device_id,binding.platform,binding.unique_id)):
            return False
        if binding.modes==("brightness",):
            from .catalog import declared_light_modes
            if declared_light_modes(self.hass.states.get(entry.entity_id),entry)["color_modes"]!=["brightness"]:
                return False
        # A shared HA device can be a set of independent channels, but is
        # never assumed to be safe for a new unqualified output authority.
        if any(e.domain=="light" and e.device_id==binding.device_id and e.id!=entry.id
               for e in registry.entities.values()):
            return False
        return True

    def observe(self,binding,lease):
        """Identity-bound HA report, not fresh hardware readback."""
        if not self._identity(binding,lease):
            raise ValueError("HA light binding or lease unavailable")
        return capture_reported_light(self.hass.states.get(binding.entity_id),binding.modes)

    async def apply(self,binding,lease,expected,target):
        """Refused before dispatch; uncertain after dispatch; never auto-retry.

        Cancellation must not release the transaction while an HA service is
        still executing. The caller must retain its own engine lease until
        this coroutine returns or raises after settling.
        """
        if not isinstance(binding,HABinding):
            return "refused"
        key=binding.device_id
        if key in self._busy:
            return "refused"
        self._busy.add(key)
        task=asyncio.create_task(self._apply(binding,lease,expected,target))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    continue
            if not task.cancelled():
                task.exception()
            raise
        finally:
            self._busy.discard(key)

    async def _apply(self,binding,lease,expected,target):
        try:
            if not self._identity(binding,lease):
                return "refused"
            before=self.hass.states.get(binding.entity_id)
            if (not matches_reported_light(expected,before,binding.modes)
                    or target.mode not in binding.modes):
                return "refused"
            service,attrs=reported_restore_intent(target)
            # Refuse power-only snapshots for multi-mode lights; capture
            # would not be able to confirm the same full target afterward.
            if target.mode=="onoff" and set(binding.modes)!={"onoff"}:
                return "refused"
            # Kelvin ranges are specific to the enrolled entity, not merely
            # the generic parser range.
            if target.mode=="color_temp":
                for field,check in (("min_color_temp_kelvin",lambda x:target.color>=x),
                                    ("max_color_temp_kelvin",lambda x:target.color<=x)):
                    limit=before.attributes.get(field)
                    if limit is not None and (type(limit) is not int or not check(limit)):
                        return "refused"
        except (ValueError,TypeError,AttributeError,RuntimeError):
            return "refused"
        if expected==target:
            return "unchanged_reported"
        context=Context()
        changed=asyncio.Event()
        matching=False
        foreign=False

        @callback
        def state_changed(event):
            nonlocal matching,foreign
            state=event.data.get("new_state")
            if state is None or state.context.id!=context.id:
                foreign=True
            elif (state.last_updated>before.last_updated
                  and matches_reported_light(target,state,binding.modes)):
                matching=True
            changed.set()

        unsubscribe=async_track_state_change_event(self.hass,[binding.entity_id],state_changed)
        try:
            # There is no await between this last identity/state fence and
            # the awaited service call. HA external writers are not locked.
            if (not self._identity(binding,lease)
                    or self.hass.states.get(binding.entity_id) is not before):
                return "refused"
            try:
                await self.hass.services.async_call("light",service,
                    {"entity_id":binding.entity_id,**attrs},blocking=True,context=context)
                async with asyncio.timeout(self._timeout):
                    while True:
                        if foreign or not self._identity(binding,lease):
                            return "unconfirmed"
                        current=self.hass.states.get(binding.entity_id)
                        if (matching and current is not None
                                and current.context.id==context.id
                                and matches_reported_light(target,current,binding.modes)):
                            return "ha_reported"
                        changed.clear()
                        await changed.wait()
            except Exception:
                # A failure after service invocation may have changed the
                # lamp. Never claim refusal, retry or attempt another writer.
                return "unconfirmed"
        finally:
            unsubscribe()
