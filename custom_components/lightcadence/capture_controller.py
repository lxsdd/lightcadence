"""Review-only HA backend lifecycle. Reuses existing EngineClient source ownership."""
import asyncio
import base64
import struct
from time import monotonic
from .client import EngineError

START = b"LC1 START DJ\n"
STATUS = b"LC1 STATUS\n"
FRAME = 4096
PACKET = FRAME + 8
CAPTURE_IDLE = 5.0
FRESH = .25
MIN_INTERVAL = .025
# One original failure plus at most two new-frame recovery attempts, bounded
# by a 3s incident window AND the existing 5s owned source lease. No new open.
MAX_TRANSIENT_FAILURES = 3
RECOVERY_SECONDS = 3.
LEASE_MARGIN = .10
TRANSIENT = frozenset(("audio_frame_timeout","audio_transport_unconfirmed",
                       "audio_ack_unconfirmed","audio_frame_rate_limited"))
FATAL = {"stale_instance":"engine_instance_changed",
         "audio_authorization_rejected":"engine_authorization_rejected",
         "audio_source_missing":"engine_source_lost",
         "audio_sequence_rejected":"engine_sequence_rejected",
         "audio_frame_rejected":"engine_frame_rejected"}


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
        self.frames_unconfirmed=0
        self.recoveries=0
        self.last_error=None
        self.last_attempted_sequence=None

    def status(self):
        return {"phase":self.phase,"error":self.error,"profile":"dj_usb",
                "frames_confirmed":self.frames_confirmed,"skipped":self.skipped,
                "source_id":self.source_id,"cleanup":self.cleanup,
                "capture_stopped":self.capture_stopped,"engine_source_closed":self.engine_source_closed,
                "frames_unconfirmed":self.frames_unconfirmed,"recoveries":self.recoveries,
                "last_error":self.last_error,"last_attempted_sequence":self.last_attempted_sequence}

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
            # No automatic new source or process. New explicit Start only.
            if self.cleanup=="unconfirmed" and await self._broker_status()!=b"IDLE\n":
                self.error="previous_capture_cleanup_unconfirmed"
                return self.status()
            self.phase="starting";self.error=None;self.cleanup="pending"
            self.frames_confirmed=0;self.skipped=0;self.source_id=None
            self.frames_unconfirmed=0;self.recoveries=0;self.last_error=None
            self.last_attempted_sequence=None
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
        failures=0
        recovery_until=None
        def recovery_budget():
            lease=self.client.audio_lease_remaining(owner,instance,sid)
            if lease is None:
                raise CaptureFault("engine_source_ownership_lost")
            lease-=LEASE_MARGIN
            if lease<=0:
                raise CaptureFault("engine_source_lease_expired")
            remaining=recovery_until-monotonic()
            if remaining<=0:
                raise CaptureFault("engine_recovery_exhausted")
            return min(lease,remaining)
        try:
            while not stop.is_set():
                if ended and latest is None:
                    raise CaptureFault("capture_protocol_error" if producer_error else "capture_eof")
                wait_for=CAPTURE_IDLE if recovery_until is None else min(CAPTURE_IDLE,recovery_budget())
                try: await asyncio.wait_for(ready.wait(),wait_for)
                except asyncio.TimeoutError:
                    raise CaptureFault("capture_idle" if recovery_until is None else "engine_recovery_exhausted") from None
                if stop.is_set(): break
                await asyncio.sleep(max(0.,next_allowed-monotonic()))
                ready.clear()
                packet,latest=latest,None
                if stop.is_set(): break
                if packet is not None and monotonic()-packet[1]<=FRESH:
                    seq,_,data=packet
                    if self.last_attempted_sequence is not None and seq<=self.last_attempted_sequence:
                        raise CaptureFault("capture_protocol_error")
                    timeout=None if recovery_until is None else min(2.,recovery_budget())
                    if stop.is_set():break
                    next_allowed=monotonic()+MIN_INTERVAL
                    self.last_attempted_sequence=seq
                    body={"op":"frame","instance_id":instance,"source_id":sid,"sequence":seq,
                          "pcm":base64.b64encode(data).decode("ascii")}
                    failure=None
                    try:
                        request=self.client.browser_audio_command(owner,body)
                        result=await request if timeout is None else await asyncio.wait_for(request,timeout)
                        if result.get("accepted") is not True:
                            failure="audio_ack_unconfirmed"
                    except asyncio.TimeoutError:
                        failure="audio_frame_timeout"
                    except EngineError as exc:
                        failure=exc.code
                    except ValueError:
                        failure="engine_source_ownership_lost"
                    except Exception:
                        failure="engine_frame_unconfirmed"
                    if failure is not None:
                        # Submission may have succeeded despite a lost ACK.
                        # Count it unconfirmed and NEVER resend this sequence.
                        self.frames_unconfirmed+=1
                        self.skipped=seq+1-self.frames_confirmed
                        reason=failure if failure in TRANSIENT else FATAL.get(failure,
                             "engine_source_ownership_lost" if failure=="engine_source_ownership_lost" else "engine_frame_unconfirmed")
                        self.last_error=reason
                        if stop.is_set():break
                        if failure not in TRANSIENT:
                            raise CaptureFault(reason)
                        failures+=1
                        if recovery_until is None:
                            recovery_until=monotonic()+RECOVERY_SECONDS
                        self.phase="degraded"
                        self.error=reason
                        if failures>=MAX_TRANSIENT_FAILURES:
                            raise CaptureFault("engine_recovery_exhausted")
                        recovery_budget()
                        # Continue reading independent producer; the next
                        # iteration picks only newly arrived, fresh PCM. No
                        # source open, command replay or effect mutation.
                        continue
                    self.frames_confirmed+=1
                    self.skipped=seq+1-self.frames_confirmed
                    if stop.is_set():break
                    if failures:
                        self.recoveries+=1
                    failures=0
                    recovery_until=None
                    self.error=None
                    self.phase="running" # PCM accepted even when all zeros
                if ended and latest is None:
                    if not stop.is_set():
                        raise CaptureFault("capture_protocol_error" if producer_error else "capture_eof")
                    break
        finally:
            producer.cancel()
            await asyncio.gather(producer,return_exceptions=True)
