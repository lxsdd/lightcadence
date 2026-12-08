"""Backend-only authority transport and verified existing-miIO adapter.

No config flow, scheduler, public HA service, token lookup or production
authority registration. The caller must supply the actual fenced provider.
"""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import hashlib
import hmac
import json
import re
import struct
from time import time

from aiohttp import WSMsgType
from yarl import URL

PATH="/maintenance/authority"
TOTAL_TIMEOUT=125
RPC_TIMEOUT=25
IDENTITY={"device_id","ha_registry_id","model","firmware"}


def unique(pairs):
    value={}
    for k,v in pairs:
        if k in value:
            raise ValueError("duplicate authority field")
        value[k]=v
    return value


async def run_authority(client, secret, *, instance_id, record_id, binding, operation, provider):
    """Serve exactly one original engine transaction using an injected provider.

    No retries. Provider.exclusive must establish the actual owner lease;
    transport authentication and this context alone are not hardware fencing.
    """
    if (client.physical is not True or not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/v1",client.base)
            or not isinstance(secret,str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,}",secret)
            or secret==client._token or not isinstance(binding,dict) or set(binding)!=IDENTITY
            or not all(isinstance(v,str) and v for v in binding.values())
            or operation not in ("execute","reconcile")
            or any(not isinstance(v,str) or not v for v in (instance_id,record_id))):
        raise ValueError("invalid maintenance authority configuration")
    url=URL(client.base+PATH)
    seq=0
    acquired=False
    dispatched=False
    released=False
    read_count=0
    channel=None
    async with asyncio.timeout(TOTAL_TIMEOUT):
        async with client.session.ws_connect(url,headers={"Authorization":"Bearer "+client._token},
                                             max_msg_size=8192,heartbeat=10) as ws:
            # aiohttp may follow a redirect. Never transmit the separate
            # authority secret or any observations to a different endpoint.
            if getattr(getattr(ws,"_response",None),"url",None)!=url:
                raise ValueError("maintenance authority endpoint changed")
            await ws.send_json({"secret":secret,"op":operation,"instance_id":instance_id,
                                "record_id":record_id,"device_id":binding["device_id"]})
            async with AsyncExitStack() as stack:
                while True:
                    message=await ws.receive(timeout=RPC_TIMEOUT)
                    if message.type!=WSMsgType.TEXT:
                        raise OSError("maintenance authority disconnected")
                    request=json.loads(message.data,object_pairs_hook=unique)
                    if not isinstance(request,dict):
                        raise ValueError("invalid authority request")
                    op=request.get("op")
                    if op=="result":
                        if (set(request)!={"op","instance_id","record_id","outcome"}
                                or request["instance_id"]!=instance_id or request["record_id"]!=record_id
                                or request["outcome"] not in ("verified","unconfirmed","blocked_or_uncertain")
                                or (request["outcome"]=="verified" and
                                    (not released or read_count!=(2 if operation=="execute" else 1)
                                     or (operation=="execute" and not dispatched)))):
                            raise ValueError("invalid authority result")
                        return request["outcome"]
                    if (set(request)!={"seq","op","binding"} or type(request["seq"]) is not int
                            or request["seq"]!=seq+1 or request["binding"]!=binding or released):
                        raise ValueError("authority sequence or identity mismatch")
                    seq+=1
                    if op=="acquire" and not acquired and seq==1:
                        channel=await stack.enter_async_context(provider.exclusive(dict(binding)))
                        acquired=True
                        result=True
                    elif op=="read_uptime" and acquired and (
                            read_count==0 or (operation=="execute" and dispatched and read_count==1)):
                        read_count+=1
                        result=await channel.read_uptime(dict(binding))
                    elif op=="restart" and acquired and operation=="execute" and not dispatched and read_count==1:
                        dispatched=True
                        await channel.restart(dict(binding))
                        result=True
                    elif op=="release" and acquired and read_count>=1:
                        # Only acknowledge after the real owner context exits.
                        await stack.aclose()
                        released=True
                        result=True
                    else:
                        raise ValueError("unexpected authority operation")
                    await ws.send_json({"seq":seq,"op":op,"result":result})


