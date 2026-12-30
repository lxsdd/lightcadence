"""Explicit local HA-report channel for the original engine-owned sessions.

One authenticated peer, one in-flight request, no replay after disconnect.
Only a provably idle clean close permits a new explicit lifecycle connection.
Only the existing owner/reservation may issue an operation.
"""
import asyncio
import hmac
from math import isfinite

from aiohttp import web, WSMsgType
from .ha_reported import HAReportedDimmerAdapter, dimmer_state, reported_brightness


class HAChannel:
    def __init__(self, *, timeout=10.):
        if type(timeout) not in (int,float) or not isfinite(timeout) or timeout<=0:
            raise ValueError("finite HA channel timeout required")
        self.timeout=timeout
        self.sessions=None
        self.socket=None
        self.retired=False
        self.connected=False
        self._lock=asyncio.Lock()
        self._pending=None
        self._sequence=0

    def bind(self,sessions):
        if self.sessions is not None:
            raise ValueError("HA channel already bound")
        adapters={d:a for d,a in sessions._adapters.items() if isinstance(a,HAReportedDimmerAdapter)}
        if not adapters or any(a.authority is not self for a in adapters.values()):
            raise ValueError("explicit matching HA adapters required")
        self.sessions=sessions
        self.devices=frozenset(adapters)
        self.bindings={d:a.profile.binding_sha256 for d,a in adapters.items()}
        if any(value is None for value in self.bindings.values()):
            raise ValueError("exact HA binding digests required")

    def _owns(self,profile,lease,write):
        return (self.sessions is not None and profile.device_id in self.devices
                and self.sessions._adapters[profile.device_id].profile==profile
                and isinstance(lease,str) and bool(lease)
                and (not write or lease!="admission")
                and self.sessions.ha_lease(profile.device_id)==lease)

    async def read(self,profile,lease):
        reply=await self._request(profile,lease,"read")
        if type(reply) is not int or not 1<=reply<=255:
            raise OSError("HA state report unavailable")
        return dimmer_state(reply)

    async def apply(self,profile,lease,expected,target):
        result=await self._request(profile,lease,"apply",
            expected=reported_brightness(expected),target=reported_brightness(target))
        if not isinstance(result,str) or result not in ("refused","unconfirmed","ha_reported","unchanged_reported"):
            raise OSError("HA service report unavailable")
        return result

    async def _request(self,profile,lease,op,**args):
        async with self._lock:
            if not self.connected or self.retired or not self._owns(profile,lease,op=="apply"):
                raise OSError("HA channel or session unavailable")
            ws=self.socket
            self._sequence+=1
            seq=self._sequence
            future=asyncio.get_running_loop().create_future()
            self._pending=(seq,future)
            try:
                async with asyncio.timeout(self.timeout):
                    await ws.send_json({"id":seq,"device":profile.device_id,"lease":lease,"op":op,**args})
                    result=await asyncio.shield(future)
                if not self._owns(profile,lease,op=="apply"):
                    raise OSError("HA session no longer current")
                return result
            except BaseException:
                # A delivered write may still be settling at HA. Retire this
                # channel rather than replaying or granting another peer.
                self.retired=True
                self.connected=False
                await ws.close()
                raise
            finally:
                self._pending=None
                if not future.done():
                    future.cancel()

    def _idle(self):
        journal=self.sessions.journal
        return (self._pending is None and not self._lock.locked()
                and journal is not None and not journal.fault
                and all(self.sessions.ha_lease(d) is None and d not in journal.records
                        for d in self.devices))

    def status(self):
        return {"configured":True,"connected":self.connected,"retired":self.retired}

    async def serve(self,request):
        if self.socket is not None or self.retired:
            return web.json_response({"error":"ha_channel_unavailable"},status=409)
        ws=web.WebSocketResponse(max_msg_size=4096,heartbeat=15)
        self.socket=ws
        try:
            await ws.prepare(request)
            async with asyncio.timeout(self.timeout):
                hello=await ws.receive_json()
            if (not isinstance(hello,dict) or set(hello)!={"kind","devices"}
                    or hello["kind"]!="hello" or not isinstance(hello["devices"],dict)
                    or hello["devices"]!=self.bindings):
                await ws.close(code=1008)
                return ws
            self._sequence=0
            self.connected=True
            await ws.send_json({"kind":"ready"})
            async for message in ws:
                if message.type is not WSMsgType.TEXT:
                    break
                data=message.json()
                pending=self._pending
                if (not isinstance(data,dict) or set(data)!={"id","result"}
                        or pending is None or type(data["id"]) is not int
                        or data["id"]!=pending[0] or pending[1].done()):
                    break
                pending[1].set_result(data["result"])
        except (ValueError,TypeError,OSError,asyncio.TimeoutError):
            pass
        finally:
            # Only a normal idle close after all settled requests permits a
            # fresh explicit HA lifecycle. An uncertain or active peer loss
            # is terminal for this engine instance; never replay a write.
            self.retired=self.retired or (self.connected and
                (ws.close_code!=1000 or not self._idle()))
            self.connected=False
            self.socket=None
            if self._pending is not None and not self._pending[1].done():
                self._pending[1].set_exception(OSError("HA channel disconnected"))
            await ws.close()
        return ws


def register_ha_channel(app,runtime,channel,token):
    if not isinstance(channel,HAChannel):
        raise ValueError("explicit HA channel required")
    channel.bind(runtime.physical)
    expected=token.encode("ascii")

    async def handler(request):
        if not hmac.compare_digest(request.headers.get("X-LightCadence-HA-Channel","").encode("utf-8"),expected):
            return web.json_response({"error":"unauthorized"},status=401)
        return await channel.serve(request)

    app.router.add_get("/v1/ha-channel",handler)
