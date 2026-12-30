"""Explicit Windows line-in capture -> local HA LightCadence admin WebSocket.
No capture enumeration, recording, playback, device/lamp commands or auto-reconnect.
Requires Python, websockets 16.x and an already installed FFmpeg with DirectShow.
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


def capture_args(ffmpeg,device):
    if not isinstance(device,str) or not device.strip() or '\0' in device or device.startswith('@'):
        raise ValueError('Select one explicit DirectShow audio input device')
    if not isinstance(ffmpeg,str) or not ffmpeg.strip() or '\0' in ffmpeg:
        raise ValueError('Specify an existing FFmpeg executable')
    return [ffmpeg,'-hide_banner','-nostdin','-loglevel','error','-f','dshow','-i','audio='+device,'-vn','-ac','1','-ar',str(RATE),'-c:a','pcm_s16le','-f','s16le','pipe:1']


class Bridge:
    def __init__(self, socket, entry):
        if entry is not None and (not isinstance(entry,str) or not 1<=len(entry)<=128):
            raise ValueError('Invalid explicit LightCadence config entry')
        self.socket=socket; self.entry=entry; self.seq=0
    async def receive(self):
        raw=await asyncio.wait_for(self.socket.recv(),3)
        if not isinstance(raw,str):raise RuntimeError('Unexpected HA response')
        obj=json.loads(raw)
        if not isinstance(obj,dict):raise RuntimeError('Unexpected HA response')
        return obj
    async def send(self,data):
        await asyncio.wait_for(self.socket.send(json.dumps(data)),3)
    async def authenticate(self,token):
        if (await self.receive()).get('type')!='auth_required':raise RuntimeError('Unexpected HA auth challenge')
        await self.send({'type':'auth','access_token':token})
        if (await self.receive()).get('type')!='auth_ok':raise RuntimeError('HA authorization rejected')
    async def command(self,typ,payload=None):
        if typ not in ('lightcadence/catalog','lightcadence/state','lightcadence/browser_audio'):raise ValueError('Unauthorized command type')
        self.seq+=1
        data={'id':self.seq,'type':typ}
        if typ=='lightcadence/catalog':
            if payload is not None:raise ValueError('Invalid catalog request')
            data['workspace']='primary'
        else:
            if not self.entry:raise RuntimeError('Primary engine entry unavailable')
            data['entry_id']=self.entry
            if payload is not None:data['payload']=payload
        await self.send(data);r=await self.receive()
        if r.get('type')!='result' or type(r.get('id')) is not int or r['id']!=self.seq or r.get('success') is not True or not isinstance(r.get('result'),dict):
            raise RuntimeError('HA audio command refused or unconfirmed')
        return r['result']
    async def open(self):
        if self.entry is None:
            cat=await self.command('lightcadence/catalog')
            entries=cat.get('entries')
            if (type(cat.get('schema_version')) is not int or cat['schema_version']!=1 or type(cat.get('physical_output_enabled')) is not bool or
                    cat.get('simulation_only') is True or cat.get('native_simulation') is True or
                    not isinstance(entries,list) or len(entries)!=1 or not isinstance(entries[0],str) or not 1<=len(entries[0])<=128):
                raise RuntimeError('Exact primary LightCadence workspace unavailable')
            self.entry=entries[0]
        s=await self.command('lightcadence/state');instance=s.get('instance_id')
        if not isinstance(instance,str) or not 1<=len(instance)<=128 or s.get('simulation_only') is True:raise RuntimeError('Invalid primary engine identity')
        r=await self.command('lightcadence/browser_audio',{'op':'open','instance_id':instance,'kind':'line_input'})
        sid=r.get('source_id')
        if not isinstance(sid,str) or str(UUID(sid))!=sid:raise RuntimeError('Invalid source identity')
        return instance,sid
    async def frame(self,instance,sid,sequence,frame):
        if type(sequence) is not int or not 0<=sequence<=2**53-1 or not isinstance(frame,bytes) or len(frame)!=FRAME:raise ValueError('Invalid PCM frame')
        result=await self.command('lightcadence/browser_audio',{'op':'frame','instance_id':instance,'source_id':sid,'sequence':sequence,'pcm':base64.b64encode(frame).decode('ascii')})
        if result.get('accepted') is not True:raise RuntimeError('PCM frame unconfirmed')
    async def close(self,instance,sid):
        r=await self.command('lightcadence/browser_audio',{'op':'close','instance_id':instance,'source_id':sid})
        if r.get('closed') is not True:raise RuntimeError('Source close unconfirmed; expiry remains active')


async def forward_latest(reader,send,clock=monotonic):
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
    try:
        while True:
            await ready.wait()
            await asyncio.sleep(max(0.,next_allowed-clock()))
            ready.clear();item,latest=latest,None
            if item is not None and clock()-item[1]<=FRESH:
                next_allowed=clock()+SAMPLES/RATE
                await send(item[0],item[2])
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
    async with connect(url,host=host,port=port,proxy=None,open_timeout=5,close_timeout=2,max_size=1024*1024) as ws:
        bridge=Bridge(ws,entry);await bridge.authenticate(token)
        instance,sid=await bridge.open();proc=None
        try:
            proc=await asyncio.create_subprocess_exec(*argv,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,stdin=asyncio.subprocess.DEVNULL,limit=FRAME*2)
            print('Line-In verbunden. In LightCadence → Musik die Quelle „Line-In (DJ-Audio)“ wählen. Ctrl+C beendet.',flush=True)
            await forward_latest(proc.stdout,lambda n,data:bridge.frame(instance,sid,n,data))
            if await proc.wait()!=0:raise RuntimeError('Explicit audio capture ended with an error')
        finally:
            try:
                if proc is not None and proc.returncode is None:
                    try:proc.terminate()
                    except ProcessLookupError:pass
                    try:await asyncio.wait_for(proc.communicate(),2)
                    except asyncio.TimeoutError:
                        try:proc.kill()
                        except ProcessLookupError:pass
                        await proc.communicate()
            finally:
                try:await bridge.close(instance,sid)
                except Exception:print('Source close not confirmed; engine inactivity expiry applies.',file=sys.stderr)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ha',required=True);parser.add_argument('--entry-id',help='Optional exact entry ID; otherwise require one primary workspace via read-only catalog')
    parser.add_argument('--ffmpeg',required=True);parser.add_argument('--device',required=True)
    parser.add_argument('--allow-insecure-lan',action='store_true',help='Only trusted isolated LAN; token is transmitted unencrypted')
    args=parser.parse_args();url,host,port=local_url(args.ha,args.allow_insecure_lan)
    if sys.platform!='win32':parser.error('DirectShow capture is Windows only')
    if not sys.stdin.isatty():parser.error('Run in an interactive terminal for a hidden HA admin token prompt')
    exe=Path(args.ffmpeg)
    if not exe.is_absolute() or not exe.is_file() or exe.suffix.lower()!='.exe':parser.error('Select the existing FFmpeg executable by absolute path')
    argv=capture_args(str(exe),args.device)
    token=getpass.getpass('HA admin token (not saved): ')
    if not token.strip():parser.error('Token required')
    try:asyncio.run(run(url,host,port,token,args.entry_id,argv))
    except KeyboardInterrupt:pass
    except Exception:raise SystemExit('Capture or local HA connection failed. No automatic retry.') from None

if __name__=='__main__':main()
