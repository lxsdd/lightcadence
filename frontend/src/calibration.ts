import {LitElement, html, css} from "lit";
import {whiteTone,whiteTones,whiteSwatch} from "./white-light";
type Binding={model:string;firmware:string;transport:string;device_id?:string};
type Point={goal:number[];command:number[]};
type Level={goal:number;command:number};
type WhitePoint={goal:number;command:number|number[]};
type CtRange={kelvin_min:number;kelvin_max:number;brightness_min:number;brightness_max:number};
type GuideStep={kind:"colour"|"white"|"brightness";label:string;goal:string|number;level:number;recorded:boolean};
const colourGoals=[["Neutral RGB white","#ffffff"],["Warm RGB","#ffb070"],["Cool RGB","#80b0ff"],["Red","#ff4040"],["Green","#40ff80"],["Blue","#4040ff"]] as const;
const rangeKeys=["kelvin_min","kelvin_max","brightness_min","brightness_max"] as const;
export type CalibrationRow={id:string;name:string;selector:Binding;points:Point[];brightness:Level[];minimum:number;revision:number;white_points?:WhitePoint[];excluded_ct?:CtRange[]};
type Raw=({rgb:number[]}|{kelvin:number})&{brightness:number};
type Source={id:string;revision:number};
type ProfileValue=Omit<CalibrationRow,"id"|"revision">;
export type CalibrationDraft={id:string;revision:number;name:string;reference:string;device:string;reference_binding:Binding;profile:ProfileValue;targets:Record<string,Raw>;source:Source|null};
const sameBinding=(a:Binding|undefined,b:Binding|undefined)=>!!a&&!!b&&a.model===b.model&&a.firmware===b.firmware&&a.transport===b.transport;
type Target={red:number;green:number;blue:number;brightness:number;kelvin?:number};
export type CalibrationSelection={device:string;entity?:string;from?:"devices";instance:string;revision:number;sceneGoal?:{name:string;entity_id:string;nominal:Target}};
export function validCalibrationGoal(t:Target|null|undefined):t is Target{
  return !!t&&[t.red,t.green,t.blue,t.brightness].every(v=>Number.isFinite(v)&&v>=0&&v<=1)
    &&t.brightness>=.01&&(t.kelvin===undefined?Math.max(t.red,t.green,t.blue)>0:
      Number.isInteger(t.kelvin)&&t.kelvin>=1700&&t.kelvin<=6500&&t.red===1&&t.green===1&&t.blue===1);
}
type Comparison={reference:string|null;variant?:"A"|"B";targets:Record<string,Target>};
type Session={id:string;phase:string;revision:number;generation?:number;devices:string[];detached?:string[];comparison?:Comparison};
export type TransportStatus={session_id:string;generation:number;outcome:string;sequence?:number|null};
type Snap={tuya_static_readback?:Record<string,{session_id:string;generation:number;readback_generation?:number;outcome:string}>;recovery_journal_fault?:boolean;recovery_required?:{device_id:string;binding_matches:boolean}[];maintenance_holds?:{device_id:string;binding_matches:boolean}[];simulation_only?:boolean;calibration_coverage?:Coverage;transport_status?:Record<string,TransportStatus>;instance_id:string;calibration_bindings?:Record<string,Binding>;sessions:Session[];library?:{revision:number;calibrations?:CalibrationRow[];calibration_drafts?:CalibrationDraft[];fault:boolean;persistent:boolean}};
type Lamp={id:string;name:string;available?:boolean;entity_id?:string;transport?:{kind?:string;white_kelvin?:number;ct_min_kelvin?:number;ct_max_kelvin?:number}|null};
export type Projection={instance_id:string;revision:number;targets:Record<string,{ha:Record<string,unknown>;native:Record<string,unknown>;corrected?:Target}>};
export type Coverage={revision:number;fault:boolean;devices:Record<string,{profile:{name:string;scope:string;revision:number}|null;related:boolean;rgb_capable:boolean;native_white:boolean;rgb_anchors:number;brightness_anchors:number;white_goals_kelvin:number[];missing_rgb_goals:number[][];missing_brightness_pct:number[];model_exclusions:number;device_exclusions:number;compatible_drafts:number;incompatible_drafts:number}>;unmatched_profiles:{id:string;name:string}[];missing_device_drafts:number};
export type CalibrationCommand=
  {op:"stop";instance_id:string;session_id:string;revision:number}|
  {op:"calibration_project";instance_id:string;revision:number;devices:string[];targets:Record<string,Raw>}|
  {op:"calibration_start";request_id:string;instance_id:string;devices:string[];reference:string;targets:Record<string,Raw>}|
  {op:"calibration_adjust";instance_id:string;session_id:string;revision:number;targets:Record<string,Raw>}|
  {op:"library_save"|"library_delete";kind:"calibrations"|"calibration_drafts";instance_id:string;revision:number;id:string|null;value:Record<string,unknown>|null};
