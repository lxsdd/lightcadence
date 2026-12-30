import {LitElement,html,css,nothing} from "lit";
import {workspaceStyles} from "./workspace-styles";
import {uniqueJson} from "./floor-import";
import type {SceneReview} from "./floorplan";
import {validCalibrationGoal} from "./calibration";
import type {CalibrationSelection} from "./calibration";

type Target=Record<string,unknown>|null;
type Binding={id:string;entity_id:string};
type Device={key:string;entity_id:string;related_entity_ids:string[];source_registry_id:string|null;binding:Binding|null};
type Scene={key:string;name:string;original:Record<string,Target>;targets:Record<string,Target>};
export type DraftValue={name:string;source_schema:string;devices:Device[];scenes:Scene[]};
export type DraftRow=DraftValue&{id:string;revision:number};
type Light={id:string;entity_id:string;name:string;available:boolean;area_id?:string|null;area_name?:string|null};
export type DraftSource={draft_id:string;draft_revision:number;scene_key:string};
type PublishedScene={id:string;name:string;revision:number;draft_source?:DraftSource};
type Library={revision:number;fault:boolean;scene_drafts?:DraftRow[];scenes?:PublishedScene[]};
type Nominal={red:number;green:number;blue:number;brightness:number;kelvin?:number};
export type DraftSeed={instance:string;revision:number;name:string;mode:"layered"|"timeline";targets:{id:string;entity_id:string;nominal:Nominal}[]};
type ReviewRow={nominal?:Nominal|null;original:Target;goal:Target;device_id:string|null;status:string;reason?:string;ha?:Record<string,unknown>;profile?:{name:string;scope:string;revision:number}|null;comparison_blocked?:string|null;ab_status?:string;ab_reason?:string};
export type DraftReview={instance_id:string;revision:number;scene_key:string;name:string;targets:Record<string,ReviewRow>;complete:boolean;comparison_ready?:boolean;publish_ready?:boolean;publish_reason?:string;fingerprint?:string;nominal_entities?:Record<string,Record<string,unknown>>|null;native_entities?:Record<string,Record<string,unknown>>|null;hardware_qualified:false};
type Fence={instance_id:string;revision:number};
export type SceneDraftCommand=Fence&(
 {op:"scene_draft_prepare";document:Record<string,unknown>;name:string}|
 {op:"scene_draft_create";bindings:Binding[];name:string}|
 {op:"scene_draft_review";value:DraftValue;scene_key:string}|
 {op:"scene_draft_publish";value:DraftValue;scene_key:string;draft_id:string;draft_revision:number;fingerprint:string;replace_scene_id?:string}|
 {op:"scene_draft_ab_start";value:DraftValue;scene_key:string;fingerprint:string;request_id:string;include_off:boolean}|
 {op:"library_save"|"library_delete";kind:"scene_drafts";id:string|null;value:DraftValue|null});
type Result={instance_id:string;library?:Library;prepared_scene_draft?:DraftValue;scene_draft_review?:DraftReview;published_scene_id?:string};
type HistoryEntry={value:DraftValue;sceneKey:string};
// Bound browser-local edit history, not the number of devices, scenes or sessions.
const HISTORY_LIMIT=40;
const clone=<T,>(v:T):T=>structuredClone(v);
const asValue=(v:DraftValue):DraftValue=>clone({name:v.name,source_schema:v.source_schema,devices:v.devices,scenes:v.scenes});
const mode=(t:Target)=>t===null?"unchanged":t.state==="off"?"off":String(t.color_mode);
const number=(x:unknown,a:number,b:number,integer=false)=>typeof x==="number"&&Number.isFinite(x)&&x>=a&&x<=b&&(!integer||Number.isInteger(x));
const range=(x:unknown,n:number,a:number,b:number,integer=false)=>Array.isArray(x)&&x.length===n&&x.every(v=>number(v,a,b,integer));
function validTarget(t:Target){
  if(t===null)return true;
  if(t.state==="off")return Object.keys(t).length===1;
  if(t.state!=="on"||!number(t.brightness,1,255,true))return false;
  return t.color_mode==="rgb"?range(t.rgb_color,3,0,255,true)&&(t.rgb_color as number[]).some(Boolean):
    t.color_mode==="hs"?Array.isArray(t.hs_color)&&t.hs_color.length===2&&number(t.hs_color[0],0,360)&&number(t.hs_color[1],0,100):
    t.color_mode==="color_temp"&&number(t.color_temp_kelvin,1700,6500,true);
}
function format(t?:Target){return t===undefined?"Unavailable":t===null?"Unchanged":t.state==="off"?"OFF":
  (t.color_temp_kelvin!==undefined?String(t.color_temp_kelvin)+" K":
   t.rgb_color!==undefined?"RGB "+String(t.rgb_color):t.hs_color!==undefined?"HS "+String(t.hs_color):"Incomplete color")+
  " · brightness "+String(t.brightness??"—");}
