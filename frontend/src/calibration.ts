import {LitElement, html, css} from "lit";
type Binding={model:string;firmware:string;transport:string;device_id?:string};
type Point={goal:number[];command:number[]};
type Level={goal:number;command:number};
type WhitePoint={goal:number;command:number|number[]};
export type CalibrationRow={id:string;name:string;selector:Binding;points:Point[];brightness:Level[];minimum:number;revision:number;white_points?:WhitePoint[]};
type Raw=({rgb:number[]}|{kelvin:number})&{brightness:number};
type Target={red:number;green:number;blue:number;brightness:number;kelvin?:number};
type Comparison={reference:string;targets:Record<string,Target>};
type Session={id:string;phase:string;revision:number;generation?:number;devices:string[];comparison?:Comparison};
export type TransportStatus={session_id:string;generation:number;outcome:string;sequence?:number|null};
type Snap={transport_status?:Record<string,TransportStatus>;instance_id:string;calibration_bindings?:Record<string,Binding>;sessions:Session[];library?:{revision:number;calibrations?:CalibrationRow[];fault:boolean;persistent:boolean}};
type Lamp={id:string;name:string;entity_id?:string;transport?:{kind?:string;white_kelvin?:number;ct_min_kelvin?:number;ct_max_kelvin?:number}|null};
export type Projection={instance_id:string;revision:number;targets:Record<string,{ha:Record<string,unknown>;native:Record<string,unknown>}>};
export type CalibrationCommand=
  {op:"calibration_project";instance_id:string;revision:number;devices:string[];targets:Record<string,Raw>}|
  {op:"calibration_start";request_id:string;instance_id:string;devices:string[];reference:string;targets:Record<string,Raw>}|
  {op:"calibration_adjust";instance_id:string;session_id:string;revision:number;targets:Record<string,Raw>}|
  {op:"library_save"|"library_delete";kind:"calibrations";instance_id:string;revision:number;id:string|null;value:Record<string,unknown>|null};
