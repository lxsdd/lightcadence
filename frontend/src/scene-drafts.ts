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
type Light={id:string;entity_id:string;name:string;available:boolean};
type Library={revision:number;fault:boolean;scene_drafts?:DraftRow[]};
type Nominal={red:number;green:number;blue:number;brightness:number;kelvin?:number};
export type DraftSeed={instance:string;revision:number;name:string;mode:"layered"|"timeline";targets:{id:string;entity_id:string;nominal:Nominal}[]};
type ReviewRow={nominal?:Nominal|null;original:Target;goal:Target;device_id:string|null;status:string;reason?:string;ha?:Record<string,unknown>;profile?:{name:string;scope:string;revision:number}|null;comparison_blocked?:string|null;ab_status?:string;ab_reason?:string};
export type DraftReview={instance_id:string;revision:number;scene_key:string;name:string;targets:Record<string,ReviewRow>;complete:boolean;comparison_ready?:boolean;fingerprint?:string;nominal_entities?:Record<string,Record<string,unknown>>|null;native_entities?:Record<string,Record<string,unknown>>|null;hardware_qualified:false};
type Fence={instance_id:string;revision:number};
export type SceneDraftCommand=Fence&(
 {op:"scene_draft_prepare";document:Record<string,unknown>;name:string}|
 {op:"scene_draft_create";bindings:Binding[];name:string}|
 {op:"scene_draft_review";value:DraftValue;scene_key:string}|
 {op:"scene_draft_ab_start";value:DraftValue;scene_key:string;fingerprint:string;request_id:string;include_off:boolean}|
 {op:"library_save"|"library_delete";kind:"scene_drafts";id:string|null;value:DraftValue|null});
