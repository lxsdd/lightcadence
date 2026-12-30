"""Private, separately authenticated authority channel for the original transaction.

Not registered by normal deployment. The remote backend is a trusted execution
authority, not proof of actual exclusive hardware ownership. Never accept
browser commands or cached evidence as an authority response.
"""
import asyncio
from contextlib import asynccontextmanager
import hmac
import json

from aiohttp import web, WSMsgType
from .chroma import _unique_pairs
from .sessions import Conflict

PATH="/v1/maintenance/authority"
RPC_TIMEOUT=20
TOTAL_TIMEOUT=120


async def receive(ws,timeout):
    msg=await ws.receive(timeout=timeout)
    if msg.type!=WSMsgType.TEXT:
        raise OSError("maintenance authority disconnected")
    value=json.loads(msg.data,object_pairs_hook=_unique_pairs)
    if not isinstance(value,dict):
        raise ValueError("invalid authority message")
    return value


def binding(profile):
    return {"device_id":profile.device_id,"ha_registry_id":profile.ha_registry_id,
            "model":profile.model,"firmware":profile.firmware}


class RemoteAuthority:
    def __init__(self,ws):
        self.ws=ws
        self.seq=0

    async def exchange(self,op,profile):
        self.seq+=1
        await self.ws.send_json({"seq":self.seq,"op":op,"binding":binding(profile)})
        reply=await receive(self.ws,RPC_TIMEOUT)
        if (set(reply)!={"seq","op","result"} or type(reply["seq"]) is not int
                or reply["seq"]!=self.seq or reply["op"]!=op):
            raise ValueError("maintenance authority sequence mismatch")
        if op!="read_uptime" and reply["result"] is not True:
            raise OSError("maintenance authority did not acknowledge")
        return reply["result"]

    @asynccontextmanager
    async def exclusive(self,profile):
        await self.exchange("acquire",profile)
        # On an exceptional or disconnected channel the remote context must
        # clean up on close. Do not send further requests on an ambiguous stream.
        yield self
        await self.exchange("release",profile)

    async def read_uptime(self,profile):
        return await self.exchange("read_uptime",profile)

    async def restart(self,profile):
        # The original journal is persisted before this single dispatch.
        await self.exchange("restart",profile)


def register_authority(app,runtime,secret,local_clock):
    active=False
    expected=secret.encode("ascii")

    async def handle(request):
        nonlocal active
        ws=web.WebSocketResponse(max_msg_size=8192,heartbeat=10)
        ws.headers["Cache-Control"]="no-store"
        await ws.prepare(request)
        acquired=False
        try:
            hello=await receive(ws,5)
            if (set(hello)!={"secret","instance_id","device_id","record_id","op"}
                    or not isinstance(hello["secret"],str)
                    or not hmac.compare_digest(hello["secret"].encode("utf-8"),expected)):
                await ws.close(code=1008,message=b"authority authentication failed")
                return ws
            if (hello["instance_id"]!=runtime.instance_id or runtime._closing
                    or hello["op"] not in ("execute","reconcile")
                    or any(not isinstance(hello[k],str) or not hello[k] for k in ("device_id","record_id"))
                    or active):
                await ws.close(code=1008,message=b"authority admission rejected")
                return ws
            active=acquired=True
            outcome="blocked_or_uncertain"
            try:
                async with asyncio.timeout(TOTAL_TIMEOUT):
                    action=(runtime.physical.execute_preventive_maintenance if hello["op"]=="execute"
                            else runtime.physical.reconcile_preventive_maintenance)
                    outcome=await action(hello["device_id"],hello["record_id"],RemoteAuthority(ws),local_clock)
            except (Conflict,ValueError,TypeError,KeyError,AttributeError,OSError,TimeoutError,RuntimeError):
                # The durable journal, not a transport result, is authoritative.
                # Do not log device details, provider exception strings or secrets.
                pass
            if not ws.closed:
                await ws.send_json({"op":"result","instance_id":runtime.instance_id,
                                    "record_id":hello["record_id"],"outcome":outcome})
        except (ValueError,TypeError,KeyError,OSError,TimeoutError,RuntimeError):
            pass
        finally:
            if acquired:
                active=False
            await ws.close()
        return ws

    app.router.add_get(PATH,handle)
