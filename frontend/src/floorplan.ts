import {LitElement,html,svg,css,nothing} from "lit";
import {importFloor,inspectSvg,reviewSchematic} from "./floor-import";
import type {SchematicReview} from "./floor-import";
import type {Coverage} from "./calibration";
type IdentityReviewRow={id:string;entity_id:string;role:string;feature:string};
export type SceneReviewRow={original:Record<string,unknown>;corrected?:Record<string,unknown>;status:string;reason?:string;comparisonBlocked?:string|null;offSupported?:boolean};
export type SceneReview={name:string;revision:number;instance:string;rows:Record<string,SceneReviewRow>;complete:boolean;sample?:boolean;draft?:boolean;nominal?:boolean;bindings?:Record<string,string>};
function targetLabel(t?:Record<string,unknown>){if(!t)return "Blocked / unavailable";if(t.state==="unchanged")return "Unchanged — no scene command";if(t.state==="off")return "OFF";if(t.state==="dark")return "Dark target — not confirmed OFF";const brightness=typeof t.brightness==="number"?` · ${Math.round(t.brightness/255*100)}%`:"";if(typeof t.color_temp_kelvin==="number")return `${t.color_temp_kelvin} K${brightness}`;if(Array.isArray(t.rgb_color))return `RGB ${t.rgb_color.join(", ")}${brightness}`;if(Array.isArray(t.hs_color))return `HS ${t.hs_color.join(" / ")}${brightness}`;return "Unsupported target";}
function targetSwatch(t?:Record<string,unknown>){if(t?.state==="off")return "var(--disabled-text-color,#777)";const hs=t?.hs_color;if(t?.state==="on"&&Array.isArray(hs)&&hs.length===2&&hs.every(v=>typeof v==="number"&&Number.isFinite(v))&&hs[0]>=0&&hs[0]<=360&&hs[1]>=0&&hs[1]<=100)return `hsl(${hs[0]} ${hs[1]===0?0:100}% ${100-hs[1]/2}%)`;const c=t?.rgb_color;return t?.state==="on"&&Array.isArray(c)&&c.length===3&&c.every(v=>Number.isInteger(v)&&v>=0&&v<=255)?"rgb("+c.join(",")+")":"var(--secondary-text-color,#aaa)";}
export type Point=[number,number];
export type Feature={id:string;kind:string;name:string;points:Point[];device_id:string|null;zone_id:string|null;related_device_ids?:string[]};
type SourceScale={view_box:number[];meters_per_unit:number;measured:false};
export type Plan={id:string;name:string;revision:number;width:number;height:number;features:Feature[];source_scale?:SourceScale};
export type SpatialPath={geometry_fingerprint?:string;floorplan_id:string;path_id:string;name:string;zone_id:string;positions:Record<string,number>|null;missing:string[]};
export type Zone={id:string;name:string;devices:string[]};
type Library={revision:number;floorplans?:Plan[];zones:Zone[];fault:boolean};
export type Light={id:string;name:string;entity_id?:string;available?:boolean;observation?:{source:string;status:string;power:boolean|null;rgb:number[]|null;brightness:number|null;kelvin?:number|null;hs?:number[]|null}};
export type Draft={name:string;width:number;height:number;features:Feature[];source_scale?:SourceScale;new_zones?:Zone[]};
const polygon=(kind:string)=>["room","zone","furniture"].includes(kind);
const lamp=(kind:string)=>["lamp","strip"].includes(kind);
const zoned=(kind:string)=>["zone","effect_path"].includes(kind);
const key=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join("");
const blank=():Draft=>({name:"",width:10,height:8,features:[]});
const clone=<T,>(v:T):T=>structuredClone(v);
const kinds:Record<string,string>={room:"Room outline",zone:"Functional zone",furniture:"Furniture",wall:"Wall",opening:"Opening",lamp:"Point lamp",strip:"Light strip path",effect_path:"Effect path"};

