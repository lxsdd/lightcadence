"""Review-only NAS-side one-profile local PCM broker. No HA credentials or recording."""
import asyncio
import os
import struct
from pathlib import Path
from dataclasses import dataclass

import LightCadence_DJ_LineIn_R24 as r24

START = b"LC1 START DJ\n"
STATUS = b"LC1 STATUS\n"
FRAME = 4096
PACKET = FRAME + 8
HANDSHAKE_TIMEOUT = 3.0
DRAIN_TIMEOUT = 0.35

@dataclass(frozen=True)
class ApprovedProfile:
    # Must be established by one explicit local read-only preflight, not guessed.
    selector: str
    usb_vendor: str
    usb_product: str
    usb_port: str
    label: str

    def argv(self, ffmpeg="/usr/bin/ffmpeg", proc=Path("/proc/asound"),
             sys_sound=Path("/sys/class/sound")):
        import re
        if not re.fullmatch(r"[0-9a-f]{4}", self.usb_vendor) or not re.fullmatch(r"[0-9a-f]{4}", self.usb_product):
            raise ValueError("unapproved_usb_identity")
        # No default, mic, numeric-index or arbitrary ALSA grammar. R24 re-enumerates
        # exact direction/selector; also bind to the explicit USB hardware + port.
        rows = r24.list_alsa_devices(ffmpeg, proc=proc)
        # Display ordinals can change on reboot. Stable CARD= identity + pinned
        # USB product and port are authoritative; retain descriptive label.
        label = lambda value: re.sub(r" \(ALSA [0-9]+-[0-9]+\)$","",value)
        matches = [r for r in rows if r.selector == self.selector and label(r.label) == label(self.label)]
        if len(matches) != 1:
            raise ValueError("approved_input_missing")
        card_id = self.selector.split("CARD=",1)[-1].split(",",1)[0]
        cards = [p for p in proc.glob("card*") if p.name[4:].isdigit()
                 and (p/"id").is_file() and (p/"id").read_text().strip() == card_id]
        if len(cards) != 1:
            raise ValueError("approved_card_ambiguous")
        usb = (sys_sound/cards[0].name/"device").resolve(strict=True)
        for parent in (usb,*usb.parents):
            if (parent/"idVendor").is_file() and (parent/"idProduct").is_file():
                if ((parent/"idVendor").read_text().strip(),
                    (parent/"idProduct").read_text().strip(), parent.name) != (
                    self.usb_vendor,self.usb_product,self.usb_port):
                    raise ValueError("approved_usb_changed")
                return r24.alsa_capture_args(ffmpeg,rows,self.selector)
        raise ValueError("approved_usb_missing")

class Broker:
    def __init__(self, argv, spawn=None):
        self.argv = argv
        self.spawn = spawn or asyncio.create_subprocess_exec
        self.active = None
        self.fault = False
        self.last = "idle"
        self.handlers = set()

    def status(self):
        return "FAULT" if self.fault else "BUSY" if self.active is not None else "IDLE"

    async def _line(self, writer, line):
        writer.write(line+b"\n")
        await asyncio.wait_for(writer.drain(),DRAIN_TIMEOUT)

    async def _cleanup(self, proc):
        if proc is None or proc.returncode is not None:
            return True
        try:
            proc.terminate()
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(proc.communicate(),2.0)
        except asyncio.TimeoutError:
            try: proc.kill()
            except ProcessLookupError: pass
            try: await asyncio.wait_for(proc.communicate(),2.0)
            except Exception: return False
        except Exception:
            return False
        return proc.returncode is not None

    async def shutdown(self):
        # Service listener must be closed before this is called.
        handlers = tuple(self.handlers)
        for task in handlers:
            task.cancel()
        await asyncio.gather(*handlers,return_exceptions=True)
        return self.status()=="IDLE"

    async def handle(self, reader, writer):
        this_task = asyncio.current_task()
        self.handlers.add(this_task)
        lease = None
        proc = None
        waiting = []
        try:
            line = await asyncio.wait_for(reader.readline(),HANDSHAKE_TIMEOUT)
            if line == STATUS:
                await self._line(writer,self.status().encode("ascii"))
                return
            if line != START:
                await self._line(writer,b"DENIED")
                return
            if self.active is not None or self.fault:
                await self._line(writer,b"BUSY")
                return
            # Single event loop, no await between check and grant.
            lease = object()
            self.active = lease
            self.last = "starting"
            try:
                argv = self.argv() # pre-approved local profile; never from wire
                if not isinstance(argv,(list,tuple)) or not argv:
                    raise ValueError("unapproved_argv")
                # No shell. No credentials. No logs/files of audio.
                spawn_task = asyncio.create_task(self.spawn(*argv,stdout=asyncio.subprocess.PIPE,
                       stderr=asyncio.subprocess.DEVNULL,stdin=asyncio.subprocess.DEVNULL,limit=FRAME*2))
                try:
                    proc = await asyncio.shield(spawn_task)
                except asyncio.CancelledError:
                    # Even cancellation during spawn must reap any actual child.
                    proc = await spawn_task
                    raise
            except (OSError,ValueError,RuntimeError):
                self.last = "capture_start_failed"
                await self._line(writer,b"FAILED")
                return
            await self._line(writer,b"OK")
            self.last = "streaming"

            async def packet(seq, data):
                # R24 producer drains independently and preserves sequence gaps.
                writer.write(struct.pack("!Q",seq)+data)
                await asyncio.wait_for(writer.drain(),DRAIN_TIMEOUT)

            forward = asyncio.create_task(r24.forward_latest(proc.stdout,packet))
            peer = asyncio.create_task(reader.read(1)) # EOF or additional input terminates
            waiting = [forward,peer]
            done,_ = await asyncio.wait(waiting,return_when=asyncio.FIRST_COMPLETED)
            if peer in done:
                self.last = "peer_closed"
            else:
                try:
                    await forward
                    self.last = "capture_eof"
                except Exception:
                    self.last = "capture_pipeline_failed"
        except (ConnectionError,asyncio.TimeoutError,asyncio.IncompleteReadError,ValueError):
            if lease is not None:
                self.last = "peer_or_protocol_failed"
        finally:
            for task in waiting:
                if not task.done():
                    task.cancel()
            if waiting:
                await asyncio.gather(*waiting,return_exceptions=True)
            if lease is not None:
                try:
                    reaped = await self._cleanup(proc)
                except Exception:
                    reaped = False
                # A failed cleanup stays locked until service administrator resolves it.
                if reaped:
                    self.active = None
                else:
                    self.fault = True
                    self.last = "cleanup_unconfirmed"
            writer.close()
            try: await asyncio.wait_for(writer.wait_closed(),.5)
            except Exception: pass
            self.handlers.discard(this_task)

async def listen(path, broker):
    """Call only from a separately authorized dedicated host service.
    Deployment requires a protected real parent dir, dedicated uid/gid, umask
    0077 initially and final group access 0660; no world-exposed socket."""
    path = Path(path)
    if path.exists() or path.is_symlink() or not path.is_absolute():
        raise ValueError("refuse_existing_socket")
    parent = path.parent
    if parent.is_symlink() or parent.stat().st_mode & 0o027:
        raise ValueError("unprotected_socket_directory")
    server = await asyncio.start_unix_server(broker.handle,str(path),limit=64)
    os.chmod(path,0o660)
    return server