type Result={instance_id:string;library?:Library;prepared_scene_draft?:DraftValue;scene_draft_review?:DraftReview};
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
  `];
  static properties={library:{attribute:false},lights:{attribute:false},enrolled:{attribute:false},instanceId:{type:String},physical:{type:Boolean},privateReference:{type:Boolean},disabled:{type:Boolean},
    draft:{state:true},selectedId:{state:true},sceneKey:{state:true},baseRevision:{state:true},baseInstance:{state:true},
    dirty:{state:true},importName:{state:true},sourceText:{state:true},message:{state:true},review:{state:true},deviceFilter:{state:true},authorName:{state:true},authorSelection:{state:true},bulkSelection:{state:true},bulkSource:{state:true}};
  declare library?:Library;declare lights:Light[];declare enrolled:string[];declare instanceId:string;declare physical:boolean;declare privateReference:boolean;declare disabled:boolean;
  declare draft?:DraftValue;declare selectedId:string;declare sceneKey:string;declare baseRevision:number;declare baseInstance:string;
  declare dirty:boolean;declare importName:string;declare sourceText:string;declare message:string;declare review?:DraftReview;
  declare deviceFilter:string;
  declare authorName:string;declare authorSelection:Binding[];declare bulkSelection:string[];declare bulkSource:string;
  private fileGeneration=0;
  private undoStack:HistoryEntry[]=[];
  private redoStack:HistoryEntry[]=[];
  private cleanValue?:DraftValue;
  constructor(){super();this.lights=[];this.enrolled=[];this.instanceId="";this.physical=false;this.privateReference=false;this.disabled=true;this.selectedId="";this.sceneKey="";
    this.baseRevision=-1;this.baseInstance="";this.dirty=false;this.importName="Imported scene matrix";this.sourceText="";this.message="";this.deviceFilter="all";this.authorName="";this.authorSelection=[];this.bulkSelection=[];this.bulkSource="";}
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
    this.fileGeneration++;this.sourceText="";this.selectedId=id;const row=this.library?.scene_drafts?.find(d=>d.id===id);
    this.draft=row?asValue(row):undefined;this.sceneKey=this.draft?.scenes[0]?.key??"";this.baseRevision=this.library?.revision??-1;this.baseInstance=this.instanceId;
    this.resetHistory(!!row);this.deviceFilter="all";this.bulkSelection=[];this.bulkSource="";this.message="";this.clearReview();
  }
  private async readFile(e:Event){
    const file=(e.target as HTMLInputElement).files?.[0],seq=++this.fileGeneration;if(!file)return;
    try{const source=await file.text();if(seq===this.fileGeneration&&!this.disabled&&!this.dirty){this.sourceText=source;this.message="Private source loaded locally — prepare to validate.";}}
    catch{if(seq===this.fileGeneration)this.message="Cannot read local source file.";}
  }
  private emit(command:SceneDraftCommand){this.dispatchEvent(new CustomEvent("scene-draft-command",{detail:command,bubbles:true,composed:true}));}
  private get authorValid(){
    return !this.disabled&&!this.dirty&&!!this.library&&!this.library.fault&&!!this.authorName.trim()&&
      !!this.authorSelection.length&&this.authorSelection.every(b=>this.lights.some(l=>l.id===b.id&&l.entity_id===b.entity_id));
  }
  private selectAuthor(light:Light,checked:boolean){
    if(this.disabled||this.dirty)return;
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
  private bulkApply(action:"copy"|"off"|"unchanged"){
    if(this.disabled||!this.current||!this.scene||!this.bulkSelection.length||action==="copy"&&!this.bulkCopyValid)return;
    const value=action==="copy"?clone(this.scene.targets[this.bulkSource]):action==="off"?{state:"off"}:null;
    const keys=new Set(this.bulkSelection);
    this.edit(d=>{const s=d.scenes.find(x=>x.key===this.sceneKey);if(s)for(const key of Object.keys(s.targets))if(keys.has(key))s.targets[key]=clone(value);});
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
  private save(remove=false){
    if(this.disabled||!this.current||!this.draft||(!remove&&!this.valid)||remove&&(!this.selectedId||this.dirty))return;
    this.emit({op:remove?"library_delete":"library_save",kind:"scene_drafts",id:this.selectedId||null,revision:this.baseRevision,
      instance_id:this.instanceId,value:remove?null:asValue(this.draft)});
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
    }else if(command.op==="library_save"){
      const row=command.id?state.library.scene_drafts?.find(d=>d.id===command.id):state.library.scene_drafts?.at(-1);
      if(!row)return;
      this.selectedId=row.id;this.draft=asValue(row);this.sceneKey=this.draft.scenes.some(s=>s.key===this.sceneKey)?this.sceneKey:this.draft.scenes[0]?.key??"";
      this.baseRevision=state.library.revision;this.baseInstance=state.instance_id;this.resetHistory(true);this.clearReview();this.message="Inactive draft saved.";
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
  render(){
    const d=this.draft,s=this.scene,r=this.currentReview,locked=this.disabled||!this.current;
    return html`<details><summary>Private scene draft workspace</summary>
      <p>Prepare a review-only handoff JSON or an already prepared unbound scene matrix. Only scene evidence is imported; no geometry, calibration measurements, safety limits, HA scene changes or device commands are inferred. Bind each source light explicitly; unresolved rows can be saved but not controlled.</p>
      <label>Saved inactive draft<select aria-label="Saved inactive draft" .value=${this.selectedId} ?disabled=${this.disabled||this.dirty} @change=${(e:Event)=>this.load((e.target as HTMLSelectElement).value)}><option value="">New draft</option>${(this.library?.scene_drafts??[]).map(x=>html`<option value=${x.id}>${x.name}</option>`)}</select></label>
      ${!this.privateReference?html`<details><summary>Create a new static scene</summary>
        <p>Choose exact registry lights. No current state is captured or assumed; all goals begin unchanged.</p>
        <label>New static scene name<input aria-label="New static scene name" .value=${this.authorName} ?disabled=${this.disabled||this.dirty} @input=${(e:Event)=>this.authorName=(e.target as HTMLInputElement).value}></label>
        ${this.lights.map(l=>html`<label class="identity"><input type="checkbox" aria-label=${"Add "+l.entity_id+" to new scene"} .checked=${this.authorSelection.some(b=>b.id===l.id&&b.entity_id===l.entity_id)} ?disabled=${this.disabled||this.dirty} @change=${(e:Event)=>this.selectAuthor(l,(e.target as HTMLInputElement).checked)}> ${l.name} · ${l.entity_id}</label>`)}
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
customElements.define("lightcadence-scene-drafts",LightCadenceSceneDrafts);
