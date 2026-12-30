"""Native HA diagnostic review lifecycle. No new lamp poll or restart path."""
import asyncio
from datetime import timedelta
from time import time

from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later, async_track_state_change_event, async_track_time_interval,
)

from .client import EngineError
from .quota_maintenance import GUARD, async_collect_review, project_fleet_plan

EVENT="lightcadence_quota_maintenance_reviewed"
REVIEW_INTERVAL=timedelta(minutes=15)


class QuotaMonitor:
    """Observe existing Guard entity changes; timer covers unchanged caches and late load.

    Subscribe to HA state events, not DataUpdateCoordinator listeners: adding
    provider listeners could cause otherwise inactive provider polling. All
    review traffic stays on the authenticated loopback engine API.
    """
    def __init__(self,hass,client,collector=async_collect_review,clock=time):
        self.hass=hass
        self.client=client
        self.collector=collector
        self.clock=clock
        self.report=None
        self._source=None
        self._last_signature=None
        self._lock=asyncio.Lock()
        self._interval=None
        self._unlisten=None
        self._entities=()
        self._delay=None
        self._task=None
        self._dirty=False
        self.closed=False
        self.status="not_reviewed"

    def _provider(self):
        entries=self.hass.config_entries.async_entries(GUARD)
        if len(entries)==1 and entries[0].state.value=="loaded":
            return entries[0]
        return None

    def _provider_identity(self):
        entry=self._provider()
        return (entry.entry_id,id(getattr(entry,"runtime_data",None))) if entry is not None else None

    @callback
    def start(self):
        if self.closed or self._interval is not None:
            raise ValueError("invalid quota monitor lifecycle")
        self._interval=async_track_time_interval(self.hass,self._tick,REVIEW_INTERVAL)
        self._tick(None)

    @callback
    def _tick(self,_now):
        if self.closed:
            return
        entry=self._provider()
        entities=tuple(sorted(e.entity_id for e in er.async_get(self.hass).entities.values()
                              if entry is not None and e.config_entry_id==entry.entry_id and not e.disabled))
        if entities!=self._entities:
            if self._unlisten is not None:
                self._unlisten()
                self._unlisten=None
            self._entities=entities
            if entities:
                self._unlisten=async_track_state_change_event(self.hass,list(entities),self._changed)
        if entry is not None:
            self.request()
        else:
            self.report=None
            self._source=None
            self.status="provider_not_loaded"

    @callback
    def _changed(self,_event):
        if self._provider() is not None:
            self.request()

    @callback
    def request(self):
        if self.closed:
            return
        self._dirty=True
        if self._task is None and self._delay is None:
            self._delay=async_call_later(self.hass,1,self._launch)

    @callback
    def _launch(self,_now):
        self._delay=None
        if self.closed:
            return
        self._dirty=False
        self._task=self.hass.async_create_task(self._run(),"LightCadence quota cache review")
        self._task.add_done_callback(self._done)

    @callback
    def _done(self,task):
        if self._task is task:
            self._task=None
        if not task.cancelled() and task.exception() is not None:
            self.report=None
            self.status="review_unavailable"
        if self._dirty and not self.closed:
            self.request()

    async def _run(self):
        if self._provider() is None:
            self.report=None
            self.status="provider_not_loaded"
            return
        try:
            await self.review()
        except (EngineError,ValueError,TypeError,KeyError,AttributeError,OSError):
            self.report=None
            self.status="review_unavailable"
            self._emit(("review_unavailable",),{"status":"review_unavailable","automatic_restart_enabled":False})

    @callback
    def _emit(self,signature,payload):
        if not self.closed and signature!=self._last_signature:
            self._last_signature=signature
            self.hass.bus.async_fire(EVENT,payload)

    async def review(self):
        async with self._lock:
            if self.closed:
                raise EngineError("maintenance_monitor_unloaded")
            source=self._provider_identity()
            try:
                result=await self.collector(self.hass,self.client)
                if self.closed or source!=self._provider_identity():
                    raise EngineError("maintenance_provider_changed")
                plan=result["fleet_plan"]
                if plan.get("automatic_restart_enabled") is not False:
                    raise ValueError("unexpected maintenance action")
            except (EngineError,ValueError,TypeError,KeyError,AttributeError,OSError):
                # Manual and scheduled review share the same invalidation.
                # A failed fresh review must not keep presenting an older
                # positive diagnostic as current.
                self.report=None
                self._source=None
                self.status="review_unavailable"
                self._emit(("review_unavailable",),{"status":self.status,"automatic_restart_enabled":False})
                raise
            self.report=result
            self._source=source
            self.status=result["provider_status"]
            # Ignore ordinary uptime increments and observation age; only
            # meaningful planning state changes notify HA automations.
            signature=(result["instance_id"],self.status,plan["window_open"],
                       tuple(sorted(plan["counts"].items())),
                       tuple(plan["preventive_review_order"]),tuple(plan["overflow_attention"]),
                       tuple((d,r["classification"],r["reported_power"],tuple(r["blockers"]))
                             for d,r in sorted(plan["devices"].items())))
            self._emit(signature,{"status":self.status,"automatic_restart_enabled":False,
                "counts":dict(plan["counts"]),"window_open":plan["window_open"],"reviewed_at":plan["reviewed_at"]})
            return result

    @callback
    def snapshot(self,instance_id):
        # A cached diagnostic must not survive provider/engine replacement or
        # clock reversal as if it were current. Never return an action ticket.
        if self.report is None:
            return {"status":self.status,"automatic_restart_enabled":False}
        plan=self.report["fleet_plan"]
        now=self.clock()
        if self.report["instance_id"]!=instance_id or self._source!=self._provider_identity():
            return {"status":"stale_review","automatic_restart_enabled":False}
        try:
            projected=project_fleet_plan(plan,now)
        except (ValueError,TypeError,KeyError):
            return {"status":"stale_review","automatic_restart_enabled":False}
        return {"status":self.status,"automatic_restart_enabled":False,
                "review_age_seconds":now-plan["reviewed_at"],"fleet_plan":projected}

    async def stop(self):
        self.closed=True
        for cancel in (self._interval,self._unlisten,self._delay):
            if cancel is not None:
                cancel()
        self._interval=self._unlisten=self._delay=None
        if self._task is not None:
            task=self._task
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        self.report=None
        self._entities=()
        self.status="unloaded"