def verified_miio_class(base):
    """Harden the reviewed Guard's transport, do not implement another driver.

    Only used with the independently reviewed original version. No provider
    import, installation or credential access here. Private transport
    primitives are checked by contract; a version change requires review.
    """
    class VerifiedMiio(base):
        def _read(self,reply,request_id):
            if (not isinstance(reply,bytes) or len(reply)<48 or (len(reply)-32)%16
                    or type(request_id) is not int):
                raise ValueError("invalid miIO response")
            magic,length,_reserved,did,_stamp=struct.unpack_from(">HHIII",reply)
            token=getattr(self,"_token",None)
            if (magic!=0x2131 or length!=len(reply) or type(getattr(self,"_expected_did",None)) is not int
                    or did!=self._expected_did or did!=self.did
                    or not isinstance(token,bytes) or len(token)!=16):
                raise ValueError("miIO response identity or length mismatch")
            digest=hashlib.md5(reply[:16]+token+reply[32:]).digest()
            if not hmac.compare_digest(reply[16:32],digest):
                raise ValueError("miIO response integrity mismatch")
            try:
                plain=self._decrypt(reply[32:]).rstrip(b"\x00")
                message=json.loads(plain.decode("utf-8"),object_pairs_hook=unique)
            except (ValueError,UnicodeError,TypeError):
                raise ValueError("invalid authenticated miIO payload") from None
            if (not isinstance(message,dict) or type(message.get("id")) is not int
                    or message["id"]!=request_id or "error" in message or "result" not in message):
                raise ValueError("miIO response rejected")
            return message["result"]

        async def send(self,method,params=None,retries=0):
            if retries!=0 or type(retries) is not int or not (
                    (method in ("miIO.info","miIO.reboot") and params in (None,[]))
                    or (method=="get_prop" and params==["power"])):
                raise ValueError("only one-attempt maintenance methods permitted")
            return await super().send(method,params,retries=0)
    return VerifiedMiio


class RawMiioChannel:
    """Raw, identity-bound observations from one already fenced verified peer."""
    def __init__(self,device,binding,did,clock=time):
        if (not isinstance(binding,dict) or set(binding)!=IDENTITY
                or type(did) is not int or not 0<did<=0xffffffff
                or getattr(device,"_expected_did",None)!=did):
            raise ValueError("invalid miIO channel binding")
        self.device=device
        self.binding=dict(binding)
        self.did=did
        self.clock=clock
        self.dispatched=False
        self.last_sample=None

    def _check(self,binding):
        if binding!=self.binding:
            raise ValueError("miIO channel binding mismatch")

    async def read_uptime(self,binding):
        self._check(binding)
        self.last_sample=None
        observed=int(self.clock())
        if await self.device.hello()!=self.did:
            raise ValueError("miIO identity mismatch")
        info=await self.device.send("miIO.info",retries=0)
        power=await self.device.send("get_prop",["power"],retries=0)
        if (not isinstance(info,dict) or info.get("model") not in
                (binding["model"],"yeelink.light."+binding["model"])
                or info.get("fw_ver")!=binding["firmware"]
                or type(info.get("life")) is not int or not 0<=info["life"]<=2**53-1
                or power not in (["on"],["off"]) or self.device.did!=self.did
                or not 0<=self.clock()-observed<=30):
            raise ValueError("miIO observation incomplete or inconsistent")
        sample={"ha_registry_id":binding["ha_registry_id"],"model":binding["model"],
                "firmware":binding["firmware"],"miio_did":self.did,
                "uptime_seconds":info["life"],"observed_at":observed,"power":power==["on"]}
        self.last_sample=dict(sample)
        return sample

    async def restart(self,binding):
        self._check(binding)
        sample=self.last_sample
        if self.dispatched:
            raise ValueError("restart already dispatched")
        if (sample is None or sample["power"] is not False
                or not 45*86400<=sample["uptime_seconds"]<=4294967
                or not 0<=self.clock()-sample["observed_at"]<=30
                or (binding["model"],binding["firmware"])!=("color4","2.1.7_0039")):
            raise ValueError("fresh due/off miIO observation required before restart")
        self.dispatched=True
        if await self.device.hello()!=self.did:
            raise ValueError("miIO identity mismatch")
        if await self.device.send("miIO.reboot",retries=0)!=["ok"]:
            raise OSError("miIO restart not confirmed")


