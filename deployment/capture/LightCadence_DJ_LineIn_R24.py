"""Explicit Linux ALSA or Windows DirectShow line-in -> local HA LightCadence admin WebSocket.
Optional explicit local audio-input enumeration; no recordings, playback, device/lamp commands or auto-reconnect.
No automatic installs or capture selection.
Requires Python, websockets 16.x and an already installed FFmpeg with ALSA (Linux) or DirectShow (Windows).
"""
import argparse
import asyncio
import base64
import getpass
import ipaddress
import json
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit
from uuid import UUID
import sys
import re
import shutil
import subprocess
import math
import struct
from dataclasses import dataclass
from importlib.metadata import version,PackageNotFoundError

RATE, SAMPLES, FRAME = 48000, 2048, 4096
FRESH = .25
LAN = tuple(ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','127.0.0.0/8'))


def local_url(raw, insecure=False):
    if not isinstance(raw,str) or any(c.isspace() or ord(c)<32 for c in raw):raise ValueError("Invalid HA address")
    p = urlsplit(raw)
    if p.scheme not in ('http','https') or p.username is not None or p.password is not None or p.query or p.fragment or p.path not in ('','/'):
        raise ValueError('Enter the local HA base address, not a proxy or login URL')
    try:
        ip=ipaddress.IPv4Address(p.hostname or '')
        port=p.port if p.port is not None else (443 if p.scheme=='https' else 8123)
    except ValueError:
        raise ValueError('A literal private IPv4 address is required') from None
    if not any(ip in net for net in LAN) or not 1<=port<=65535:
        raise ValueError('Only a private IPv4 HA address is supported')
    if p.scheme=='http' and not insecure:
        raise ValueError('Plain HTTP transfers the admin token unencrypted; explicit trusted LAN opt-in required')
    return f'{"wss" if p.scheme=="https" else "ws"}://{ip}:{port}/api/websocket',str(ip),port


def _safe_input_name(name,alternative=False):
    # DirectShow parses TYPE=NAME[:TYPE=NAME] internally. Passing a single
    # shell-free argument is insufficient to prevent another input segment.
    if (not isinstance(name,str) or not name.strip() or len(name)>1024 or
            any(not c.isprintable() or c in ':"=' for c in name) or
            (name.startswith('@') and not alternative)):
        return False
    if alternative and not name.startswith('@device_'):return False
    return True


def _capture_args(ffmpeg,device,audio_buffer_ms=None,alternative=False):
    if not _safe_input_name(device,alternative):
        raise ValueError('Select one explicit DirectShow audio input device (no extra input syntax)')
    if not isinstance(ffmpeg,str) or not ffmpeg.strip() or '\0' in ffmpeg:
        raise ValueError('Specify an existing FFmpeg executable')
    if audio_buffer_ms is not None and (type(audio_buffer_ms) is not int or not 50<=audio_buffer_ms<=500):
        raise ValueError('Audio buffer must be 50–500 ms or omit for device default')
    argv=[ffmpeg,'-hide_banner','-nostdin','-loglevel','error','-f','dshow']
    if audio_buffer_ms is not None:argv+=['-audio_buffer_size',str(audio_buffer_ms)]
    return argv+['-i','audio='+device,'-vn','-ac','1','-ar',str(RATE),'-c:a','pcm_s16le','-f','s16le','pipe:1']


def capture_args(ffmpeg,device,audio_buffer_ms=None):
    return _capture_args(ffmpeg,device,audio_buffer_ms)


@dataclass(frozen=True)
class AudioDevice:
    label:str
    selector:str|None


def parse_audio_devices(stderr):
    """Parse only DirectShow device-list records; video-only and unknown ignored."""
    if not isinstance(stderr,bytes) or not 1<=len(stderr)<=1024*1024:
        raise ValueError('Invalid DirectShow device listing')
    try:text=stderr.decode('utf-8-sig')
    except UnicodeDecodeError:raise ValueError('DirectShow listing is not valid UTF-8; select the exact device manually') from None
    section=None;records=[];last=None
    for line in text.splitlines():
        logger=re.fullmatch(r'\[(?:in#[0-9]+/)?dshow\s+@\s+[0-9a-fA-F]+\]\s+(.*)',line)
        if not logger:continue
        item=logger.group(1).strip()
        if item.startswith('DirectShow audio devices'):
            section='audio';last=None;continue
        if item.startswith('DirectShow video devices'):
            section='video';last=None;continue
        alt=re.fullmatch(r'Alternative name "(.*)"',item)
        if alt:
            if last is not None and last['alt'] is None:last['alt']=alt.group(1)
            continue
        last=None
        match=re.fullmatch(r'"(.*)"(?:\s+\(([^()]+)\))?',item)
        if match is None:continue
        label,kinds=match.groups()
        if kinds is not None:
            media={x.strip() for x in kinds.split(',')}
            is_audio='audio' in media and media<={'audio','video'}
        else:is_audio=section=='audio'
        if not is_audio or not label.strip() or len(label)>512 or any(not c.isprintable() for c in label):
            continue
        last={'label':label,'alt':None};records.append(last)
        if len(records)>256:raise ValueError('Too many DirectShow audio records')
    if not records:raise ValueError('No unambiguous audio-input listing from DirectShow; no capture started')
    names={r['label']:sum(x['label']==r['label'] for x in records) for r in records}
    alternatives={r['alt']:sum(x['alt']==r['alt'] for x in records) for r in records if r['alt']}
    rows=[]
    for r in records:
        label,alt=r['label'],r['alt']
        # Prefer an exact unique alternate moniker emitted by the enumerator.
        # If duplicates have no unique alternative do not silently select one.
        selector=(alt if alt and alternatives[alt]==1 and _safe_input_name(alt,True) else
                  label if names[label]==1 and _safe_input_name(label) else None)
        rows.append(AudioDevice(label,selector))
    return rows


def list_audio_devices(ffmpeg,runner=subprocess.run):
    argv=[ffmpeg,'-hide_banner','-nostdin','-list_devices','true','-f','dshow','-i','dummy']
    try:result=runner(argv,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=12,check=False)
    except (OSError,subprocess.TimeoutExpired):raise RuntimeError('DirectShow input enumeration failed; no capture started') from None
    # FFmpeg commonly returns nonzero because the deliberately invalid dummy
    # input is not opened after listing. Admit only parsed audio records.
    return parse_audio_devices(result.stderr)


def capture_selected_args(ffmpeg,rows,number,audio_buffer_ms=None):
    if type(number) is not int or not 1<=number<=len(rows):
        raise ValueError('Select an existing numbered audio input')
    row=rows[number-1]
    if not isinstance(row,AudioDevice) or row.selector is None:
        raise ValueError('Ambiguous device; no capture started')
    return _capture_args(ffmpeg,row.selector,audio_buffer_ms,row.selector.startswith('@'))


def _alsa_card_id(raw):
    # Card identifiers avoid ordinal-only selection across boots. Numeric
    # IDs are excluded because ALSA interprets them as indexes.
    return isinstance(raw,str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,14}',raw) is not None


def _alsa_selector(raw):
    return isinstance(raw,str) and re.fullmatch(
        r'plughw:CARD=[A-Za-z_][A-Za-z0-9_]{0,14},DEV=(?:0|[1-9][0-9]{0,2})',raw) is not None


def _read_bounded(path,limit):
    with path.open('rb') as f:
        raw=f.read(limit+1)
    if len(raw)>limit:raise ValueError('ALSA enumeration too large')
    return raw.decode('utf-8','strict')


def parse_alsa_devices(pcm,card_ids,capture_endpoints=None):
    """Only explicit CAPTURE PCM endpoints from kernel read-only metadata."""
    if not isinstance(pcm,str) or len(pcm)>65536:raise ValueError('Invalid ALSA PCM listing')
    rows=[];seen=set()
    by_id={}
    for card,ident in card_ids.items():
        if type(card) is int and _alsa_card_id(ident):by_id.setdefault(ident,[]).append(card)
    for line in pcm.splitlines():
        # Kernel /proc/asound/pcm ends with playback N and/or capture N.
        # Inspect terminal colon-delimited stream declarations only, never
        # interpret a device label containing the word "capture".
        m=re.fullmatch(r'([0-9]{2,3})-([0-9]{2,3}):[ \t]*(.+)',line)
        if not m:continue
        ci,di,rest=m.groups();card,dev=int(ci),int(di)
        sections=rest.split(':')
        streams=[]
        while sections and re.fullmatch(r'[ \t]*(?:playback|capture)[ \t]+[0-9]+[ \t]*',sections[-1]):
            kind,count=sections.pop().split();streams.append((kind,int(count)))
        if len(sections)<2 or len({kind for kind,_ in streams})!=len(streams) or not any(k=='capture' and n>0 for k,n in streams):
            continue
        if capture_endpoints is not None and (card,dev) not in capture_endpoints:continue
        if (card,dev) in seen:raise ValueError('Duplicate ALSA PCM identity')
        seen.add((card,dev))
        label=':'.join(sections).strip()
        if not label or len(label)>512 or any(not c.isprintable() for c in label):continue
        ident=card_ids.get(card)
        selector=f'plughw:CARD={ident},DEV={dev}' if _alsa_card_id(ident) and by_id.get(ident)==[card] else None
        rows.append(AudioDevice(f'{label} (ALSA {card:02d}-{dev:02d})',selector))
        if len(rows)>256:raise ValueError('Too many ALSA capture endpoints')
    if not rows:raise ValueError('Keine ALSA-Audioeingänge erkannt. Kein Mitschnitt gestartet.')
    return rows


def alsa_capture_supported(ffmpeg,runner=subprocess.run):
    try:
        r=runner([ffmpeg,'-hide_banner','-devices'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10,check=False)
    except (OSError,subprocess.TimeoutExpired):raise RuntimeError('FFmpeg device query failed; no capture started') from None
    if r.returncode!=0 or not isinstance(r.stdout,bytes) or len(r.stdout)>65536:
        raise RuntimeError('FFmpeg device query failed; no capture started')
    return any(re.match(rb'^[ \t]*D[E. \t]+alsa(?:[ \t]|$)',line) for line in r.stdout.splitlines())


def list_alsa_devices(ffmpeg,proc=Path('/proc/asound')):
    if not alsa_capture_supported(ffmpeg):raise ValueError('Existing FFmpeg has no ALSA input support')
    try:
        pcm=_read_bounded(proc/'pcm',65536)
        ids={};capture_endpoints=set()
        for path in proc.glob('card[0-9]*'):
            match=re.fullmatch(r'card([0-9]{1,3})',path.name)
            if match:
                card=int(match.group(1))
                try:ids[card]=_read_bounded(path/'id',64).strip()
                except (OSError,UnicodeError,ValueError):continue
                for stream in path.glob('pcm*c'):
                    device=re.fullmatch(r'pcm([0-9]{1,3})c',stream.name)
                    # Verify the separate capture-direction kernel endpoint.
                    # Playback-only labels cannot smuggle "capture 1".
                    if device and (stream/'info').is_file():
                        capture_endpoints.add((card,int(device.group(1))))
    except (OSError,UnicodeError):raise ValueError('Keine ALSA-Gerätedaten verfügbar. Kein Mitschnitt gestartet.') from None
    return parse_alsa_devices(pcm,ids,capture_endpoints)


def alsa_capture_args(ffmpeg,rows,selected):
    # Never accept default, network PCM, alias, raw ALSA plugin syntax, or
    # numeric-only index. Require one currently enumerated capture endpoint.
    if not _alsa_selector(selected) or sum(row.selector==selected for row in rows)!=1:
        raise ValueError('Choose a currently listed exact ALSA capture input')
    if not isinstance(ffmpeg,str) or not ffmpeg.strip() or '\0' in ffmpeg:
        raise ValueError('Specify an existing FFmpeg executable')
    return [ffmpeg,'-hide_banner','-nostdin','-loglevel','error','-f','alsa',
            '-sample_rate',str(RATE),'-i',selected,'-vn','-ac','1','-ar',str(RATE),
            '-c:a','pcm_s16le','-f','s16le','pipe:1']


def show_audio_devices(rows):
    for i,r in enumerate(rows,1):
        print(f'{i}. {r.label}'+(' [nicht eindeutig – gesperrt]' if r.selector is None else (' ['+r.selector+']' if _alsa_selector(r.selector) else '')))
    print('Nur Audio-Eingänge; Mikrofon/Stereo-Mix nicht automatisch auswählen.',flush=True)


def installed_websockets():
    try:found=version('websockets')
    except PackageNotFoundError:return None
    return found


def find_ffmpeg(explicit):
    windows=sys.platform=='win32'
    raw=explicit if explicit is not None else shutil.which('ffmpeg.exe' if windows else 'ffmpeg')
    if not raw:raise ValueError('Kein bestehendes FFmpeg gefunden. Absoluten Pfad angeben.')
    exe=Path(raw)
    if not exe.is_absolute() or not exe.is_file() or (windows and exe.suffix.lower()!='.exe'):
        raise ValueError('Select the existing FFmpeg executable by absolute path')
    resolved=exe.resolve(strict=True)
    if (not resolved.is_file() or (windows and resolved.suffix.lower()!='.exe')
            or (not windows and not resolved.stat().st_mode & 0o111)):
        raise ValueError('Select the existing FFmpeg executable by absolute path')
    return resolved


def choose_ffmpeg(explicit):
    exe=find_ffmpeg(explicit)
    if explicit is None:
        if not sys.stdin.isatty():raise ValueError('Confirm the discovered FFmpeg executable interactively')
        print('Vorhandenes FFmpeg: '+str(exe),flush=True)
        if input('Dieses FFmpeg verwenden? [ja/nein] ').strip().lower()!='ja':
            raise ValueError('Abgebrochen; FFmpeg nicht gestartet')
    return str(exe)


class LineInputFault(RuntimeError):
    """Fixed diagnostic codes only; never output peer messages, URLs, PCM or tokens."""
    def __init__(self,code,*,operation=None,exit_code=None,capture_hint=None):
        self.code=code;self.operation=operation
        self.exit_code=exit_code;self.capture_hint=capture_hint
        details=[code]
        if operation is not None:details.append("operation="+operation)
        if type(exit_code) is int:details.append("ffmpeg_exit="+str(exit_code))
        if capture_hint is not None:details.append("capture_hint="+capture_hint)
        super().__init__(' '.join(details)+(' (No complete PCM frame within 5 seconds)' if code=='CAPTURE_IDLE_5S' else ''))


def local_transport_fault(exc,operation):
    # No exception strings: a WebSocket/TLS/parser or peer failure may include
    # credentials, URLs or malicious response text.
    if isinstance(exc,LineInputFault):return exc
    if isinstance(exc,asyncio.TimeoutError):code="HA_RPC_TIMEOUT"
    elif type(exc).__name__ in ("ConnectionClosed","ConnectionClosedError","ConnectionClosedOK"):code="HA_WS_CLOSED"
    elif isinstance(exc,(OSError,ConnectionError)):code="HA_TRANSPORT_IO"
    else:code="HA_PROTOCOL_ERROR"
    return LineInputFault(code,operation=operation)


def capture_hint(data):
    # The retained window is bounded and exists only transiently in memory.
    # Return only fixed non-secret labels, never raw FFmpeg stderr.
    d=data.lower()
    if any(x in d for x in (b"device or resource busy",b"resource busy",b"device busy")):return "DEVICE_BUSY"
    if any(x in d for x in (b"permission denied",b"access is denied")):return "PERMISSION"
    if any(x in d for x in (b"no such device",b"no such file or directory",b"cannot find card",b"unknown pcm")):return "DEVICE_MISSING"
    if any(x in d for x in (b"input/output error",b"error reading",b"read error",b"broken pipe")):return "CAPTURE_IO"
    if any(x in d for x in (b"xrun",b"overrun",b"underrun")):return "BUFFER_OVERRUN"
    if any(x in d for x in (b"invalid argument",b"invalid sample rate",b"channel count")):return "CAPTURE_FORMAT"
    return None

async def inspect_capture_stderr(reader,observed):
    # Consume bounded chunks from the real FFmpeg process, so stderr cannot
    # fill its pipe and block PCM; never save or echo arbitrary content.
    tail=b''
    while True:
        chunk=await reader.read(1024)
        if not chunk:return
        window=tail+chunk
        hint=capture_hint(window)
        if hint is not None:observed[0]=hint
        tail=window[-128:]


class Bridge:
    def __init__(self, socket, entry):
        if entry is not None and (not isinstance(entry,str) or not 1<=len(entry)<=128):
            raise ValueError('Invalid explicit LightCadence config entry')
        self.socket=socket; self.entry=entry; self.seq=0
    async def receive(self,operation="receive"):
        try:
            raw=await asyncio.wait_for(self.socket.recv(),3)
            if not isinstance(raw,str):raise LineInputFault("HA_PROTOCOL_ERROR",operation=operation)
            obj=json.loads(raw)
            if not isinstance(obj,dict):raise LineInputFault("HA_PROTOCOL_ERROR",operation=operation)
            return obj
        except Exception as exc:raise local_transport_fault(exc,operation) from None
    async def send(self,data,operation="send"):
        try:await asyncio.wait_for(self.socket.send(json.dumps(data)),3)
        except Exception as exc:raise local_transport_fault(exc,operation) from None
    async def authenticate(self,token):
        if (await self.receive("auth")).get('type')!='auth_required':raise LineInputFault("HA_AUTH_CHALLENGE",operation="auth")
        await self.send({'type':'auth','access_token':token},"auth")
        if (await self.receive("auth")).get('type')!='auth_ok':raise LineInputFault("HA_AUTH_REJECTED",operation="auth")
    async def command(self,typ,payload=None):
        if typ not in ('lightcadence/catalog','lightcadence/state','lightcadence/browser_audio'):raise ValueError('Unauthorized command type')
        self.seq+=1
        data={'id':self.seq,'type':typ}
        if typ=='lightcadence/catalog':
            if payload is not None:raise ValueError('Invalid catalog request')
            data['workspace']='primary'
            op="catalog"
        else:
            if not self.entry:raise LineInputFault("HA_WORKSPACE_UNAVAILABLE",operation="state")
            data['entry_id']=self.entry
            op="state"
            if payload is not None:
                data['payload']=payload
                op=payload.get("op")
                if op not in ("open","frame","close"):op="audio"
        await self.send(data,op);r=await self.receive(op)
        if r.get('type')!='result' or type(r.get('id')) is not int or r['id']!=self.seq:
            raise LineInputFault("HA_REPLY_INVALID",operation=op)
        if r.get('success') is not True:
            # R23 maps engine errors and workspace failure alike to this code.
            # Do not speculate about the underlying engine reason.
            err=r.get("error")
            peer_code=err.get("code") if isinstance(err,dict) else None
            code="HA_AUDIO_UNAVAILABLE" if peer_code=="audio_unavailable" else "HA_RPC_REFUSED"
            raise LineInputFault(code,operation=op)
        if not isinstance(r.get('result'),dict):raise LineInputFault("HA_REPLY_INVALID",operation=op)
        return r['result']
    async def open(self):
        if self.entry is None:
            cat=await self.command('lightcadence/catalog')
            entries=cat.get('entries')
            if (type(cat.get('schema_version')) is not int or cat['schema_version']!=1 or type(cat.get('physical_output_enabled')) is not bool or
                    cat.get('simulation_only') is True or cat.get('native_simulation') is True or
                    not isinstance(entries,list) or len(entries)!=1 or not isinstance(entries[0],str) or not 1<=len(entries[0])<=128):
                raise LineInputFault('HA_WORKSPACE_UNAVAILABLE',operation='catalog')
            self.entry=entries[0]
        s=await self.command('lightcadence/state');instance=s.get('instance_id')
        if not isinstance(instance,str) or not 1<=len(instance)<=128 or s.get('simulation_only') is True:raise LineInputFault('HA_INSTANCE_INVALID',operation='state')
        r=await self.command('lightcadence/browser_audio',{'op':'open','instance_id':instance,'kind':'line_input'})
        sid=r.get('source_id')
        try:
            if not isinstance(sid,str) or str(UUID(sid))!=sid:raise ValueError('invalid source')
        except (ValueError,TypeError):raise LineInputFault('HA_SOURCE_INVALID',operation='open') from None
        return instance,sid
    async def frame(self,instance,sid,sequence,frame):
        if type(sequence) is not int or not 0<=sequence<=2**53-1 or not isinstance(frame,bytes) or len(frame)!=FRAME:raise ValueError('Invalid PCM frame')
        result=await self.command('lightcadence/browser_audio',{'op':'frame','instance_id':instance,'source_id':sid,'sequence':sequence,'pcm':base64.b64encode(frame).decode('ascii')})
        if result.get('accepted') is not True:raise LineInputFault('HA_PCM_UNCONFIRMED',operation='frame')
    async def close(self,instance,sid):
        r=await self.command('lightcadence/browser_audio',{'op':'close','instance_id':instance,'source_id':sid})
        if r.get('closed') is not True:raise LineInputFault('HA_CLOSE_UNCONFIRMED',operation='close')


CAPTURE_IDLE_SECONDS=5.
MIN_SEND_INTERVAL=.025
PROGRESS_INTERVAL=5.

def line_input_progress(sequence,accepted,skipped,mean_ack,max_ack):
    # Only counters and round-trip timing. This is PCM transport evidence, not
    # a claim of useful audio level, beat recognition or optical sync.
    print(f'PCM_TRANSPORT frames_confirmed={accepted} skipped={skipped} '
          f'last_sequence={sequence} ack_mean_ms={mean_ack*1000:.1f} '
          f'ack_max_ms={max_ack*1000:.1f}',flush=True)

async def forward_latest(reader,send,clock=monotonic,progress=None):
    """Drain live input independently, keep only newest complete block; no backlog/replay."""
    ready=asyncio.Event();latest=None;ended=False
    async def drain():
        nonlocal latest,ended
        seq=0
        try:
            while True:
                try:data=await reader.readexactly(FRAME)
                except asyncio.IncompleteReadError:return
                latest=(seq,clock(),data);seq+=1;ready.set()
        finally:ended=True;ready.set()
    producer=asyncio.create_task(drain()); next_allowed=clock()
    accepted=0;ack_sum=0.;ack_max=0.;last_report=None
    try:
        while True:
            try:await asyncio.wait_for(ready.wait(),CAPTURE_IDLE_SECONDS)
            except asyncio.TimeoutError:
                raise LineInputFault('CAPTURE_IDLE_5S',operation='capture') from None
            await asyncio.sleep(max(0.,next_allowed-clock()))
            ready.clear();item,latest=latest,None
            if item is not None and clock()-item[1]<=FRESH:
                # The PCM source is already clocked at 2048/48000 s. A full
                # second software cadence accumulates scheduler jitter and
                # periodically discards valid consecutive frames -> beat reset.
                # This is a minimum 25ms dispatch guard, not a resampler.
                # The engine rejects <10ms arrivals; keep ample local margin.
                sent_at=clock()
                next_allowed=sent_at+MIN_SEND_INTERVAL
                await send(item[0],item[2])
                # Count only a confirmed RPC, never a submitted or expired block.
                now=clock();ack=max(0.,now-sent_at)
                accepted+=1;ack_sum+=ack;ack_max=max(ack_max,ack)
                if progress is not None and (last_report is None or now-last_report>=PROGRESS_INTERVAL):
                    progress(item[0],accepted,item[0]+1-accepted,ack_sum/accepted,ack_max)
                    last_report=now
            if ended and latest is None:
                await producer;break
    finally:
        producer.cancel()
        try:await producer
        except asyncio.CancelledError:pass


async def run(url,host,port,token,entry,argv,connect=None):
    if connect is None:
        from websockets.asyncio.client import connect as Connector
        class StrictConnector(Connector):
            # Refuse every HTTP redirect, including same-origin, before auth.
            def process_redirect(self,exc):return exc
        connect=StrictConnector
    stage="connect"
    try:
        async with connect(url,host=host,port=port,proxy=None,open_timeout=5,close_timeout=2,max_size=1024*1024) as ws:
            stage="auth"
            bridge=Bridge(ws,entry);await bridge.authenticate(token)
            stage="open";instance,sid=await bridge.open();proc=None;stderr_task=None;observed=[None]
            try:
                stage="capture"
                try:
                    proc=await asyncio.create_subprocess_exec(*argv,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,stdin=asyncio.subprocess.DEVNULL,limit=FRAME*2)
                except OSError:raise LineInputFault("CAPTURE_START_FAILED",operation="capture") from None
                if isinstance(getattr(proc,"stderr",None),asyncio.StreamReader):
                    stderr_task=asyncio.create_task(inspect_capture_stderr(proc.stderr,observed))
                print('Line-In geöffnet; warte auf bestätigte PCM-Blöcke. LightCadence → Musik. Ctrl+C beendet.',flush=True)
                stage="forward"
                try:
                    await forward_latest(proc.stdout,lambda n,data:bridge.frame(instance,sid,n,data),progress=line_input_progress)
                except LineInputFault as exc:
                    if exc.code.startswith("CAPTURE_"):
                        raise LineInputFault(exc.code,operation="capture",exit_code=proc.returncode,capture_hint=observed[0]) from None
                    raise
                except (OSError,ValueError,RuntimeError) as exc:
                    raise LineInputFault("CAPTURE_PIPE_ERROR",operation="capture",exit_code=proc.returncode,capture_hint=observed[0]) from None
                stage="capture_eof"
                try:code=await asyncio.wait_for(proc.wait(),2)
                except asyncio.TimeoutError:
                    raise LineInputFault("CAPTURE_EOF_STILL_RUNNING",operation="capture",capture_hint=observed[0]) from None
                if stderr_task is not None:
                    try:await asyncio.wait_for(stderr_task,.25)
                    except (asyncio.TimeoutError,OSError):pass
                if code!=0:
                    raise LineInputFault("CAPTURE_EXIT_ERROR",operation="capture",exit_code=code,capture_hint=observed[0])
                # Live capture should not end on its own. Preserve clean finite
                # capture behavior for diagnostics but make EOF explicit.
                print('PCM_CAPTURE_EOF ffmpeg_exit=0; Quelle wird geschlossen.',flush=True)
            finally:
                try:
                    # Do not concurrently read stderr in task and communicate().
                    if stderr_task is not None:
                        if not stderr_task.done():stderr_task.cancel()
                        try:await stderr_task
                        except (asyncio.CancelledError,OSError):pass
                    if proc is not None and proc.returncode is None:
                        try:proc.terminate()
                        except ProcessLookupError:pass
                        try:await asyncio.wait_for(proc.communicate(),2)
                        except asyncio.TimeoutError:
                            try:proc.kill()
                            except ProcessLookupError:pass
                            await proc.communicate()
                except Exception:
                    print("DIAG_CAPTURE_CLEANUP_UNCONFIRMED",file=sys.stderr,flush=True)
                finally:
                    try:await bridge.close(instance,sid)
                    except Exception:print('Source close not confirmed; engine inactivity expiry applies.',file=sys.stderr)
    except LineInputFault:raise
    except Exception as exc:
        # Stage-specific connect/auth/open outside capture errors; no raw peer text.
        if stage=="connect":raise LineInputFault("HA_CONNECT_FAILED",operation="connect") from None
        raise local_transport_fault(exc,stage) from None


METER_SECONDS=10
METER_FRAMES=RATE*METER_SECONDS
METER_CHUNK=RATE//10*4 # 100 ms of stereo signed-16 PCM


LIVE_METER_SECONDS=60

def meter_args(argv,seconds=METER_SECONDS):
    """Reuse the already verified one-input capture argv, only stereo + bounded duration."""
    if seconds not in (METER_SECONDS,LIVE_METER_SECONDS):raise ValueError('Invalid meter duration')
    original=list(argv)
    tail=['-vn','-ac','1','-ar',str(RATE),'-c:a','pcm_s16le','-f','s16le','pipe:1']
    if original[-len(tail):]!=tail:
        raise ValueError('Unexpected capture argument contract')
    # ALSA timestamps are derived from a device/host clock, not the exact
    # number of PCM samples. A timestamp-only -t limit can emit >480000
    # samples even for a normal ten-second capture. Trim after conversion
    # to the meter's sample rate, then retime to the sample clock.
    sample_filter=f'aresample={RATE},atrim=end_sample={RATE*seconds},asetpts=N/SR/TB'
    return original[:-len(tail)]+['-vn','-ac','2','-ar',str(RATE),'-af',sample_filter,
        '-c:a','pcm_s16le','-t',str(seconds),'-flush_packets','1','-f','s16le','pipe:1']


class LevelMeter:
    """Streaming integer statistics. Never retain or return audio samples."""
    def __init__(self):
        self.frames=0
        self.peak=[0,0]
        self.square=[0,0]
        self.fullscale=[0,0]
    def add(self,pcm):
        if not isinstance(pcm,bytes) or not pcm or len(pcm)%4 or len(pcm)>METER_CHUNK:
            raise ValueError('Invalid stereo PCM block')
        count=len(pcm)//4
        if self.frames+count>METER_FRAMES:
            raise ValueError('Level check exceeded its sample limit')
        for left,right in struct.iter_unpack('<hh',pcm):
            for i,v in enumerate((left,right)):
                self.peak[i]=max(self.peak[i],abs(v))
                self.square[i]+=v*v
                self.fullscale[i]+=int(v==-32768 or v==32767)
        self.frames+=count
    @staticmethod
    def _db(value):
        return None if value==0 else round(20*math.log10(value/32768),1)
    def result(self):
        if self.frames!=METER_FRAMES:
            raise RuntimeError('Level check incomplete; no valid measurement')
        return {'seconds':METER_SECONDS,'channels':[
            {'channel':label,'peak_dbfs':self._db(self.peak[i]),
             'rms_dbfs':self._db(math.sqrt(self.square[i]/self.frames)),
             'digital_fullscale_samples':self.fullscale[i],
             'caution':'FULL_SCALE' if self.fullscale[i] else
               'LOW_OR_SILENT' if self.peak[i]<58 else
               'NEAR_FULL_SCALE' if self.peak[i]>=26028 else 'LEVEL_OBSERVED'}
            for i,label in enumerate(('L','R'))]}


async def measure_stream(reader):
    meter=LevelMeter()
    while meter.frames<METER_FRAMES:
        size=min(METER_CHUNK,(METER_FRAMES-meter.frames)*4)
        try:data=await reader.readexactly(size)
        except asyncio.IncompleteReadError:raise RuntimeError('Level check incomplete; no valid measurement') from None
        meter.add(data)
    if await reader.read(1):
        raise RuntimeError('Level check exceeded sample limit')
    return meter.result()


async def run_level_check(argv,create=None):
    if create is None:create=asyncio.create_subprocess_exec
    proc=None
    async def perform():
        nonlocal proc
        proc=await create(*meter_args(argv),stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,stdin=asyncio.subprocess.DEVNULL,limit=METER_CHUNK*2)
        result=await measure_stream(proc.stdout)
        if await proc.wait()!=0:
            raise RuntimeError('Audio capture failed; no valid measurement')
        return result
    try:
        # Bounded wall-clock time in addition to FFmpeg's 10s sample cap.
        return await asyncio.wait_for(perform(),16)
    except asyncio.TimeoutError:
        raise RuntimeError('Audio input did not complete in time; no valid measurement') from None
    finally:
        if proc is not None and proc.returncode is None:
            try:proc.terminate()
            except ProcessLookupError:pass
            try:await asyncio.wait_for(proc.communicate(),2)
            except asyncio.TimeoutError:
                try:proc.kill()
                except ProcessLookupError:pass
                await proc.communicate()


def live_bar(peak):
    db=LevelMeter._db(peak)
    value=-60 if db is None else max(-60,min(0,db))
    filled=int((value+60)/2)
    bar='█'*filled+'░'*(30-filled)
    return f'[{bar}] {db if db is not None else "−∞":>5} dBFS'

async def measure_live_stream(reader,output=None,seconds=LIVE_METER_SECONDS):
    """Only numeric peak windows are retained; no captured media saved."""
    if output is None:output=lambda line:print(line,end='',flush=True)
    windows=[];frames=0;limit=seconds*RATE;worst=[0,0]
    while frames<limit:
        size=min(METER_CHUNK,(limit-frames)*4)
        try:data=await reader.readexactly(size)
        except asyncio.IncompleteReadError:raise RuntimeError('Live-Pegelmessung unvollständig') from None
        m=LevelMeter();m.add(data);frames+=m.frames
        worst=[max(a,b) for a,b in zip(worst,m.peak)]
        windows.append(tuple(m.peak));windows=windows[-10:]
        if len(windows)==1 or frames%(METER_CHUNK//4*2)==0:
            peaks=[max(w[i] for w in windows) for i in (0,1)]
            maximum=max(peaks);db=LevelMeter._db(maximum)
            hint=('ÜBERSTEUERUNG! BOOTH runter' if maximum>=32767 else
                  'ZU LAUT – BOOTH etwas runter' if db is not None and db>-6 else
                  'GUT – BOOTH so lassen' if db is not None and db>=-12 else
                  'BOOTH vorsichtig erhöhen')
            line=f'\rL {live_bar(peaks[0])} R {live_bar(peaks[1])} | {hint}'
            output(line+' '*12)
    if await reader.read(1):raise RuntimeError('Live-Pegelmessung überschritt das Zeitfenster')
    return worst

async def run_live_meter(argv,create=None,output=None):
    if create is None:create=asyncio.create_subprocess_exec
    proc=None
    async def perform():
        nonlocal proc
        proc=await create(*meter_args(argv,LIVE_METER_SECONDS),stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,stdin=asyncio.subprocess.DEVNULL,limit=METER_CHUNK*2)
        worst=await measure_live_stream(proc.stdout,output)
        if await proc.wait()!=0:raise RuntimeError('Audioaufnahme fehlgeschlagen')
        return worst
    try:return await asyncio.wait_for(perform(),LIVE_METER_SECONDS+8)
    except asyncio.TimeoutError:raise RuntimeError('Live-Pegelmessung Zeitüberschreitung') from None
    finally:
        if proc is not None and proc.returncode is None:
            try:proc.terminate()
            except ProcessLookupError:pass
            try:await asyncio.wait_for(proc.communicate(),2)
            except asyncio.TimeoutError:
                try:proc.kill()
                except ProcessLookupError:pass
                await proc.communicate()
        print(flush=True)

def show_level_result(result):
    print('10 Sekunden lokale Messung; keine Aufnahme/Übertragung gespeichert.')
    for row in result['channels']:
        def fmt(v):return '-∞' if v is None else str(v)
        tips={'FULL_SCALE':'Digitaler Vollpegel: BOOTH reduzieren.',
              'NEAR_FULL_SCALE':'Wenig Reserve: BOOTH etwas reduzieren.',
              'LOW_OR_SILENT':'Sehr schwach/still: Kabel und BOOTH prüfen.',
              'LEVEL_OBSERVED':'Digitaler Pegel vorhanden.'}
        print(f"{row['channel']}: Peak {fmt(row['peak_dbfs'])} dBFS, RMS {fmt(row['rms_dbfs'])} dBFS; "
              f"Vollpegel-Samples {row['digital_fullscale_samples']}. {tips[row['caution']]}")
    print('Nur digitale Pegel; analoges Clipping, Kanalqualität und Beat-Erkennung damit nicht bewiesen.',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ha');parser.add_argument('--entry-id',help='Optional exact entry ID; otherwise require one primary workspace via read-only catalog')
    parser.add_argument('--ffmpeg',help='Existing absolute ffmpeg/ffmpeg.exe; otherwise ask before using PATH discovery')
    parser.add_argument('--device',help='Explicit DirectShow audio name or listed ALSA selector; otherwise choose numbered audio input')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--list-devices',action='store_true',help='Local dependency and input-device check only; no capture or HA connection')
    mode.add_argument('--level-check',action='store_true',help='Explicit 10-second local stereo level measurement only; no network, recording or HA token')
    mode.add_argument('--level-live',action='store_true',help='60-second local live stereo level meter; Ctrl+C stops, no network or file')
    parser.add_argument('--audio-buffer-ms',type=int,help='Optional 50–500 ms DirectShow buffer, device-specific; omit for current default')
    parser.add_argument('--allow-insecure-lan',action='store_true',help='Only trusted isolated LAN; token is transmitted unencrypted')
    args=parser.parse_args()
    meter_mode=args.level_check or args.level_live
    meter_prompt='Nur diesen Eingang 60 Sekunden lokal live anzeigen (kein HA, keine Datei)? [ja/nein] ' if args.level_live else 'Nur diesen Eingang 10 Sekunden lokal messen (kein HA, keine Datei)? [ja/nein] '
    linux=sys.platform.startswith('linux')
    if not linux and sys.platform!='win32':parser.error('Only Linux ALSA and Windows DirectShow are supported')
    if linux and args.audio_buffer_ms is not None:parser.error('--audio-buffer-ms is DirectShow-only; ALSA uses native defaults')
    if args.list_devices and (args.ha or args.entry_id or args.device or args.allow_insecure_lan or args.audio_buffer_ms is not None):
        parser.error('--list-devices is local-only; no HA or capture options')
    if meter_mode and (args.ha or args.entry_id or args.allow_insecure_lan):
        parser.error('--level-check is local only; no HA connection options')
    if not args.list_devices and not meter_mode and not args.ha:parser.error('Explicit local HA address required')
    if not args.list_devices and not sys.stdin.isatty():parser.error('Run in an interactive terminal for explicit capture confirmation')
    try:
        # Validate remote destination before FFmpeg enumeration or secrets.
        if not args.list_devices and not meter_mode:url,host,port=local_url(args.ha,args.allow_insecure_lan)
        exe=choose_ffmpeg(args.ffmpeg)
        ws_ver=installed_websockets()
        if args.list_devices:
            print('websockets: '+(ws_ver or 'nicht installiert')+' (erwartet 16.x)')
            show_audio_devices(list_alsa_devices(exe) if linux else list_audio_devices(exe))
            print('INPUT_PREFLIGHT_ONLY; NO_CAPTURE; NO_HA_CONNECTION',flush=True)
            return
        if not meter_mode and (not ws_ver or not re.fullmatch(r'16\.[0-9]+(?:\.[0-9]+)?',ws_ver)):
            raise ValueError('websockets 16.x erforderlich; keine automatische Installation')
        if linux:
            rows=list_alsa_devices(exe);show_audio_devices(rows)
            if args.device is None:
                raw=input('Nummer des tatsächlichen DJ-Line-In (leer = Abbruch): ').strip()
                if not re.fullmatch(r'[1-9][0-9]{0,2}',raw) or not 1<=int(raw)<=len(rows):
                    raise ValueError('Keine gültige Eingangsnummer; kein Mitschnitt')
                selected=rows[int(raw)-1].selector
            else:selected=args.device
            argv=alsa_capture_args(exe,rows,selected)
            chosen=next(row for row in rows if row.selector==selected)
            print('Gewählter Eingang: '+chosen.label,flush=True)
            prompt=(meter_prompt if meter_mode else 'Nur diesen Eingang live an LightCadence senden? [ja/nein] ')
            if input(prompt).strip().lower()!='ja':
                raise ValueError('Abgebrochen; keine Aufnahme')
            # Recheck the exact selected device label + selector after the
            # confirmation and before credentials or any capture.
            fresh=list_alsa_devices(exe)
            if sum(row==chosen for row in fresh)!=1:
                raise ValueError('ALSA input changed; no capture started')
            argv=alsa_capture_args(exe,fresh,selected)
        elif args.device is not None:
            argv=capture_args(exe,args.device,args.audio_buffer_ms)
            if meter_mode:
                print('Gewählter Eingang: '+args.device,flush=True)
                if input(meter_prompt).strip().lower()!='ja':
                    raise ValueError('Abgebrochen; keine Aufnahme')
        else:
            rows=list_audio_devices(exe);show_audio_devices(rows)
            raw=input('Nummer des tatsächlichen DJ-Line-In (leer = Abbruch): ').strip()
            if not raw:raise ValueError('Abgebrochen; keine Aufnahme')
            if not re.fullmatch(r'[1-9][0-9]{0,2}',raw):raise ValueError('Ungültige Eingangsnummer')
            idx=int(raw);argv=capture_selected_args(exe,rows,idx,args.audio_buffer_ms)
            print('Gewählter Eingang: '+rows[idx-1].label,flush=True)
            prompt=(meter_prompt if meter_mode else 'Nur diesen Eingang live an LightCadence senden? [ja/nein] ')
            if input(prompt).strip().lower()!='ja':
                raise ValueError('Abgebrochen; keine Aufnahme')
    except (ValueError,RuntimeError,OSError) as exc:parser.error(str(exc))
    if meter_mode:
        try:
            if args.level_live:
                print('Live-Pegel (1s Spitzenwert); Ziel −12 bis −6 dBFS. Ctrl+C beendet.',flush=True)
                worst=asyncio.run(run_live_meter(argv))
                print('60 Sekunden beendet. Maximalpegel L/R:',*[LevelMeter._db(v) for v in worst],flush=True)
            else:show_level_result(asyncio.run(run_level_check(argv)))
        except KeyboardInterrupt:return
        except (ValueError,RuntimeError,OSError) as exc:parser.error(str(exc))
        return
    token=getpass.getpass('HA admin token (not saved): ')
    if not token.strip():parser.error('Token required')
    if linux:
        try:
            fresh=list_alsa_devices(exe)
            if sum(row==chosen for row in fresh)!=1:
                raise ValueError('ALSA input changed; no capture started')
            argv=alsa_capture_args(exe,fresh,selected)
        except (ValueError,RuntimeError,OSError) as exc:parser.error(str(exc))
    try:asyncio.run(run(url,host,port,token,args.entry_id,argv))
    except KeyboardInterrupt:pass
    except LineInputFault as exc:raise SystemExit('DIAG '+str(exc)+'; kein automatischer Wiederholungsversuch.') from None
    except Exception:raise SystemExit('DIAG UNCLASSIFIED_FAILURE; kein automatischer Wiederholungsversuch.') from None

if __name__=='__main__':main()
