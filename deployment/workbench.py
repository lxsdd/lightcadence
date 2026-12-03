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
IDS = ("sim-reference", "sim-rgb", "sim-tuya")


class SyntheticAuthority:
    def __init__(self, ids=IDS):
        self.states = {d: DeviceState(True, LightTarget(1, 1, 1, .5)) for d in ids}

    async def read(self, profile):
        state = self.states[profile.device_id]
        return Observation(profile.device_id, profile.ha_registry_id, profile.model,
                           profile.firmware, "ct" if state.kelvin is not None else "rgb", state)

    async def write(self, profile, state):
        self.states[profile.device_id] = state
        return True

    async def power_off(self, profile, original):
        self.states[profile.device_id] = replace(original, power=False)
        return True

    async def power_on(self, profile, original):
        self.states[profile.device_id] = replace(original, power=True)
        return True


class SyntheticTransport:
    def __init__(self, profile, authority):
        self.profile, self.authority = profile, authority
        self.acquired = False

    async def acquire(self):
        self.acquired = True

    async def maintain(self):
        if not self.acquired:
            raise ValueError("synthetic lease not acquired")

    async def send_frame(self, frame):
        if not self.acquired or frame.device_id != self.profile.device_id:
            raise ValueError("synthetic lease mismatch")
        t = frame.target
        if isinstance(t, KelvinTarget) and t.brightness >= .01:
            state = DeviceState(True, LightTarget(1, 1, 1, t.brightness), t.kelvin)
        elif isinstance(t, KelvinTarget):
            state = replace(self.authority.states[frame.device_id], power=False)
        else:
            state = DeviceState(t.brightness > 0 and max(t.red,t.green,t.blue)>0, t)
        self.authority.states[frame.device_id] = state
        return True

    def close(self):
        self.acquired = False


def runtime_for(directory, reference=None):
    profiles = [
        ChromaProfile(IDS[0], IDS[0], "synthetic-reference", "simulation-v1", "127.0.0.1", 1., 19001,
                      transport="yeelight_tcp", ct_min_kelvin=2700, ct_max_kelvin=6500),
        ChromaProfile(IDS[1], IDS[1], "synthetic-rgb", "simulation-v1", "127.0.0.1", .04, 19002),
        ChromaProfile(IDS[2], IDS[2], "synthetic-tuya", "simulation-v1", "127.0.0.1", .05, 19003,
                      transport="tuya_v35"),
    ]
    if reference is not None:
        # Simulation capabilities, deliberately independent of real device models.
        profiles = [ChromaProfile(row['id'],row['id'],'synthetic-dual-rgb-ct','simulation-v1',
                    '127.0.0.1',1.,19000+i,transport='yeelight_tcp',ct_min_kelvin=1700,ct_max_kelvin=6500)
                    for i,row in enumerate(reference['primary'])]
    authority = SyntheticAuthority([p.device_id for p in profiles])
    lib = ProjectLibrary(directory)
    try:
        runtime = PhysicalRuntime(profiles, authority, enabled=True,
                                  transport_factory=lambda p, c: SyntheticTransport(p, authority))
        runtime.library.close()
        runtime.library = lib
        return runtime
    except BaseException:
        lib.close()
        raise


def lights_for(runtime, reference=None):
    if reference is not None:
        return [{**r,'transport':runtime.device_transports[r['id']]} for r in reference['primary']]
    names = ("SIM Reference", "SIM RGB", "SIM Tuya")
    return [dict(id=d, entity_id="light."+d.replace("-", "_"), name=name, area_id=None,
                 available=True, transport=runtime.device_transports[d]) for d,name in zip(IDS,names)]


def examples():
    # Entirely invented geometry and goals. No household reference data.
    entities = ["light."+d.replace("-", "_") for d in IDS]
    devices = [dict(local_key=f"d{i+1}", primary_entity_id=e, related_entity_ids=[], ha_registry_id=None)
               for i,e in enumerate(entities)]
    goals = [dict(state="on", color_mode="color_temp", color_temp_kelvin=3200, brightness=128),
             dict(state="on", color_mode="rgb", rgb_color=[255,176,112], brightness=128),
             dict(state="on", color_mode="hs", hs_color=[210,60], brightness=153)]
    scene = dict(id="synthetic-scene", name="Synthetic colour study", entities=dict(zip(entities,goals)))
    handoff = dict(schema="lightcadence-handoff.v1", status="LOCAL_PRIVATE_REVIEW_ONLY_NOT_LIBRARY_IMPORT",
                   devices=devices, native_scenes=[scene],
                   scene_matrix=[dict(local_key=d["local_key"], primary_entity_id=e,
                                      null_means="not a scene participant", targets={scene["id"]:g})
                                 for d,e,g in zip(devices,entities,goals)])
    positions = dict(schema="spatial-position-review.v1",
                     coordinate_system=dict(viewBox=[0,0,100,80],units="schematic_svg_units",measured=False),
                     furniture=[], devices=[dict(number=i+1,name=f"SIM position {i+1}",zone="Synthetic studio",
                                                entity_id=e,x=20+i*30,y=40,confirmed=True)
                                            for i,e in enumerate(entities)])
    return {"floor.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80"><rect width="100" height="80"/></svg>',
            "positions.json":positions, "mapping.json":[dict(index=1,kind="room",name="Synthetic room")],
            "scenes.json":handoff}


