// Detached XML parsing and schematic conversion; imported markup is never rendered.
import type {Point,Feature,Draft,Zone,Light} from "./floorplan";
const fail=(s:string):never=>{throw new Error(s);};
const finite=(x:unknown):x is number=>typeof x==="number"&&Number.isFinite(x);
const label=(x:unknown):string=>typeof x==="string"&&x.trim()?x.trim():fail("Missing name");
const area=(k:string)=>["room","zone","furniture"].includes(k);
const geometryKinds=["room","zone","furniture","wall","opening","effect_path"];
function uuid(){
  const a=crypto.getRandomValues(new Uint8Array(16));a[6]=(a[6]&15)|64;a[8]=(a[8]&63)|128;
  const h=Array.from(a,b=>b.toString(16).padStart(2,"0")).join("");
  return [h.slice(0,8),h.slice(8,12),h.slice(12,16),h.slice(16,20),h.slice(20)].join("-");
}
function nums(s:string){
  const t=s.trim().split(/[\s,]+/);
  if(!s.trim()||t.some(v=>!/^[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?$/i.test(v)))fail("Invalid coordinates");
  const n=t.map(Number);if(!n.every(finite))fail("Non-finite coordinates");return n;
}
function path(d:string,closed:boolean):Point[]{
  const rx=/[MLHVZmlhvz]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?/gi,t=d.match(rx)??[];
  if(!t.length||d.replace(rx,"").replace(/[\s,]/g,""))fail("Unsupported SVG path");
  let x=0,y=0,i=0,cmd="",done=false;const p:Point[]=[];
  const next=()=>{const s=t[i++];if(s===undefined||!finite(Number(s)))fail("Invalid path coordinate");return Number(s);};
  while(i<t.length){
    if(done)fail("Multiple contours unsupported");
    if(/^[a-z]$/i.test(t[i]))cmd=t[i++];
    const k=cmd.toUpperCase(),rel=cmd!==k;
    if(k==="Z"){done=true;continue;}
    if(!p.length&&k!=="M"||p.length&&k==="M")fail("One path contour required");
    if(k==="M"||k==="L"){const a=next(),b=next();x=rel?x+a:a;y=rel?y+b:b;}
    else if(k==="H"){const a=next();x=rel?x+a:a;}
    else if(k==="V"){const a=next();y=rel?y+a:a;}
    else fail("Unsupported path command");
    p.push([x,y]);if(k==="M")cmd=rel?"l":"L";
  }
  const repeated=p.length>1&&p[0][0]===p[p.length-1][0]&&p[0][1]===p[p.length-1][1];
  if(closed&&!done&&!repeated||!closed&&done)fail("Path closure does not match geometry");
  if(closed&&repeated)p.pop();return p;
}
function svgData(raw:string){
  if(/<!DOCTYPE|<!ENTITY/i.test(raw))fail("DTD and entities prohibited");
  const doc=new DOMParser().parseFromString(raw,"image/svg+xml"),root=doc.documentElement;
  if(root.localName!=="svg"||root.namespaceURI!=="http://www.w3.org/2000/svg"||doc.querySelector("parsererror"))fail("Invalid SVG");
  if(Array.from(doc.querySelectorAll("*")).some(e=>["script","foreignObject","image","use","iframe","object","embed","a","animate","set","animateTransform"].includes(e.localName)||Array.from(e.attributes).some(a=>/^on/i.test(a.localName)||a.localName==="href")))fail("Active or external SVG content prohibited");
  const box=nums(root.getAttribute("viewBox")??"");
  if(box.length!==4||box[2]<=0||box[3]<=0)fail("Explicit SVG viewBox required");
  const shapes=Array.from(root.querySelectorAll("path,rect,polygon,polyline,line,circle,ellipse"));
  return {box,shapes};
}
export function inspectSvg(raw:string){return svgData(raw).shapes.map((e,i)=>String(i+1)+": "+e.localName+" "+(e.getAttribute("id")??"")+" "+(e.getAttribute("data-kind")??"")).join("\n");}
function shape(e:Element,k:string):Point[]{
  for(let p:Element|null=e;p;p=p.parentElement)if(p.hasAttribute("transform")||/transform\s*:/i.test(p.getAttribute("style")??"")||p.localName==="svg"&&p!==e.ownerDocument.documentElement)fail("Flatten SVG transforms and nested viewports explicitly");
  const n=(a:string,d?:number)=>{const v=e.getAttribute(a);if(v===null&&d!==undefined)return d;const x=nums(v??"");if(x.length!==1)fail("Invalid shape attribute");return x[0];};
  if(e.localName==="path")return path(e.getAttribute("d")??"",area(k));
  if(e.localName==="rect"&&area(k)&&!e.hasAttribute("rx")&&!e.hasAttribute("ry")){
    const x=n("x",0),y=n("y",0),w=n("width"),h=n("height");if(w<=0||h<=0)fail("Invalid rectangle");return [[x,y],[x+w,y],[x+w,y+h],[x,y+h]];
  }
  if(e.localName==="line"&&!area(k))return [[n("x1",0),n("y1",0)],[n("x2",0),n("y2",0)]];
  if(e.localName==="polygon"&&area(k)||e.localName==="polyline"&&!area(k)){
    const a=nums(e.getAttribute("points")??"");if(a.length%2)fail("Invalid points");const p:Point[]=[];for(let i=0;i<a.length;i+=2)p.push([a[i],a[i+1]]);return p;
  }
  return fail("Unsupported mapped SVG shape");
}
export function uniqueJson(raw:string){
  // Let the platform validate JSON grammar. Scan only validated string/key
  // tokens so duplicate decoded keys cannot silently change an identity.
  const value=JSON.parse(raw),stack:(Set<string>|null)[]=[];
  for(const token of raw.matchAll(/"(?:\\[\s\S]|[^"\\])*"|[{}\[\]]/g)){
    const v=token[0];
    if(v==="{")stack.push(new Set());
    else if(v==="[")stack.push(null);
    else if(v==="}"||v==="]")stack.pop();
    else{
      let i=token.index!+v.length;while(/\s/.test(raw[i]??""))i++;
      if(raw[i]!==":")continue;
      const keys=stack.at(-1),key=JSON.parse(v);
      if(!keys||keys.has(key))throw new Error("Duplicate JSON object key");
      keys.add(key);
    }
  }
  return value;
}
type SourceIdentity={entity_id:string;registry_id?:string;related_entity_ids:string[];related_registry_ids?:string[]};
type ReviewFeature={kind:string;name:string;points:Point[];source?:SourceIdentity;zone?:string};
export type SchematicReview={viewBox:number[];features:ReviewFeature[];zones:{name:string;entities:string[]}[]};

