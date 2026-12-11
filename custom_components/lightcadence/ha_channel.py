"""HA-side worker of the explicitly configured local dimmer channel.

Only a private injected binding set is used. No discovery, registry writes,
new public API, automatic enrollment, automatic reconnect or replay.
"""
from aiohttp import WSMsgType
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