def _pending_waiters(primitive):
    return any(not waiter.done() for waiter in (getattr(primitive,"_waiters",None) or ()))


@asynccontextmanager
async def guard_quiescence(coordinator,is_current):
    """Fence the reviewed Guard's original manual/automatic and poll paths.

    The native HA Yeelight writer is NOT fenced by this context. Four slots
    cover the reviewed provider globally; use only during a bounded separately
    authorized maintenance transaction, never as an ordinary polling wrapper.
    """
    lock=getattr(coordinator,"_lock",None)
    parallel=getattr(coordinator,"_parallel",None)

    def valid():
        settings=getattr(coordinator,"settings",None)
        return (is_current() is True and getattr(settings,"prevent",None) is False
                and getattr(settings,"repair",None) is False
                and getattr(coordinator,"_acting",None) is False
                and getattr(coordinator,"last_update_success",None) is True
                and getattr(coordinator,"_lock",None) is lock
                and getattr(coordinator,"_parallel",None) is parallel)

    # Reject instead of waiting behind a foreign reboot or poll. On the HA
    # event loop uncontended acquire does not yield. Inspect pending waiters
    # as well as the current count: an already-awakened waiter owns a slot.
    if (type(lock) is not asyncio.Lock or type(parallel) is not asyncio.Semaphore
            or not valid() or lock.locked() or _pending_waiters(lock)
            or parallel._value!=4 or _pending_waiters(parallel)):
        raise ValueError("Guard writer or poll path not idle")
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(lock)
        for _ in range(4):
            await stack.enter_async_context(parallel)
        if not valid() or parallel._value!=0 or _pending_waiters(lock):
            raise ValueError("Guard changed while acquiring maintenance context")
        yield
        # A foreign manual restart may have queued while we held the lock.
        # We do not cancel another owner's command. Retain the engine hold
        # rather than claim an uncontested handback in that case.
        if not valid() or _pending_waiters(lock):
            raise OSError("Guard changed or competing restart queued")


class GuardAuthority:
    """Combine the reviewed Guard locks with a separately verified native fence.

    No native fence is registered by the product. A production caller must
    supply the actual per-device fence and a protected, scoped channel factory.
    This adapter never treats NOT_LOADED, a registry flag or a boolean as
    proof that the native HA transport has drained.
    """
    def __init__(self,coordinator,is_current,native_fence,channel_factory):
        if not all(callable(v) for v in (is_current,native_fence,channel_factory)):
            raise ValueError("explicit maintenance authority dependencies required")
        self.coordinator=coordinator
        self.is_current=is_current
        self.native_fence=native_fence
        self.channel_factory=channel_factory

    @asynccontextmanager
    async def exclusive(self,binding):
        if not isinstance(binding,dict) or set(binding)!=IDENTITY:
            raise ValueError("invalid authority binding")
        async with self.native_fence(dict(binding)):
            async with guard_quiescence(self.coordinator,self.is_current):
                channel=self.channel_factory(dict(binding))
                if not isinstance(channel,RawMiioChannel) or channel.binding!=binding:
                    raise ValueError("invalid scoped maintenance channel")
                yield channel
