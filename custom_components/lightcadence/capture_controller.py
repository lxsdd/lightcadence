"""Review-only HA backend lifecycle. Reuses existing EngineClient source ownership."""
import asyncio
import base64
import struct
from time import monotonic

START = b"LC1 START DJ\n"
STATUS = b"LC1 STATUS\n"
FRAME = 4096
PACKET = FRAME + 8
CAPTURE_IDLE = 5.0
FRESH = .25
MIN_INTERVAL = .025

class CaptureFault(Exception):
    pass

class CaptureController:
    def __init__(self,client,socket_path,connect=asyncio.open_unix_connection):
        self.client=client
        self.socket_path=socket_path # trusted backend deployment, never UI payload
        self.connect=connect
        self._task=None
        self._lock=asyncio.Lock()
        self._stop=None
        self._writer=None
        self._retire=False
        self.phase="idle"
        self.error=None
        self.frames_confirmed=0
        self.skipped=0
        self.source_id=None
        self.cleanup="confirmed"
        self.capture_stopped=True
        self.engine_source_closed=True

    def status(self):
        return {"phase":self.phase,"error":self.error,"profile":"dj_usb",
                "frames_confirmed":self.frames_confirmed,"skipped":self.skipped,
                "source_id":self.source_id,"cleanup":self.cleanup,
                "capture_stopped":self.capture_stopped,"engine_source_closed":self.engine_source_closed}

    async def request(self,payload):
        """HA writer must place this behind websocket_api.require_admin and exact entry.
        No token, command, path, selector or user-controlled argv is accepted here."""
        if payload=={"op":"status"}:
            reply=await self._broker_status()
            return {**self.status(),"broker_state":{b"IDLE\n":"idle",b"BUSY\n":"busy",b"FAULT\n":"fault"}.get(reply,"unavailable")}
        if (type(payload) is dict and set(payload)=={"op","profile","consent"}
                and payload["op"]=="start" and payload["profile"]=="dj_usb"
                and payload["consent"] is True):
            return await self.start()
        if payload=={"op":"stop"}:
            return await self.stop()
        raise ValueError("invalid_dj_capture_request")

    async def _broker_status(self):
        writer=None
        try:
            reader,writer=await asyncio.wait_for(self.connect(self.socket_path),.5)
            writer.write(STATUS)
            await asyncio.wait_for(writer.drain(),.5)
            return await asyncio.wait_for(reader.readline(),.5)
        except (ConnectionError,OSError,asyncio.TimeoutError,ValueError):
            return b"UNKNOWN\n"
        finally:
            if writer:
                writer.close()
                try: await asyncio.wait_for(writer.wait_closed(),.5)
                except Exception: pass

    async def start(self):
        async with self._lock:
            if self._retire or not self.client.workspace_ready or self.client.simulation or not self.client.physical:
                raise ValueError("primary_audio_workspace_only")
            if self._task is not None and not self._task.done():
                return self.status() # no duplicate process, including stopping
            # No automatic retry or restart. New explicit Start only.
            if self.cleanup=="unconfirmed" and await self._broker_status()!=b"IDLE\n":
                self.error="previous_capture_cleanup_unconfirmed"
                return self.status()
            self.phase="starting";self.error=None;self.cleanup="pending"
            self.frames_confirmed=0;self.skipped=0;self.source_id=None
            self.capture_stopped=None;self.engine_source_closed=None
            self._stop=asyncio.Event()
            self._task=asyncio.create_task(self._run(self._stop))
            return self.status()

    async def stop(self):
        async with self._lock:
            task=self._task
            if task is None or task.done():
                return self.status()
            self.phase="stopping"
            self._stop.set()
            # Close source transport immediately, independently of any HA RPC.
            if self._writer is not None: self._writer.close()
        try:
            await asyncio.wait_for(asyncio.shield(task),10.0)
        except asyncio.TimeoutError:
            self.phase="stopping"
            self.error="stop_unconfirmed"
            self.cleanup="unconfirmed"
        return self.status()

    async def unload(self):
        # Permanent retirement of this controller; fresh HA entry remains idle.
        self._retire=True
        return await self.stop()

    def restore_admission_after_failed_unload(self):
        # Integration only: failed HA platform unload may restore workspace-ready.
        # Deliberately never starts the previously stopped capture.
        self._retire=False

    async def _run(self,stop):
        owner=object()
        instance=None
        sid=None
        client_writer=None
        capture_requested=False
        fault=None
        try:
            try:
                state=await self.client.state()
                instance=state.get("instance_id")
                if not isinstance(instance,str) or not instance: raise ValueError()
                if stop.is_set(): return
                result=await self.client.browser_audio_command(owner,{"op":"open","instance_id":instance,
                                                                        "kind":"line_input"})
                sid=result["source_id"]
            except Exception:
                raise CaptureFault("engine_source_unavailable") from None
            if stop.is_set(): return
            try:
                reader,client_writer=await asyncio.wait_for(self.connect(self.socket_path),1.0)
                self._writer=client_writer
                if stop.is_set(): return
                capture_requested=True
                client_writer.write(START)
                await asyncio.wait_for(client_writer.drain(),1.0)
                response=await asyncio.wait_for(reader.readline(),4.0)
            except (ConnectionError,OSError,ValueError,asyncio.TimeoutError):
                raise CaptureFault("capture_broker_unavailable") from None
            if response!=b"OK\n":
                if response in (b"BUSY\n",b"FAILED\n",b"DENIED\n"):
                    capture_requested=False # explicit negative admission
                raise CaptureFault("capture_busy" if response==b"BUSY\n" else "capture_start_failed")
            self.source_id=sid
            await self._relay(reader,owner,instance,sid,stop)
        except CaptureFault as exc:
            if not stop.is_set(): fault=str(exc)
        except Exception:
            if not stop.is_set(): fault="capture_failed"
        finally:
            if client_writer is not None:
                client_writer.close()
                try: await asyncio.wait_for(client_writer.wait_closed(),.5)
                except Exception: pass
            self._writer=None
            # Native broker must confirm capture reaped. Lease cannot restart while busy/fault.
            broker_closed=True
            if capture_requested:
                broker_closed=False
                until=monotonic()+3.5
                while monotonic()<until:
                    if await self._broker_status()==b"IDLE\n":
                        broker_closed=True
                        break
                    await asyncio.sleep(.1)
            engine_closed=True
            if sid is not None:
                try:
                    response=await self.client.browser_audio_command(owner,
                       {"op":"close","instance_id":instance,"source_id":sid})
                    engine_closed=response.get("closed") is True
                except Exception:
                    # Engine's existing lease expiry still applies. Never claim immediate close.
                    engine_closed=False
            self.source_id=None
            self.capture_stopped=broker_closed
            self.engine_source_closed=engine_closed
            self.cleanup="confirmed" if broker_closed and engine_closed else "unconfirmed"
            self.error=fault or (None if self.cleanup=="confirmed" else "cleanup_unconfirmed")
            self.phase="failed" if fault or self.cleanup=="unconfirmed" else "idle"

    async def _relay(self,reader,owner,instance,sid,stop):
        ready=asyncio.Event()
        latest=None
        ended=False
        producer_error=False
        async def drain():
            nonlocal latest,ended,producer_error
            last=-1
            try:
                while not stop.is_set():
                    packet=await reader.readexactly(PACKET)
                    seq=struct.unpack("!Q",packet[:8])[0]
                    if seq<=last or seq>2**53-1:
                        producer_error=True
                        break
                    last=seq
                    latest=(seq,monotonic(),packet[8:])
                    ready.set()
            except (OSError,asyncio.IncompleteReadError):
                pass
            finally:
                ended=True
                ready.set()
        producer=asyncio.create_task(drain())
        next_allowed=0.0
        try:
            while not stop.is_set():
                try: await asyncio.wait_for(ready.wait(),CAPTURE_IDLE)
                except asyncio.TimeoutError:
                    raise CaptureFault("capture_idle") from None
                if stop.is_set(): break
                await asyncio.sleep(max(0.,next_allowed-monotonic()))
                ready.clear()
                packet,latest=latest,None
                if stop.is_set(): break
                if packet is not None and monotonic()-packet[1]<=FRESH:
                    seq,_,data=packet
                    next_allowed=monotonic()+MIN_INTERVAL
                    try:
                        result=await self.client.browser_audio_command(owner,{
                           "op":"frame","instance_id":instance,"source_id":sid,"sequence":seq,
                           "pcm":base64.b64encode(data).decode("ascii")})
                        if result.get("accepted") is not True: raise ValueError()
                    except Exception:
                        raise CaptureFault("engine_frame_unconfirmed") from None
                    if stop.is_set(): break
                    self.frames_confirmed+=1
                    self.skipped=seq+1-self.frames_confirmed
                    self.phase="running" # PCM accepted even when all zeros
                if ended and latest is None:
                    if not stop.is_set():
                        raise CaptureFault("capture_protocol_error" if producer_error else "capture_eof")
                    break
        finally:
            producer.cancel()
            await asyncio.gather(producer,return_exceptions=True)