export class LightCadenceSceneDrafts extends LitElement{
  static styles=[workspaceStyles,css`
    :host{display:block;min-block-size:0;background:transparent}
    .row{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,15rem),1fr));gap:12px}
    .row>*{min-inline-size:0}
    .actions{display:flex;flex-wrap:wrap;gap:8px;margin-block:12px}
    .numbers{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,6rem),1fr));gap:8px}
    .identity{overflow-wrap:anywhere}
    summary{min-block-size:44px;align-content:center;cursor:pointer;font-weight:600}
    .designer-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,16rem),1fr));gap:12px}
    .designer-card{min-inline-size:0;margin:0;padding:14px;border:1px solid var(--divider-color,#596273);border-radius:12px;background:var(--card-background-color,#242933)}
    .designer-card h4{margin:0 0 8px;overflow-wrap:anywhere}
    .designer-card label{margin-block:8px}
    .designer-card input[type=color]{inline-size:100%;block-size:54px;padding:4px;box-sizing:border-box}
    .designer-card input[type=range]{inline-size:100%}
    .designer-card output{font-weight:600}
    .designer-main{min-block-size:48px;font-weight:600}
    .designer-preview{min-block-size:42px;border-radius:8px;border:1px solid var(--divider-color,#596273);margin-block:8px}
    .designer-summary{display:flex;flex-wrap:wrap;gap:8px;margin-block:12px}
    .designer-summary span{border:1px solid var(--divider-color,#596273);border-radius:8px;padding:8px}
    .designer-options{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,13rem),1fr));gap:8px}
    .designer-options label{border:1px solid var(--divider-color,#596273);border-radius:8px;padding:10px;overflow-wrap:anywhere}
    .designer-options label input{margin-inline-end:6px}
    .designer-batch{margin-block:12px;border:1px solid var(--divider-color,#596273);border-radius:12px;padding:8px 12px;min-inline-size:0}
    .designer-batch .batch-options label{min-block-size:44px;box-sizing:border-box;display:flex;align-items:center;flex-wrap:wrap;gap:4px;margin:0}
    .designer-batch .batch-options small{color:var(--secondary-text-color);overflow-wrap:anywhere}
    .designer-batch p{overflow-wrap:anywhere}
    .designer-batch input[type=range]{inline-size:100%}
    .designer-author-filter{display:flex;flex-wrap:wrap;gap:8px;align-items:end;margin-block:10px}
    .designer-author-filter label{flex:1 1 160px;min-inline-size:0}
    .designer-author-filter input,.designer-author-filter select{inline-size:100%;min-block-size:44px}
    .designer-author-filter button,.designer-bulk-target button{min-block-size:44px}
    .designer-bulk-target{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,12rem),1fr));align-items:end;gap:8px;padding:12px;border:1px solid var(--divider-color,#596273);border-radius:8px;margin-block:12px}
    .designer-bulk-target h4,.designer-bulk-target p{grid-column:1/-1;margin:0}
    .designer-bulk-target label{min-inline-size:0}
    .designer-bulk-target input[type=color]{inline-size:100%;min-block-size:44px}
  `];
  static properties={library:{attribute:false},lights:{attribute:false},authorLights:{attribute:false},enrolled:{attribute:false},instanceId:{type:String},physical:{type:Boolean},privateReference:{type:Boolean},disabled:{type:Boolean},guided:{type:Boolean},
    draft:{state:true},selectedId:{state:true},sceneKey:{state:true},baseRevision:{state:true},baseInstance:{state:true},
    dirty:{state:true},importName:{state:true},sourceText:{state:true},message:{state:true},review:{state:true},deviceFilter:{state:true},authorName:{state:true},authorSelection:{state:true},bulkSelection:{state:true},bulkSource:{state:true},bulkLevel:{state:true},authorSearch:{state:true},authorArea:{state:true},bulkColor:{state:true},bulkKelvin:{state:true}};
  declare library?:Library;declare lights:Light[];declare authorLights?:Light[];declare enrolled:string[];declare instanceId:string;declare physical:boolean;declare privateReference:boolean;declare disabled:boolean;declare guided:boolean;
  declare draft?:DraftValue;declare selectedId:string;declare sceneKey:string;declare baseRevision:number;declare baseInstance:string;
  declare dirty:boolean;declare importName:string;declare sourceText:string;declare message:string;declare review?:DraftReview;
  declare deviceFilter:string;
  declare authorName:string;declare authorSelection:Binding[];declare bulkSelection:string[];declare bulkSource:string;declare bulkLevel:number;
  declare authorSearch:string;declare authorArea:string;declare bulkColor:string;declare bulkKelvin:number;
  private reviewAfterSave?:{instance:string;revision:number;id:string|null;sceneKey:string;value:string};
  private savedReviewQueue?:{instance:string;revision:number;id:string;sceneKey:string;value:string};
  private fileGeneration=0;
  private undoStack:HistoryEntry[]=[];
  private redoStack:HistoryEntry[]=[];
  private cleanValue?:DraftValue;
  constructor(){super();this.lights=[];this.enrolled=[];this.instanceId="";this.physical=false;this.privateReference=false;this.disabled=true;this.guided=false;this.selectedId="";this.sceneKey="";
    this.baseRevision=-1;this.baseInstance="";this.dirty=false;this.importName="Imported scene matrix";this.sourceText="";this.message="";this.deviceFilter="all";this.authorName="";this.authorSelection=[];this.bulkSelection=[];this.bulkSource="";this.bulkLevel=50;this.authorSearch="";this.authorArea="";this.bulkColor="#ffd1a0";this.bulkKelvin=2700;}
  private get current(){return !!this.draft&&this.baseInstance===this.instanceId&&this.baseRevision===this.library?.revision&&!this.library?.fault;}
  private get scene(){return this.draft?.scenes.find(s=>s.key===this.sceneKey);}
  private get currentReview(){const r=this.review;return this.current&&r&&r.instance_id===this.instanceId&&r.revision===this.library?.revision&&r.scene_key===this.sceneKey&&this.draft?.devices.every(d=>this.bindingValid(d))?r:undefined;}
  private clearReview(){this.review=undefined;this.dispatchEvent(new CustomEvent("scene-draft-spatial",{detail:undefined,bubbles:true,composed:true}));}
  private resetHistory(saved:boolean){
    this.undoStack=[];this.redoStack=[];
    this.cleanValue=saved&&this.draft?asValue(this.draft):undefined;
    this.dirty=!!this.draft&&!saved;
  }
  private updateDirty(){this.dirty=!!this.draft&&(!this.cleanValue||JSON.stringify(this.draft)!==JSON.stringify(this.cleanValue));}
  private history(redo:boolean){
    if(this.disabled||!this.current||!this.draft)return;
    const from=redo?this.redoStack:this.undoStack,to=redo?this.undoStack:this.redoStack;
    const entry=from.pop();if(!entry)return;
    to.push({value:this.draft,sceneKey:this.sceneKey});
    this.draft=entry.value;this.sceneKey=entry.sceneKey;this.bulkSelection=[];this.bulkSource="";
    this.updateDirty();this.clearReview();
  }
  private load(id:string){
    this.reviewAfterSave=undefined;this.savedReviewQueue=undefined;
    this.fileGeneration++;this.sourceText="";this.selectedId=id;const row=this.library?.scene_drafts?.find(d=>d.id===id);
    this.draft=row?asValue(row):undefined;this.sceneKey=this.draft?.scenes[0]?.key??"";this.baseRevision=this.library?.revision??-1;this.baseInstance=this.instanceId;
    this.resetHistory(!!row);this.deviceFilter="all";this.bulkSelection=[];this.bulkSource="";this.message="";this.clearReview();
  }
  openSource(source:DraftSource,instance:string,revision:number):boolean{
    if(this.disabled||this.dirty||instance!==this.instanceId||revision!==this.library?.revision||this.library?.fault)return false;
    const row=this.library.scene_drafts?.find(d=>d.id===source.draft_id);
    if(!row||!row.scenes.some(s=>s.key===source.scene_key))return false;
    this.load(row.id);this.sceneKey=source.scene_key;
    this.message="Zugehöriger Entwurf geöffnet. Änderungen werden erst nach erneutem Speichern, Prüfen und Bereitstellen wirksam.";
    return true;
  }
  private async readFile(e:Event){
    const file=(e.target as HTMLInputElement).files?.[0],seq=++this.fileGeneration;if(!file)return;
    try{const source=await file.text();if(seq===this.fileGeneration&&!this.disabled&&!this.dirty){this.sourceText=source;this.message="Private source loaded locally — prepare to validate.";}}
    catch{if(seq===this.fileGeneration)this.message="Cannot read local source file.";}
  }
  private emit(command:SceneDraftCommand){this.dispatchEvent(new CustomEvent("scene-draft-command",{detail:command,bubbles:true,composed:true}));}
  private get authorCandidates(){return this.guided?(this.authorLights??[]):this.lights;}
  private get visibleAuthors(){
    const query=this.authorSearch.trim().toLocaleLowerCase("de");
    return this.authorCandidates.filter(l=>(!this.authorArea||l.area_id===this.authorArea)&&(!query||[l.name,l.area_name??""].some(v=>v.toLocaleLowerCase("de").includes(query))));
  }
  seedAuthor(bindings:Binding[],instance:string,revision:number):boolean{
    if(!this.guided||this.privateReference||this.disabled||this.dirty||instance!==this.instanceId||revision!==this.library?.revision||this.library?.fault||!bindings.length||new Set(bindings.map(b=>b.id)).size!==bindings.length||!bindings.every(b=>this.authorCandidates.some(l=>l.id===b.id&&l.entity_id===b.entity_id)))return false;
    this.load("");this.authorSelection=clone(bindings);this.authorName="";this.authorSearch="";this.authorArea="";
    this.message="Leuchtenauswahl übernommen. Benenne die Lichtstimmung und gestalte die Zielwerte.";
    return true;
  }
  private selectVisibleAuthors(){
    if(this.disabled||this.dirty)return;
    const visible=this.visibleAuthors;
    this.authorSelection=[...this.authorSelection.filter(b=>!visible.some(l=>l.id===b.id)),...visible.map(l=>({id:l.id,entity_id:l.entity_id}))];
  }
  private get authorValid(){
    return !this.disabled&&!this.dirty&&!!this.library&&!this.library.fault&&!!this.authorName.trim()&&
      !!this.authorSelection.length&&this.authorSelection.every(b=>this.authorCandidates.some(l=>l.id===b.id&&l.entity_id===b.entity_id));
  }
  private selectAuthor(light:Light,checked:boolean){
    if(this.disabled||this.dirty||checked&&!this.authorCandidates.some(l=>l.id===light.id&&l.entity_id===light.entity_id))return;
    this.authorSelection=this.authorSelection.filter(b=>b.id!==light.id);
    if(checked)this.authorSelection=[...this.authorSelection,{id:light.id,entity_id:light.entity_id}];
  }
  private createDraft(){
    if(!this.authorValid||!this.library)return;
    this.emit({op:"scene_draft_create",instance_id:this.instanceId,revision:this.library.revision,
      name:this.authorName.trim(),bindings:clone(this.authorSelection)});
  }
  private selectBulk(key:string,checked:boolean){
    if(this.disabled||!this.current||!this.draft?.devices.some(d=>d.key===key))return;
    this.bulkSelection=this.bulkSelection.filter(k=>k!==key);
    if(checked)this.bulkSelection=[...this.bulkSelection,key];
  }
  private get bulkCopyValid(){const s=this.scene;return !!(s&&this.bulkSource&&Object.hasOwn(s.targets,this.bulkSource)&&validTarget(s.targets[this.bulkSource]));}
  private get bulkTargets(){
    const scene=this.scene;
    return scene&&this.bulkSelection.length&&new Set(this.bulkSelection).size===this.bulkSelection.length&&
      this.bulkSelection.every(k=>Object.hasOwn(scene.targets,k)&&this.draft?.devices.some(d=>d.key===k))
      ?this.bulkSelection.map(k=>({key:k,target:scene.targets[k]})):[];
  }
  private get bulkBrightnessValid(){
    return number(this.bulkLevel,1,100,true)&&!!this.bulkTargets.length&&
      this.bulkTargets.every(({target})=>target?.state==="on"&&validTarget(target));
  }
  private bulkApply(action:"copy"|"off"|"unchanged"|"brightness"|"rgb"|"white"){
    const rows=this.bulkTargets;
    if(this.disabled||!this.current||!this.scene||!rows.length||
      action==="copy"&&!this.bulkCopyValid||action==="brightness"&&!this.bulkBrightnessValid||
      (action==="rgb"||action==="white")&&(!number(this.bulkLevel,1,100,true)||action==="rgb"&&(!/^#[0-9a-f]{6}$/i.test(this.bulkColor)||this.bulkColor.toLowerCase()==="#000000")||action==="white"&&!number(this.bulkKelvin,1700,6500,true)))return;
    const value=action==="copy"?clone(this.scene.targets[this.bulkSource]):action==="off"?{state:"off"}:
      action==="rgb"?{state:"on",color_mode:"rgb",brightness:Math.max(1,Math.round(this.bulkLevel*255/100)),rgb_color:[1,3,5].map(i=>parseInt(this.bulkColor.slice(i,i+2),16))}:
      action==="white"?{state:"on",color_mode:"color_temp",brightness:Math.max(1,Math.round(this.bulkLevel*255/100)),color_temp_kelvin:this.bulkKelvin}:null;
    const keys=new Set(rows.map(r=>r.key));
    const level=Math.max(1,Math.round(this.bulkLevel*255/100));
    this.edit(d=>{
      const s=d.scenes.find(x=>x.key===this.sceneKey);if(!s)return;
      for(const key of keys)s.targets[key]=action==="brightness"?{...s.targets[key]!,brightness:level}:clone(value);
    });
    this.message="Selected goals edited — review and save explicitly.";
  }
  private prepare(){
    if(this.disabled||this.dirty||!this.library||this.library.fault||!this.sourceText||!this.importName.trim())return;
    try{
      const data=uniqueJson(this.sourceText);
      const prepared=Object.hasOwn(data,"source_schema");
      const document=prepared?data:Object.fromEntries(["schema","status","devices","native_scenes","scene_matrix"].map(k=>[k,data[k]]));
      if(!prepared&&Array.isArray(data.devices))document.devices=data.devices.map((row:Record<string,unknown>)=>Object.fromEntries(["local_key","primary_entity_id","related_entity_ids","ha_registry_id"].map(k=>[k,row[k]])));
      this.emit({op:"scene_draft_prepare",instance_id:this.instanceId,revision:this.library.revision,document,name:this.importName.trim()});
    }catch{this.message="Invalid JSON or duplicate source key. No draft saved.";}
  }
  private edit(fn:(draft:DraftValue)=>void){
    if(this.disabled||!this.current||!this.draft)return;
    const next=clone(this.draft);fn(next);
    if(JSON.stringify(next)===JSON.stringify(this.draft))return;
    this.undoStack.push({value:this.draft,sceneKey:this.sceneKey});
    if(this.undoStack.length>HISTORY_LIMIT)this.undoStack.shift();
    this.redoStack=[];this.draft=next;this.updateDirty();this.clearReview();
  }
  private restoreScene(){this.edit(d=>{const s=d.scenes.find(x=>x.key===this.sceneKey);if(s)s.targets=clone(s.original);});}
  private changed(scene:Scene,key:string){return JSON.stringify(scene.original[key])!==JSON.stringify(scene.targets[key]);}
  private visibleDevices(d:DraftValue,s:Scene){return d.devices.filter(x=>this.deviceFilter==="all"||
    (this.deviceFilter==="changed"&&this.changed(s,x.key))||
    (this.deviceFilter==="unresolved"&&(!x.binding||!this.bindingValid(x))));}
  private options(d:Device){
    const aliases=new Set(this.draft?.devices.flatMap(x=>x.related_entity_ids)??[]);
    const used=new Set(this.draft?.devices.filter(x=>x.key!==d.key).map(x=>x.binding?.id)??[]);
    return this.lights.filter(l=>!aliases.has(l.entity_id)&&!used.has(l.id)&&(!d.source_registry_id||l.id===d.source_registry_id));
  }
  private bindingValid(d:Device){return !d.binding||this.options(d).some(l=>l.id===d.binding!.id&&l.entity_id===d.binding!.entity_id);}
  private bind(d:Device,id:string){
    const l=this.options(d).find(x=>x.id===id);if(id&&!l)return;
    this.edit(v=>{v.devices.find(x=>x.key===d.key)!.binding=l?{id:l.id,entity_id:l.entity_id}:null;});
  }
  private bindReference(){
    if(!this.privateReference||this.disabled||!this.current||!this.draft)return;
    const pending=this.draft.devices.filter(x=>!x.binding&&x.source_registry_id===null);
    const matches=pending.map(x=>({key:x.key,options:this.options(x).filter(l=>l.entity_id===x.entity_id&&l.id.startsWith("sim-"))}));
    if(matches.some(x=>x.options.length!==1)) {this.message="Reference mapping incomplete — bind individually.";return;}
    this.edit(v=>{for(const m of matches){const l=m.options[0];v.devices.find(x=>x.key===m.key)!.binding={id:l.id,entity_id:l.entity_id};}});
    this.message="Matched synthetic identities only — review and save explicitly.";
  }
  private bindRegistry(){
    if(this.privateReference||this.disabled||!this.current||!this.draft)return;
    const pending=this.draft.devices.filter(d=>!d.binding||!this.bindingValid(d));
    const proposals=pending.map(d=>{
      const stable=d.binding?.id??d.source_registry_id;
      const candidates=this.options(d).filter(l=>stable?l.id===stable:l.entity_id===d.entity_id);
      return {key:d.key,light:candidates.length===1?candidates[0]:undefined};
    });
    const matches=proposals.filter(p=>p.light&&proposals.filter(q=>q.light?.id===p.light!.id).length===1);
    this.edit(v=>{for(const m of matches){const l=m.light!;v.devices.find(d=>d.key===m.key)!.binding={id:l.id,entity_id:l.entity_id};}});
    this.message=matches.length+" exact registry matches staged; "+(pending.length-matches.length)+" unresolved or ambiguous. Review and save explicitly.";
  }
  private get abReady(){
    const r=this.currentReview;
    return !!(this.physical&&!this.privateReference&&r?.comparison_ready&&r.fingerprint&&
      Object.values(r.targets).filter(t=>t.ab_status==="ready").every(t=>this.lights.some(l=>l.id===t.device_id&&l.available)));
  }
  private startAB(includeOff:boolean){
    const r=this.currentReview;
    if(this.disabled||!this.abReady||!r?.fingerprint||!this.draft||!this.scene)return;
    const hasOff=Object.values(r.targets).some(t=>t.ab_status==="ready"&&t.original?.state==="off");
    if(hasOff!==includeOff)return;
    this.emit({op:"scene_draft_ab_start",instance_id:this.instanceId,revision:this.baseRevision,
      value:asValue(this.draft),scene_key:this.sceneKey,fingerprint:r.fingerprint,
      request_id:Array.from(crypto.getRandomValues(new Uint32Array(4)),x=>x.toString(16).padStart(8,"0")).join(""),include_off:includeOff});
    this.clearReview();
  }
  private get valid(){const d=this.draft;return !!d?.name.trim()&&d.devices.every(x=>this.bindingValid(x))&&d.scenes.every(s=>s.name.trim()&&Object.values(s.targets).every(validTarget));}
  private setTarget(key:string,target:Target){this.edit(d=>{const s=d.scenes.find(x=>x.key===this.sceneKey);if(s)s.targets[key]=target;});}
  private setMode(key:string,t:Target,m:string){
    const brightness=t?.state==="on"?t.brightness:null;
    this.setTarget(key,m==="unchanged"?null:m==="off"?{state:"off"}:{state:"on",color_mode:m,brightness,
      ...(m==="rgb"?{rgb_color:[null,null,null]}:m==="hs"?{hs_color:[null,null]}:{color_temp_kelvin:null})});
  }
  private num(key:string,t:Target,field:string,value:number,index?:number){
    if(!t)return;
    const target=clone(t),v=Number.isFinite(value)?value:null;
    if(index===undefined)target[field]=v;else{const a=[...(target[field] as unknown[])];a[index]=v;target[field]=a;}
    this.setTarget(key,target);
  }
  private save(remove=false,review=false){
    if(this.disabled||!this.current||!this.draft||(!remove&&!this.valid)||remove&&(!this.selectedId||this.dirty))return;
    const value=remove?null:asValue(this.draft),id=this.selectedId||null;
    this.reviewAfterSave=review&&!remove&&value?{instance:this.instanceId,revision:this.baseRevision,id,sceneKey:this.sceneKey,value:JSON.stringify(value)}:undefined;
    this.savedReviewQueue=undefined;
    this.emit({op:remove?"library_delete":"library_save",kind:"scene_drafts",id,revision:this.baseRevision,
      instance_id:this.instanceId,value});
  }
  updated(){
    const queued=this.savedReviewQueue;
    if(!queued)return;
    if(queued.instance!==this.instanceId||this.library&&this.library.revision>queued.revision||
      this.selectedId!==queued.id||this.sceneKey!==queued.sceneKey||this.dirty||!this.draft||JSON.stringify(asValue(this.draft))!==queued.value){
      this.savedReviewQueue=undefined;return;
    }
    if(this.disabled||!this.current||this.library?.revision!==queued.revision)return;
    this.savedReviewQueue=undefined;
    this.requestReview();
  }
  private get linkedScenes(){return (this.library?.scenes??[]).filter(s=>s.draft_source?.draft_id===this.selectedId&&s.draft_source.scene_key===this.sceneKey);}
  private get publishReady(){
    const saved=this.library?.scene_drafts?.find(d=>d.id===this.selectedId),r=this.currentReview;
    return !!(this.current&&!this.dirty&&this.valid&&saved&&this.draft&&this.scene&&r?.publish_ready&&r.fingerprint&&this.linkedScenes.length<=1);
  }
  private publish(){
    const saved=this.library?.scene_drafts?.find(d=>d.id===this.selectedId),r=this.currentReview;
    if(this.disabled||!this.publishReady||!saved||!r?.fingerprint||!this.draft)return;
    this.emit({op:"scene_draft_publish",instance_id:this.instanceId,revision:this.baseRevision,
      draft_id:saved.id,draft_revision:saved.revision,value:asValue(this.draft),scene_key:this.sceneKey,fingerprint:r.fingerprint,
      ...(this.linkedScenes.length===1?{replace_scene_id:this.linkedScenes[0].id}:{})});
  }
  private requestReview(){
    if(this.disabled||!this.current||!this.valid||!this.scene||!this.draft)return;
    this.clearReview();this.emit({op:"scene_draft_review",instance_id:this.instanceId,revision:this.baseRevision,value:asValue(this.draft),scene_key:this.sceneKey});
  }
  confirmed(command:SceneDraftCommand,state:Result){
    if(command.instance_id!==state.instance_id||!state.library)return;
    if((command.op==="scene_draft_prepare"||command.op==="scene_draft_create")&&state.prepared_scene_draft){
      this.draft=asValue(state.prepared_scene_draft);this.selectedId="";this.sceneKey=this.draft.scenes[0]?.key??"";
      this.baseRevision=state.library.revision;this.baseInstance=state.instance_id;this.resetHistory(false);this.deviceFilter="all";this.sourceText="";this.authorSelection=[];this.authorName="";this.bulkSelection=[];this.bulkSource="";this.clearReview();
      this.message=command.op==="scene_draft_create"?"New inactive scene prepared — all goals unchanged; save explicitly.":"Inactive draft prepared — originals retained; save explicitly.";
    }else if(command.op==="scene_draft_review"&&state.scene_draft_review&&this.draft&&JSON.stringify(command.value)===JSON.stringify(asValue(this.draft))&&command.scene_key===this.sceneKey){
      const r=state.scene_draft_review;if(r.revision!==this.baseRevision||r.instance_id!==this.baseInstance)return;
      this.review=r;const spatial:SceneReview={name:"Draft: "+r.name,revision:r.revision,instance:r.instance_id,complete:r.complete,draft:true,nominal:!this.physical,
        bindings:Object.fromEntries(this.draft.devices.filter(d=>d.binding!==null).map(d=>[d.binding!.id,d.binding!.entity_id])),
        rows:Object.fromEntries(Object.values(r.targets).filter(x=>x.device_id!==null).map(x=>[x.device_id!,{
          original:x.original??{state:"unchanged"},corrected:x.goal===null?{state:"unchanged"}:x.ha??(x.status==="preview_only"?x.goal:undefined),
          status:x.status,reason:x.reason,comparisonBlocked:x.ab_reason}]))};
      this.dispatchEvent(new CustomEvent("scene-draft-spatial",{detail:spatial,bubbles:true,composed:true}));
      this.message="Draft reviewed — no lamp or scene changed.";
    }else if(command.op==="scene_draft_publish"&&state.published_scene_id){
      this.baseRevision=state.library.revision;this.clearReview();this.message=command.replace_scene_id?"Lichtstimmung aktualisiert. Bestehende Wiedergabe-ID erhalten. Kein Licht geändert.":"Lichtstimmung bereitgestellt. Auf der Übersicht auswählen und ausdrücklich einschalten. Kein Licht geändert.";
    }else if(command.op==="library_save"){
      const follow=this.reviewAfterSave;this.reviewAfterSave=undefined;
      const row=command.id?state.library.scene_drafts?.find(d=>d.id===command.id):state.library.scene_drafts?.at(-1);
      if(!row)return;
      this.selectedId=row.id;this.draft=asValue(row);this.sceneKey=this.draft.scenes.some(s=>s.key===this.sceneKey)?this.sceneKey:this.draft.scenes[0]?.key??"";
      this.baseRevision=state.library.revision;this.baseInstance=state.instance_id;this.resetHistory(true);this.clearReview();this.message="Inactive draft saved.";
      if(follow&&follow.instance===command.instance_id&&follow.revision===command.revision&&follow.id===command.id&&
        follow.sceneKey===this.sceneKey&&follow.value===JSON.stringify(command.value)&&follow.value===JSON.stringify(asValue(row))&&
        state.library.revision>follow.revision){
        this.savedReviewQueue={instance:state.instance_id,revision:state.library.revision,id:row.id,sceneKey:this.sceneKey,value:follow.value};
      }
    }else if(command.op==="library_delete"){this.load("");this.message="Inactive draft deleted.";}
  }
  private get seedTargets(){
    const r=this.currentReview,s=this.scene,d=this.draft;if(!r||!s||!d)return undefined;
    const rows=d.devices.filter(x=>s.targets[x.key]?.state==="on");
    if(!rows.length||rows.some(x=>!x.binding||!this.bindingValid(x)))return undefined;
    const targets=rows.map(x=>({id:x.binding!.id,entity_id:x.binding!.entity_id,nominal:r.targets[x.key]?.nominal,status:r.targets[x.key]?.status}));
    if(targets.some(t=>!t.nominal||!["projected","preview_only"].includes(t.status??"")))return undefined;
    return targets.map(({id,entity_id,nominal})=>({id,entity_id,nominal:nominal!}));
  }
  private stage(mode:DraftSeed["mode"]){
    const targets=this.seedTargets;if(this.disabled||!targets||!this.scene)return;
    const detail:DraftSeed={instance:this.instanceId,revision:this.baseRevision,name:this.scene.name,mode,targets};
    this.dispatchEvent(new CustomEvent("scene-draft-seed",{detail,bubbles:true,composed:true}));
  }
  private sceneCalibrationGoal(device:Device):CalibrationSelection|undefined{
    const review=this.currentReview,scene=this.scene,row=review?.targets[device.key],binding=device.binding;
    if(this.disabled||!this.physical||this.privateReference||!scene||!binding||!this.bindingValid(device)
        ||!this.enrolled.includes(binding.id)||scene.targets[device.key]?.state!=="on"
        ||row?.device_id!==binding.id||!validCalibrationGoal(row.nominal))return undefined;
    // The nominal goal can remain useful when B cannot yet be projected,
    // e.g. missing RGB white anchors. Do not copy native corrected values.
    return {device:binding.id,instance:this.instanceId,revision:this.baseRevision,
      sceneGoal:{name:scene.name,entity_id:binding.entity_id,nominal:clone(row.nominal)}};
  }
  private stageSceneGoal(device:Device){
    const detail=this.sceneCalibrationGoal(device);
    if(detail)this.dispatchEvent(new CustomEvent("scene-draft-calibration",{detail,bubbles:true,composed:true}));
  }
  private field(key:string,t:Target,field:string,label:string,min:number,max:number,step:number,index?:number){
    const v=index===undefined?t?.[field]:(t?.[field] as unknown[])?.[index];
    return html`<label>${label}<input aria-label=${key+" "+label} type="number" min=${min} max=${max} step=${step} .value=${v==null?"":String(v)}
      ?disabled=${this.disabled||!this.current} @input=${(e:Event)=>this.num(key,t,field,(e.target as HTMLInputElement).valueAsNumber,index)}></label>`;
  }
  private guidedMode(device:Device,target:Target,kind:string){
    if(this.disabled||!this.current||kind===mode(target))return;
    if(kind==="unchanged"||kind==="off"){this.setMode(device.key,target,kind);return;}
    if(kind==="rgb"||kind==="color_temp"){
      const level=target?.state==="on"&&number(target.brightness,1,255,true)?target.brightness:128;
      this.setTarget(device.key,{state:"on",color_mode:kind,brightness:level,
        ...(kind==="rgb"?{rgb_color:[255,255,255]}:{color_temp_kelvin:2700})});
    }
  }
  private draftName(device:Device){
    const lamp=this.lights.find(l=>l.id===device.binding?.id&&l.entity_id===device.binding?.entity_id);
    return lamp?(this.lights.filter(l=>l.name===lamp.name).length>1?lamp.name+" ("+lamp.entity_id+")":lamp.name):device.entity_id;
  }
  private renderGuidedCard(device:Device,s:Scene,locked:boolean){
    const t=s.targets[device.key],m=mode(t),name=this.draftName(device),r=this.currentReview?.targets[device.key];
    const validRgb=m==="rgb"&&range(t?.rgb_color,3,0,255,true);
    const hex=validRgb?"#"+(t!.rgb_color as number[]).map(v=>v.toString(16).padStart(2,"0")).join(""):"#ffffff";
    const pct=t?.state==="on"&&number(t.brightness,1,255,true)?Math.max(1,Math.round(Number(t.brightness)*100/255)):undefined;
    return html`<article class="designer-card"><h4>${name}</h4>
      <p>${!device.binding||!this.bindingValid(device)?"Gerätezuordnung prüfen":this.physical&&!this.enrolled.includes(device.binding.id)?"Noch nicht für die reale Lichtausgabe eingerichtet":"Zielwerte im Entwurf"}</p>
      <label>Licht in dieser Stimmung<select aria-label=${name+" – Licht in dieser Stimmung"} .value=${m} ?disabled=${locked} @change=${(e:Event)=>this.guidedMode(device,t,(e.target as HTMLSelectElement).value)}>
        <option value="unchanged">Unverändert lassen</option><option value="off">Ausschalten</option><option value="rgb">Farbe</option><option value="color_temp">Weißlicht</option>
        ${m==="hs"?html`<option value="hs">Importierter Farbton</option>`:nothing}</select></label>
      ${m==="rgb"&&t?html`<div class="designer-preview" style=${"background:"+hex}></div><label>Farbe wählen<input aria-label=${name+" – Farbe"} type="color" .value=${hex} ?disabled=${locked} @input=${(e:Event)=>{const v=(e.target as HTMLInputElement).value;if(/^#[0-9a-f]{6}$/i.test(v))this.setTarget(device.key,{...t,rgb_color:[1,3,5].map(i=>parseInt(v.slice(i,i+2),16))});}}></label>`:nothing}
      ${m==="color_temp"&&t?html`<label>Farbtemperatur (K)<input aria-label=${name+" – Farbtemperatur"} type="number" min="1700" max="6500" step="1" .value=${t.color_temp_kelvin==null?"":String(t.color_temp_kelvin)} ?disabled=${locked} @input=${(e:Event)=>this.num(device.key,t,"color_temp_kelvin",(e.target as HTMLInputElement).valueAsNumber)}></label><div class="actions">${[{label:"Warm",kelvin:2700},{label:"Neutral",kelvin:4000},{label:"Kühl",kelvin:6500}].map(v=>html`<button ?disabled=${locked} aria-pressed=${String(t.color_temp_kelvin===v.kelvin)} @click=${()=>this.num(device.key,t,"color_temp_kelvin",v.kelvin)}>${v.label} · ${v.kelvin} K</button>`)}</div><p>Die tatsächliche Eignung wird bei der Prüfung ermittelt.</p>`:nothing}
      ${m==="hs"?html`<p>Importierter Farbton bleibt unverändert erhalten. Für genaue Farbtonwerte die erweiterten Werkzeuge öffnen.</p>`:nothing}
      ${t?.state==="on"?html`<label>Helligkeit <output>${pct===undefined?"Nicht festgelegt":pct+" %"}</output><input aria-label=${name+" – Helligkeit (%)"} type="range" min="1" max="100" step="1" .value=${String(pct??50)} ?disabled=${locked} @input=${(e:Event)=>this.num(device.key,t,"brightness",Math.max(1,Math.round((e.target as HTMLInputElement).valueAsNumber*255/100)))}></label>`:nothing}
      ${!validTarget(t)?html`<p role="alert">Zielwerte unvollständig oder ungültig. Wähle eine gültige Farbe und Helligkeit oder ausdrücklich Ausschalten.</p>`:nothing}
      ${r?html`<p role="status">${r.status==="projected"?"Ziel berechnet – keine optische Bestätigung":r.status==="unchanged"?"Bleibt unverändert":r.status==="preview_only"?"Nur Vorschau":r.status==="blocked"?"Ausgabe nicht bestätigt – Details prüfen":"Prüfergebnis in den erweiterten Werkzeugen"}</p>`:nothing}
      ${this.changed(s,device.key)?html`<button ?disabled=${locked} @click=${()=>this.setTarget(device.key,clone(s.original[device.key]))}>Ursprünglichen Entwurfswert übernehmen</button>`:nothing}
    </article>`;
  }
  private renderGuidedBatch(d:DraftValue,s:Scene,locked:boolean){
    const selected=this.bulkTargets;
    return html`<details class="designer-batch"><summary>Mehrere Leuchten gemeinsam bearbeiten · ${selected.length} ausgewählt</summary>
      <p>Nur markierte Leuchten im Entwurf ändern. Gleiche Zielwerte bedeuten nicht automatisch gleiches sichtbares Licht; Korrekturprofile werden bei der späteren Prüfung berücksichtigt.</p>
      <div class="actions"><button ?disabled=${locked||selected.length===d.devices.length} @click=${()=>{if(!locked)this.bulkSelection=d.devices.map(x=>x.key);}}>Alle im Entwurf auswählen</button>
      <button ?disabled=${locked||!selected.length} @click=${()=>this.bulkSelection=[]}>Auswahl aufheben</button></div>
      <div class="designer-options batch-options">${d.devices.map(device=>html`<label><input type="checkbox" aria-label=${"Gemeinsam bearbeiten: "+this.draftName(device)} .checked=${this.bulkSelection.includes(device.key)} ?disabled=${locked} @change=${(e:Event)=>this.selectBulk(device.key,(e.target as HTMLInputElement).checked)}>${this.draftName(device)} <small>· ${({rgb:"Farbe",color_temp:"Weißlicht",hs:"Farbton",off:"Aus",unchanged:"Unverändert"} as Record<string,string>)[mode(s.targets[device.key])]??"Ziel prüfen"}</small></label>`)}</div>
      <p role="status">${selected.length?selected.length+" ausgewählt: "+selected.map(row=>this.draftName(d.devices.find(x=>x.key===row.key)!)).join(", "):"Keine Leuchten ausgewählt."}</p>
      <label>Zielwerte übernehmen von<select aria-label="Zielwerte übernehmen von" .value=${this.bulkSource} ?disabled=${locked} @change=${(e:Event)=>this.bulkSource=(e.target as HTMLSelectElement).value}><option value="">Leuchte auswählen</option>${d.devices.filter(x=>validTarget(s.targets[x.key])).map(x=>html`<option value=${x.key}>${this.draftName(x)} · ${s.targets[x.key]===null?"Unverändert":s.targets[x.key]?.state==="off"?"Aus":format(s.targets[x.key])}</option>`)}</select></label>
      <button ?disabled=${locked||!selected.length||!this.bulkCopyValid} @click=${()=>this.bulkApply("copy")}>Zielwerte auf Auswahl übertragen</button>
      <label>Gemeinsame Helligkeit <output>${Number.isFinite(this.bulkLevel)?this.bulkLevel+" %":"Nicht festgelegt"}</output><input aria-label="Gemeinsame Helligkeit (%)" type="range" min="1" max="100" step="1" .value=${String(this.bulkLevel)} ?disabled=${locked} @input=${(e:Event)=>this.bulkLevel=(e.target as HTMLInputElement).valueAsNumber}></label>
      <button ?disabled=${locked||!this.bulkBrightnessValid} @click=${()=>this.bulkApply("brightness")}>Helligkeit auf Auswahl übertragen</button>
      ${selected.length&&!this.bulkBrightnessValid?html`<p>Für die gemeinsame Helligkeit müssen alle ausgewählten Leuchten gültige eingeschaltete Zielwerte haben. Ausgeschaltete oder unveränderte Leuchten werden nicht automatisch eingeschaltet.</p>`:nothing}
      <div class="designer-bulk-target"><h4>Neue gemeinsame Lichtfarbe</h4><p>Setzt die markierten Zielwerte im Entwurf ausdrücklich auf Ein, mit der oben gewählten Helligkeit.</p>
        <label>Farbe <input aria-label="Gemeinsame Szenenfarbe" type="color" .value=${this.bulkColor} ?disabled=${locked} @input=${(e:Event)=>this.bulkColor=(e.target as HTMLInputElement).value}></label>
        <button ?disabled=${locked||!selected.length||!number(this.bulkLevel,1,100,true)||this.bulkColor==="#000000"} @click=${()=>this.bulkApply("rgb")}>Farbe auf Auswahl setzen</button>
        <label>Weißlicht <output>${this.bulkKelvin} K</output><input aria-label="Gemeinsame Szenen-Farbtemperatur" type="range" min="1700" max="6500" step="1" .value=${String(this.bulkKelvin)} ?disabled=${locked} @input=${(e:Event)=>this.bulkKelvin=(e.target as HTMLInputElement).valueAsNumber}></label>
        <button ?disabled=${locked||!selected.length||!number(this.bulkLevel,1,100,true)||!number(this.bulkKelvin,1700,6500,true)} @click=${()=>this.bulkApply("white")}>Weißlicht auf Auswahl setzen</button></div>
      <div class="actions"><button ?disabled=${locked||!selected.length} @click=${()=>this.bulkApply("off")}>Auswahl ausschalten (Entwurf)</button>
      <button ?disabled=${locked||!selected.length} @click=${()=>this.bulkApply("unchanged")}>Auswahl unverändert lassen</button></div>
      <p>Jede gemeinsame Änderung lässt sich mit einem Schritt rückgängig machen. Keine Lichtbefehle beim Bearbeiten.</p></details>`;
  }
  private renderGuided(){
    const d=this.draft,s=this.scene,r=this.currentReview,locked=this.disabled||!this.current;
    const rooms=[...new Map(this.authorCandidates.filter(l=>l.area_id).map(l=>[l.area_id!,l.area_name??"Raum"])).entries()].sort((a,b)=>a[1].localeCompare(b[1],"de"));
    return html`<section aria-label="Lichtstimmung gestalten">
      <h3>Lichtstimmung gestalten</h3><p>Wähle die Leuchten und gestalte ihr Licht. Alle Änderungen bleiben zunächst ein Entwurf – keine Leuchte wird dadurch geschaltet.</p>
      <label>Gespeicherter Entwurf<select aria-label="Gespeicherter Entwurf" .value=${this.selectedId} ?disabled=${this.disabled||this.dirty} @change=${(e:Event)=>this.load((e.target as HTMLSelectElement).value)}><option value="">Neuer Entwurf</option>${(this.library?.scene_drafts??[]).map(x=>html`<option value=${x.id}>${x.name}</option>`)}</select></label>
      ${!d?html`<h4>1. Namen und Leuchten wählen</h4>
        <label>Name der neuen Lichtstimmung<input aria-label="Name der neuen Lichtstimmung" .value=${this.authorName} ?disabled=${this.disabled} @input=${(e:Event)=>this.authorName=(e.target as HTMLInputElement).value}></label>
        <div class="designer-author-filter"><label>Raum <select aria-label="Szenenleuchten nach Raum filtern" .value=${this.authorArea} @change=${(e:Event)=>this.authorArea=(e.target as HTMLSelectElement).value}><option value="">Alle Räume</option>${rooms.map(([id,name])=>html`<option value=${id}>${name}</option>`)}</select></label>
        <label>Leuchten suchen <input type="search" aria-label="Szenenleuchten suchen" placeholder="Name oder Raum" .value=${this.authorSearch} @input=${(e:Event)=>this.authorSearch=(e.target as HTMLInputElement).value}></label>
        <button ?disabled=${this.disabled||!this.visibleAuthors.length} @click=${()=>this.selectVisibleAuthors()}>Sichtbare Leuchten auswählen (${this.visibleAuthors.length})</button></div>
        <div class="designer-options">${this.visibleAuthors.map(l=>html`<label><input type="checkbox" aria-label=${"Leuchte auswählen: "+(this.lights.filter(x=>x.name===l.name).length>1?l.name+" ("+l.entity_id+")":l.name)} .checked=${this.authorSelection.some(b=>b.id===l.id&&b.entity_id===l.entity_id)} ?disabled=${this.disabled} @change=${(e:Event)=>this.selectAuthor(l,(e.target as HTMLInputElement).checked)}>${this.lights.filter(x=>x.name===l.name).length>1?l.name+" ("+l.entity_id+")":l.name}${this.physical&&!this.enrolled.includes(l.id)?html` <small>· noch nicht eingerichtet</small>`:nothing}</label>`)}</div>
        <p>${this.authorSelection.length} Leuchten ausgewählt · ${this.visibleAuthors.length} von ${this.authorCandidates.length} sichtbar. Auch ausgeblendete Auswahlen bleiben erhalten.</p>${this.authorSelection.some(b=>!this.authorCandidates.some(l=>l.id===b.id&&l.entity_id===b.entity_id))?html`<p role="alert">Eine Auswahl ist nicht mehr eindeutig. Leuchten erneut auswählen.</p>`:nothing}<button ?disabled=${this.disabled||!this.authorSelection.length} @click=${()=>this.authorSelection=[]}>Auswahl zurücksetzen</button><button class="primary designer-main" ?disabled=${!this.authorValid} @click=${()=>this.createDraft()}>Entwurf gestalten</button>`:nothing}
      ${d?html`<h4>2. Licht einstellen</h4>
        <label>Stimmung<select aria-label="Stimmung im Entwurf" .value=${this.sceneKey} ?disabled=${locked} @change=${(e:Event)=>{this.sceneKey=(e.target as HTMLSelectElement).value;this.bulkSelection=[];this.bulkSource="";this.clearReview();}}>${d.scenes.map(x=>html`<option value=${x.key}>${x.name}</option>`)}</select></label>
        ${!this.current?html`<p role="alert">Die Bibliothek oder Verbindung hat sich geändert. Lade den Entwurf erneut, bevor du weiterarbeitest.</p>`:nothing}
        ${s?html`<label>Name der Stimmung<input aria-label="Name der Stimmung" .value=${s.name} ?disabled=${locked} @input=${(e:Event)=>this.edit(x=>x.scenes.find(y=>y.key===this.sceneKey)!.name=(e.target as HTMLInputElement).value)}></label>
          <div class="designer-summary"><span>${d.devices.filter(x=>s.targets[x.key]?.state==="on").length} mit Licht</span><span>${d.devices.filter(x=>s.targets[x.key]?.state==="off").length} aus</span><span>${d.devices.filter(x=>s.targets[x.key]===null).length} unverändert</span></div>
          <p>Bei einem neuen Farb- oder Weißlichtmodus beginnen die Zielwerte mit Weiß bzw. 2700 K und 50 %, sofern keine Helligkeit übernommen werden kann. Farbfelder sind keine Messung des realen Lichts.</p>
          ${this.renderGuidedBatch(d,s,locked)}
          <div class="designer-grid">${d.devices.map(device=>this.renderGuidedCard(device,s,locked))}</div>
          <div class="actions"><button ?disabled=${locked||!this.undoStack.length} @click=${()=>this.history(false)}>Rückgängig</button><button ?disabled=${locked||!this.redoStack.length} @click=${()=>this.history(true)}>Wiederholen</button></div>
          <h4>3. Prüfen und speichern</h4><p>Speichern legt nur einen lokalen Entwurf an. Die vorhandenen HA-Szenen und Lampen bleiben unverändert.</p>
          <button class="designer-main" ?disabled=${locked||!this.valid} @click=${()=>this.requestReview()}>Lichtstimmung prüfen</button>
          <button class="primary designer-main" ?disabled=${locked||!this.valid||!this.dirty} @click=${()=>this.save(false,true)}>Speichern und prüfen</button>
          <button ?disabled=${locked||!this.valid||!this.dirty} @click=${()=>this.save()}>Entwurf speichern</button>
          <h4>4. Zur Wiedergabe bereitstellen</h4><p>Speichern und prüfen erledigt beide Schritte. Bereitstellen bleibt eine separate Aktion. Aus bleibt Aus; unveränderte Leuchten erhalten keinen Befehl. Beim Beenden wird das ursprüngliche Licht wiederhergestellt.</p>
          ${this.linkedScenes.length===1?html`<p>Bereits bereitgestellt: <strong>${this.linkedScenes[0].name}</strong> · Revision ${this.linkedScenes[0].revision}. Aktualisieren ersetzt nur die gespeicherten Zielwerte dieser Wiedergabe, nicht ihre HA-ID. Beende eine laufende Wiedergabe zuerst.</p>`:this.linkedScenes.length>1?html`<p role="alert">Mehrere zugehörige Wiedergaben. Keine eindeutige Aktualisierung möglich.</p>`:html`<p>Bereitstellen erzeugt eine eigenständige Lichtstimmung.</p>`}
          <button class="primary designer-main" ?disabled=${locked||!this.publishReady} @click=${()=>this.publish()}>${this.linkedScenes.length===1?"Bereitgestellte Lichtstimmung aktualisieren":"Lichtstimmung bereitstellen"}</button>${r&&!r.publish_ready?html`<p>Bereitstellen noch nicht möglich: Prüfe die Zielwerte, Zuordnungen und eingerichteten Leuchten.</p>`:nothing}
          ${r?html`<p role="status">${r.complete?"Vollständiger berechneter Vorschlag.":"Vorschlag nicht vollständig – Details prüfen."} Keine Geräteabnahme.</p><button ?disabled=${locked||!this.seedTargets} @click=${()=>this.stage("layered")}>Nur eingeschaltete Leuchten im Effekteditor vorbereiten</button><p>Ausgeschaltete und unveränderte Leuchten bleiben im Entwurf. Sie werden bei dieser Übernahme nicht gesteuert.</p>`:nothing}
        `:nothing}
        <details><summary>Entwurf verlassen oder neu laden</summary><p>Nicht gespeicherte Änderungen gehen dabei verloren.</p><button ?disabled=${this.disabled} @click=${()=>this.load(this.selectedId)}>Änderungen verwerfen / neu laden</button><button ?disabled=${this.disabled||this.dirty} @click=${()=>this.load("")}>Neuen Entwurf beginnen</button></details>`:nothing}
      ${this.message?html`<p role="status">${({"New inactive scene prepared — all goals unchanged; save explicitly.":"Entwurf vorbereitet. Alle Leuchten zunächst unverändert.","Inactive draft saved.":"Entwurf lokal gespeichert.","Draft reviewed — no lamp or scene changed.":"Entwurf geprüft. Keine Leuchte oder HA-Szene verändert.","Inactive draft prepared — originals retained; save explicitly.":"Entwurf vorbereitet. Originalwerte bleiben erhalten.","Selected goals edited — review and save explicitly.":"Ausgewählte Zielwerte geändert. Prüfe und speichere den Entwurf."} as Record<string,string>)[this.message]??this.message}</p>`:nothing}
      <details><summary>Erweiterte Szenenwerkzeuge, Import und Zuordnung</summary>${this.renderExpert()}</details>
    </section>`;
  }
  render(){return this.guided&&!this.privateReference?this.renderGuided():this.renderExpert();}
  private renderExpert(){
    const d=this.draft,s=this.scene,r=this.currentReview,locked=this.disabled||!this.current;
    return html`<details><summary>Private scene draft workspace</summary>
      <p>Prepare a review-only handoff JSON or an already prepared unbound scene matrix. Only scene evidence is imported; no geometry, calibration measurements, safety limits, HA scene changes or device commands are inferred. Bind each source light explicitly; unresolved rows can be saved but not controlled.</p>
      <label>Saved inactive draft<select aria-label="Saved inactive draft" .value=${this.selectedId} ?disabled=${this.disabled||this.dirty} @change=${(e:Event)=>this.load((e.target as HTMLSelectElement).value)}><option value="">New draft</option>${(this.library?.scene_drafts??[]).map(x=>html`<option value=${x.id}>${x.name}</option>`)}</select></label>
      ${!this.privateReference?html`<details><summary>Create a new static scene</summary>
        <p>Choose exact registry lights. No current state is captured or assumed; all goals begin unchanged.</p>
        <label>New static scene name<input aria-label="New static scene name" .value=${this.authorName} ?disabled=${this.disabled||this.dirty} @input=${(e:Event)=>this.authorName=(e.target as HTMLInputElement).value}></label>
        ${this.authorCandidates.map(l=>html`<label class="identity"><input type="checkbox" aria-label=${"Add "+l.entity_id+" to new scene"} .checked=${this.authorSelection.some(b=>b.id===l.id&&b.entity_id===l.entity_id)} ?disabled=${this.disabled||this.dirty} @change=${(e:Event)=>this.selectAuthor(l,(e.target as HTMLInputElement).checked)}> ${l.name} · ${l.entity_id}</label>`)}
        <p>${this.authorSelection.length} selected. Stale selections must be cleared or selected again.</p>
        <button ?disabled=${this.disabled||!this.authorSelection.length} @click=${()=>this.authorSelection=[]}>Clear new scene selection</button>
        <button ?disabled=${!this.authorValid} @click=${()=>this.createDraft()}>Prepare new static scene</button>
      </details>`:nothing}
      <label>Private handoff JSON<input aria-label="Private handoff JSON" type="file" accept=".json,application/json" ?disabled=${this.disabled||this.dirty} @change=${(e:Event)=>void this.readFile(e)}></label>
      <label>New draft name<input aria-label="New draft name" .value=${this.importName} ?disabled=${this.disabled||this.dirty} @input=${(e:Event)=>this.importName=(e.target as HTMLInputElement).value}></label>
      <button ?disabled=${this.disabled||this.dirty||!this.sourceText||!this.importName.trim()} @click=${()=>this.prepare()}>Prepare private scene draft</button>
      ${this.message?html`<p role="status">${this.message}</p>`:nothing}
      ${d?html`<p>${d.devices.length} source lights · ${d.scenes.length} scenes · ${d.devices.length*d.scenes.length} cells · ${d.devices.filter(x=>!x.binding).length} unresolved identities</p>
        ${!this.current?html`<p role="alert">Library or engine changed — reload before saving or reviewing.</p>`:nothing}
        ${this.privateReference?html`<p>Original private reference targets. Registry bindings in this workspace are synthetic, not HA identities.</p><button ?disabled=${locked||!d.devices.some(x=>!x.binding)} @click=${()=>this.bindReference()}>Match exact synthetic reference identities</button>`:nothing}
        ${!this.privateReference?html`<button ?disabled=${locked||!d.devices.some(x=>!x.binding||!this.bindingValid(x))} @click=${()=>this.bindRegistry()}>Stage exact HA registry matches</button><p>Uses a known stable registry ID first, otherwise an exact entity ID. Never guesses names, reassigns a missing stable ID, or saves automatically.</p>`:nothing}
        ${d.source_schema==="lightcadence-authored-scene.v1"?html`<p>New authored scene — no imported original or physical A/B baseline.</p>`:nothing}
        <label>Draft name<input aria-label="Draft name" .value=${d.name} ?disabled=${locked} @input=${(e:Event)=>this.edit(x=>x.name=(e.target as HTMLInputElement).value)}></label>
        <label>Draft scene<select aria-label="Draft scene" .value=${this.sceneKey} ?disabled=${locked} @change=${(e:Event)=>{this.sceneKey=(e.target as HTMLSelectElement).value;this.bulkSelection=[];this.bulkSource="";this.clearReview();}}>${d.scenes.map(x=>html`<option value=${x.key}>${x.name}</option>`)}</select></label>
        ${s?html`<label>Draft scene name<input aria-label="Draft scene name" .value=${s.name} ?disabled=${locked} @input=${(e:Event)=>this.edit(x=>x.scenes.find(y=>y.key===this.sceneKey)!.name=(e.target as HTMLInputElement).value)}></label>
          <div class="actions"><button ?disabled=${locked||!this.valid} @click=${()=>this.requestReview()}>Review edited scene targets</button>
          <button ?disabled=${locked||!this.valid||!this.dirty} @click=${()=>this.save()}>Save inactive scene draft</button>
          <button ?disabled=${locked||!this.undoStack.length} @click=${()=>this.history(false)}>Undo draft edit</button>
          <button ?disabled=${locked||!this.redoStack.length} @click=${()=>this.history(true)}>Redo draft edit</button>
          <button ?disabled=${locked||!d.devices.some(x=>this.changed(s,x.key))} @click=${()=>this.restoreScene()}>Restore all original targets in this scene</button>
          <button ?disabled=${this.disabled} @click=${()=>this.load(this.selectedId)}>Discard draft edits / reload</button>
          <button ?disabled=${locked||this.dirty||!this.selectedId} @click=${()=>this.save(true)}>Delete inactive draft</button></div>
          ${r?html`<p role="status">${r.complete?"Complete native proposal":"Incomplete or nominal-only proposal"} — hardware not qualified. Inspect original and edited targets on the saved floor.</p><p role="status">${r.comparison_ready?"Both A/B sides compatible with declared native limits — no comparison started.":"Physical A/B not established — inspect per-light reasons. Visual floor comparison remains read-only."}</p>`:nothing}
          ${r&&this.physical&&!this.privateReference?html`<p>Start a real comparison only when both sides are compatible. A = original raw intent; B = edited goal with the active calibration applied once. Stop restores captured states. No HA scene is written. Do not start until the lamps are ready for a hardware test.</p>
            ${Object.values(r.targets).some(t=>t.ab_status==="ready"&&t.original?.state==="off")?
              html`<button ?disabled=${locked||!this.abReady} @click=${()=>this.startAB(true)}>Start draft A/B including explicit OFF targets</button>`:
              html`<button ?disabled=${locked||!this.abReady} @click=${()=>this.startAB(false)}>Start draft A/B (ON targets)</button>`}`:nothing}
          ${r?html`<p>Prepare a separate effect using reviewed nominal ON goals only. OFF and unchanged targets remain in the original draft and are not included in the show. No calibrated command is copied back into the renderer.</p><button ?disabled=${locked||!this.seedTargets} @click=${()=>this.stage("layered")}>Replace effect editor with ON goals</button><button ?disabled=${locked||!this.seedTargets} @click=${()=>this.stage("timeline")}>Replace timeline with ON goals</button>`:nothing}
          ${r?.nominal_entities&&!this.privateReference?html`<details><summary>Read-only scene proposal</summary>
            <p>Nominal targets, before calibration. Explicit OFF is retained; unchanged lights are omitted. No scene is saved or activated.</p>
            <label>Nominal scene entities JSON<textarea aria-label="Nominal scene entities JSON" readonly rows="8" .value=${JSON.stringify(r.nominal_entities,null,2)}></textarea></label>
            ${r.native_entities&&this.physical?html`<p>Calibrated/native proposal, based on the current reviewed profiles. No hardware verification.</p>
              <label>Calibrated scene entities JSON<textarea aria-label="Calibrated scene entities JSON" readonly rows="8" .value=${JSON.stringify(r.native_entities,null,2)}></textarea></label>`:html`<p>No complete calibrated/native proposal available.</p>`}
          </details>`:nothing}
          <details><summary>Batch edit selected lights</summary>
            <p>Explicitly select lights below; edits affect only those selected, including any hidden by the filter. No commands are sent. Copy only an existing goal, never invent a value.</p>
            <p>${this.bulkSelection.length} lights selected.</p>
            <label>Copy goal from<select aria-label="Copy goal from" .value=${this.bulkSource} ?disabled=${locked} @change=${(e:Event)=>this.bulkSource=(e.target as HTMLSelectElement).value}><option value="">Select source goal</option>${d.devices.map(x=>html`<option value=${x.key}>${x.entity_id} · ${format(s.targets[x.key])}</option>`)}</select></label>
            <div class="actions"><button ?disabled=${locked||!this.bulkSelection.length||!this.bulkCopyValid} @click=${()=>this.bulkApply("copy")}>Copy goal to selected lights</button>
            <button ?disabled=${locked||!this.bulkSelection.length} @click=${()=>this.bulkApply("off")}>Set selected lights OFF</button>
            <button ?disabled=${locked||!this.bulkSelection.length} @click=${()=>this.bulkApply("unchanged")}>Leave selected lights unchanged</button>
            <button ?disabled=${locked||!this.bulkSelection.length} @click=${()=>this.bulkSelection=[]}>Clear batch selection</button></div>
          </details>
          <label>Show scene lights<select aria-label="Show scene lights" .value=${this.deviceFilter} @change=${(e:Event)=>this.deviceFilter=(e.target as HTMLSelectElement).value}><option value="all">All lights</option><option value="changed">Changed targets</option><option value="unresolved">Unresolved or stale bindings</option></select></label>
          <p role="status">${this.visibleDevices(d,s).length} of ${d.devices.length} lights shown · ${d.devices.filter(x=>this.changed(s,x.key)).length} edited targets. Review and save always include the full matrix.</p>
          ${this.visibleDevices(d,s).map(device=>{const t=s.targets[device.key],m=mode(t),result=r?.targets[device.key];return html`<article><h3 class="identity">${device.entity_id}</h3>
            <label><input type="checkbox" aria-label=${device.key+" select for batch edit"} .checked=${this.bulkSelection.includes(device.key)} ?disabled=${locked} @change=${(e:Event)=>this.selectBulk(device.key,(e.target as HTMLInputElement).checked)}> Select for batch edit</label>
            ${device.related_entity_ids.length?html`<p>Related, not separately controlled: ${device.related_entity_ids.join(", ")}</p>`:nothing}
            <label>Registry binding<select aria-label=${device.key+" registry binding"} .value=${device.binding?.id??""} ?disabled=${locked} @change=${(e:Event)=>this.bind(device,(e.target as HTMLSelectElement).value)}><option value="">Unresolved — no physical target</option>
              ${device.binding&&!this.bindingValid(device)?html`<option value=${device.binding.id}>Stale binding — select again or clear</option>`:nothing}${this.options(device).map(l=>html`<option value=${l.id}>${l.entity_id} · ${l.name}${l.available?"":" (unavailable)"}</option>`)}</select></label>
            ${device.source_registry_id?html`<small>Source registry identity: ${device.source_registry_id}</small>`:nothing}
            <div class="row"><div><strong>${d.source_schema==="lightcadence-authored-scene.v1"?"Imported original (none)":"Original"}</strong><p>${d.source_schema==="lightcadence-authored-scene.v1"?"No reference":format(s.original[device.key])}</p></div><div><strong>Edited goal</strong><p>${format(t)}</p></div></div>
            <label>Target mode<select aria-label=${device.key+" target mode"} .value=${m} ?disabled=${locked} @change=${(e:Event)=>this.setMode(device.key,t,(e.target as HTMLSelectElement).value)}>${["unchanged","off","rgb","hs","color_temp"].map(x=>html`<option value=${x}>${x}</option>`)}</select></label>
            ${t?.state==="on"?html`<div class="numbers">${this.field(device.key,t,"brightness","Brightness (1–255)",1,255,1)}${m==="rgb"?["Red","Green","Blue"].map((x,i)=>this.field(device.key,t,"rgb_color",x,0,255,1,i)):m==="hs"?[this.field(device.key,t,"hs_color","Hue",0,360,.1,0),this.field(device.key,t,"hs_color","Saturation",0,100,.1,1)]:this.field(device.key,t,"color_temp_kelvin","Kelvin",1700,6500,1)}</div>`:nothing}
            <button ?disabled=${locked} @click=${()=>this.setTarget(device.key,clone(s.original[device.key]))}>Restore original target</button>
            ${this.physical&&device.binding&&this.enrolled.includes(device.binding.id)?html`<button ?disabled=${locked||!this.bindingValid(device)} @click=${()=>this.dispatchEvent(new CustomEvent("scene-draft-calibration",{detail:{device:device.binding!.id,instance:this.instanceId,revision:this.baseRevision},bubbles:true,composed:true}))}>Prepare lamp for calibration</button>${this.sceneCalibrationGoal(device)?html`<button @click=${()=>this.stageSceneGoal(device)}>Prepare reviewed goal for calibration</button>`:nothing}`:nothing}
            ${result?html`<p>Review: ${result.status}${result.reason?" — "+result.reason:""}${result.profile?" · "+result.profile.name:""}</p><p>A/B: ${result.ab_status??"not assessed"}${result.ab_reason?" — "+result.ab_reason:""}</p><p>Calibrated/native: ${format(result.ha)}</p>`:nothing}
          </article>`;})}`:nothing}
      `:nothing}
    </details>`;
  }
}
if (!customElements.get("lightcadence-scene-drafts")) customElements.define("lightcadence-scene-drafts",LightCadenceSceneDrafts);