const hex=(rgb:number[])=>"#"+rgb.map(v=>v.toString(16).padStart(2,"0")).join("");
const rgb=(value:string)=>[1,3,5].map(i=>parseInt(value.slice(i,i+2),16));
const toHex=(t:Target)=>hex([t.red,t.green,t.blue].map(v=>Math.round(255*(v<=.0031308?12.92*v:1.055*v**(1/2.4)-.055))));
class CalibrationAssistant extends LitElement {
  static properties={lights:{attribute:false},snapshot:{attribute:false},projection:{attribute:false},disabled:{type:Boolean},reference:{state:true},device:{state:true},goal:{state:true},command:{state:true},level:{state:true},outLevel:{state:true},points:{state:true},curve:{state:true},minimum:{state:true},title:{state:true},model:{state:true},selected:{state:true},draftRevision:{state:true},draftInstance:{state:true},projectionGoal:{state:true},whiteMode:{state:true},goalKelvin:{state:true},outKelvin:{state:true},whitePoints:{state:true}};
  declare lights:Lamp[];declare snapshot?:Snap;declare projection?:Projection;declare disabled:boolean;
  declare reference:string;declare device:string;declare goal:string;declare command:string;declare level:number;declare outLevel:number;declare points:Point[];declare curve:Level[];declare minimum:number;declare title:string;declare model:boolean;declare selected:string;declare draftRevision:number;declare draftInstance:string;declare projectionGoal:string;declare whiteMode:boolean;declare goalKelvin:number;declare outKelvin:number;declare whitePoints:WhitePoint[];
  constructor(){super();this.lights=[];this.disabled=false;this.reference="";this.device="";this.goal="#ffffff";this.command="#ffffff";this.level=50;this.outLevel=50;this.points=[];this.curve=[];this.minimum=1;this.title="";this.model=false;this.selected="";this.draftRevision=-1;this.draftInstance="";this.projectionGoal="";this.whiteMode=false;this.goalKelvin=3000;this.outKelvin=3000;this.whitePoints=[];}
  private emit(command:CalibrationCommand){this.dispatchEvent(new CustomEvent("calibration-command",{detail:command,bubbles:true,composed:true}));}
  private get comparisons(){return this.snapshot?.sessions.filter(s=>s.phase==="running"&&s.comparison&&s.devices.length===2&&s.devices.includes(s.comparison.reference)&&s.devices.every(id=>this.snapshot?.calibration_bindings?.[id]&&s.comparison?.targets[id]))??[];}
  private get active(){return this.comparisons.find(s=>s.comparison!.reference===this.reference&&s.devices.includes(this.device));}
  private resume(id:string){const a=this.comparisons.find(s=>s.id===id);if(!a?.comparison||this.disabled)return;const ref=a.comparison.reference,device=a.devices.find(d=>d!==ref)!;const goal=a.comparison.targets[ref],command=a.comparison.targets[device];if(this.reference!==ref||this.device!==device)this.choose(device);this.reference=ref;this.whiteMode=goal.kelvin!==undefined;this.goal=toHex(goal);this.command=toHex(command);this.goalKelvin=goal.kelvin??3000;this.outKelvin=command.kelvin??3000;this.level=goal.brightness*100;this.outLevel=command.brightness*100;this.projectionGoal="";}
  private get goalKey(){return JSON.stringify([this.snapshot?.instance_id,this.reference,this.device,this.whiteMode,this.whiteMode?this.goalKelvin:this.goal,this.level]);}
  private native(id:string){const t=this.lights.find(l=>l.id===id)?.transport;return t?.kind==="yeelight_tcp"&&t.ct_min_kelvin!==undefined?t:undefined;}
  private inRange(id:string,k:number){const t=this.native(id);return !!t&&Number.isInteger(k)&&k>=t.ct_min_kelvin!&&k<=t.ct_max_kelvin!;}
  private get valid(){return !!this.reference&&!!this.device&&this.reference!==this.device&&[this.level,this.outLevel].every(v=>Number.isFinite(v)&&v>=1&&v<=100)&&(!this.whiteMode||(this.inRange(this.reference,this.goalKelvin)&&(!this.native(this.device)||this.inRange(this.device,this.outKelvin))));}
  private get targets():Record<string,Raw>{return {[this.reference]:{...(this.whiteMode?{kelvin:this.goalKelvin}:{rgb:rgb(this.goal)}),brightness:this.level/100},[this.device]:{...(this.whiteMode&&this.native(this.device)?{kelvin:this.outKelvin}:{rgb:rgb(this.command)}),brightness:this.outLevel/100}};}
  private matchesTarget(t:Target|undefined,raw:Raw){return !!t&&Math.abs(t.brightness-raw.brightness)<1e-8&&("kelvin" in raw?t.kelvin===raw.kelvin:t.kelvin===undefined&&toHex(t)===hex(raw.rgb));}
  private transportState(a:Session|undefined,id:string){
    const status=this.snapshot?.transport_status?.[id];
    if(!a||!status||a.generation===undefined||status.session_id!==a.id||status.generation!==a.generation)return "pending";
    return status.outcome==="submitted_unverified"||status.outcome==="deduplicated_unverified"?"ready":"error";
  }
  private compare(){const s=this.snapshot;if(!s||!this.valid||this.disabled)return;const a=this.active;
    if(a)this.emit({op:"calibration_adjust",instance_id:s.instance_id,session_id:a.id,revision:a.revision,targets:this.targets});
    else this.emit({op:"calibration_start",instance_id:s.instance_id,request_id:Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join(""),devices:[this.reference,this.device],reference:this.reference,targets:this.targets});}
  private project(){const s=this.snapshot;if(!s?.library||!this.valid||this.disabled)return;
    const ids=[this.reference,this.device],t:Raw={...(this.whiteMode?{kelvin:this.goalKelvin}:{rgb:rgb(this.goal)}),brightness:this.level/100};
    this.projectionGoal=this.goalKey;
    this.emit({op:"calibration_project",instance_id:s.instance_id,revision:s.library.revision,devices:ids,targets:Object.fromEntries(ids.map(d=>[d,t]))});}
  private choose(device:string){this.device=device;this.selected="";this.points=[];this.curve=[];this.whitePoints=[];this.minimum=1;this.title="";this.model=false;this.draftRevision=this.snapshot?.library?.revision??-1;this.draftInstance=this.snapshot?.instance_id??"";this.projectionGoal="";}
  private load(id:string){const row=this.snapshot?.library?.calibrations?.find(p=>p.id===id);if(!row)return;this.selected=id;this.title=row.name;this.model=!row.selector.device_id;this.points=structuredClone(row.points);this.curve=structuredClone(row.brightness);this.whitePoints=structuredClone(row.white_points??[]);this.minimum=row.minimum*100;this.draftRevision=this.snapshot?.library?.revision??-1;this.draftInstance=this.snapshot?.instance_id??"";}
  // Only an acknowledged mutation may advance the draft fence. Polls and failed writes never do.
  confirmed(command:CalibrationCommand,s:Snap){if((command.op!=="library_save"&&command.op!=="library_delete")||!s.library||s.instance_id!==this.draftInstance||command.instance_id!==this.draftInstance||command.revision!==this.draftRevision||s.library.revision!==command.revision+1||command.id!==(this.selected||null))return;
    if(command.op==="library_delete"){this.selected="";this.title="";this.points=[];this.curve=[];this.whitePoints=[];this.minimum=1;this.model=false;this.draftRevision=s.library.revision;return;}
    const selector=command.value?.selector as Binding|undefined,b=s.calibration_bindings?.[this.device];if(!selector||!b||selector.model!==b.model||selector.firmware!==b.firmware||selector.transport!==b.transport||(selector.device_id??null)!==(this.model?null:this.device))return;
    const row=s.library.calibrations?.find(p=>(!command.id||p.id===command.id)&&p.selector.model===selector.model&&p.selector.firmware===selector.firmware&&p.selector.transport===selector.transport&&p.selector.device_id===selector.device_id);if(!row)return;this.selected=row.id;this.draftRevision=s.library.revision;}
  private save(remove=false){const s=this.snapshot,b=s?.calibration_bindings?.[this.device],lib=s?.library;if(!s||!b||!lib||this.disabled||s.instance_id!==this.draftInstance||lib.revision!==this.draftRevision)return;
    const value={name:this.title,selector:{...b,...(this.model?{}:{device_id:this.device})},points:this.points,brightness:this.curve,minimum:this.minimum/100,...(this.whitePoints.length?{white_points:this.whitePoints}:{})};
    this.emit({op:remove?"library_delete":"library_save",kind:"calibrations",instance_id:s.instance_id,revision:this.draftRevision,id:this.selected||null,value:remove?null:value});}
  render(){const s=this.snapshot,lib=s?.library,b=s?.calibration_bindings?.[this.device],active=this.active;
    const lamps=this.lights.filter(l=>s?.calibration_bindings?.[l.id]&&(this.whiteMode||l.transport?.white_kelvin===undefined));
    const profiles=(lib?.calibrations??[]).filter(p=>b&&p.selector.model===b.model&&p.selector.firmware===b.firmware&&p.selector.transport===b.transport&&(!p.selector.device_id||p.selector.device_id===this.device));
    const accepted=active?.comparison&&this.matchesTarget(active.comparison.targets[this.reference],this.targets[this.reference])&&this.matchesTarget(active.comparison.targets[this.device],this.targets[this.device]);
    const refStatus=this.transportState(active,this.reference),deviceStatus=this.transportState(active,this.device);
    const confirmed=!!accepted&&refStatus==="ready"&&deviceStatus==="ready";
    const stale=this.draftRevision!==lib?.revision||this.draftInstance!==s?.instance_id;
    return html`<p>Visual comparison — RGB or explicit native Kelvin reference. Compare sends real light commands only after pressing Start/Apply. Raw test targets bypass calibration. Stop the comparison in Running shows to restore originals. Other HA/LAN clients are not intercepted.</p>
    ${this.comparisons.length?html`<p>Running comparisons on the server — reopen without sending commands. Switching pairs resets the unsaved profile draft.</p>${this.comparisons.map(a=>html`<button ?disabled=${this.disabled} @click=${()=>this.resume(a.id)}>Resume comparison: ${a.devices.map(id=>this.lights.find(l=>l.id===id)?.name??id).join(" / ")}</button>`)}`:null}
    <label><input type="checkbox" aria-label="Native Kelvin comparison" .checked=${this.whiteMode} ?disabled=${this.disabled||!!active} @change=${(e:Event)=>{this.whiteMode=(e.target as HTMLInputElement).checked;this.reference="";if(!this.whiteMode&&this.lights.find(l=>l.id===this.device)?.transport?.white_kelvin!==undefined)this.choose("");}}> Native Kelvin reference (enrolled Yeelight TCP only)</label>
    <div class="cols"><label>Reference lamp<select aria-label="Calibration reference" .value=${this.reference} ?disabled=${this.disabled||!!active} @change=${(e:Event)=>this.reference=(e.target as HTMLSelectElement).value}><option value="">Choose reference</option>${lamps.filter(l=>!this.whiteMode||!!this.native(l.id)).map(l=>html`<option value=${l.id}>${l.name}</option>`)}</select></label>
    <label>Lamp to calibrate<select aria-label="Calibration lamp" .value=${this.device} ?disabled=${this.disabled||!!active} @change=${(e:Event)=>this.choose((e.target as HTMLSelectElement).value)}><option value="">Choose lamp</option>${lamps.map(l=>html`<option value=${l.id}>${l.name}</option>`)}</select></label>
    ${this.whiteMode?html`<label>Reference Kelvin<input aria-label="Calibration goal Kelvin" type="number" min="1700" max="6500" step="1" .value=${String(this.goalKelvin)} @input=${(e:Event)=>this.goalKelvin=(e.target as HTMLInputElement).valueAsNumber}></label>`:html`<label>Reference colour<input aria-label="Calibration goal colour" type="color" .value=${this.goal} @input=${(e:Event)=>this.goal=(e.target as HTMLInputElement).value}></label>`}
    ${this.whiteMode&&this.native(this.device)?html`<label>Adjusted Kelvin<input aria-label="Calibration command Kelvin" type="number" min="1700" max="6500" step="1" .value=${String(this.outKelvin)} @input=${(e:Event)=>this.outKelvin=(e.target as HTMLInputElement).valueAsNumber}></label>`:html`<label>Adjusted lamp colour<input aria-label="Calibration command colour" type="color" .value=${this.command} @input=${(e:Event)=>this.command=(e.target as HTMLInputElement).value}></label>`}
    <label>Reference brightness (%)<input type="number" min="1" max="100" .value=${String(this.level)} @input=${(e:Event)=>this.level=(e.target as HTMLInputElement).valueAsNumber}></label>
    <label>Adjusted brightness (%)<input type="number" min="1" max="100" .value=${String(this.outLevel)} @input=${(e:Event)=>this.outLevel=(e.target as HTMLInputElement).valueAsNumber}></label></div>
    <button ?disabled=${this.disabled||!this.valid} @click=${()=>this.compare()}>${active?"Apply comparison targets":"Start comparison"}</button>
    <p role="status">${confirmed?"Transport submitted — visually check both lamps before recording.":!accepted?"Apply the current targets before recording.":refStatus==="error"||deviceStatus==="error"?"Transport error — recording blocked. Inspect both lamps and stop safely.":"Waiting for current-generation transport submission — recording blocked."}</p>
    ${active?html`<p>Reference transport: ${refStatus}; comparison transport: ${deviceStatus}. No optical confirmation.</p>`:null}
    ${this.whiteMode?html`<button ?disabled=${this.disabled||!confirmed} @click=${()=>{const a={goal:this.goalKelvin,command:this.native(this.device)?this.outKelvin:rgb(this.command)};this.whitePoints=[...this.whitePoints.filter(p=>p.goal!==a.goal),a].sort((a,b)=>a.goal-b.goal);}}>Record white point</button>`:html`<button ?disabled=${this.disabled||!confirmed} @click=${()=>{const a={goal:rgb(this.goal),command:rgb(this.command)};this.points=[...this.points.filter(p=>hex(p.goal)!==this.goal),a];}}>Record colour point</button>`}
    <button ?disabled=${this.disabled||!confirmed} @click=${()=>{this.curve=[...this.curve.filter(p=>p.goal!==this.level/100),{goal:this.level/100,command:this.outLevel/100}].sort((a,b)=>a.goal-b.goal);}}>Record brightness point</button>
    <p>Colour anchors: ${this.points.length}; brightness anchors: ${this.curve.length}; white anchors: ${this.whitePoints.length}</p>
    ${this.whitePoints.map((p,i)=>html`<div>${p.goal} K → ${typeof p.command==="number"?p.command+" K":hex(p.command)} <button @click=${()=>this.whitePoints=this.whitePoints.filter((_,j)=>i!==j)}>Remove white point</button></div>`)}
    ${this.points.map((p,i)=>html`<div>${hex(p.goal)} → ${hex(p.command)} <button @click=${()=>this.points=this.points.filter((_,j)=>i!==j)}>Remove colour point</button></div>`)}
    ${this.curve.map((p,i)=>html`<div>${p.goal*100}% → ${p.command*100}% <button @click=${()=>this.curve=this.curve.filter((_,j)=>i!==j)}>Remove brightness point</button></div>`)}
    <label>Load existing profile<select aria-label="Load existing profile" .value=${this.selected} @change=${(e:Event)=>{const id=(e.target as HTMLSelectElement).value;if(id)this.load(id);else this.choose(this.device);}}><option value="">New profile</option>${profiles.map(p=>html`<option value=${p.id}>${p.name}</option>`)}</select></label>
    <label>Profile name<input .value=${this.title} @input=${(e:Event)=>this.title=(e.target as HTMLInputElement).value}></label>
    <label><input type="checkbox" .checked=${this.model} ?disabled=${!!this.selected} @change=${(e:Event)=>this.model=(e.target as HTMLInputElement).checked}> Reusable model / firmware / transport profile (otherwise this lamp only)</label>
    <label>Minimum stable brightness (%)<input type="number" min="0" max="100" .value=${String(this.minimum)} @input=${(e:Event)=>this.minimum=(e.target as HTMLInputElement).valueAsNumber}></label>
    <p>${lib?.persistent?"Owner-local persistent library":"Volatile library — profiles lost on restart"}. ${stale?"Library changed: reload the profile or start a new draft.":""} Stop ordinary shows before saving.</p>
    <button ?disabled=${this.disabled||!b||!this.title.trim()||stale||!!lib?.fault||!Number.isFinite(this.minimum)||this.minimum<0||this.minimum>100} @click=${()=>this.save()}>Save calibration profile</button>
    <button ?disabled=${this.disabled||!this.valid||!!lib?.fault} @click=${()=>this.project()}>Calculate common-goal HA targets</button>
    ${this.projection&&this.projectionGoal===this.goalKey&&this.projection.instance_id===s?.instance_id&&this.projection.revision===lib?.revision?html`<label>Proposed HA scene entities<textarea aria-label="Common-goal HA targets" readonly rows="8" style="width:100%;box-sizing:border-box" .value=${JSON.stringify(Object.fromEntries(Object.entries(this.projection.targets).map(([id,value])=>[this.lights.find(l=>l.id===id)?.entity_id??id,value.ha])),null,2)}></textarea></label><p>Proposal only, not physical feedback or a scene write. Recalculate after editing the goal.</p>`:null}
    <button ?disabled=${this.disabled||!this.selected||stale} @click=${()=>this.save(true)}>Delete calibration profile</button>`;
  }
  static styles=css`:host{display:block;min-width:0}.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,13rem),1fr));gap:12px}label{display:block;margin:8px 0}select,input:not([type=checkbox]){display:block;width:100%;box-sizing:border-box}button,input,select{font:inherit;min-height:44px;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:6px;padding:6px}button{margin:4px}button:disabled{opacity:.5}input[type=color]{padding:4px}p{color:var(--secondary-text-color)}`;
}
customElements.define("lightcadence-calibration",CalibrationAssistant);
