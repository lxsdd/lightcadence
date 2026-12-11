"""HA-side worker of the explicitly configured local dimmer channel.

Only a private injected binding set is used. No discovery, registry writes,
new public API, automatic enrollment, automatic reconnect or replay.
"""
import asyncio
import re
from aiohttp import WSMsgType, ClientSession, ClientTimeout, TraceConfig
from homeassistant.helpers import entity_registry as er
from .catalog import declared_light_modes
from .ha_service_authority import HABinding,HAServiceAuthority
from .ha_output import ReportedLight


class HAChannelWorker:
    def __init__(self,hass,bindings,*,confirmation_timeout=2.):
        rows=tuple(bindings)
        if (not rows or not all(isinstance(b,HABinding) and b.modes==("brightness",) for b in rows)
                or any(len({getattr(b,key) for b in rows})!=len(rows)
                       for key in ("registry_id","entity_id","device_id"))):
            raise ValueError("unique explicit dimmer bindings required")
        self.bindings={b.registry_id:b for b in rows}
        self._active=None
        self.authority=HAServiceAuthority(hass,lambda b,l:self._active==(b,l),
                                         confirmation_timeout=confirmation_timeout)
        self._started=False

    async def run(self,socket,ready=None):
        if self._started:
            raise ValueError("HA channel worker cannot reconnect")
        self._started=True
        await socket.send_json({"kind":"hello","devices":{d:b.binding_sha256 for d,b in self.bindings.items()}})
        if await socket.receive_json()!={"kind":"ready"}:
            raise ValueError("HA channel handshake refused")
        if ready is not None:
            ready.set()
        seq=0
        async for message in socket:
            if message.type is not WSMsgType.TEXT:
                break
            data=message.json()
            if (not isinstance(data,dict) or type(data.get("id")) is not int
                    or data["id"]!=seq+1 or not isinstance(data.get("device"),str)
                    or data["device"] not in self.bindings or not isinstance(data.get("lease"),str)
                    or not data["lease"]):
                break
            op=data.get("op")
            fields={"id","device","lease","op"}
            if (op=="read" and set(data)!=fields or op=="apply" and (
                    set(data)!=fields|{"expected","target"} or data["lease"]=="admission"
                    or any(type(data[k]) is not int or not 1<=data[k]<=255 for k in ("expected","target")))
                    or op not in ("read","apply")):
                break
            seq=data["id"]
            binding=self.bindings[data["device"]]
            self._active=(binding,data["lease"])
            try:
                if op=="read":
                    try:
                        report=self.authority.observe(*self._active)
                        result=report.brightness if report.mode=="brightness" and report.power else None
                    except ValueError:
                        result=None
                else:
                    result=await self.authority.apply(*self._active,
                        ReportedLight(True,"brightness",data["expected"]),
                        ReportedLight(True,"brightness",data["target"]))
            finally:
                self._active=None
            await socket.send_json({"id":seq,"result":result})


def enrolled_dimmer_bindings(hass,state):
    """Resolve only explicit engine profiles, never auto-enroll HA lights."""
    transports=state.get("device_transports")
    enrolled=state.get("enrolled_devices")
    if (not isinstance(transports,dict) or not isinstance(enrolled,(tuple,list))
            or not all(isinstance(d,str) for d in enrolled)):
        raise ValueError("invalid engine enrollment")
    selected={d for d in enrolled if isinstance(transports.get(d),dict)
              and transports[d].get("kind")=="ha_reported_dimmer"}
    if not selected:
        return ()
    entries=tuple(er.async_get(hass).entities.values())
    by_id={entry.id:entry for entry in entries}
    bindings=[]
    for identity in sorted(selected):
        entry=by_id.get(identity)
        if (entry is None or entry.domain!="light" or entry.hidden or entry.disabled
                or not entry.device_id or entry.platform=="group"
                or any(other.domain=="light" and other.device_id==entry.device_id
                       and other.id!=identity for other in entries)):
            raise ValueError("HA dimmer identity unavailable")
        modes=declared_light_modes(hass.states.get(entry.entity_id),entry)["color_modes"]
        if modes!=["brightness"]:
            raise ValueError("HA dimmer capabilities not declared")
        bindings.append(HABinding(entry.id,entry.entity_id,entry.device_id,
                                  entry.platform,entry.unique_id,("brightness",)))
    return tuple(bindings)


class HAChannelConnection:
    """One HA entry-owned lifecycle. Never reconnect automatically.

    The dedicated client rejects redirects before another request can be sent.
    A close drains the worker, including an already running HA service. The
    original engine retains recovery ownership on an uncertain disconnect.
    """
    def __init__(self,hass,base,token,channel_token,bindings):
        if (not isinstance(base,str) or re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/v1",base) is None
                or not all(isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_-]{32,}",v)
                           for v in (token,channel_token)) or token==channel_token):
            raise ValueError("explicit local HA channel credentials required")
        self.hass=hass
        self.base=base
        self._headers={"Authorization":"Bearer "+token,
                       "X-LightCadence-HA-Channel":channel_token}
        self.worker=HAChannelWorker(hass,bindings)
        self.session=None
        self.socket=None
        self.task=None
        self._started=False

    @property
    def connected(self):
        return self.socket is not None and not self.socket.closed and self.task is not None and not self.task.done()

    async def start(self):
        if self._started:
            raise ValueError("HA channel lifecycle already used")
        self._started=True
        trace=TraceConfig()
        async def reject_redirect(*_args):
            raise ValueError("HA channel redirects refused")
        trace.on_request_redirect.append(reject_redirect)
        self.session=ClientSession(timeout=ClientTimeout(total=5),trust_env=False,
                                   trace_configs=[trace])
        waiter=None
        try:
            async with asyncio.timeout(5):
                self.socket=await self.session.ws_connect(self.base+"/ha-channel",
                    headers=self._headers,max_msg_size=4096,heartbeat=15)
                ready=asyncio.Event()
                self.task=self.hass.async_create_background_task(
                    self.worker.run(self.socket,ready),"lightcadence-ha-channel")
                waiter=asyncio.create_task(ready.wait())
                await asyncio.wait((waiter,self.task),return_when=asyncio.FIRST_COMPLETED)
                if not ready.is_set() or self.task.done():
                    raise ValueError("HA channel handshake unavailable")
        except BaseException:
            await self.close()
            raise
        finally:
            if waiter is not None:
                waiter.cancel()
                await asyncio.gather(waiter,return_exceptions=True)

    async def close(self):
        try:
            if self.socket is not None:
                await self.socket.close()
            if self.task is not None:
                # The worker may still be settling a dispatched service.
                await asyncio.gather(self.task,return_exceptions=True)
        finally:
            if self.session is not None:
                await self.session.close()
            self.socket=None
            self.session=None
            self.task=None
            self._headers.clear()