class FloorplanEditor extends LitElement {
  static properties={library:{attribute:false},lights:{attribute:false},disabled:{type:Boolean},targetColors:{attribute:false},instanceId:{attribute:false},coverage:{attribute:false},sceneReview:{attribute:false},reviewMode:{state:true},calibrationDisabled:{type:Boolean},
    draft:{state:true},selected:{state:true},planId:{state:true},kind:{state:true},featureName:{state:true},device:{state:true},zone:{state:true},points:{state:true},snap:{state:true},message:{state:true},dirty:{state:true},zoom:{state:true},viewX:{state:true},viewY:{state:true},panMode:{state:true},showGrid:{state:true},importOpen:{state:true},importSvg:{state:true},importJson:{state:true},importMapping:{state:true},importScale:{state:true},importName:{state:true},importReport:{state:true},importReview:{state:true},importIdentityReview:{state:true},importIdentityConfirmed:{state:true},actualMode:{state:true},selectMode:{state:true},selectionDisabled:{type:Boolean}};
  declare library?:Library;
  declare lights:Light[];
  declare disabled:boolean;
  declare targetColors:Record<string,string>;
  declare coverage?:Coverage;
  declare sceneReview?:SceneReview;
  declare reviewMode:""|"A"|"B";
  declare calibrationDisabled:boolean;
  private planRevision=-1;
  declare instanceId:string;
  declare draft:Draft;
  declare planId:string;
  declare selected:string;
  declare kind:string;
  declare featureName:string;
  declare device:string;
  declare zone:string;
  declare points:Point[];
  declare snap:number;
  declare message:string;
  declare dirty:boolean;
  declare zoom:number;
  declare viewX:number;
  declare viewY:number;
  declare panMode:boolean;
  declare showGrid:boolean;
  declare importOpen:boolean; declare importSvg:string; declare importJson:string; declare importMapping:string;
  declare importScale:number; declare importName:string; declare importReport:string;
  declare importReview?:SchematicReview;
  private importReadGeneration={svg:0,json:0,mapping:0};
  declare importIdentityReview:IdentityReviewRow[];declare importIdentityConfirmed:boolean;
  declare actualMode:boolean; declare selectMode:boolean; declare selectionDisabled:boolean;
  private panDrag?:{pointer:number;start:DOMPoint;inverse:DOMMatrix;x:number;y:number};
  private baseRevision=-1;
  private baseInstance="";
  private undoStack:Draft[]=[];
  private redoStack:Draft[]=[];
  private drag?:{id:string;index:number;pointer:number;before:Draft};
  constructor(){
    super();this.lights=[];this.disabled=false;this.targetColors={};this.instanceId="";this.reviewMode="";this.calibrationDisabled=true;
    this.draft=blank();this.planId="";this.selected="";this.kind="room";this.featureName="";this.device="";this.zone="";this.points=[];this.snap=.1;this.message="";this.dirty=false;this.zoom=1;this.viewX=0;this.viewY=0;this.panMode=false;this.showGrid=true;
    this.importOpen=false;this.importSvg="";this.importJson="";this.importMapping="[]";this.importScale=NaN;this.importName="";this.importReport="";this.importIdentityReview=[];this.importIdentityConfirmed=false;this.actualMode=false;this.selectMode=false;this.selectionDisabled=false;
  }
  private load(id:string){
    const p=this.library?.floorplans?.find(p=>p.id===id);
    if(id&&!p)return;
    if(this.dirty||this.points.length){this.message="Discard draft first before loading another floor.";return;}
    this.draft=p?clone({name:p.name,width:p.width,height:p.height,features:p.features,...(p.source_scale?{source_scale:p.source_scale}:{})}):blank();
    this.importIdentityReview=[];this.importIdentityConfirmed=false;this.planId=id;this.planRevision=p?.revision??-1;this.baseRevision=this.library?.revision??-1;this.baseInstance=this.instanceId;this.selected="";this.points=[];this.undoStack=[];this.redoStack=[];this.dirty=false;this.message="";this.fit();this.panMode=false;
  }
  private change(next:Draft){
    if(this.disabled)return;
    if(this.baseRevision<0){this.baseRevision=this.library?.revision??-1;this.baseInstance=this.instanceId;}
    this.undoStack.push(clone(this.draft));this.redoStack=[];this.draft=next;this.dirty=true;
  }
  private history(redo:boolean){
    const from=redo?this.redoStack:this.undoStack,to=redo?this.undoStack:this.redoStack;
    const value=from.pop();if(!value)return;
    to.push(clone(this.draft));this.draft=value;this.dirty=true;this.selected="";
  }
  private view(){
    const w=this.draft.width/this.zoom,h=this.draft.height/this.zoom;
    return {w,h,x:Math.max(0,Math.min(this.draft.width-w,this.viewX)),y:Math.max(0,Math.min(this.draft.height-h,this.viewY))};
  }
  private fit(){this.zoom=1;this.viewX=0;this.viewY=0;}
  private setView(x:number,y:number){
    this.viewX=x;this.viewY=y;
    const v=this.view();this.viewX=v.x;this.viewY=v.y;
  }
  private magnify(factor:number){
    if(this.drag||this.panDrag)return;
    const old=this.view();
    this.zoom=Math.max(1,Math.min(32,this.zoom*factor));
    const next=this.view();
    this.setView(old.x+(old.w-next.w)/2,old.y+(old.h-next.h)/2);
  }
  private nudge(dx:number,dy:number){
    if(this.drag||this.panDrag)return;
    const v=this.view();this.setView(v.x+dx*v.w/4,v.y+dy*v.h/4);
  }
  private point(e:PointerEvent):Point|undefined{
    const canvas=this.renderRoot.querySelector<SVGSVGElement>('svg[aria-label="Floor drawing surface"]');
    const m=canvas?.getScreenCTM();if(!m)return;
    const v=new DOMPoint(e.clientX,e.clientY).matrixTransform(m.inverse());
    const limit=(n:number,max:number)=>Math.max(0,Math.min(max,this.snap>0?Math.round(n/this.snap)*this.snap:n));
    return [limit(v.x,this.draft.width),limit(v.y,this.draft.height)];
  }
  private async readImport(e:Event,kind:"svg"|"json"|"mapping"){
    const input=e.target as HTMLInputElement,file=input.files?.[0];if(!file)return;
    const generation=++this.importReadGeneration[kind];
    this.importReview=undefined;this.importReport="";
    const assign=(value:string)=>{if(kind==="svg")this.importSvg=value;else if(kind==="json")this.importJson=value;else this.importMapping=value;};
    assign("");
    try{const contents=await file.text();if(generation!==this.importReadGeneration[kind])return;
      if(kind==="svg")this.importReport=inspectSvg(contents);
      assign(contents);}
    catch(error){if(generation===this.importReadGeneration[kind])this.importReport=error instanceof Error?error.message:"Invalid local file";}
    finally{if(generation===this.importReadGeneration[kind])input.value="";}
  }
  private reviewImport(){
    this.importReview=undefined;
    try{this.importReview=reviewSchematic(this.importSvg,this.importJson,this.importMapping);this.importReport="Schematic review ready — source units only. No registry binding, draft or command.";}
    catch(error){this.importReport=error instanceof Error?error.message:"Invalid local import";}
  }
  private renderImportReview(){
    const review=this.importReview;if(!review)return nothing;
    const [x,y,w,h]=review.viewBox,r=Math.min(w,h)/80,pts=(points:Point[])=>points.map(v=>v.join(",")).join(" ");
    const order=["room","furniture","wall","opening","zone","effect_path","strip","lamp"];
    const visible=[...review.features].sort((a,b)=>order.indexOf(a.kind)-order.indexOf(b.kind));
    const lamps=review.features.filter(f=>f.source),aliases=lamps.reduce((n,f)=>n+(f.source?.related_entity_ids.length??0),0);
    return html`<section aria-label="Read-only schematic review">
      <p>${review.features.length} geometry items · ${lamps.length} light positions · ${aliases} related identities · ${review.zones.length} zones. Source units only; no measured scale or registry confirmation.</p>
      <svg aria-label="Unscaled schematic preview" role="img" class="schematic-preview" style=${"aspect-ratio:"+w+"/"+h} viewBox=${[x,y,w,h].join(" ")}>
        <rect x=${x} y=${y} width=${w} height=${h} fill="var(--primary-background-color,#202735)"/>
        ${visible.map(g=>svg`<g class=${"geometry "+g.kind}><title>${g.name}</title>
          ${g.kind==="lamp"?svg`<circle cx=${g.points[0][0]} cy=${g.points[0][1]} r=${r*2} fill="var(--primary-color,#448bd0)"/>`:polygon(g.kind)?svg`<polygon points=${pts(g.points)} vector-effect="non-scaling-stroke"/>`:svg`<polyline points=${pts(g.points)} vector-effect="non-scaling-stroke"/>`}
        </g>`)}
      </svg>
      <details><summary>Source lights and zones (unbound)</summary>${lamps.map(f=>html`<p style="overflow-wrap:anywhere">${f.name} · ${f.zone} · ${f.source?.entity_id}${f.source?.related_entity_ids.length?html` · Related: ${f.source.related_entity_ids.join(", ")}`:nothing}</p>`)}</details>
      <p>Preparing a savable floor still requires an explicit positive scale and current HA registry review.</p>
    </section>`;
  }
  private prepareImport(){
    if(this.disabled||this.dirty||this.points.length||this.planId||!this.library)return;
    try{const next=importFloor(this.importSvg,this.importJson,this.importMapping,this.importScale,this.importName,this.lights,this.library.zones);
      const review=next.features.flatMap(f=>f.device_id?[{id:f.device_id,role:"Primary",feature:f.name},...(f.related_device_ids??[]).map(id=>({id,role:"Related",feature:f.name}))]:[]).map(row=>{const entity=this.lights.find(l=>l.id===row.id)?.entity_id;if(!entity)throw new Error("Missing registry identity");return {...row,entity_id:entity};});
      this.change(next);this.importIdentityReview=review;this.importIdentityConfirmed=false;this.fit();this.importReport="Draft prepared — review geometry and save explicitly. No commands sent.";
      this.importSvg="";this.importJson="";this.importMapping="[]";this.importReview=undefined;
    }catch(error){this.importReport=error instanceof Error?error.message:"Invalid local import";}
  }
  private get identityReviewCurrent(){
    const review=this.importIdentityReview,ids=this.draft.features.flatMap(f=>f.device_id?[f.device_id,...(f.related_device_ids??[])]:[]);
    return !!review.length&&this.baseInstance===this.instanceId&&this.baseRevision===this.library?.revision&&!this.library?.fault&&
      ids.length===review.length&&new Set(ids).size===ids.length&&review.every(r=>ids.includes(r.id)&&this.lights.filter(l=>l.id===r.id&&l.entity_id===r.entity_id).length===1&&this.lights.filter(l=>l.entity_id===r.entity_id).length===1);
  }
  private get identityReviewBlocked(){return this.importIdentityReview.length>0&&(!this.importIdentityConfirmed||!this.identityReviewCurrent);}
  private selectGeometry(f:Feature){
    if(this.selectionDisabled)return;
    let ids:string[]=[];
    if(f.device_id)ids=[f.device_id];
    else if(f.zone_id)ids=[...(this.library?.zones??[]),...(this.draft.new_zones??[])].find(z=>z.id===f.zone_id)?.devices??[];
    else if(f.kind==="room"){
      const inside=(p:Point)=>{let result=false;for(let i=0,j=f.points.length-1;i<f.points.length;j=i++){
        const a=f.points[i],b=f.points[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])result=!result;
      }return result;};
      ids=this.draft.features.filter(g=>g.device_id&&g.points.every(inside)).map(g=>g.device_id!);
    }
    if(ids.length&&ids.every(id=>this.lights.some(l=>l.id===id)))this.dispatchEvent(new CustomEvent("floorplan-selection",{detail:{devices:ids,zone_id:f.zone_id,name:f.name},bubbles:true,composed:true}));
    else this.message="No complete registered primary-light selection for this geometry.";
  }
  private get savedGeometry(){return !this.dirty&&!this.points.length&&!!this.planId&&this.baseInstance===this.instanceId&&this.library?.floorplans?.some(p=>p.id===this.planId&&p.revision===this.planRevision)===true;}
  private get currentCoverage(){return this.coverage&&this.coverage.revision===this.library?.revision&&!this.coverage.fault&&!this.library?.fault?this.coverage:undefined;}
  private get currentReview(){const r=this.sceneReview;return this.savedGeometry&&r&&r.instance===this.instanceId&&r.revision===this.library?.revision&&!this.library?.fault?r:undefined;}
  private canCalibrate(f:Feature){const id=f.device_id;const c=id?this.currentCoverage?.devices[id]:undefined;return this.savedGeometry&&!this.calibrationDisabled&&!!id&&!!c&&!c.related&&this.lights.some(l=>l.id===id&&l.available===true);}
  private requestCalibration(f:Feature){if(!this.canCalibrate(f))return;this.dispatchEvent(new CustomEvent("floorplan-calibration",{detail:{device:f.device_id,instance:this.instanceId,revision:this.library!.revision},bubbles:true,composed:true}));}
  private displayColor(id:string){if(this.reviewMode){const row=this.currentReview?.rows[id];return targetSwatch(this.reviewMode==="A"?row?.original:row?.corrected);}return this.actualMode?this.actualColor(id):this.targetColors[id]??"var(--primary-color,#448bd0)";}
  private renderReview(){const r=this.currentReview;if(!this.reviewMode)return nothing;if(!r)return html`<p role="status">Scene review unavailable — use current saved geometry and refresh the scene projection.</p>`;const placed=new Set(this.draft.features.map(f=>f.device_id));return html`<p role="status">${r.name} · ${this.reviewMode==="A"?"Original":r.nominal?"Edited nominal":"Calibrated"} ${r.draft?"draft targets":r.sample?"sample targets":"saved targets"} · ${r.sample?(r.complete?"sample not excluded":"sample blocked"):(r.complete?"complete proposal":"incomplete proposal")}. RGB swatches show target colour, not brightness or measured output. Kelvin, OFF and blocked targets are labelled numerically/textually.</p>${this.draft.features.filter(f=>f.device_id).map(f=>{const row=r.rows[f.device_id!];return html`<p>${f.name}: ${row?targetLabel(this.reviewMode==="A"?row.original:row.corrected):"Not in scene"}${row?.reason?" · "+row.reason:""}${row?.comparisonBlocked?" · A/B blocked: "+row.comparisonBlocked:""}</p>`;})}${Object.keys(r.rows).filter(id=>!placed.has(id)).map(id=>html`<p>${this.lights.find(l=>l.id===id)?.name??id}: scene target not placed on this floor</p>`)}`;}
  private actualColor(id:string){
    const l=this.lights.find(l=>l.id===id),o=l?.observation;
    if(!l?.available||o?.power!==true)return "var(--disabled-text-color,#777)";
    if(o.status==="cached_rgb"&&o.rgb?.length===3)return "rgb("+o.rgb.join(",")+")";
    if(o.status==="cached_hs"&&o.hs?.length===2){
      const [h,s]=o.hs;const l=100-s/2;return "hsl("+h+" "+(s===0?0:100)+"% "+l+"%)";
    }
    return "var(--secondary-text-color,#aaa)";
  }
  private actualLabel(id:string){
    const l=this.lights.find(l=>l.id===id),o=l?.observation;
    if(!l||!l.available)return "Unavailable / missing";
    if(!o)return "No HA cached state";
    return (o.power===null?"Unknown":o.power?"On":"Off")+" · "+o.status+(o.brightness===null?"":" · "+Math.round(o.brightness/255*100)+"%")+(o.kelvin!=null?" · "+o.kelvin+" K":"")+(o.hs?" · "+o.hs.join(" / "):"");
  }
  private draw(e:PointerEvent){
    if(e.button!==0||this.drag||this.panDrag)return;
    if(this.panMode){
      const canvas=e.currentTarget as SVGSVGElement;
      const matrix=canvas.getScreenCTM();if(!matrix)return;
      const inverse=matrix.inverse(),v=this.view();
      this.panDrag={pointer:e.pointerId,start:new DOMPoint(e.clientX,e.clientY).matrixTransform(inverse),inverse,x:v.x,y:v.y};
      canvas.setPointerCapture(e.pointerId);return;
    }
    if(this.disabled||this.selectMode)return;
    const p=this.point(e);if(!p)return;
    this.points=this.kind==="lamp"?[p]:[...this.points,p];
  }
  private add(){
    const min=this.kind==="lamp"?1:polygon(this.kind)?3:2;
    if(this.points.length<min||!this.featureName.trim()||(lamp(this.kind)&&!this.device)||(zoned(this.kind)&&!this.zone))return;
    if(lamp(this.kind)&&this.draft.features.some(f=>f.device_id===this.device)){this.message="Device already placed on this floor.";return;}
    const f:Feature={id:key(),kind:this.kind,name:this.featureName.trim(),points:clone(this.points),device_id:lamp(this.kind)?this.device:null,zone_id:zoned(this.kind)?this.zone:null};
    this.change({...this.draft,features:[...this.draft.features,f]});this.selected=f.id;this.points=[];this.featureName="";this.message="";
  }
  private dragStart(e:PointerEvent,id:string,index:number){
    if(this.panMode||this.selectMode)return;
    e.stopPropagation();if(this.disabled||e.button!==0||this.drag||this.panDrag)return;
    this.drag={id,index,pointer:e.pointerId,before:clone(this.draft)};
    (e.currentTarget as SVGElement).setPointerCapture(e.pointerId);
  }
  private move(e:PointerEvent){
    const pan=this.panDrag;
    if(pan?.pointer===e.pointerId){
      const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(pan.inverse);
      this.setView(pan.x+pan.start.x-p.x,pan.y+pan.start.y-p.y);return;
    }
    const d=this.drag;if(!d||d.pointer!==e.pointerId)return;
    const p=this.point(e);if(!p)return;
    this.draft={...this.draft,features:this.draft.features.map(f=>f.id!==d.id?f:{...f,points:f.points.map((v,i)=>i===d.index?p:v)})};
  }
  private end(e:PointerEvent,cancel=false){
    if(this.panDrag?.pointer===e.pointerId){this.panDrag=undefined;return;}
    const d=this.drag;if(!d||d.pointer!==e.pointerId)return;
    this.drag=undefined;
    const next=this.draft;this.draft=d.before;if(!cancel)this.change(next);
  }
  private vertex(id:string,index:number,axis:number,value:number){
    if(!Number.isFinite(value))return;
    this.change({...this.draft,features:this.draft.features.map(f=>f.id!==id?f:{...f,points:f.points.map((p,i)=>i!==index?p:axis===0?[value,p[1]]:[p[0],value])})});
  }
  private editVertex(id:string,index:number,insert:boolean){
    const f=this.draft.features.find(g=>g.id===id);
    if(!f||lamp(f.kind)&&f.kind==="lamp")return;
    const minimum=polygon(f.kind)?3:2,points=clone(f.points);
    if(insert){
      const a=points[index],b=points[index+1]??(polygon(f.kind)?points[0]:undefined);
      if(!a||!b)return;
      const mid:Point=[a[0]+(b[0]-a[0])/2,a[1]+(b[1]-a[1])/2];
      if((mid[0]===a[0]&&mid[1]===a[1])||(mid[0]===b[0]&&mid[1]===b[1]))return;
      points.splice(index+1,0,mid);
    }else{
      if(points.length<=minimum)return;
      points.splice(index,1);
    }
    this.change({...this.draft,features:this.draft.features.map(g=>g.id===id?{...g,points}:g)});
  }
  private save(remove=false){
    if(this.disabled||!this.library||this.library.fault||this.baseRevision!==this.library.revision||this.baseInstance!==this.instanceId){this.message="Library changed — discard and reload before saving.";return;}
    if(!remove&&(!this.draft.name.trim()||!Number.isFinite(this.draft.width)||!Number.isFinite(this.draft.height)||this.draft.width<=0||this.draft.height<=0||this.points.length)){this.message="Finish drawing and enter valid floor dimensions.";return;}
    if(!remove&&this.identityReviewBlocked){this.message="Confirm current imported registry identities before saving.";return;}
    this.dispatchEvent(new CustomEvent("floorplan-command",{detail:{op:remove?"library_delete":"library_save",kind:"floorplans",id:this.planId||null,revision:this.baseRevision,instance_id:this.instanceId,value:remove?null:clone(this.draft),...(!remove&&this.importIdentityReview.length?{identity_review:this.importIdentityReview.map(({id,entity_id})=>({id,entity_id}))}:{})},bubbles:true,composed:true}));
  }
  // Only a matching successful response clears a draft; server refresh alone does not.
  confirmed(){this.dirty=false;this.points=[];this.undoStack=[];this.redoStack=[];this.load("");this.baseRevision=-1;this.baseInstance="";this.message="Floor library updated.";}
  render(){
    const f=this.draft.features.find(x=>x.id===this.selected),w=this.draft.width,h=this.draft.height;
    const valid=Number.isFinite(w)&&Number.isFinite(h)&&w>0&&h>0;
    const pts=(p:Point[])=>p.map(v=>v.join(",")).join(" ");
    const view=this.view();
    const radius=valid?Math.min(view.w,view.h)/65:.1;
    const gridStep=valid?Math.max(this.snap||.1,Math.pow(10,Math.floor(Math.log10(Math.max(view.w,view.h)/20)))):1;
    const gridId="floor-grid";
    const order=["room","furniture","wall","opening","zone","effect_path","strip","lamp"];
    const visible=[...this.draft.features].sort((a,b)=>order.indexOf(a.kind)-order.indexOf(b.kind));

    return html`
      <div class="editor-controls">
        <button aria-expanded=${String(this.importOpen)} @click=${()=>this.importOpen=!this.importOpen}>Local schematic import</button>
        ${this.importOpen?html`<section aria-label="Local schematic import">
          <p>Import local SVG and confirmed position JSON. Classify every shape by index; ignore only decoration or geometry already in the position file. Scale is schematic, not measured.</p>
          <label>Architecture SVG<input aria-label="Architecture SVG" type="file" accept=".svg,image/svg+xml" @change=${(e:Event)=>void this.readImport(e,"svg")}></label>
          <label>Position JSON<input aria-label="Position JSON" type="file" accept=".json,application/json" @change=${(e:Event)=>void this.readImport(e,"json")}></label>
          <label>Imported floor name<input aria-label="Imported floor name" .value=${this.importName} @input=${(e:Event)=>this.importName=(e.target as HTMLInputElement).value}></label>
          <label>Meters per SVG unit<input aria-label="Meters per SVG unit" type="number" min="0" step="any" .value=${Number.isFinite(this.importScale)?String(this.importScale):""} @input=${(e:Event)=>this.importScale=(e.target as HTMLInputElement).valueAsNumber}></label>
          <label>Shape mapping JSON file<input aria-label="Shape mapping JSON file" type="file" accept=".json,application/json" @change=${(e:Event)=>void this.readImport(e,"mapping")}></label>
          <label>Shape mapping JSON<textarea aria-label="Shape mapping JSON" rows="5" style="width:100%;box-sizing:border-box" .value=${this.importMapping} @input=${(e:Event)=>{this.importReadGeneration.mapping++;this.importMapping=(e.target as HTMLTextAreaElement).value;this.importReview=undefined;this.importReport="";}}></textarea></label>
          <p>Fields: index (1-based), kind, name, zone for zone/effect_path. Ignore needs index and kind. Unsupported paths/transforms must be flattened explicitly.</p>
          <pre role="status" style="white-space:pre-wrap;overflow-wrap:anywhere">${this.importReport}</pre>
          <button ?disabled=${!this.importSvg||!this.importJson||!this.importMapping} @click=${()=>this.reviewImport()}>Review schematic without scale</button>
          ${this.renderImportReview()}
          <button ?disabled=${this.disabled||this.dirty||!!this.points.length||!!this.planId||!this.importSvg||!this.importJson||!this.importMapping} @click=${()=>this.prepareImport()}>Prepare imported draft</button>
        </section>`:nothing}
        ${this.draft.source_scale?html`<p>Imported schematic scale: ${this.draft.source_scale.meters_per_unit} m/unit · not measured.</p>`:nothing}
        <label>Saved floor <select aria-label="Saved floor" .value=${this.planId} ?disabled=${this.disabled||this.dirty||!!this.points.length} @change=${(e:Event)=>this.load((e.target as HTMLSelectElement).value)}><option value="">New floor</option>${this.library?.floorplans?.map(p=>html`<option value=${p.id}>${p.name}</option>`)}</select></label>
        <button ?disabled=${this.disabled} @click=${()=>{this.dirty=false;this.points=[];this.load(this.library?.floorplans?.some(p=>p.id===this.planId)?this.planId:"");}}>Discard draft / reload</button>
        <label>Floor name <input aria-label="Floor name" .value=${this.draft.name} ?disabled=${this.disabled} @input=${(e:Event)=>this.change({...this.draft,name:(e.target as HTMLInputElement).value})}></label>
        <div class="pair">${(["width","height"] as const).map(axis=>html`<label>Floor ${axis} (m)<input aria-label=${"Floor "+axis+" (m)"} type="number" min=".01" step=".1" .value=${String(this.draft[axis])} ?disabled=${this.disabled} @change=${(e:Event)=>this.change({...this.draft,[axis]:(e.target as HTMLInputElement).valueAsNumber})}></label>`)}</div>
        <label>Geometry type <select aria-label="Geometry type" .value=${this.kind} ?disabled=${this.disabled} @change=${(e:Event)=>{this.kind=(e.target as HTMLSelectElement).value;this.points=[];this.selected="";}}>${Object.entries(kinds).map(([k,v])=>html`<option value=${k}>${v}</option>`)}</select></label>
        <label>Geometry name <input aria-label="Geometry name" .value=${this.featureName} ?disabled=${this.disabled} @input=${(e:Event)=>this.featureName=(e.target as HTMLInputElement).value}></label>
        ${lamp(this.kind)?html`<label>Registry lamp <select aria-label="Registry lamp" .value=${this.device} ?disabled=${this.disabled} @change=${(e:Event)=>this.device=(e.target as HTMLSelectElement).value}><option value="">Select lamp</option>${this.lights.map(l=>html`<option value=${l.id}>${l.name}</option>`)}</select></label>`:nothing}
        ${zoned(this.kind)?html`<label>Linked zone <select aria-label="Linked zone" .value=${this.zone} ?disabled=${this.disabled} @change=${(e:Event)=>this.zone=(e.target as HTMLSelectElement).value}><option value="">Select zone</option>${this.library?.zones.map(z=>html`<option value=${z.id}>${z.name}</option>`)}</select></label>`:nothing}
        <label>Snap (m) <select .value=${String(this.snap)} @change=${(e:Event)=>this.snap=Number((e.target as HTMLSelectElement).value)}><option value="0">Free</option><option value="0.1">0.1</option><option value="0.5">0.5</option><option value="1">1</option></select></label>
        <p>Tap or click vertices on the floor. Finish adds the shape to your draft. Select a saved shape below to move vertices.</p>
        <div class="buttons"><button ?disabled=${this.disabled||!this.points.length} @click=${()=>this.add()}>Finish geometry</button><button ?disabled=${this.disabled||!this.points.length} @click=${()=>this.points=this.points.slice(0,-1)}>Remove last point</button></div>
      </div>
      ${valid?html`
      <div class="buttons" role="group" aria-label="Floor view controls">
        <button aria-label="Zoom in" ?disabled=${this.zoom>=32} @click=${()=>this.magnify(2)}>Zoom +</button>
        <button aria-label="Zoom out" ?disabled=${this.zoom<=1} @click=${()=>this.magnify(.5)}>Zoom −</button>
        <button @click=${()=>this.fit()}>Fit floor</button>
        <button aria-pressed=${String(this.panMode)} @click=${()=>{if(!this.drag&&!this.panDrag){this.panMode=!this.panMode;this.selectMode=false;}}}>Pan mode</button>
        <button aria-pressed=${String(this.showGrid)} @click=${()=>this.showGrid=!this.showGrid}>Grid</button>
        <button aria-pressed=${String(this.actualMode&&!this.reviewMode)} @click=${()=>{this.reviewMode="";this.actualMode=!this.actualMode;}}>HA cached states</button>
        <button aria-pressed=${String(this.reviewMode==="A")} ?disabled=${!this.currentReview} @click=${()=>{this.reviewMode=this.reviewMode==="A"?"":"A";this.actualMode=false;}}>Original scene targets</button><button aria-pressed=${String(this.reviewMode==="B")} ?disabled=${!this.currentReview} @click=${()=>{this.reviewMode=this.reviewMode==="B"?"":"B";this.actualMode=false;}}>${this.currentReview?.nominal?"Edited draft targets":"Calibrated scene targets"}</button>
        <button aria-pressed=${String(this.selectMode)} @click=${()=>{if(!this.drag&&!this.panDrag){this.selectMode=!this.selectMode;this.panMode=false;}}}>Select on floor</button>
        ${([[ -1,0,"Pan left"],[1,0,"Pan right"],[0,-1,"Pan up"],[0,1,"Pan down"]] as const).map(([x,y,label])=>html`<button aria-label=${label} ?disabled=${this.zoom<=1} @click=${()=>this.nudge(x,y)}>${label}</button>`)}
      </div>
      <p role="status">View ${Math.round(this.zoom*100)}% · ${this.panMode?"Pan: drag the view":this.selectMode?"Select: tap a room, zone or light":"Draw: tap vertices"} · ${this.showGrid?"Grid "+gridStep.toPrecision(2)+" m":"Grid hidden"}</p>
      <svg aria-label="Floor drawing surface" class=${this.panMode?"panning":""} style=${"aspect-ratio:"+w+"/"+h} viewBox=${[view.x,view.y,view.w,view.h].join(" ")} @pointerdown=${this.draw} @pointermove=${this.move} @pointerup=${(e:PointerEvent)=>this.end(e)} @pointercancel=${(e:PointerEvent)=>this.end(e,true)} @lostpointercapture=${(e:PointerEvent)=>this.end(e,true)}>
        <defs><pattern id=${gridId} patternUnits="userSpaceOnUse" width=${gridStep} height=${gridStep}><path d=${"M"+gridStep+" 0H0V"+gridStep} fill="none" stroke="var(--divider-color,#8290a2)" stroke-opacity=".45" stroke-width=".75" vector-effect="non-scaling-stroke"/></pattern></defs>
        <rect width=${w} height=${h} fill="var(--primary-background-color,#202735)" stroke="var(--divider-color,#8290a2)" stroke-width=".025"/>
        ${this.showGrid?svg`<rect width=${w} height=${h} fill=${"url(#"+gridId+")"} pointer-events="none"/>`:nothing}
        ${visible.map(g=>svg`<g class=${"geometry "+g.kind} pointer-events=${this.selectMode&&(g.device_id||g.zone_id||g.kind==="room")?"visiblePainted":"none"} role=${this.selectMode&&(g.device_id||g.zone_id||g.kind==="room")?"button":"presentation"} tabindex=${this.selectMode&&(g.device_id||g.zone_id||g.kind==="room")?"0":"-1"} aria-label=${"Select "+g.name} @pointerdown=${(e:PointerEvent)=>{if(this.selectMode&&e.button===0)e.stopPropagation();}} @click=${()=>{if(this.selectMode){this.selected=g.id;this.selectGeometry(g);}}} @keydown=${(e:KeyboardEvent)=>{if(this.selectMode&&(e.key==="Enter"||e.key===" ")){e.preventDefault();this.selected=g.id;this.selectGeometry(g);}}}>
          ${this.selectMode&&g.kind==="lamp"?svg`<circle cx=${g.points[0][0]} cy=${g.points[0][1]} r=${radius*4} fill="transparent"/>`:nothing}
          ${g.kind==="lamp"?svg`<circle cx=${g.points[0][0]} cy=${g.points[0][1]} r=${radius*2} fill=${this.displayColor(g.device_id??"")}/>`:polygon(g.kind)?svg`<polygon points=${pts(g.points)} vector-effect="non-scaling-stroke"/>`:svg`<polyline points=${pts(g.points)} vector-effect="non-scaling-stroke" style=${g.kind==="strip"?"stroke:"+this.displayColor(g.device_id??""):""}/>`}
          ${g.points.length?svg`<text x=${g.points[0][0]} y=${g.points[0][1]+radius*3} font-size=${radius*2.5}>${g.name}</text>`:nothing}</g>`)}
        ${this.points.length?svg`<polyline class="draft-line" points=${pts(this.points)} vector-effect="non-scaling-stroke"/>`:nothing}
        ${this.points.map(p=>svg`<circle cx=${p[0]} cy=${p[1]} r=${radius} fill="var(--primary-color,#448bd0)" pointer-events="none"/>`)}
        ${!this.selectMode?f?.points.map((p,i)=>svg`<circle class="vertex" cx=${p[0]} cy=${p[1]} r=${radius*2} @pointerdown=${(e:PointerEvent)=>this.dragStart(e,f.id,i)}/>`):nothing}
      </svg>`:html`<p role="alert">Enter positive floor dimensions.</p>`}
      ${this.importIdentityReview.length?html`<section aria-label="Imported registry identity review"><h3>Imported device identities</h3><p>Confirm the exact current HA registry binding for every primary and related light. Unavailable lights can remain placed; no physical identity is inferred from a name. Changes to the registry or draft identities require re-import.</p>${this.importIdentityReview.map(r=>html`<p style="overflow-wrap:anywhere">${r.feature} · ${r.role}: ${r.entity_id} · registry ${r.id}</p>`)}${!this.identityReviewCurrent?html`<p role="alert">Imported identity review is stale — discard and re-import against the current registry.</p>`:nothing}<button ?disabled=${this.disabled||!this.identityReviewCurrent||this.importIdentityConfirmed} @click=${()=>this.importIdentityConfirmed=true}>Confirm imported device identities</button>${this.importIdentityConfirmed&&this.identityReviewCurrent?html`<p role="status">Imported device identities confirmed.</p>`:nothing}</section>`:nothing}
      ${this.renderReview()}
      ${this.actualMode?html`<p>HA cache, not optical feedback. Kelvin is shown numerically; RGB and HS swatches represent cached colour, not measured light. Related entities share one placement.</p>
        ${this.draft.features.filter(g=>g.device_id).map(g=>html`<p>${g.name}: ${this.actualLabel(g.device_id!)}${g.related_device_ids?.map(id=>html`<span> · Related ${this.lights.find(l=>l.id===id)?.name??id}: ${this.actualLabel(id)}</span>`)}</p>`)}`:nothing}
      <label>Selected geometry <select aria-label="Selected geometry" .value=${this.selected} @change=${(e:Event)=>this.selected=(e.target as HTMLSelectElement).value}><option value="">Select shape</option>${this.draft.features.map(g=>html`<option value=${g.id}>${g.name}</option>`)}</select></label>
      ${f?html`<button ?disabled=${this.selectionDisabled} @click=${()=>this.selectGeometry(f)}>Select geometry lights</button>${f.device_id?html`<p>${this.currentCoverage?.devices[f.device_id]?.profile?.name??"No current calibration profile"}${this.currentCoverage?.devices[f.device_id]?.related?" · Related entity — not independently controllable":""}</p><p>Zones: ${this.library?.zones.filter(z=>z.devices.includes(f.device_id!)).map(z=>z.name).join(", ")||"None"}</p><button ?disabled=${!this.canCalibrate(f)} @click=${()=>this.requestCalibration(f)}>Prepare selected lamp for calibration</button>`:nothing}<label>Selected geometry name <input aria-label="Selected geometry name" .value=${f.name} ?disabled=${this.disabled} @change=${(e:Event)=>{const name=(e.target as HTMLInputElement).value.trim();if(name)this.change({...this.draft,features:this.draft.features.map(g=>g.id===f.id?{...g,name}:g)});}}></label><div class="vertices">${f.points.map((p,i)=>html`<div class="pair">${p.map((n,a)=>html`<label>Vertex ${i+1} ${a?"Y":"X"}<input aria-label=${"Vertex "+(i+1)+(a?" Y":" X")} type="number" step=".1" .value=${String(n)} ?disabled=${this.disabled} @change=${(e:Event)=>this.vertex(f.id,i,a,(e.target as HTMLInputElement).valueAsNumber)}></label>`)}${f.kind!=="lamp"?html`<div class="buttons"><button aria-label=${"Insert vertex after "+(i+1)} ?disabled=${this.disabled||(!polygon(f.kind)&&i===f.points.length-1)} @click=${()=>this.editVertex(f.id,i,true)}>Insert midpoint</button><button aria-label=${"Remove vertex "+(i+1)} ?disabled=${this.disabled||f.points.length<=(polygon(f.kind)?3:2)} @click=${()=>this.editVertex(f.id,i,false)}>Remove vertex</button></div>`:nothing}</div>`)}</div><button ?disabled=${this.disabled} @click=${()=>{this.change({...this.draft,features:this.draft.features.filter(g=>g.id!==f.id)});this.selected="";}}>Delete geometry</button>`:nothing}
      <div class="buttons"><button ?disabled=${this.disabled||!this.undoStack.length} @click=${()=>this.history(false)}>Undo</button><button ?disabled=${this.disabled||!this.redoStack.length} @click=${()=>this.history(true)}>Redo</button><button ?disabled=${this.disabled||!this.dirty||this.identityReviewBlocked} @click=${()=>this.save()}>Save floor</button><button ?disabled=${this.disabled||!this.planId||this.dirty} @click=${()=>this.save(true)}>Delete floor</button></div>
      <p role="status">${this.message|| (this.dirty?"Unsaved geometry":"No unsaved geometry")}</p>`;
  }
  static styles=css`
    :host{display:block;min-inline-size:0;color:var(--primary-text-color,#eef1f5)}
    *{box-sizing:border-box} .pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.buttons{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0}
    label{display:block;margin:8px 0;min-inline-size:0} input,select,button{font:inherit;color:inherit;min-block-size:44px;min-inline-size:0;background:var(--secondary-background-color,#303948);border:1px solid var(--divider-color,#657080);border-radius:6px;padding:8px}input,select{inline-size:100%;display:block}button:disabled{opacity:.5}button[aria-pressed="true"]{border-color:var(--primary-color,#448bd0);background:var(--primary-color,#448bd0);color:var(--text-primary-color,#fff)}svg.panning,svg.panning .vertex{cursor:grab}svg.panning:active{cursor:grabbing}button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid var(--primary-color,#448bd0)}
    svg{display:block;inline-size:100%;min-block-size:180px;aspect-ratio:auto;touch-action:none;border:1px solid var(--divider-color,#657080);border-radius:8px} svg.schematic-preview{touch-action:pan-y} .geometry polygon{fill:var(--primary-color,#448bd0);fill-opacity:.13;stroke:var(--primary-color,#448bd0);stroke-width:1.5}.geometry.furniture polygon{fill:var(--secondary-text-color,#aab3c0);stroke:var(--secondary-text-color,#aab3c0)}.geometry.zone polygon{stroke-dasharray:5 4}.geometry polyline,.draft-line{fill:none;stroke:var(--primary-text-color,#eef1f5);stroke-width:2}.geometry.opening polyline,.geometry.effect_path polyline{stroke-dasharray:5 3}.geometry.strip polyline{stroke-width:5}.geometry text{fill:var(--primary-text-color,#eef1f5);pointer-events:none}.vertex{fill:var(--card-background-color,#202735);stroke:var(--primary-color,#448bd0);stroke-width:.03;cursor:grab}.draft-line{stroke:var(--primary-color,#448bd0);pointer-events:none}
  `;
}
if (!customElements.get("lightcadence-floorplan")) customElements.define("lightcadence-floorplan",FloorplanEditor);
