import {uniqueJson} from "./floor-import";
import type {Track,Timing} from "./timeline";

type SourceLight={entity_id:string;registry_id:string|null};
export type LocalTimelineEffect=Timing&{kind:"timeline";period_seconds:number;brightness:number;color:number[];width:number;loop:boolean;auto_end?:boolean;tracks:Track[]};
export type LocalCandidate={id:string;name:string;duration_s:number;loop:boolean;devices:string[];effect:LocalTimelineEffect;stop_policy:"restore";physical_admission:false;art_direction?:unknown};
export type CandidateFile={device_keys:Record<string,SourceLight>;shows:LocalCandidate[]};
type RegistryLight={id:string;entity_id:string;name:string};
const fail=(s:string):never=>{throw new Error(s);};
const record=(v:unknown):v is Record<string,any>=>!!v&&typeof v==="object"&&!Array.isArray(v);
const nonempty=(v:unknown):v is string=>typeof v==="string"&&!!v.trim();
const positive=(v:unknown):v is number=>typeof v==="number"&&Number.isFinite(v)&&v>0;
const uniqueStrings=(v:unknown):v is string[]=>Array.isArray(v)&&v.length>0&&v.every(nonempty)&&new Set(v).size===v.length;

export function parseLocalCandidates(raw:string):CandidateFile{
  const doc=uniqueJson(raw);
  if(!record(doc)||!["loft-light-regie.local-effects-review.v1","lightcadence.local-effects-review.v1"].includes(doc.schema)||
     doc.status!=="UNBOUND_REVIEW_ONLY_DO_NOT_SAVE_OR_START"||!record(doc.device_keys)||!Array.isArray(doc.shows)||!doc.shows.length)
    fail("Expected an unbound local timeline review file");
  const source=Object.entries(doc.device_keys);
  if(!source.length||source.some(([k,v])=>!nonempty(k)||!record(v)||typeof v.entity_id!=="string"||!/^light\.[a-z0-9_]+$/.test(v.entity_id)||(v.registry_id!==null&&!nonempty(v.registry_id))))
    fail("Invalid source light identities");
  const devices=source.map(([k,v])=>[k,v] as [string,SourceLight]);
  const entities=devices.map(([,v])=>v.entity_id),stable=devices.map(([,v])=>v.registry_id).filter(v=>v!==null);
  if(new Set(entities).size!==entities.length||new Set(stable).size!==stable.length)fail("Duplicate source light identities");
  const shows:LocalCandidate[]=doc.shows;
  if(!uniqueStrings(shows.map(s=>s?.id)))fail("Duplicate or missing candidate IDs");
  for(const s of shows){
    if(!record(s)||!nonempty(s.name)||!positive(s.duration_s)||typeof s.loop!=="boolean"||
       s.stop_policy!=="restore"||s.physical_admission!==false||!uniqueStrings(s.devices)||
       s.devices.some(k=>!Object.hasOwn(doc.device_keys,k)))fail("Invalid inactive candidate");
    const e=s.effect;
    if(!record(e)||e.kind!=="timeline"||e.loop!==s.loop||!Array.isArray(e.tracks)||!e.tracks.length||
       Object.keys(e).some(k=>!["kind","period_seconds","brightness","color","width","loop","auto_end","tracks","tempo_map","markers"].includes(k))||
       !positive(e.period_seconds)||!positive(e.width)||typeof e.brightness!=="number"||!Number.isFinite(e.brightness)||
       !Array.isArray(e.color)||e.color.length!==3||!e.color.every(v=>typeof v==="number"&&Number.isFinite(v)))
      fail("Invalid timeline effect header");
    const covered=new Set<string>();
    for(const track of e.tracks){
      if(!record(track)||!uniqueStrings(track.devices)||!track.devices.every(k=>s.devices.includes(k))||
         !Array.isArray(track.clips)||!track.clips.length)fail("Explicit complete track masks required");
      for(const k of track.devices!)covered.add(k);
    }
    if(covered.size!==s.devices.length)fail("Candidate masks do not cover the full participant list");
  }
  return {device_keys:Object.fromEntries(devices.map(([k,v])=>[k,{entity_id:v.entity_id,registry_id:v.registry_id}])),shows:structuredClone(shows)};
}