def selection_fence(payload, lights, spatial=None):
    actual = {r["id"]:r["entity_id"] for r in lights}
    spatial_actual = {r['id']:r['entity_id'] for r in (spatial if spatial is not None else lights)}
    value = payload.get("value")
    if payload.get("op") == "library_save" and payload.get("kind") == "floorplans":
        if not isinstance(value,dict):
            raise ValueError("invalid floor")
        ids = [d for f in value["features"] if f.get("device_id") for d in [f["device_id"],*f.get("related_device_ids",[])]]
        if len(set(ids))!=len(ids) or not set(ids)<=spatial_actual.keys():
            raise ValueError("unknown synthetic light")
        review = payload.pop("identity_review", None)
        if payload.get("id") is None and "source_scale" in value and review is None:
            raise ValueError("identity review required")
        if review is not None and (not isinstance(review,list) or len(review)!=len(ids) or
                any(not isinstance(r,dict) or set(r)!={"id","entity_id"} or spatial_actual.get(r["id"])!=r["entity_id"] for r in review)
                or {r["id"] for r in review}!=set(ids)):
            raise ValueError("invalid synthetic identity review")
    if "identity_review" in payload:
        raise ValueError("unexpected identity review")
    if payload.get("op") == "scene_draft_review" or (payload.get("op") == "library_save" and payload.get("kind") == "scene_drafts"):
        if not isinstance(value,dict):
            raise ValueError("invalid draft")
        bindings=[r["binding"] for r in value["devices"] if r["binding"] is not None]
        if any(set(b)!={"id","entity_id"} or actual.get(b["id"])!=b["entity_id"] for b in bindings):
            raise ValueError("unknown synthetic registry binding")
    devices = payload.get("devices")
    if devices is not None and (not isinstance(devices,list) or any(d not in actual for d in devices)):
        raise ValueError("unknown synthetic selection")
    if payload.get("op")=="library_save" and payload.get("kind")=="zones" and (
            not isinstance(value,dict) or any(d not in actual for d in value["devices"])):
        raise ValueError("unknown synthetic zone selection")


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


def read_private_reference(path, member, expected_sha):
    """Read an owner-local archive; no extraction, network or real enrollment."""
    document, integrity, names = load_source(path, member, expected_sha)
    report = review(document, names, member)
    matrix = {key:document[key] for key in SECTIONS}
    draft = prepare_scene_draft(matrix,"Private reference")
    # Real stable registry IDs must never be treated as simulator enrollment.
    if any(row["source_registry_id"] is not None for row in draft["devices"]):
        raise ValueError("private reference requires unresolved registry identities")
    raw = Path(path).read_bytes()
    if len(raw)>ARCHIVE_LIMIT or sha256(raw).hexdigest()!=integrity["input_sha256"]:
        raise ValueError("reference changed during review")
    from pathlib import PurePosixPath
    root=PurePosixPath(member).parent
    with ZipFile(io.BytesIO(raw)) as archive:
        manifest=str(root/"SHA256SUMS.txt")
        if manifest not in names:
            raise ValueError("private reference manifest missing")
        hashes={}
        for line in archive.read(manifest).decode("utf-8-sig").splitlines():
            if not line.strip(): continue
            digest,name=line.split(maxsplit=1)
            name=name.removeprefix("*").removeprefix("./")
            full=str(root/name)
            if full in hashes or full not in names or sha256(archive.read(full)).hexdigest()!=digest.lower():
                raise ValueError("reference manifest mismatch")
            hashes[full]=digest
        geo=document["geometry"]
        companions={k:str(root/geo[k]) for k in ("positions_file","svg_file","mapping_file")}
        if not {member,*companions.values()}<=hashes.keys():
            raise ValueError("reference manifest incomplete")
        positions=json.loads(archive.read(companions["positions_file"]),object_pairs_hook=_unique_pairs)
        mapping=json.loads(archive.read(companions["mapping_file"]),object_pairs_hook=_unique_pairs)
        svg=archive.read(companions["svg_file"]).decode("utf-8-sig")
    source={r["entity_id"]:r for r in draft["devices"]}
    rows=positions["devices"]
    if len(rows)!=len(source) or {r["entity_id"] for r in rows}!=source.keys():
        raise ValueError("reference position identity mismatch")
    primary=[]; aliases=[]
    for row in rows:
        entity=row["entity_id"]
        related=source[entity]["related_entity_ids"]
        if row.get("related_entity_ids",[])!=related:
            raise ValueError("reference related identity mismatch")
        if "registry_id" in row or "related_registry_ids" in row:
            raise ValueError("real registry identity cannot be used for simulation")
        def light(e,name):
            return dict(id="sim-"+sha256(e.encode()).hexdigest(),entity_id=e,
                        name=name,area_id=None,available=True)
        primary.append(light(entity,"SIM · "+row["name"]))
        aliases.extend(light(e,"SIM alias · "+e) for e in related)
    return {"digest":integrity["input_sha256"],"primary":primary,"aliases":aliases,
            "examples":{"floor.svg":svg,"positions.json":positions,"mapping.json":mapping,
                        "scenes.json":matrix},"report":report}


def mark_volume(directory, reference=None):
    marker=directory/"SYNTHETIC-WORKBENCH"
    expected="synthetic-only-v1\n" if reference is None else "private-reference-v1:"+reference["digest"]+"\n"
    if marker.is_symlink():
        raise ValueError("invalid marker")
    if not marker.exists():
        if any(directory.iterdir()):
            raise ValueError("refusing nonempty unmarked library")
        with marker.open("x",encoding="ascii") as f: f.write(expected)
    if marker.read_text(encoding="ascii")!=expected:
        raise ValueError("workbench library belongs to another reference")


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