// Shared source validation for read-only schematic review and actual import.
// No synthetic registry identity, scale, UUID or persisted object in review.
function vertices(kind:string,p:Point[]){
  if(p.length<(kind==="lamp"?1:area(kind)?3:2)||kind==="lamp"&&p.length!==1||p.some((a,i)=>i>0&&a.join(",")===p[i-1].join(","))||area(kind)&&(new Set(p.map(a=>a.join(","))).size<3||p[0].join(",")===p[p.length-1].join(",")))fail("Invalid feature vertices");
}
export function reviewSchematic(svgText:string,jsonText:string,mappingText:string):SchematicReview{
  const {box,shapes}=svgData(svgText),source=uniqueJson(jsonText),map=uniqueJson(mappingText);
  if(!source||!["loft-position-review.v1","spatial-position-review.v1"].includes(source.schema)||source.coordinate_system?.units!=="schematic_svg_units"||source.coordinate_system?.measured!==false||!Array.isArray(source.coordinate_system?.viewBox)||source.coordinate_system.viewBox.length!==4||!box.every((v,i)=>v===source.coordinate_system.viewBox[i]))fail("Position and SVG viewBox must match");
  if(!Array.isArray(source.devices)||!source.devices.length||!Array.isArray(source.furniture)||!Array.isArray(map))fail("Incomplete source or mapping");
  if(!finite(box[0]+box[2])||!finite(box[1]+box[3]))fail("Invalid dimensions");
  const features:ReviewFeature[]=[],used=new Set<string>(),seen=new Set<number>(),groups=new Map<string,string[]>();
  const add=(kind:string,name:string,points:Point[],identity?:SourceIdentity,zone?:string)=>{
    if(!Array.isArray(points))fail("Missing explicit geometry");
    const p=points.map(v=>{
      if(!Array.isArray(v)||v.length!==2||!v.every(finite)||v[0]<box[0]||v[1]<box[1]||v[0]>box[0]+box[2]||v[1]>box[1]+box[3])fail("Coordinate outside source viewBox");
      return [v[0],v[1]] as Point;
    });
    vertices(kind,p);
    features.push({kind,name,points:p,...(identity?{source:identity}:{}),...(zone?{zone}:{})});
  };
  const entity=(value:unknown):string=>{
    if(typeof value!=="string"||!/^light\.[a-z0-9_]+$/.test(value))return fail("Invalid light entity reference");
    if(used.has(value))fail("Duplicate source light identity: "+value);
    used.add(value);return value;
  };
  const stable=(value:unknown,e:string):string=>typeof value==="string"&&value.trim()?value:fail("Stable registry identity mismatch: "+e);
  for(const row of source.devices){
    if(!row||row.confirmed!==true||!Number.isInteger(row.number)||row.number<=0||seen.has(row.number))fail("Every position must be uniquely confirmed");
    seen.add(row.number);const primary=entity(row.entity_id),aliases=row.related_entity_ids??[];
    if(!Array.isArray(aliases))fail("Invalid related light identities");
    const related=aliases.map(entity),explicitAliases=Object.hasOwn(row,"related_registry_ids"),stableAliases=row.related_registry_ids;
    if(explicitAliases&&(!Array.isArray(stableAliases)||stableAliases.length!==aliases.length))fail("Related registry identity list mismatch");
    const identity:SourceIdentity={entity_id:primary,related_entity_ids:related,...(Object.hasOwn(row,"registry_id")?{registry_id:stable(row.registry_id,primary)}:{}),...(explicitAliases?{related_registry_ids:related.map((e:string,i:number)=>stable(stableAliases[i],e))}:{})};
    const zone=label(row.zone);
    if([...groups.keys()].some(n=>n!==zone&&n.toLowerCase()===zone.toLowerCase()))fail("Ambiguous imported zone name: "+zone);
    if(row.kind!==undefined&&!["lamp","strip"].includes(row.kind)||row.kind!=="strip"&&row.points!==undefined)fail("Explicit strip geometry required for a line");
    add(row.kind==="strip"?"strip":"lamp",label(row.name),row.kind==="strip"?row.points:[[row.x,row.y]],identity,zone);
    groups.set(zone,[...(groups.get(zone)??[]),primary]);
  }
  for(const row of source.furniture){if(!row||typeof row.path!=="string")fail("Invalid furniture");add("furniture",label(row.name),path(row.path,true));}
  const mapped=new Set<number>();
  for(const row of map){
    if(!row||!Number.isInteger(row.index)||row.index<1||row.index>shapes.length||mapped.has(row.index))fail("Invalid or duplicate shape mapping");
    mapped.add(row.index);if(row.kind==="ignore")continue;
    if(!geometryKinds.includes(row.kind))fail("Unknown mapped geometry");
    const zone=row.kind==="zone"||row.kind==="effect_path"?label(row.zone):undefined;
    if(zone&&!groups.has(zone))fail("Unknown functional zone");
    add(row.kind,label(row.name),shape(shapes[row.index-1],row.kind),undefined,zone);
  }
  if(mapped.size!==shapes.length)fail("Classify or explicitly ignore every SVG shape");
  if(!features.some(f=>f.kind==="room"))fail("Import at least one confirmed room");
  return {viewBox:box,features,zones:[...groups].map(([name,entities])=>({name,entities}))};
}