export function bindLocalCandidate(file:CandidateFile,id:string,lights:RegistryLight[]){
  const show=file.shows.find(s=>s.id===id);
  if(!show)return undefined;
  const rows=show.devices.map(key=>{
    const source=file.device_keys[key];
    const matches=lights.filter(l=>source.registry_id===null?l.entity_id===source.entity_id:l.id===source.registry_id);
    return {key,source,match:matches.length===1?matches[0]:undefined};
  });
  const ids=rows.map(r=>r.match?.id);
  if(ids.some(id=>!id)||new Set(ids).size!==ids.length)return {show,rows,ready:false as const};
  const mapping=new Map(rows.map(r=>[r.key,r.match!.id]));
  const effect=structuredClone(show.effect);
  effect.tracks=effect.tracks.map(t=>({...t,devices:t.devices!.map(k=>mapping.get(k)!)}));
  return {show,rows,ready:true as const,devices:ids as string[],effect};
}

/** Advisory clock arithmetic from the original inactive file; never an admission ticket. */
export function candidateClockReview(show:LocalCandidate){
  const art=show.art_direction;
  if(!record(art)||!Object.hasOwn(art,"suggested_wall_clock_start"))return undefined;
  const blocked=(reason:string)=>({valid:false as const,reason});
  if(art.clock_binding!=null)return blocked("Source is not an unbound clock suggestion");
  if(show.effect.tempo_map!==undefined)return blocked("Beat-based markers require native tempo conversion before clock review");
  if(show.loop||show.effect.auto_end!==true||show.stop_policy!=="restore")
    return blocked("Clock review requires a one-shot auto-end restore timeline");
  return reviewExplicitClock(art.suggested_wall_clock_start,show.duration_s,show.effect.markers);
}

/** Shared advisory clock arithmetic; no scheduler or machine-clock assumption. */
export function reviewExplicitClock(stamp:unknown,duration:number,markers:Timing["markers"]){
  const blocked=(reason:string)=>({valid:false as const,reason});
  if(!positive(duration))return blocked("Invalid timeline duration");
  const match=typeof stamp==="string"?/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(Z|[+-]\d{2}:\d{2})$/.exec(stamp):null;
  if(!match)return blocked("Explicit ISO date, time and UTC offset required");
  const offset=match[2],hours=offset==="Z"?0:Number(offset.slice(1,3)),minutes=offset==="Z"?0:Number(offset.slice(4,6));
  if(hours>23||minutes>59)return blocked("Invalid UTC offset");
  const shift=(offset.startsWith("-")?-1:1)*(hours*60+minutes)*60000;
  const start=Date.parse(match[0]);
  if(!Number.isFinite(start)||new Date(start+shift).toISOString().slice(0,19)!==match[1])
    return blocked("Invalid calendar date or clock time");
  const format=(elapsed:number)=>{
    const value=start+shift+elapsed*1000;
    if(!Number.isSafeInteger(value)||Math.abs(value)>8640000000000000)throw new Error("Unrepresentable cue time");
    const iso=new Date(value).toISOString();
    if(iso.length!==24)throw new Error("Unrepresentable cue date");
    return iso.slice(0,iso.endsWith(".000Z")?19:23)+offset;
  };
  if(!Array.isArray(markers)||!markers.length)return blocked("Explicit timeline markers required");
  try{
    let last=-1;
    const cues=markers.map(m=>{
      if(!record(m)||!nonempty(m.name)||typeof m.time!=="number"||!Number.isFinite(m.time)||
         m.time<=last||m.time<0||m.time>duration)throw new Error("Invalid or unordered cue marker");
      last=m.time;
      const at=format(m.time);
      // Clock-labelled markers must agree with the arithmetic. Other
      // descriptive marker names remain valid and are not interpreted.
      const clock=/^(\d{2}:\d{2}(?::\d{2})?)\s*[·–—-]/.exec(m.name);
      if(clock&&at.slice(11,11+clock[1].length)!==clock[1])throw new Error("Clock-labelled marker disagrees with source start");
      return {elapsed:m.time,name:m.name,at};
    });
    return {valid:true as const,start:format(0),end:format(duration),cues};
  }catch(error){return blocked(error instanceof Error?error.message:"Invalid cue clock");}
}