const hex=(rgb:number[])=>"#"+rgb.map(v=>v.toString(16).padStart(2,"0")).join("");
const rgb=(value:string)=>[1,3,5].map(i=>parseInt(value.slice(i,i+2),16));
const toHex=(t:Target)=>hex([t.red,t.green,t.blue].map(v=>Math.round(255*(v<=.0031308?12.92*v:1.055*v**(1/2.4)-.055))));
class CalibrationAssistant extends LitElement {
  static properties={german:{type:Boolean},floorSelection:{attribute:false},lights:{attribute:false},snapshot:{attribute:false},projection:{attribute:false},disabled:{type:Boolean},stopDisabled:{type:Boolean},reference:{state:true},device:{state:true},goal:{state:true},command:{state:true},level:{state:true},outLevel:{state:true},points:{state:true},curve:{state:true},minimum:{state:true},title:{state:true},model:{state:true},selected:{state:true},draftRevision:{state:true},draftInstance:{state:true},projectionGoal:{state:true},whiteMode:{state:true},goalKelvin:{state:true},outKelvin:{state:true},whitePoints:{state:true},excludedCt:{state:true},checkpoint:{state:true},source:{state:true},measurementReference:{state:true},guidedStep:{state:true},resetConfirmed:{state:true}};
  declare german:boolean;
  private tr(de:string,en:string){return this.german?de:en;}
  declare floorSelection?:CalibrationSelection;
  declare lights:Lamp[];declare snapshot?:Snap;declare projection?:Projection;declare disabled:boolean;declare stopDisabled:boolean;
  declare reference:string;declare device:string;declare goal:string;declare command:string;declare level:number;declare outLevel:number;declare points:Point[];declare curve:Level[];declare minimum:number;declare title:string;declare model:boolean;declare selected:string;declare draftRevision:number;declare draftInstance:string;declare projectionGoal:string;declare whiteMode:boolean;declare goalKelvin:number;declare outKelvin:number;declare whitePoints:WhitePoint[];declare excludedCt:CtRange[];declare checkpoint:string;declare source:Source|null;declare measurementReference:{id:string;binding:Binding}|null;
  declare guidedStep:GuideStep|null;declare resetConfirmed:boolean;
  constructor(){super();this.german=false;this.lights=[];this.disabled=false;this.stopDisabled=false;this.reference="";this.device="";this.goal="#ffffff";this.command="#ffffff";this.level=50;this.outLevel=50;this.points=[];this.curve=[];this.minimum=1;this.title="";this.model=false;this.selected="";this.draftRevision=-1;this.draftInstance="";this.projectionGoal="";this.whiteMode=false;this.goalKelvin=3000;this.outKelvin=3000;this.whitePoints=[];this.excludedCt=[];this.checkpoint="";this.source=null;this.measurementReference=null;this.guidedStep=null;this.resetConfirmed=false;}
  private get stagedFloorLamp(){const p=this.floorSelection,s=this.snapshot;return p&&p.instance===s?.instance_id&&p.revision===s?.library?.revision&&!s?.library?.fault&&s?.calibration_bindings?.[p.device]&&!s?.calibration_coverage?.devices[p.device]?.related?this.lights.find(l=>l.id===p.device&&l.available!==false&&(!p.entity||p.entity===l.entity_id)):undefined;}
  private useFloorLamp(){const l=this.stagedFloorLamp;if(!l||this.disabled||this.active||(this.german&&(this.pairBlocked||this.hasAnchors))||l.id===this.device||(!this.whiteMode&&l.transport?.white_kelvin!==undefined))return;if(this.reference===l.id)this.reference="";this.choose(l.id);this.dispatchEvent(new CustomEvent("calibration-selection-consumed",{detail:this.floorSelection,bubbles:true,composed:true}));}
  private get stagedSceneGoal(){
    const goal=this.floorSelection?.sceneGoal,l=this.stagedFloorLamp;
    return l&&goal&&l.entity_id===goal.entity_id&&validCalibrationGoal(goal.nominal)?goal:undefined;
  }
  private get canUseSceneGoal(){
    const goal=this.stagedSceneGoal,l=this.stagedFloorLamp;
    return !!goal&&!!l&&!this.disabled&&!this.active&&!(this.german&&this.pairBlocked)&&
      (goal.nominal.kelvin!==undefined||l.transport?.white_kelvin===undefined)&&!(this.german&&this.hasAnchors&&l.id!==this.device);
  }
  private useSceneGoal(){
    const goal=this.stagedSceneGoal,l=this.stagedFloorLamp;
    if(!this.canUseSceneGoal||!goal||!l)return;
    const t=goal.nominal;
    // Copy an explicit nominal goal, never a calibrated command. Require
    // an independently selected reference; staging cannot send a command.
    if(this.device!==l.id)this.choose(l.id);
    this.reference="";this.whiteMode=t.kelvin!==undefined;
    this.level=this.outLevel=t.brightness*100;this.projectionGoal="";
    if(t.kelvin!==undefined){
      this.goalKelvin=t.kelvin;
      if(this.native(l.id))this.outKelvin=this.inRange(l.id,t.kelvin)?t.kelvin:NaN;
      // RGB-only white: retain the editable raw colour, not a guessed mapping.
    }else{
      this.goal=this.command=toHex(t);
    }
    this.dispatchEvent(new CustomEvent("calibration-selection-consumed",{detail:this.floorSelection,bubbles:true,composed:true}));
  }
  private emit(command:CalibrationCommand){this.dispatchEvent(new CustomEvent("calibration-command",{detail:command,bubbles:true,composed:true}));}
  private get comparisons(){return this.snapshot?.sessions.filter(s=>s.phase==="running"&&s.comparison&&!s.comparison.variant&&s.comparison.reference!==null&&s.devices.length===2&&s.devices.includes(s.comparison.reference)&&s.devices.every(id=>this.snapshot?.calibration_bindings?.[id]&&s.comparison?.targets[id]))??[];}
  private get active(){return this.comparisons.find(s=>s.comparison!.reference===this.reference&&s.devices.includes(this.device));}
  private resume(id:string){const a=this.comparisons.find(s=>s.id===id);if(!a?.comparison||a.comparison.reference===null||this.disabled||(this.german&&this.pairBlocked&&a.id!==this.pairSession?.id))return;const ref=a.comparison.reference,device=a.devices.find(d=>d!==ref)!;const goal=a.comparison.targets[ref],command=a.comparison.targets[device];if(this.reference!==ref||this.device!==device)this.choose(device);this.reference=ref;this.whiteMode=goal.kelvin!==undefined;this.goal=toHex(goal);this.command=toHex(command);this.goalKelvin=goal.kelvin??3000;this.outKelvin=command.kelvin??3000;this.level=goal.brightness*100;this.outLevel=command.brightness*100;this.projectionGoal="";}
  private get goalKey(){return JSON.stringify([this.snapshot?.instance_id,this.reference,this.device,this.whiteMode,this.whiteMode?this.goalKelvin:this.goal,this.level]);}
  private native(id:string){const t=this.lights.find(l=>l.id===id)?.transport;return t?.kind==="yeelight_tcp"&&t.ct_min_kelvin!==undefined?t:undefined;}
  private inRange(id:string,k:number){const t=this.native(id);return !!t&&Number.isInteger(k)&&k>=t.ct_min_kelvin!&&k<=t.ct_max_kelvin!;}
  private get valid(){return !!this.reference&&!!this.device&&this.reference!==this.device&&[this.reference,this.device].every(id=>!!this.snapshot?.calibration_bindings?.[id]&&this.lights.some(l=>l.id===id&&l.available!==false))&&[this.level,this.outLevel].every(v=>Number.isFinite(v)&&v>=1&&v<=100)&&(!this.whiteMode||(this.inRange(this.reference,this.goalKelvin)&&(!this.native(this.device)||this.inRange(this.device,this.outKelvin))));}
  private get targets():Record<string,Raw>{return {[this.reference]:{...(this.whiteMode?{kelvin:this.goalKelvin}:{rgb:rgb(this.goal)}),brightness:this.level/100},[this.device]:{...(this.whiteMode&&this.native(this.device)?{kelvin:this.outKelvin}:{rgb:rgb(this.command)}),brightness:this.outLevel/100}};}
  private matchesTarget(t:Target|undefined,raw:Raw){return !!t&&Math.abs(t.brightness-raw.brightness)<1e-8&&("kelvin" in raw?t.kelvin===raw.kelvin:t.kelvin===undefined&&toHex(t)===hex(raw.rgb));}
  private transportState(a:Session|undefined,id:string){
    const status=this.snapshot?.transport_status?.[id];
    if(!a||!status||a.generation===undefined||status.session_id!==a.id||status.generation!==a.generation)return "pending";
    if(status.outcome!=="submitted_unverified"&&status.outcome!=="deduplicated_unverified")return "error";
    if(!this.snapshot?.simulation_only&&this.snapshot?.calibration_bindings?.[id]?.transport==="tuya_v35"){
      const report=this.snapshot.tuya_static_readback?.[id];
      if(!report||report.session_id!==a.id||report.generation!==a.generation)return "pending";
      return report.outcome==="confirmed"?"ready":"error";
    }
    return "ready";
  }
  private get guideSteps():GuideStep[]{
    if(!this.reference||!this.device||this.reference===this.device)return [];
    const levels=[25,50,75];
    if(!this.whiteMode)return [...colourGoals.map(([label,goal]):GuideStep=>({kind:"colour",label,goal,level:50,recorded:this.points.some(p=>hex(p.goal)===goal)})),...levels.map((level):GuideStep=>({kind:"brightness",label:`Brightness ${level}%`,goal:"#ffffff",level,recorded:this.curve.some(p=>Math.abs(p.goal-level/100)<1e-8)}))];
    const ref=this.native(this.reference),other=this.native(this.device);if(!ref)return [];
    const lo=Math.max(ref.ct_min_kelvin!,other?.ct_min_kelvin??ref.ct_min_kelvin!),hi=Math.min(ref.ct_max_kelvin!,other?.ct_max_kelvin??ref.ct_max_kelvin!);
    if(lo>hi)return []; // manual comparison can still use different native ranges
    const mid=Math.round((lo+hi)/2),goals=[...new Set([lo,mid,hi])];
    return [...goals.map((goal):GuideStep=>({kind:"white",label:`White ${goal} K`,goal,level:50,recorded:this.whitePoints.some(p=>p.goal===goal)})),...levels.map((level):GuideStep=>({kind:"brightness",label:`Brightness ${level}%`,goal:mid,level,recorded:this.curve.some(p=>Math.abs(p.goal-level/100)<1e-8)}))];
  }
  private get hasAnchors(){return !!(this.points.length||this.curve.length||this.whitePoints.length);}
  private get pairSession(){
    return this.snapshot?.sessions.find(s=>{
      if(s.phase==="stopped"||!s.comparison||s.comparison.variant||s.comparison.reference!==this.reference)return false;
      const participants=new Set([...s.devices,...(s.detached??[])]);
      return participants.size===2&&participants.has(this.reference)&&participants.has(this.device);
    });
  }
  private get pairRecovery(){
    const s=this.snapshot,ids=[this.reference,this.device];
    return !!s?.recovery_journal_fault||[...(s?.recovery_required??[]),...(s?.maintenance_holds??[])].some(r=>!r.binding_matches||ids.includes(r.device_id));
  }
  private get pairBlocked(){return !!this.pairSession||this.pairRecovery;}
  private stopPair(){const a=this.pairSession,s=this.snapshot;if(!a||!s||this.stopDisabled)return;this.emit({op:"stop",instance_id:s.instance_id,session_id:a.id,revision:a.revision});}
  private get guidedMatches(){const step=this.guidedStep;return !!step&&this.level===step.level&&(this.whiteMode?typeof step.goal==="number"&&this.goalKelvin===step.goal:typeof step.goal==="string"&&this.goal===step.goal);}
  private guideLabel(step:GuideStep){if(step.kind==="brightness")return `Helligkeit ${step.level} %`;if(step.kind==="white")return `Weißlicht: ${whiteTone(Number(step.goal))} (${this.guideSteps.filter(s=>s.kind==="white").findIndex(s=>s.goal===step.goal)+1})`;return ({"#ffffff":"Neutrales Weiß (RGB)","#ffb070":"Warmes Licht","#80b0ff":"Kühles Licht","#ff4040":"Rot","#40ff80":"Grün","#4040ff":"Blau"} as Record<string,string>)[String(step.goal)]??step.label;}
  private visualWhite(id:string,value:number,set:(v:number)=>void,prefix:string){
    const tr=this.native(id),lo=tr?.ct_min_kelvin,hi=tr?.ct_max_kelvin;
    if(lo===undefined||hi===undefined)return html`<p>Wähle eine Referenz mit nativer Weißlichtsteuerung.</p>`;
    const valid=Number.isInteger(value)&&value>=lo&&value<=hi;
    const displayed=valid?value:Math.round((lo+hi)/2);
    const choose=(v:number,commit=false)=>{if(!this.disabled&&Number.isInteger(v)&&v>=lo&&v<=hi){set(v);this.projectionGoal="";if(commit)this.applyLiveAdjustment();}};
    return html`<section class="white-choice" aria-label=${prefix+" Weißlichtfarben"}><strong>${prefix}</strong><div class="guide">${whiteTones.filter(t=>t.k>=lo&&t.k<=hi).map(t=>html`<button ?disabled=${this.disabled} aria-label=${prefix+": "+t.name} aria-pressed=${String(value===t.k)} @click=${()=>choose(t.k,true)}><span class="white-sample" style=${"background:"+t.hex}></span>${t.name}</button>`)}</div>
      <label>Gemütlich bis frisch · ${valid?whiteTone(value):"Noch nicht gewählt"}<input class="white-gradient" aria-label=${prefix+" Weißlichtregler"} aria-valuetext=${valid?whiteTone(value):"Noch nicht gewählt"} type="range" min=${lo} max=${hi} step="1" .value=${String(displayed)} ?disabled=${this.disabled||lo===hi} @input=${(e:Event)=>choose((e.target as HTMLInputElement).valueAsNumber)} @change=${(e:Event)=>choose((e.target as HTMLInputElement).valueAsNumber,true)}></label>
      ${!valid?html`<button ?disabled=${this.disabled} @click=${()=>choose(displayed,true)}>Mittleres Weißlicht wählen</button>`:null}<small>Farbvorschau, kein gemessenes Licht</small></section>`;
  }
  private prepareStep(step:GuideStep){
    if(this.disabled)return;
    // Stage one explicit goal. A running German comparison adjusts directly;
    // before start there is no command, and no point is recorded automatically.
    this.guidedStep={...step};this.level=step.level;this.outLevel=step.level;
    const level=this.curve.find(p=>Math.abs(p.goal-step.level/100)<1e-8);if(level)this.outLevel=level.command*100;
    if(typeof step.goal==="number"){
      this.goalKelvin=step.goal;
      const point=this.whitePoints.find(p=>p.goal===step.goal);
      if(this.native(this.device))this.outKelvin=typeof point?.command==="number"&&this.inRange(this.device,point.command)?point.command:step.goal;
      else if(Array.isArray(point?.command))this.command=hex(point.command);
      // For RGB-only white there is deliberately no guessed Kelvin-to-RGB seed.
    }else{
      this.goal=step.goal;const point=this.points.find(p=>hex(p.goal)===step.goal);this.command=point?hex(point.command):step.goal;
    }
    this.projectionGoal="";
    this.applyLiveAdjustment();
  }
  private setCommandChannel(channel:number,value:number){
    if(this.disabled||!Number.isInteger(channel)||channel<0||channel>2||!Number.isInteger(value)||value<0||value>255)return;
    const channels=rgb(this.command);channels[channel]=value;this.command=hex(channels);
  }
  private get referenceMismatch(){
    const m=this.measurementReference;
    return !!m&&!!(this.points.length||this.curve.length||this.whitePoints.length)&&
      (m.id!==this.reference||!sameBinding(m.binding,this.snapshot?.calibration_bindings?.[this.reference]));
  }
  private bindMeasurementReference(){
    const b=this.snapshot?.calibration_bindings?.[this.reference];
    if(!b||this.referenceMismatch)return false;
    if(!this.measurementReference||!(this.points.length||this.curve.length||this.whitePoints.length))
      this.measurementReference={id:this.reference,binding:{...b}};
    return true;
  }
  private get validAnchors(){
    return Number.isFinite(this.minimum)&&this.minimum>=0&&this.minimum<=100&&this.points.every(p=>p.goal.some(v=>v>0)&&p.command.some(v=>v>0))&&
      this.curve.every((p,i)=>p.goal>0&&p.goal<=1&&p.command>0&&p.command<=1&&(!i||(p.goal>this.curve[i-1].goal&&p.command>=this.curve[i-1].command)))&&
      this.whitePoints.every((p,i)=>Number.isInteger(p.goal)&&p.goal>=1700&&p.goal<=6500&&(!i||p.goal>this.whitePoints[i-1].goal)&&
        (typeof p.command==="number"?this.inRange(this.device,p.command)&&(!i||(typeof this.whitePoints[i-1].command==="number"&&p.command>=Number(this.whitePoints[i-1].command))):!this.native(this.device)&&p.command.some(v=>v>0)&&(!i||Array.isArray(this.whitePoints[i-1].command))))&&
      this.minimum/100<=(this.curve.at(-1)?.goal===1?this.curve.at(-1)!.command:1);
  }
  private get currentProjection(){const p=this.projection,s=this.snapshot;return p&&this.projectionGoal===this.goalKey&&p.instance_id===s?.instance_id&&p.revision===s?.library?.revision&&!s?.library?.fault?p:undefined;}
  private get baselinePossible(){return this.valid&&(!this.whiteMode||this.inRange(this.device,this.goalKelvin));}
  private stageBaseline(){if(this.disabled||!this.baselinePossible)return;this.outLevel=this.level;if(this.whiteMode)this.outKelvin=this.goalKelvin;else this.command=this.goal;}
  private stageCorrected(){const t=this.currentProjection?.targets[this.device]?.corrected;if(this.disabled||!t||!Number.isFinite(t.brightness)||t.brightness<=0||t.brightness>1)return;
    if(this.whiteMode&&this.native(this.device)){if(t.kelvin===undefined||!this.inRange(this.device,t.kelvin))return;this.outKelvin=t.kelvin;}
    else{if(t.kelvin!==undefined)return;this.command=toHex(t);}
    this.outLevel=t.brightness*100;
  }
  private renderCoverage(){const s=this.snapshot,c=s?.calibration_coverage;if(!c||c.revision!==s?.library?.revision)return null;
    const rows=Object.entries(c.devices),individual=rows.filter(([,r])=>r.profile?.scope==="device"&&!r.related).length,model=rows.filter(([,r])=>r.profile?.scope==="model"&&!r.related).length,missing=rows.filter(([,r])=>!r.profile&&!r.related).length;
    return html`<details><summary>${this.german?`Profilübersicht · ${individual} individuell · ${model} Modell · ${missing} ohne Profil`:`Calibration coverage · ${individual} individual · ${model} model · ${missing} no profile`}</summary><p>${this.tr("Gespeicherte Messpunkte, keine Geräteabnahme. Fehlende Vorschläge sind keine Pflicht oder geprüfte sichere Werte. Einzelprofile haben Vorrang; Ausschlüsse bleiben wirksam.","Saved anchors only, not hardware acceptance. Suggested gaps are not mandatory or safe test points. Model profiles are inherited; individual corrections override them. CT exclusions remain cumulative.")}</p>${c.fault?html`<p role="alert">Library fault — coverage unavailable for reliable use.</p>`:null}
    ${rows.map(([id,r])=>html`<article class="coverage"><h4>${this.lights.find(l=>l.id===id)?.name??id}</h4><p>${r.related?"Related entity — not independently selectable":r.profile?`${r.profile.scope} profile: ${r.profile.name} (revision ${r.profile.revision})`:"No matching active profile"}</p><p>${r.rgb_capable?`RGB anchors ${r.rgb_anchors}; suggested missing ${r.missing_rgb_goals.map(hex).join(", ")||"none"}`:"Native white only"} · Brightness anchors ${r.brightness_anchors}; suggested missing ${r.missing_brightness_pct.join(", ")||"none"}%</p><p>${r.native_white?"Native Kelvin":"RGB white projection"} · White goals: ${r.white_goals_kelvin.join(", ")||"none"}${r.white_goals_kelvin.length?" K":""} · CT exclusions: ${r.model_exclusions} model / ${r.device_exclusions} individual</p><p>Drafts: ${r.compatible_drafts} compatible / ${r.incompatible_drafts} incompatible</p></article>`)}
    ${c.unmatched_profiles.length?html`<p role="status">Profiles with no current enrollment match: ${c.unmatched_profiles.map(p=>p.name).join(", ")}</p>`:null}${c.missing_device_drafts?html`<p>Drafts for missing devices: ${c.missing_device_drafts}</p>`:null}</details>`;
  }
  // A deliberately started comparison already owns both lamps. A committed
  // control gesture adjusts that same revision, never starts a new session.
  // No background retry, automatic sweep or queued replay after a refusal.
  private applyLiveAdjustment(){
    const a=this.active,s=this.snapshot;
    if(!this.german||!a||!s||this.disabled||!this.valid||this.referenceMismatch||this.pairRecovery||this.draftInstance!==s.instance_id||a.detached?.length)return;
    const targets=this.targets;
    if([this.reference,this.device].every(id=>this.matchesTarget(a.comparison?.targets[id],targets[id])))return;
    this.compare();
  }
  private compare(){const s=this.snapshot;if(!s||!this.valid||this.disabled||(this.german&&(this.referenceMismatch||this.pairRecovery||this.draftInstance!==s.instance_id||(!!this.pairSession&&!this.active))))return;const a=this.active;
    if(a)this.emit({op:"calibration_adjust",instance_id:s.instance_id,session_id:a.id,revision:a.revision,targets:this.targets});
    else this.emit({op:"calibration_start",instance_id:s.instance_id,request_id:Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join(""),devices:[this.reference,this.device],reference:this.reference,targets:this.targets});}
  private project(){const s=this.snapshot;if(!s?.library||!this.valid||this.disabled)return;
    const ids=[this.reference,this.device],t:Raw={...(this.whiteMode?{kelvin:this.goalKelvin}:{rgb:rgb(this.goal)}),brightness:this.level/100};
    this.projectionGoal=this.goalKey;
    this.emit({op:"calibration_project",instance_id:s.instance_id,revision:s.library.revision,devices:ids,targets:Object.fromEntries(ids.map(d=>[d,t]))});}
  private choose(device:string){if(this.german&&this.pairBlocked)return;this.guidedStep=null;this.resetConfirmed=false;this.measurementReference=null;this.device=device;this.selected="";this.checkpoint="";this.source=null;this.points=[];this.curve=[];this.whitePoints=[];this.excludedCt=[];this.minimum=1;this.title=this.german&&device?("Lichtabgleich – "+(this.lights.find(l=>l.id===device)?.name??device)):"";this.model=false;this.draftRevision=this.snapshot?.library?.revision??-1;this.draftInstance=this.snapshot?.instance_id??"";this.projectionGoal="";}
  private load(id:string){const row=this.snapshot?.library?.calibrations?.find(p=>p.id===id);if(!row||(this.german&&this.pairBlocked))return;this.guidedStep=null;this.resetConfirmed=false;this.measurementReference=null;this.checkpoint="";this.source={id:row.id,revision:row.revision};this.selected=id;this.title=row.name;this.model=!row.selector.device_id;this.points=structuredClone(row.points);this.curve=structuredClone(row.brightness);this.whitePoints=structuredClone(row.white_points??[]);this.excludedCt=structuredClone(row.excluded_ct??[]);this.minimum=row.minimum*100;this.draftRevision=this.snapshot?.library?.revision??-1;this.draftInstance=this.snapshot?.instance_id??"";}
  private get modelForIndividual(){
    const s=this.snapshot,lib=s?.library,b=s?.calibration_bindings?.[this.device];
    if(this.disabled||(this.german&&this.pairBlocked)||!s||!lib||lib.fault||this.draftRevision!==lib.revision||this.draftInstance!==s.instance_id
        ||!b||!this.selected||!this.model||this.sourceConflict)return undefined;
    const row=lib.calibrations?.find(p=>p.id===this.selected&&!p.selector.device_id&&sameBinding(p.selector,b));
    if(!row||lib.calibrations?.some(p=>p.selector.device_id===this.device&&sameBinding(p.selector,b)))return undefined;
    return row;
  }
  private forkModel(){
    const row=this.modelForIndividual;if(!row)return;
    // Explicit independent snapshot, not an update to the shared source.
    // Model exclusions remain cumulative, not individually observed.
    this.load(row.id);this.selected="";this.source=null;this.model=false;
    this.excludedCt=[];this.title=row.name+" — "+(this.lights.find(l=>l.id===this.device)?.name??"individual");
    this.projectionGoal="";
  }
  private draftCompatible(row:CalibrationDraft){const bindings=this.snapshot?.calibration_bindings;return this.lights.some(l=>l.id===row.reference)&&this.lights.some(l=>l.id===row.device)&&sameBinding(bindings?.[row.reference],row.reference_binding)&&sameBinding(bindings?.[row.device],row.profile.selector);}
  private get sourceConflict(){const b=this.snapshot?.calibration_bindings?.[this.device];return !!this.source&&!this.snapshot?.library?.calibrations?.some(p=>p.id===this.source!.id&&p.revision===this.source!.revision&&sameBinding(p.selector,b)&&(p.selector.device_id??null)===(this.model?null:this.device));}
  private reopen(row:CalibrationDraft){if(this.disabled||!this.draftCompatible(row)||(this.german&&this.pairBlocked))return;
    this.choose(row.device);this.reference=row.reference;this.measurementReference={id:row.reference,binding:{...row.reference_binding}};this.checkpoint=row.id;this.source=row.source?{...row.source}:null;this.selected=row.source?.id??"";
    const profile=row.profile;this.title=profile.name;this.model=!profile.selector.device_id;this.points=structuredClone(profile.points);this.curve=structuredClone(profile.brightness);this.whitePoints=structuredClone(profile.white_points??[]);this.excludedCt=structuredClone(profile.excluded_ct??[]);this.minimum=profile.minimum*100;
    const ref=row.targets[row.reference],target=row.targets[row.device];this.whiteMode="kelvin" in ref;this.level=ref.brightness*100;this.outLevel=target.brightness*100;
    if("kelvin" in ref)this.goalKelvin=ref.kelvin;else this.goal=hex(ref.rgb);
    if("kelvin" in target)this.outKelvin=target.kelvin;else this.command=hex(target.rgb);
  }
  private profileValue(b:Binding){return {name:this.title.trim(),selector:{...b,...(this.model?{}:{device_id:this.device})},points:this.points,brightness:this.curve,minimum:this.minimum/100,...(this.whitePoints.length?{white_points:this.whitePoints}:{}),...(this.excludedCt.length?{excluded_ct:this.excludedCt}:{})};}
  private saveCheckpoint(remove=false){const s=this.snapshot,b=s?.calibration_bindings?.[this.device],ref=s?.calibration_bindings?.[this.reference],lib=s?.library;if(!s||!lib||this.disabled||lib.fault||s.instance_id!==this.draftInstance||lib.revision!==this.draftRevision)return;
    if(remove){if(!this.checkpoint)return;this.emit({op:"library_delete",kind:"calibration_drafts",instance_id:s.instance_id,revision:this.draftRevision,id:this.checkpoint,value:null});return;}
    if(!b||!ref||!this.valid||!this.title.trim()||!this.validExclusions||!this.validAnchors||this.referenceMismatch)return;
    const old=lib.calibration_drafts?.find(d=>d.id===this.checkpoint);if(old&&(old.reference!==this.reference||old.device!==this.device))return;
    const profile=this.profileValue(b);this.emit({op:"library_save",kind:"calibration_drafts",instance_id:s.instance_id,revision:this.draftRevision,id:this.checkpoint||null,value:{name:profile.name,reference:this.reference,device:this.device,reference_binding:ref,profile,targets:this.targets,source:this.source}});
  }
  // Only an acknowledged mutation may advance the draft fence. Polls and failed writes never do.
  confirmed(command:CalibrationCommand,s:Snap){if((command.op!=="library_save"&&command.op!=="library_delete")||!s.library||s.instance_id!==this.draftInstance||command.instance_id!==this.draftInstance||command.revision!==this.draftRevision||s.library.revision!==command.revision+1 )return;
    if(command.kind==="calibration_drafts"){
      if(command.id!==(this.checkpoint||null))return;
      if(command.op==="library_delete"){this.checkpoint="";this.draftRevision=s.library.revision;return;}
      const row=s.library.calibration_drafts?.find(d=>(!command.id||d.id===command.id)&&d.reference===command.value?.reference&&d.device===command.value?.device);
      if(row&&row.reference===this.reference&&row.device===this.device){this.checkpoint=row.id;this.draftRevision=s.library.revision;}return;
    }
    if(command.id!==(this.selected||null))return;
    if(command.op==="library_delete"){this.measurementReference=null;this.selected="";this.source=null;this.title="";this.points=[];this.curve=[];this.whitePoints=[];this.excludedCt=[];this.minimum=1;this.model=false;this.draftRevision=s.library.revision;return;}
    const selector=command.value?.selector as Binding|undefined,b=s.calibration_bindings?.[this.device];if(!selector||!b||selector.model!==b.model||selector.firmware!==b.firmware||selector.transport!==b.transport||(selector.device_id??null)!==(this.model?null:this.device))return;
    const row=s.library.calibrations?.find(p=>(!command.id||p.id===command.id)&&p.selector.model===selector.model&&p.selector.firmware===selector.firmware&&p.selector.transport===selector.transport&&p.selector.device_id===selector.device_id);if(!row)return;this.selected=row.id;this.source={id:row.id,revision:row.revision};this.draftRevision=s.library.revision;}
  private get validExclusions(){const t=this.native(this.device);return this.excludedCt.every(r=>!!t&&rangeKeys.every(k=>Number.isInteger(r[k]))&&r.kelvin_min>=t.ct_min_kelvin!&&r.kelvin_min<=r.kelvin_max&&r.kelvin_max<=t.ct_max_kelvin!&&r.brightness_min>=1&&r.brightness_min<=r.brightness_max&&r.brightness_max<=100)&&new Set(this.excludedCt.map(r=>JSON.stringify(r))).size===this.excludedCt.length;}
  private get meaningfulProfile(){return !!this.selected||this.hasAnchors||this.minimum!==1||this.excludedCt.length>0;}
  private save(remove=false){const s=this.snapshot,b=s?.calibration_bindings?.[this.device],lib=s?.library;if(!s||!b||!lib||lib.fault||this.disabled||s.instance_id!==this.draftInstance||lib.revision!==this.draftRevision||this.sourceConflict||(this.german&&this.pairBlocked)||(remove?!this.selected:(!this.title.trim()||!this.validExclusions||!this.validAnchors||this.referenceMismatch||(this.german&&!this.meaningfulProfile))))return;
    const value=this.profileValue(b);
    this.emit({op:remove?"library_delete":"library_save",kind:"calibrations",instance_id:s.instance_id,revision:this.draftRevision,id:this.selected||null,value:remove?null:value});}
  render(){const s=this.snapshot,lib=s?.library,b=s?.calibration_bindings?.[this.device],active=this.active;
    const lamps=this.lights.filter(l=>s?.calibration_bindings?.[l.id]&&(this.whiteMode||l.transport?.white_kelvin===undefined));
    const profiles=(lib?.calibrations??[]).filter(p=>b&&p.selector.model===b.model&&p.selector.firmware===b.firmware&&p.selector.transport===b.transport&&(!p.selector.device_id||p.selector.device_id===this.device));
    const accepted=active?.comparison&&this.matchesTarget(active.comparison.targets[this.reference],this.targets[this.reference])&&this.matchesTarget(active.comparison.targets[this.device],this.targets[this.device]);
    const refStatus=this.transportState(active,this.reference),deviceStatus=this.transportState(active,this.device);
    const confirmed=!!accepted&&refStatus==="ready"&&deviceStatus==="ready"&&!this.referenceMismatch&&!(this.german&&(this.pairRecovery||this.draftInstance!==s?.instance_id));
    const stale=this.draftRevision!==lib?.revision||this.draftInstance!==s?.instance_id;
    const storedDraft=lib?.calibration_drafts?.find(d=>d.id===this.checkpoint),pairDraft=lib?.calibration_drafts?.find(d=>d.reference===this.reference&&d.device===this.device);
    const checkpointMismatch=!!storedDraft&&(storedDraft.reference!==this.reference||storedDraft.device!==this.device);
    const steps=this.guideSteps,remaining=steps.filter(step=>!step.recorded),projection=this.currentProjection;
    const guided=this.german&&this.guidedMatches?this.guidedStep:null,pair=this.pairSession;
    const stagedMissing=!!guided&&steps.some(step=>step.kind===guided.kind&&step.goal===guided.goal&&step.level===guided.level&&!step.recorded);
    const stage=pair?3:!this.valid?1:this.hasAnchors&&!stagedMissing?4:2;
    const next=stage===1?"Referenz und Vergleichsleuchte auswählen.":stage===2?"Vergleichspunkt vorbereiten, dann ausdrücklich starten.":stage===3?pair?.phase==="stopping"?"Wiederherstellung prüfen.":pair?.detached?.length?"Vergleich sicher beenden.":confirmed?"Licht mit den Augen abgleichen und passenden Punkt festhalten.":"Ausgabe abwarten oder fehlgeschlagene Anpassung ausdrücklich erneut anfordern.":"Profil speichern oder weiteren Vergleichspunkt vorbereiten.";
    const lampName=(id:string)=>this.lights.find(l=>l.id===id)?.name??"Nicht ausgewählt";
    return html`${this.german?html`<div class="compare-intro"><h3>Zwei Leuchten, eine Lichtstimmung</h3><ol class="steps"><li aria-current=${stage===1?"step":"false"}>Leuchten wählen</li><li aria-current=${stage===2?"step":"false"}>Vergleich starten</li><li aria-current=${stage===3?"step":"false"}>Abgleichen und festhalten</li><li aria-current=${stage===4?"step":"false"}>Profil speichern</li></ol><p class="next-action"><strong>Nächster Schritt:</strong> ${next}</p></div>`:null}<p>${s?.simulation_only?"SIMULATION ONLY — recorded anchors, comparison targets and transport results are synthetic, not measured light.":this.tr("Vor dem Start bleibt der Entwurf inaktiv. Im laufenden Vergleich werden abgeschlossene Eingaben direkt ausgegeben. Vergleiche beide Leuchten mit den Augen. Beenden fordert die Wiederherstellung des ursprünglichen Lichts an. Andere Steuerungen können den Vergleich beeinflussen.","Visual comparison — RGB or explicit native Kelvin reference. Compare sends real light commands only after pressing Start/Apply. Raw test targets bypass calibration. Stop the comparison in Running shows to restore originals. Other HA/LAN clients are not intercepted.")}</p>
    ${this.renderCoverage()}
    ${this.floorSelection?.sceneGoal?this.stagedSceneGoal?html`<p>Reviewed nominal scene goal: ${this.stagedSceneGoal.name} · ${this.stagedFloorLamp?.name}. Copy the goal to the comparison form only. Choose the reference separately; no active profile or scene is changed. RGB-only white requires an explicit adjusted colour; an out-of-range native Kelvin command must be entered manually.</p><button ?disabled=${!this.canUseSceneGoal} @click=${()=>this.useSceneGoal()}>Use reviewed scene goal</button>`:html`<p role="status">Scene goal selection expired — review the current scene again.</p>`:this.stagedFloorLamp?html`<p>${this.german?"Zum Abgleichen ausgewählt: ":"Selected on saved floor: "}${this.stagedFloorLamp.name}. ${this.tr("Nur die Vergleichsauswahl wird vorbereitet. Bestehende Messpunkte zuerst sichern oder ausdrücklich verwerfen.","Applying selection changes the editor only and replaces its unsaved profile fields. Save an inactive draft first if needed.")}</p><button ?disabled=${this.disabled||!!active||(this.german&&(this.pairBlocked||this.hasAnchors))||this.stagedFloorLamp.id===this.device||(!this.whiteMode&&this.stagedFloorLamp.transport?.white_kelvin!==undefined)} @click=${()=>this.useFloorLamp()}>${this.tr("Als Vergleichsleuchte übernehmen","Use selected floor lamp")}</button>`:this.floorSelection?html`<p role="status">${this.tr("Auswahl nicht mehr aktuell – Leuchte erneut auswählen.","Floor selection expired — select again on the current saved floor.")}</p>`:null}
    ${this.comparisons.length?html`<p>Running comparisons on the server — reopen without sending commands. Switching pairs resets the unsaved profile draft.</p>${this.comparisons.map(a=>html`<button ?disabled=${this.disabled} @click=${()=>this.resume(a.id)}>Resume comparison: ${a.devices.map(id=>this.lights.find(l=>l.id===id)?.name??id).join(" / ")}</button>`)}`:null}
    <label><input type="checkbox" aria-label=${this.tr("Weißlichtvergleich (Kelvin)","Native Kelvin comparison")} .checked=${this.whiteMode} ?disabled=${this.disabled||!!pair||(this.german&&this.pairRecovery)} @change=${(e:Event)=>{this.guidedStep=null;this.whiteMode=(e.target as HTMLInputElement).checked;this.reference="";if(!this.whiteMode&&this.lights.find(l=>l.id===this.device)?.transport?.white_kelvin!==undefined)this.choose("");}}>${this.tr(" Weißlicht (Farbtemperatur) statt RGB-Farbvergleich"," Native Kelvin reference (enrolled Yeelight TCP only)")}</label>
    ${this.german?html`<p>Die Referenz gibt das gewünschte Licht vor. Die Vergleichsleuchte wird daran angepasst. ${this.whiteMode?"Für Kelvin muss die Referenz native Farbtemperatur unterstützen; RGB-Leuchten werden visuell abgeglichen.":""}</p>`:null}
    <div class="cols"><label>${this.tr("Referenzleuchte","Reference lamp")}<select aria-label=${this.tr("Referenzleuchte","Calibration reference")} .value=${this.reference} ?disabled=${this.disabled||!!pair||(this.german&&this.pairRecovery)} @change=${(e:Event)=>{this.guidedStep=null;this.reference=(e.target as HTMLSelectElement).value;}}><option value="">${this.tr("Referenz auswählen","Choose reference")}</option>${lamps.filter(l=>!this.whiteMode||!!this.native(l.id)).map(l=>html`<option value=${l.id}>${l.name}</option>`)}</select></label>
    <label>${this.tr("Abzugleichende Leuchte","Lamp to calibrate")}<select aria-label=${this.tr("Vergleichsleuchte","Calibration lamp")} .value=${this.device} ?disabled=${this.disabled||!!pair||(this.german&&this.pairRecovery)||(this.german&&this.hasAnchors)} @change=${(e:Event)=>this.choose((e.target as HTMLSelectElement).value)}><option value="">${this.tr("Leuchte auswählen","Choose lamp")}</option>${lamps.map(l=>html`<option value=${l.id}>${l.name}</option>`)}</select></label>
    </div>
    ${this.german?html`<section class="guided-main" aria-label="Geführter Lichtabgleich"><h4>Vergleichspunkt wählen</h4>
      <p>${steps.length?remaining.length?(`${steps.length-remaining.length} von ${steps.length} vorgeschlagenen Punkten festgehalten. Du kannst jederzeit beenden und die bisherigen Punkte speichern.`):"Alle vorgeschlagenen Punkte dieser Auswahl sind vorhanden.":"Wähle zwei passende, unterschiedliche Leuchten."}</p>
      ${steps.length?html`<progress aria-label="Fortschritt des Lichtabgleichs" max=${steps.length} value=${steps.length-remaining.length}></progress><div class="guide">${steps.map(step=>html`<button aria-pressed=${String(!!guided&&guided.kind===step.kind&&guided.goal===step.goal&&guided.level===step.level)} ?disabled=${this.disabled||this.referenceMismatch} @click=${()=>this.prepareStep(step)}>${this.guideLabel(step)}${step.recorded?" ✓":""}</button>`)}</div>
      <button class="main-action" ?disabled=${this.disabled||!remaining.length||this.referenceMismatch} @click=${()=>this.prepareStep(remaining[0])}>Nächsten Messpunkt vorbereiten</button>`:null}
      <p role="status">${guided?"Vorbereitet: "+this.guideLabel(guided)+(active?". Ausgabe abwarten und visuell prüfen.":". Jetzt Vergleich starten."):"Wähle einen Vergleichspunkt oder stelle die Werte selbst ein."}</p>
      <p>Die vorgeschlagenen Werte sind keine geprüften Flackergrenzen. Bei Flackern sofort beenden.</p></section>`:null}
    ${this.german&&this.hasAnchors&&!this.pairBlocked?html`<details><summary>Neue Vergleichsleuchte wählen</summary><p>Speichere zuerst deinen Entwurf oder bestätige, dass die bisherigen Messpunkte verworfen werden dürfen.</p><label><input type="checkbox" .checked=${this.resetConfirmed} @change=${(e:Event)=>this.resetConfirmed=(e.target as HTMLInputElement).checked}> Bisherige Messpunkte verwerfen</label><button ?disabled=${this.disabled||!this.resetConfirmed} @click=${()=>{if(this.resetConfirmed)this.choose("");}}>Neuen Vergleich beginnen</button></details>`:null}
    <div class="cols">
    ${this.whiteMode?html`${this.german?this.visualWhite(this.reference,this.goalKelvin,k=>this.goalKelvin=k,"Referenz"):null}${this.german?html`<details><summary>Exakte Referenztemperatur (erweitert)</summary><label>Referenztemperatur (K)<input aria-label="Referenztemperatur (K)" type="number" min="1700" max="6500" step="1" .value=${String(this.goalKelvin)} ?disabled=${this.disabled} @input=${(e:Event)=>this.goalKelvin=(e.target as HTMLInputElement).valueAsNumber} @change=${(e:Event)=>{this.goalKelvin=(e.target as HTMLInputElement).valueAsNumber;this.applyLiveAdjustment();}}></label></details>`:html`<label>${this.tr("Referenztemperatur (K)","Reference Kelvin")}<input aria-label=${this.tr("Referenztemperatur (K)","Calibration goal Kelvin")} type="number" min="1700" max="6500" step="1" .value=${String(this.goalKelvin)} ?disabled=${this.disabled} @input=${(e:Event)=>this.goalKelvin=(e.target as HTMLInputElement).valueAsNumber} @change=${(e:Event)=>{this.goalKelvin=(e.target as HTMLInputElement).valueAsNumber;this.applyLiveAdjustment();}}></label>`}`:html`<label>${this.tr("Referenzfarbe","Reference colour")}<input aria-label=${this.tr("Referenzfarbe","Calibration goal colour")} type="color" .value=${this.goal} ?disabled=${this.disabled} @input=${(e:Event)=>this.goal=(e.target as HTMLInputElement).value} @change=${(e:Event)=>{this.goal=(e.target as HTMLInputElement).value;this.applyLiveAdjustment();}}></label>`}
    ${this.whiteMode&&this.native(this.device)?html`${this.german?this.visualWhite(this.device,this.outKelvin,k=>this.outKelvin=k,"Vergleich"):null}${this.german?html`<details><summary>Exakte Vergleichstemperatur (erweitert)</summary><label>Angepasste Farbtemperatur (K)<input aria-label="Angepasste Farbtemperatur (K)" type="number" min="1700" max="6500" step="1" .value=${String(this.outKelvin)} ?disabled=${this.disabled} @input=${(e:Event)=>this.outKelvin=(e.target as HTMLInputElement).valueAsNumber} @change=${(e:Event)=>{this.outKelvin=(e.target as HTMLInputElement).valueAsNumber;this.applyLiveAdjustment();}}></label></details>`:html`<label>${this.tr("Angepasste Farbtemperatur (K)","Adjusted Kelvin")}<input aria-label=${this.tr("Angepasste Farbtemperatur (K)","Calibration command Kelvin")} type="number" min="1700" max="6500" step="1" .value=${String(this.outKelvin)} ?disabled=${this.disabled} @input=${(e:Event)=>this.outKelvin=(e.target as HTMLInputElement).valueAsNumber} @change=${(e:Event)=>{this.outKelvin=(e.target as HTMLInputElement).valueAsNumber;this.applyLiveAdjustment();}}></label>`}`:html`<label>${this.tr("Angepasste Farbe","Adjusted lamp colour")}<input aria-label=${this.tr("Angepasste Farbe","Calibration command colour")} type="color" .value=${this.command} ?disabled=${this.disabled} @input=${(e:Event)=>this.command=(e.target as HTMLInputElement).value} @change=${(e:Event)=>{this.command=(e.target as HTMLInputElement).value;this.applyLiveAdjustment();}}></label>`}
    <label>${this.tr("Referenzhelligkeit (%)","Reference brightness (%)")}<input type="number" min="1" max="100" .value=${String(this.level)} ?disabled=${this.disabled} @input=${(e:Event)=>this.level=(e.target as HTMLInputElement).valueAsNumber} @change=${(e:Event)=>{this.level=(e.target as HTMLInputElement).valueAsNumber;this.applyLiveAdjustment();}}></label>
    <label>${this.tr("Angepasste Helligkeit (%)","Adjusted brightness (%)")}<input type="number" min="1" max="100" .value=${String(this.outLevel)} ?disabled=${this.disabled} @input=${(e:Event)=>this.outLevel=(e.target as HTMLInputElement).valueAsNumber} @change=${(e:Event)=>{this.outLevel=(e.target as HTMLInputElement).valueAsNumber;this.applyLiveAdjustment();}}></label></div>
    ${this.german&&this.valid?html`<label>Vergleichshelligkeit direkt einstellen · ${this.outLevel}%<input aria-label="Vergleichshelligkeit direkt einstellen" type="range" min="1" max="100" step="1" .value=${String(this.outLevel)} ?disabled=${this.disabled||!!pair&&!active} @input=${(e:Event)=>this.outLevel=(e.target as HTMLInputElement).valueAsNumber} @change=${(e:Event)=>{this.outLevel=(e.target as HTMLInputElement).valueAsNumber;this.applyLiveAdjustment();}}></label><div class="adjust-actions" aria-label="Vergleichshelligkeit einstellen"><button ?disabled=${this.disabled||this.outLevel<=1} @click=${()=>{this.outLevel=Math.max(1,this.outLevel-5);this.applyLiveAdjustment();}}>− 5 %</button><button ?disabled=${this.disabled||this.outLevel>=100} @click=${()=>{this.outLevel=Math.min(100,this.outLevel+5);this.applyLiveAdjustment();}}>+ 5 %</button><button ?disabled=${this.disabled} @click=${()=>{this.outLevel=this.level;this.applyLiveAdjustment();}}>Wie Referenz</button></div><p>${active?"Änderungen werden nach einer Reglerbewegung oder einem Tastendruck direkt im laufenden Vergleich ausgegeben.":"Vor dem Start ändern diese Regler nur den Entwurf."}</p>`:null}
    ${!this.whiteMode||!this.native(this.device)?html`<details><summary>${this.tr("RGB-Feinabgleich","Fine RGB adjustment")} · ${this.command.toUpperCase()}</summary><p>${this.tr("Rot, Grün und Blau einzeln anpassen. Pfeiltasten ändern jeweils eine Stufe. Im laufenden Vergleich wird die Änderung beim Abschluss der Eingabe direkt ausgegeben.","Adjust individual sRGB8 command channels without changing the reference or brightness. Keyboard arrows change one channel by one unit. No light command until explicit Apply.")}</p>
    <div class="cols">${["Red","Green","Blue"].map((name,i)=>html`<label>${this.german?["Rot","Grün","Blau"][i]:name+" command"} · ${rgb(this.command)[i]} / 255<input aria-label=${this.german?["Rot fein abgleichen","Grün fein abgleichen","Blau fein abgleichen"][i]:"Fine "+name+" command"} type="range" min="0" max="255" step="1" .value=${String(rgb(this.command)[i])} ?disabled=${this.disabled} @input=${(e:Event)=>this.setCommandChannel(i,(e.target as HTMLInputElement).valueAsNumber)} @change=${(e:Event)=>{this.setCommandChannel(i,(e.target as HTMLInputElement).valueAsNumber);this.applyLiveAdjustment();}}></label>`)}</div></details>`:null}
    <details ?hidden=${this.german}><summary>Guided calibration · ${steps.length-remaining.length} / ${steps.length} anchors recorded</summary>
    <p>Suggested reference points only, not verified safe ranges. Select a step to prepare the form, inspect the values, then explicitly Start/Apply and visually compare. Stop immediately if flicker occurs. Record only the corresponding anchor type. Existing loaded anchors count toward coverage; this is not hardware qualification.</p>
    ${steps.length?html`<progress aria-label="Guided anchor coverage" max=${steps.length} value=${steps.length-remaining.length}></progress><button ?disabled=${this.disabled||!remaining.length} @click=${()=>this.prepareStep(remaining[0])}>${this.tr("Nächsten Messpunkt vorbereiten","Prepare next missing anchor")}</button><div class="guide">${steps.map(step=>html`<button ?disabled=${this.disabled} @click=${()=>this.prepareStep(step)} aria-label=${"Prepare "+step.label}>${step.label} · ${step.recorded?"Recorded":"Missing"}</button>`)}</div>`:html`<p>Select two distinct supported lamps${this.whiteMode?" with an overlapping native Kelvin range (or RGB counterpart)":""}. Manual comparison remains available.</p>`}
    ${this.whiteMode&&!this.native(this.device)?html`<p>RGB-only counterpart: choose the adjusted colour yourself; no Kelvin-to-RGB guess is made.</p>`:null}</details>
    ${this.german?html`<div class="cols comparison-preview"><article><h4>Referenz · ${lampName(this.reference)}</h4><small>${this.whiteMode?"Native Farbtemperatur":"RGB-Farbziel"}</small>${!this.whiteMode?html`<span class="sample" style=${"background:"+this.goal}></span>`:html`<span class="sample" style=${"background:"+whiteSwatch(this.goalKelvin)}></span><strong>${whiteTone(this.goalKelvin)}</strong>`}<p>${this.level}% Helligkeit</p></article><article><h4>Vergleich · ${lampName(this.device)}</h4><small>${this.whiteMode?(this.native(this.device)?"Native Farbtemperatur":"RGB-Weißlichtabgleich"):"RGB-Farbziel"}</small>${!this.whiteMode||!this.native(this.device)?html`<span class="sample" style=${"background:"+this.command}></span>`:html`<span class="sample" style=${"background:"+whiteSwatch(this.outKelvin)}></span><strong>${whiteTone(this.outKelvin)}</strong>`}<p>${this.outLevel}% Helligkeit</p></article></div>
      <p role="status">${this.disabled?"Engine oder andere Anfrage momentan nicht bereit.":!this.reference||!this.device?"Wähle zwei Leuchten aus.":this.reference===this.device?"Referenz und Vergleich müssen verschieden sein.":[this.reference,this.device].some(id=>!s?.calibration_bindings?.[id]||!this.lights.some(l=>l.id===id&&l.available!==false))?"Eine Leuchte ist nicht verfügbar oder nicht mehr aufgenommen.":!this.valid?"Helligkeit und unterstützten Kelvin-Bereich prüfen.":this.whiteMode&&!this.native(this.device)?"RGB-Vergleich: passende Farbe selbst einstellen; keine automatische Kelvin-Umrechnung.":"Vergleich kann ausdrücklich gestartet bzw. angepasst werden."}</p>`:null}
    <button class=${this.german?"main-action":""} ?disabled=${this.disabled||!this.valid||(this.german&&(this.referenceMismatch||this.pairRecovery||this.draftInstance!==s?.instance_id||(!!pair&&!active)||!!accepted))} @click=${()=>this.compare()}>${active?this.tr("Vergleichswerte erneut anfordern","Apply comparison targets"):this.tr("Vergleich starten","Start comparison")}</button>
    ${this.referenceMismatch?html`<p role="alert">${this.tr("Referenz geändert — vorhandene Messpunkte gehören zur bisherigen Referenz. Wähle diese erneut oder beginne ausdrücklich ein neues Profil.","Reference changed — existing measurements belong to the previous reference. Select it again or explicitly begin a new profile.")}</p>`:null}
    ${this.german&&pair&&pair.detached?.length?html`<p role="alert">Eine Leuchte wurde manuell übernommen. Der Vergleich läuft für die übrige Leuchte weiter. Beenden stellt nur die noch zur Sitzung gehörenden Leuchten wieder her.</p>`:null}
    ${this.german&&this.draftInstance&&this.draftInstance!==s?.instance_id?html`<p role="alert">Die Lichtsteuerung wurde neu gestartet. Prüfe Wiederherstellungen und lade einen gespeicherten Entwurf oder beginne einen neuen Vergleich.</p>`:null}
    ${this.german&&this.pairRecovery?html`<p role="alert">Wiederherstellung oder Wartung ungeklärt. Prüfe den Bereich System und Wartung vor einer weiteren Kalibrierung.</p>`:null}
    ${this.german&&pair?html`<button class="stop-action" ?disabled=${this.stopDisabled} @click=${()=>this.stopPair()}>${pair.phase==="stopping"?"Wiederherstellung erneut prüfen":"Vergleich beenden und Licht wiederherstellen"}</button>`:null}
    <p role="status">${confirmed?this.tr("Ausgabe gesendet – beide Leuchten visuell prüfen, erst dann Messpunkt festhalten.","Transport submitted — visually check both lamps before recording."):!accepted?this.tr(active?"Aktuelle Vergleichswerte noch nicht bestätigt.":"Vergleich zuerst starten.","Apply the current targets before recording."):refStatus==="error"||deviceStatus==="error"?this.tr("Ausgabefehler – Messpunkt gesperrt. Leuchten prüfen und Vergleich beenden.","Transport error — recording blocked. Inspect both lamps and stop safely."):this.tr("Warte auf die Ausgabe der aktuellen Werte – Messpunkt noch gesperrt.","Waiting for current-generation transport submission — recording blocked.")}</p>
    ${active&&this.german?[this.reference,this.device].filter(id=>s?.calibration_bindings?.[id]?.transport==="tuya_v35"&&!s.simulation_only).map(id=>{const report=s?.tuya_static_readback?.[id],valid=report?.session_id===active.id&&report.generation===active.generation;return html`<p role="status">${lampName(id)}: ${!valid?"Native Rücklesung ausstehend":report.outcome!=="confirmed"?"Native Rücklesung fehlgeschlagen":report.readback_generation!==undefined?"Unverändertes Ziel – zuletzt nativ bestätigt":"Farbe und Helligkeit nativ zurückgelesen"}. Keine optische Bestätigung.</p>`;}):null}
    ${active?html`<details><summary>${this.tr("Technische Ausgabedetails","Transport details")}</summary><p>Reference transport: ${refStatus}; comparison transport: ${deviceStatus}. No optical confirmation.</p></details>`:null}
    ${this.whiteMode?html`<button ?disabled=${this.disabled||!confirmed||(!!guided&&guided.kind!=="white")} @click=${()=>{if(!confirmed||!this.bindMeasurementReference())return;const a={goal:this.goalKelvin,command:this.native(this.device)?this.outKelvin:rgb(this.command)};this.whitePoints=[...this.whitePoints.filter(p=>p.goal!==a.goal),a].sort((a,b)=>a.goal-b.goal);}}>${this.tr("Weißlichtpunkt festhalten","Record white point")}</button>`:html`<button ?disabled=${this.disabled||!confirmed||(!!guided&&guided.kind!=="colour")} @click=${()=>{if(!confirmed||!this.bindMeasurementReference())return;const a={goal:rgb(this.goal),command:rgb(this.command)};this.points=[...this.points.filter(p=>hex(p.goal)!==this.goal),a];}}>${this.tr("Farbpunkt festhalten","Record colour point")}</button>`}
    <button ?disabled=${this.disabled||!confirmed||(!!guided&&guided.kind!=="brightness")} @click=${()=>{if(!confirmed||!this.bindMeasurementReference())return;this.curve=[...this.curve.filter(p=>p.goal!==this.level/100),{goal:this.level/100,command:this.outLevel/100}].sort((a,b)=>a.goal-b.goal);}}>${this.tr("Helligkeitspunkt festhalten","Record brightness point")}</button>
    <p>${this.german?`Farbpunkte: ${this.points.length} · Helligkeitspunkte: ${this.curve.length} · Weißlichtpunkte: ${this.whitePoints.length}`:`Colour anchors: ${this.points.length}; brightness anchors: ${this.curve.length}; white anchors: ${this.whitePoints.length}`}</p>
    ${this.whitePoints.map((p,i)=>html`<div>${p.goal} K → ${typeof p.command==="number"?p.command+" K":hex(p.command)} <button @click=${()=>this.whitePoints=this.whitePoints.filter((_,j)=>i!==j)}>${this.tr("Weißlichtpunkt entfernen","Remove white point")}</button></div>`)}
    ${this.points.map((p,i)=>html`<div>${hex(p.goal)} → ${hex(p.command)} <button @click=${()=>this.points=this.points.filter((_,j)=>i!==j)}>${this.tr("Farbpunkt entfernen","Remove colour point")}</button></div>`)}
    ${this.curve.map((p,i)=>html`<div>${p.goal*100}% → ${p.command*100}% <button @click=${()=>this.curve=this.curve.filter((_,j)=>i!==j)}>${this.tr("Helligkeitspunkt entfernen","Remove brightness point")}</button></div>`)}
    ${lib?.calibration_drafts?html`<details><summary>Saved calibration drafts · ${lib.calibration_drafts.length}</summary><p>Explicit checkpoints are inactive and do not send lamp commands. Reopen on another browser; review and apply the staged comparison separately. Saving an active profile is a separate action. ${lib.persistent?"Stored locally across engine restart.":"Volatile library — drafts lost on engine restart."}</p>
    ${lib.calibration_drafts.map(d=>html`<button ?disabled=${this.disabled||!this.draftCompatible(d)||(this.german&&this.pairBlocked)} @click=${()=>this.reopen(d)}>Reopen draft: ${d.name} (${this.lights.find(l=>l.id===d.reference)?.name??d.reference} / ${this.lights.find(l=>l.id===d.device)?.name??d.device})</button>`)}
    ${pairDraft&&!this.checkpoint?html`<p>Saved draft already exists for this pair; reopen it before updating.</p>`:null}
    <button ?disabled=${this.disabled||stale||!!lib.fault||!this.valid||!this.title.trim()||!this.validAnchors||!this.validExclusions||this.referenceMismatch||checkpointMismatch|| (!!pairDraft&&!this.checkpoint)} @click=${()=>this.saveCheckpoint()}>${this.tr("Inaktiven Entwurf speichern","Save inactive draft")}</button>
    <button ?disabled=${this.disabled||stale||!!lib.fault||!this.checkpoint} @click=${()=>this.saveCheckpoint(true)}>${this.tr("Gespeicherten Entwurf löschen","Delete saved draft")}</button></details>`:null}
    ${this.sourceConflict?html`<p role="alert">Source profile changed or was removed. Active profile save is blocked. Load the current active profile or start a new draft; the saved checkpoint is retained.</p>`:null}
    <label>${this.tr("Vorhandenes Profil laden","Load existing profile")}<select aria-label=${this.tr("Vorhandenes Profil laden","Load existing profile")} .value=${this.selected} ?disabled=${this.disabled||(this.german&&this.pairBlocked)} @change=${(e:Event)=>{const id=(e.target as HTMLSelectElement).value;if(id)this.load(id);else this.choose(this.device);}}><option value="">${this.tr("Neues Profil","New profile")}</option>${profiles.map(p=>html`<option value=${p.id}>${p.name}</option>`)}</select></label>
    ${this.model&&this.selected?html`<p>Copy the saved model anchors into a new individual profile to tune just this lamp. Unsaved model edits are replaced. Model CT exclusions remain inherited, not copied. The shared profile is not changed. ${this.modelForIndividual?"":"An individual profile may already exist, or the library/source is stale; load the current individual profile instead."}</p><button ?disabled=${!this.modelForIndividual} @click=${()=>this.forkModel()}>Copy saved model to individual profile</button>`:null}
    <label>${this.tr("Profilname","Profile name")}<input .value=${this.title} @input=${(e:Event)=>this.title=(e.target as HTMLInputElement).value}></label>
    <label><input type="checkbox" .checked=${this.model} ?disabled=${!!this.selected} @change=${(e:Event)=>this.model=(e.target as HTMLInputElement).checked}>${this.tr(" Für gleiche Modelle, Firmware und Transport wiederverwenden (sonst nur diese Leuchte)"," Reusable model / firmware / transport profile (otherwise this lamp only)")}</label>
    <label>${this.tr("Niedrigste stabile Helligkeit (%)","Minimum stable brightness (%)")}<input type="number" min="0" max="100" .value=${String(this.minimum)} @input=${(e:Event)=>this.minimum=(e.target as HTMLInputElement).valueAsNumber}></label>
    ${this.native(this.device)||this.excludedCt.length?html`<h3>Excluded native Kelvin / brightness ranges</h3><p>Enter only known unsafe native command values. Do not deliberately reproduce flicker. Inclusive boundaries; model exclusions also apply to individual profiles. Stop a comparison immediately if a lamp flickers.</p>
    ${this.excludedCt.map((range,i)=>html`<div class="cols">${rangeKeys.map(k=>html`<label>${({kelvin_min:"Minimum Kelvin",kelvin_max:"Maximum Kelvin",brightness_min:"Minimum brightness (%)",brightness_max:"Maximum brightness (%)"})[k]}<input aria-label=${"Exclusion "+(i+1)+" "+k} type="number" step="1" .value=${Number.isFinite(range[k])?String(range[k]):""} ?disabled=${this.disabled} @input=${(e:Event)=>this.excludedCt=this.excludedCt.map((r,j)=>i===j?{...r,[k]:(e.target as HTMLInputElement).valueAsNumber}:r)}></label>`)}<button ?disabled=${this.disabled} @click=${()=>this.excludedCt=this.excludedCt.filter((_,j)=>j!==i)}>Remove exclusion</button></div>`)}
    <button ?disabled=${this.disabled||!this.native(this.device)} @click=${()=>this.excludedCt=[...this.excludedCt,{kelvin_min:NaN,kelvin_max:NaN,brightness_min:NaN,brightness_max:NaN}]}>Add CT exclusion</button>
    ${!this.validExclusions?html`<p role="alert">Complete ordered ranges within the enrolled native capability before saving.</p>`:null}`:null}
    <p>${lib?.persistent?"Owner-local persistent library":"Volatile library — profiles lost on restart"}. ${stale?"Library changed: reload the profile or start a new draft.":""} Stop ordinary shows before saving.</p>
    ${!this.validAnchors?html`<p role="alert">Resolve invalid anchors before saving: nonblack colours, ordered nondecreasing brightness and native white commands, and minimum not above the maximum output.</p>`:null}
    ${this.german&&this.pairBlocked?html`<p>Beende zuerst den Vergleich. Danach kannst du die bisherigen Messpunkte als Profil speichern.</p>`:null}
    ${this.german&&!this.meaningfulProfile?html`<p>Erfasse einen Messpunkt, kopiere ein vorhandenes Modellprofil oder ändere bewusst Mindesthelligkeit oder Ausschlüsse. Ein leeres neues Profil kann vorhandene Modellkorrekturen verdrängen.</p>`:null}
    <button ?disabled=${this.disabled||(this.german&&(this.pairBlocked||!this.meaningfulProfile))||!b||!this.title.trim()||stale||!!lib?.fault||!this.validExclusions||!this.validAnchors||this.referenceMismatch||this.sourceConflict||!Number.isFinite(this.minimum)||this.minimum<0||this.minimum>100} @click=${()=>this.save()}>${this.tr("Kalibrierungsprofil speichern / aktivieren","Save calibration profile")}</button>
    <button ?disabled=${this.disabled||!this.valid||!!lib?.fault} @click=${()=>this.project()}>${this.tr("Gemeinsame HA-Zielwerte berechnen","Calculate common-goal HA targets")}</button>
    ${projection?html`<div class="coverage"><h3>${this.tr("A/B-Vergleich vorbereiten","Staged A/B comparison")}</h3><p>Keep the reference unchanged. Prepare A (uncorrected common goal) or B (active correction, rounded to the raw comparison RGB8 input). Then explicitly Apply. No automatic switching; stop to restore originals. For an RGB-only counterpart of a Kelvin goal, A is undefined and must be chosen manually.</p><button ?disabled=${this.disabled||!this.baselinePossible} @click=${()=>this.stageBaseline()}>${this.tr("A – ohne Korrektur vorbereiten","Prepare A — uncorrected")}</button><button ?disabled=${this.disabled||!this.currentProjection?.targets[this.device]?.corrected} @click=${()=>this.stageCorrected()}>${this.tr("B – mit Korrektur vorbereiten","Prepare B — calibrated")}</button></div><label>${this.tr("Vorgeschlagene HA-Szenenwerte","Proposed HA scene entities")}<textarea aria-label=${this.tr("Vorgeschlagene HA-Zielwerte","Common-goal HA targets")} readonly rows="8" style="width:100%;box-sizing:border-box" .value=${JSON.stringify(Object.fromEntries(Object.entries(projection.targets).map(([id,value])=>[this.lights.find(l=>l.id===id)?.entity_id??id,value.ha])),null,2)}></textarea></label><p>Proposal only, not physical feedback or a scene write. Recalculate after editing the goal.</p>`:null}
    <button ?disabled=${this.disabled||(this.german&&this.pairBlocked)||!this.selected||stale||this.sourceConflict} @click=${()=>this.save(true)}>${this.tr("Kalibrierungsprofil löschen","Delete calibration profile")}</button>`;
  }
  static styles=css`:host{display:block;min-width:0}[hidden]{display:none!important}.steps{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,10rem),1fr));gap:8px;list-style-position:inside;padding:0}.steps li{border:1px solid var(--divider-color);border-radius:8px;padding:10px}.steps li[aria-current=step]{border:2px solid var(--primary-color);font-weight:600}.guided-main{border:1px solid var(--divider-color);border-radius:12px;padding:14px;margin:12px 0}.guided-main h4{margin:0 0 8px}.guide button[aria-pressed=true]{border:2px solid var(--primary-color);font-weight:600}.main-action{background:#17486b!important;background:color-mix(in srgb,var(--primary-color,#237db8) 40%,#000)!important;color:#fff!important;font-weight:600;min-height:48px;width:100%;margin:8px 0!important}.stop-action{font-weight:600;width:100%;min-height:48px;margin:8px 0!important}.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,13rem),1fr));gap:12px}label{display:block;margin:8px 0}select,input:not([type=checkbox]){display:block;width:100%;box-sizing:border-box}button,input,select{font:inherit;min-height:44px;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:6px;padding:6px}button{margin:4px}button:disabled{opacity:.5}.guide{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,10rem),1fr));gap:4px}.guide button{margin:0}progress{width:100%}summary{cursor:pointer;padding:8px 0;min-block-size:44px;align-content:center;box-sizing:border-box}.coverage{border-top:1px solid var(--divider-color);padding:8px 0;overflow-wrap:anywhere}.coverage h4{margin:4px 0}input[type=color]{padding:4px;min-height:56px}.compare-intro,.comparison-preview article{border:1px solid var(--divider-color);border-radius:12px;padding:12px}.comparison-preview h4{margin:0 0 8px;overflow-wrap:anywhere}.comparison-preview small{display:block;margin:0 0 8px;color:var(--secondary-text-color)}.next-action{margin:4px 0}.adjust-actions{display:flex;flex-wrap:wrap;gap:6px}.adjust-actions button{margin:0;flex:1 1 5rem}.compare-intro .steps{grid-template-columns:repeat(2,minmax(0,1fr));gap:4px;margin:6px 0}.compare-intro .steps li{padding:6px;overflow-wrap:anywhere}.white-choice{min-width:0}.white-sample{display:block;height:24px;border-radius:6px;border:1px solid var(--divider-color)}input.white-gradient{background:linear-gradient(90deg,#ffb35a,#fff0d9,#d5e5ff);accent-color:var(--primary-color)}.sample{display:block;min-height:54px;border:1px solid var(--divider-color);border-radius:8px}p{color:var(--secondary-text-color)}`;
}
if (!customElements.get("lightcadence-calibration")) customElements.define("lightcadence-calibration",CalibrationAssistant);