export function importFloor(svgText:string,jsonText:string,mappingText:string,scale:number,title:string,lights:Light[],zones:Zone[]):Draft{
  if(!finite(scale)||scale<=0)fail("Set explicit positive schematic scale");
  const review=reviewSchematic(svgText,jsonText,mappingText),box=review.viewBox;
  const width=box[2]*scale,height=box[3]*scale;if(!finite(width)||!finite(height)||width<=0||height<=0)fail("Invalid dimensions");
  const used=new Set<string>(),bindings=new Map<string,string>();
  const identity=(entity:string,stable?:string)=>{
    const hits=lights.filter(l=>l.entity_id===entity);
    if(hits.length!==1||!hits[0].id||used.has(hits[0].id))fail("Unresolved or duplicate light identity: "+entity);
    if(stable!==undefined&&stable!==hits[0].id)fail("Stable registry identity mismatch: "+entity);
    used.add(hits[0].id);bindings.set(entity,hits[0].id);return hits[0].id;
  };
  for(const f of review.features){
    const row=f.source;if(!row)continue;
    identity(row.entity_id,row.registry_id);
    row.related_entity_ids.forEach((entity,i)=>identity(entity,row.related_registry_ids?.[i]));
  }
  const ids=new Map<string,string>(),new_zones:Zone[]=[];
  for(const {name,entities} of review.zones){
    const devices=entities.map(e=>bindings.get(e)??fail("Missing primary identity"));
    const matches=zones.filter(z=>z.name.toLowerCase()===name.toLowerCase());
    if(matches.length>1||matches.length===1&&(matches[0].devices.length!==devices.length||!devices.every((d,i)=>matches[0].devices[i]===d)))fail("Existing zone membership conflict: "+name);
    const id=matches.length?matches[0].id:uuid();ids.set(name,id);if(!matches.length)new_zones.push({id,name,devices});
  }
  const features:Feature[]=review.features.map(f=>{
    const points=f.points.map(([x,y])=>[(x-box[0])*scale,(y-box[1])*scale] as Point);
    if(points.some(([x,y])=>!finite(x)||!finite(y)||x<0||y<0||x>width||y>height))fail("Invalid scaled coordinates");
    vertices(f.kind,points);
    const device_id=f.source?bindings.get(f.source.entity_id)??fail("Missing primary identity"):null;
    const related=f.source?.related_entity_ids.map(e=>bindings.get(e)??fail("Missing related identity"));
    const zone_id=!f.source&&f.zone?ids.get(f.zone)??fail("Unknown functional zone"):null;
    return {id:uuid(),kind:f.kind,name:f.name,points,device_id,zone_id,...(related?.length?{related_device_ids:related}:{})};
  });
  return {name:label(title),width,height,features,source_scale:{view_box:box,meters_per_unit:scale,measured:false},...(new_zones.length?{new_zones}:{})};
}
