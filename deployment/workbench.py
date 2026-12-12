"""Standalone, synthetic-only browser boundary for the original LightCadence runtime.

Not an HA integration, device simulator of optical response, or installable
hardware candidate. Synthetic enrollment; no real transport constructors
are used for frame delivery. No device addresses, credentials or HA endpoints
are read from the environment, browser or library.
"""
import argparse
import asyncio
import base64
import binascii
from hashlib import sha256
import io
import json
from zipfile import ZipFile
from dataclasses import replace
from pathlib import Path
import secrets
from aiohttp import web

from engine.lightcadence_engine.effects import LightTarget, KelvinTarget
from engine.lightcadence_engine.audio import FRAME_BYTES
from engine.lightcadence_engine.enrollment import ChromaProfile, Observation
from engine.lightcadence_engine.library import ProjectLibrary
from engine.lightcadence_engine.handoff_review import load_source, review, SECTIONS, ARCHIVE_LIMIT
from engine.lightcadence_engine.scene_drafts import prepare_scene_draft
from engine.lightcadence_engine.chroma import _unique_pairs
from engine.lightcadence_engine.runtime import PhysicalRuntime
from engine.lightcadence_engine.sessions import Conflict, DeviceState, StaleRevision

PORT = 17843
HOST = f"127.0.0.1:{PORT}"
ORIGIN = "http://" + HOST
ENTRY = "synthetic-workbench"
from engine.lightcadence_engine.simulation import (
    IDS, SyntheticAuthority, SyntheticTransport, runtime_for, lights_for,
    examples, selection_fence, read_private_reference, mark_volume,
)


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LightCadence — SYNTHETIC WORKBENCH</title>
<style>body{margin:0;padding:12px;background:#171c25;color:#edf0f5;font:16px system-ui;--primary-text-color:#edf0f5;--secondary-text-color:#b4bdcb;--primary-color:#5b9ef5;--card-background-color:#222b39;--secondary-background-color:#303948;--primary-background-color:#171c25;--divider-color:#657080}a{color:#8fbcff}aside{padding:10px;border:1px solid #657080;border-radius:8px}a{display:inline-block;margin:8px 12px 8px 0}</style>
<aside><strong>SIMULATION ONLY · Synthetic devices, targets and measurements. No connection to Home Assistant or physical lamps.</strong>
<p>Use only synthetic examples in this workspace. The persistent library is isolated; never copy it to a real installation.</p>
<a download href="/examples/floor.svg">1. Floor SVG</a><a download href="/examples/positions.json">2. Positions JSON</a><a download href="/examples/mapping.json">3. Mapping JSON</a><a download href="/examples/scenes.json">4. Scene matrix JSON</a>
<p>Example scale 0.1 m/unit is invented for software testing. Import and explicitly confirm synthetic identities, save the floor, then import the scene matrix.</p><section aria-label="Local audio file preview"><h2>Local audio file · software preview</h2>
<p>Select a local audio file, then explicitly play it. Decoded PCM is sent only to this loopback engine for its existing audio analyzer. No microphone, cloud, recording, or verified playback synchronization. Maximum selected file size: 64 MiB.</p>
<label>Local audio file <input id="audio-file" type="file" accept="audio/*,.wav"></label>
<button id="audio-play" type="button">Play local audio file</button>
<button id="audio-stop" type="button" disabled>Stop local audio</button>
<button id="audio-release" type="button">Release previous local audio source</button>
<p id="audio-status" role="status">No local audio file playing.</p></section>
</aside>
<lightcadence-panel></lightcadence-panel><script type="module" src="/bridge.js"></script></html>"""




def create_app(runtime, bundle, reference=None):
    # Per-process capability. Only the exact loopback Host can obtain it.
    # Not the HA/engine bearer token. No CORS, remote assets or HA credentials.
    capability=secrets.token_urlsafe(32)
    local_audio=None
    lights=lights_for(runtime,reference)
    spatial=lights+(reference['aliases'] if reference is not None else [])
    @web.middleware
    async def guard(request, handler):
        if request.host != HOST or request.headers.get("Sec-Fetch-Site") == "cross-site":
            return web.Response(status=403)
        if "Origin" in request.headers and request.headers["Origin"]!=ORIGIN:
            return web.Response(status=403)
        response=await handler(request)
        response.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
            "Content-Security-Policy":"default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})
        return response

    app=web.Application(middlewares=[guard],client_max_size=4*1024*1024)

    async def lifecycle(_app):
        task=asyncio.create_task(runtime.run())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            finally:
                await runtime.close()
    app.cleanup_ctx.append(lifecycle)

    async def home(_):
        page=PAGE
        if reference is not None:
            page=page.replace("Use only synthetic examples in this workspace.","PRIVATE LOCAL REFERENCE — original geometry and scene goals; simulated device identities, capabilities, states and measurements.")
            page=page.replace("Example scale 0.1 m/unit is invented for software testing.","Reference scale is unmeasured. Use an explicitly provisional positive scale only for software testing.")
        return web.Response(text=page,content_type="text/html")
    async def panel(_):
        return web.Response(body=bundle,content_type="text/javascript")
    async def bridge(_):
        js = """import '/panel.js';
const panel=document.querySelector('lightcadence-panel');
async function rpc(message){
 const response=await fetch('/rpc',{method:'POST',headers:{'Content-Type':'application/json','X-LightCadence-Workbench':'CAPABILITY'},body:JSON.stringify(message),cache:'no-store'});
 const data=await response.json();if(!response.ok)throw {code:data.error};return data;
}
panel.hass={callWS:rpc};
const play=document.querySelector('#audio-play'),stop=document.querySelector('#audio-stop'),
 release=document.querySelector('#audio-release'),file=document.querySelector('#audio-file'),status=document.querySelector('#audio-status');
let active=null,opening=false;
function controls(){play.disabled=opening||!!active;stop.disabled=!active;release.disabled=opening||!!active;}
async function audio(payload){return rpc({type:'lightcadence/workbench_audio',entry_id:'synthetic-workbench',payload});}
async function finish(a,text){
 if(active!==a)return;
 active=null;clearInterval(a.timer);a.node.onended=null;
 try{a.node.stop();}catch{}
 try{await a.context.close();}catch{}
 try{await audio({op:'close',source_id:a.id});}catch{text+=' (engine release unconfirmed; use Release previous source)';}
 opening=false;controls();status.textContent=text;
}
async function pump(a){
 if(active!==a||a.busy)return;
 const elapsed=a.context.currentTime-a.start;
 if(elapsed<0)return;
 const seq=Math.floor(elapsed*48000/2048);
 if(seq<=a.sequence)return;
 const offset=seq*2048;
 if(offset>=a.buffer.length)return;
 const pcm=new Uint8Array(4096),view=new DataView(pcm.buffer);
 const channels=Array.from({length:a.buffer.numberOfChannels},(_,i)=>a.buffer.getChannelData(i));
 for(let i=0;i<2048&&offset+i<a.buffer.length;i++){
   const sample=channels.reduce((sum,c)=>sum+c[offset+i],0)/channels.length;
   view.setInt16(i*2,Math.round(Math.max(-1,Math.min(1,sample))*32767),true);
 }
 a.busy=true;a.sequence=seq;
 try{await audio({op:'frame',source_id:a.id,sequence:seq,pcm:btoa(String.fromCharCode(...pcm))});}
 catch{await finish(a,'Audio input interrupted; playback stopped.');}
 finally{a.busy=false;}
}
play.addEventListener('click',async()=>{
 if(active||opening)return;
 const f=file.files[0];if(!f||f.size>64*1024*1024){status.textContent='Select an audio file no larger than 64 MiB.';return;}
 opening=true;controls();status.textContent='Decoding local file…';
 let context,id;
 try{
   context=new AudioContext({sampleRate:48000});await context.resume();
   const buffer=await context.decodeAudioData(await f.arrayBuffer());
   if(context.sampleRate!==48000||buffer.sampleRate!==48000||!buffer.length)throw Error('format');
   const result=await audio({op:'open'});id=result.source_id;
   const node=context.createBufferSource();node.buffer=buffer;node.connect(context.destination);
   const a={context,node,buffer,id,sequence:-1,busy:false,start:context.currentTime+.05,timer:null};
   active=a;node.onended=()=>void finish(a,'Local audio ended; source released.');
   node.start(a.start);a.timer=setInterval(()=>void pump(a),20);
   status.textContent='Local file playing. Select Local file preview in the LightCadence audio-source selector. Timing is not verified.';
 }catch(e){
   if(active){await finish(active,'Local audio could not start.');}
   else{if(context)try{await context.close();}catch{} if(id)try{await audio({op:'close',source_id:id});}catch{} status.textContent='Local audio could not start. Check file support or release a previous source.';}
 }finally{opening=false;controls();}
});
stop.addEventListener('click',()=>{if(active)void finish(active,'Local audio stopped; source released.');});
release.addEventListener('click',async()=>{
 if(active||opening)return;opening=true;controls();
 try{await audio({op:'release'});status.textContent='Previous local audio source released.';}
 catch{status.textContent='Previous source release failed.';}
 finally{opening=false;controls();}
});
window.addEventListener('pagehide',()=>{
 if(active){const a=active;active=null;clearInterval(a.timer);try{a.node.stop();}catch{}
 fetch('/rpc',{method:'POST',headers:{'Content-Type':'application/json','X-LightCadence-Workbench':'CAPABILITY'},body:JSON.stringify({type:'lightcadence/workbench_audio',entry_id:'synthetic-workbench',payload:{op:'close',source_id:a.id}}),keepalive:true}).catch(()=>{});}
});
controls();"""
        return web.Response(text=js.replace("CAPABILITY",capability),content_type="text/javascript")
    async def example(request):
        item=(examples() if reference is None else reference["examples"]).get(request.match_info["name"])
        if item is None:
            raise web.HTTPNotFound()
        if isinstance(item,str):
            # Attachment only; the original importer reconstructs safe geometry.
            return web.Response(text=item,content_type="text/plain",headers={"Content-Disposition":"attachment"})
        return web.json_response(item,headers={"Content-Disposition":"attachment"})
    def error(code,status):
        return web.json_response({"error":code},status=status)

    async def rpc(request):
        nonlocal local_audio
        if request.headers.get("Origin")!=ORIGIN or not secrets.compare_digest(
                request.headers.get("X-LightCadence-Workbench",""),capability):
            return error("unauthorized",403)
        if request.content_type!="application/json":
            return error("invalid_request",415)
        try:
            message=await request.json()
            if not isinstance(message,dict):
                raise ValueError("invalid message")
            kind=message.get("type")
            if kind=="lightcadence/catalog" and set(message)=={"type"}:
                return web.json_response(dict(schema_version=1,entries=[ENTRY],lights=lights,
                    physical_output_enabled=True,simulation_only=True,private_reference=reference is not None,spatial_lights=spatial))
            if message.get("entry_id")!=ENTRY:
                return error("not_found",404)
            if kind=="lightcadence/state" and set(message)=={"type","entry_id"}:
                return web.json_response({**runtime.state(),"simulation_only":True})
            if kind=="lightcadence/workbench_audio" and set(message)=={"type","entry_id","payload"}:
                body=message["payload"]
                if not isinstance(body,dict): return error("invalid_request",400)
                op=body.get("op")
                if op=="open" and set(body)=={"op"}:
                    if local_audio is not None: return error("device_conflict",409)
                    local_audio=runtime.audio.open("Local file preview (browser)")
                    return web.json_response({"source_id":local_audio})
                if op=="release" and set(body)=={"op"}:
                    if local_audio is not None:
                        runtime.audio.close(local_audio);local_audio=None
                    return web.json_response({"closed":True})
                if local_audio is None or body.get("source_id")!=local_audio:
                    return error("invalid_request",400)
                if op=="close" and set(body)=={"op","source_id"}:
                    runtime.audio.close(local_audio);local_audio=None
                    return web.json_response({"closed":True})
                if op=="frame" and set(body)=={"op","source_id","sequence","pcm"}:
                    encoded=body["pcm"]
                    if not isinstance(encoded,str) or len(encoded)!=4*((FRAME_BYTES+2)//3):
                        return error("invalid_request",400)
                    try: pcm=base64.b64decode(encoded,validate=True)
                    except (ValueError,binascii.Error): return error("invalid_request",400)
                    runtime.audio.push(local_audio,body["sequence"],pcm)
                    return web.json_response({"accepted":True})
                return error("invalid_request",400)
            if kind!="lightcadence/physical" or set(message)!={"type","entry_id","payload"}:
                return error("invalid_request",400)
            payload=message["payload"]
            if not isinstance(payload,dict) or payload.pop("instance_id",None)!=runtime.instance_id:
                return error("stale_instance",409)
            selection_fence(payload,lights,spatial)
            result=await runtime.command(payload)
            return web.json_response({**result,"simulation_only":True})
        except Conflict:
            return error("device_conflict",409)
        except StaleRevision:
            return error("stale_revision",409)
        except OSError:
            return error("transport_unavailable",503)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            return error("invalid_request",400)

    app.router.add_get("/",home)
    app.router.add_get("/panel.js",panel)
    app.router.add_get("/bridge.js",bridge)
    app.router.add_get("/examples/{name}",example)
    app.router.add_post("/rpc",rpc)
    return app


def main():
    directory=Path("/workbench-data")
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError("dedicated synthetic workbench volume required")
    parser=argparse.ArgumentParser()
    parser.add_argument("--private-sha256")
    parser.add_argument("--source-member")
    args=parser.parse_args()
    reference=None
    try:
        if bool(args.private_sha256)!=bool(args.source_member):
            raise ValueError("explicit reference digest and member required")
        if args.private_sha256:
            reference=read_private_reference("/private-reference.zip",args.source_member,args.private_sha256)
        mark_volume(directory,reference)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,OverflowError):
        raise SystemExit("WORKBENCH_REFERENCE_BLOCKED: invalid archive, digest or dedicated volume") from None
    bundle=Path("/app/panel.js").read_bytes()
    web.run_app(create_app(runtime_for(directory,reference),bundle,reference),host="0.0.0.0",port=PORT,access_log=None,print=None)


if __name__=="__main__":
    main()
