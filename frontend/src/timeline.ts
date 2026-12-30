import {LitElement, html, css, type PropertyValues} from "lit";

type Leaf={kind:string;period_seconds:number;brightness:number;color:number[];width:number;kelvin?:number};
type Key={time:number;value:number;curve:"linear"|"hold"|"smooth"};
type Clip={start:number;duration:number;fade_in:number;fade_out:number;layer:{effect:Leaf;opacity:number;blend:"over"|"add"|"max"};keyframes:Key[]};
export type TempoPoint={beat:number;bpm:number};
export type TimelineMarker={time:number;name:string};
export type Timing={tempo_map?:TempoPoint[];markers?:TimelineMarker[]};
export function validTiming(timing:Timing,duration:number){
  const tempo=timing.tempo_map,markers=timing.markers??[];
  return (!tempo||(tempo.length>0&&tempo[0].beat===0&&tempo.every((p,i)=>Number.isFinite(p.beat)&&p.beat>=0&&p.beat<=duration&&Number.isFinite(p.bpm)&&p.bpm>0&&(i===0||p.beat>tempo[i-1].beat))))&&markers.every((m,i)=>Number.isFinite(m.time)&&m.time>=0&&m.time<=duration&&!!m.name.trim()&&(i===0||m.time>markers[i-1].time));
}
export type Track={name:string;clips:Clip[];devices?:string[]};

class TimelineEditor extends LitElement {
  static properties={documentRevision:{type:Number},tracks:{attribute:false},loop:{type:Boolean},locked:{type:Boolean},lamps:{attribute:false},timing:{attribute:false},guided:{type:Boolean},sampleAllowed:{type:Boolean},selected:{state:true}};
  declare documentRevision:number;
  declare tracks:Track[];
  declare timing:Timing;
  declare loop:boolean;
  declare locked:boolean;
  declare selected:string;
  declare guided:boolean;
  declare sampleAllowed:boolean;
  declare lamps:{id:string;name:string}[];
  private drag?:{pointer:number;bar:HTMLElement;tracks:Track[];i:number;j:number;x:number;start:number;duration:number;total:number;width:number;next:number};
  constructor(){super();this.documentRevision=0;this.tracks=[];this.timing={};this.loop=true;this.locked=false;this.lamps=[];this.selected="";this.guided=false;this.sampleAllowed=false;}
  protected willUpdate(changed:PropertyValues<this>){
    if(changed.has("documentRevision")){
      // A loaded scene or staged import is a different editing document, even
      // when the same track/clip indices exist. Never carry the old inspector.
      this.selected="";
      const d=this.drag;this.drag=undefined;
      if(d){d.bar.style.transform="";if(d.bar.hasPointerCapture(d.pointer))d.bar.releasePointerCapture(d.pointer);}
    }
  }
  private change(tracks:Track[],loop=this.loop){
    if(this.locked)return;
    this.dispatchEvent(new CustomEvent("timeline-change",{detail:{tracks,loop},bubbles:true,composed:true}));
  }
  private changeTiming(timing:Timing){
    if(this.locked)return;
    this.dispatchEvent(new CustomEvent("timing-change",{detail:timing,bubbles:true,composed:true}));
  }
  private editTiming(fn:(timing:Timing)=>void){
    const next=structuredClone(this.timing);fn(next);this.changeTiming(next);
  }
  private edit(fn:(tracks:Track[])=>void){const next=structuredClone(this.tracks);fn(next);this.change(next);}
  private trackMove(i:number,delta:number){this.edit(t=>{const dest=i+delta;if(dest>=0&&dest<t.length){[t[i],t[dest]]=[t[dest],t[i]];}});this.selected="";}
  private clipMove(i:number,j:number,delta:number){this.edit(t=>{const clips=t[i].clips,k=j+delta;if(k>=0&&k<clips.length){[clips[j],clips[k]]=[clips[k],clips[j]];}});this.selected="";}
  private addClip(i:number){this.edit(t=>{const clips=t[i].clips;const start=clips.reduce((n,c)=>Math.max(n,Number.isFinite(c.start+c.duration)?c.start+c.duration:0),0);clips.push({start,duration:4,fade_in:0,fade_out:0,layer:{effect:{kind:"static",period_seconds:4,brightness:.7,color:[1,0,0],width:.25},opacity:1,blend:"over"},keyframes:[]});this.selected=i+"/"+(clips.length-1);});}
  private setClip(i:number,j:number,fn:(clip:Clip)=>void){this.edit(t=>fn(t[i].clips[j]));}
  private tr(de:string,en:string){return this.guided?de:en;}
  private effectName(kind:string){return this.guided?({static:"Einfarbig",white:"Weißlicht",rainbow:"Regenbogen",scanner:"Lauflicht",pulse:"Pulsieren",audio_spectrum:"Musikreaktiv",audio_beat:"Beat-Akzente"} as Record<string,string>)[kind]??kind:kind;}
  private selectPhase(i:number,j:number){
    if(this.locked||!this.tracks[i]?.clips[j])return;
    this.selected=i+"/"+j;
    if(this.guided)void this.updateComplete.then(()=>{
      const target=this.renderRoot.querySelector<HTMLElement>("#phase-inspector");
      if(target){target.scrollIntoView({block:"start",behavior:"auto"});target.focus({preventScroll:true});}
    });
  }
  private phaseSample(i:number,j:number,midpoint:boolean){
    const c=this.tracks[i]?.clips[j];
    if(this.locked||!this.guided||!this.sampleAllowed||this.timing.tempo_map||!c||
      !Number.isFinite(c.start+c.duration)||c.start<0||c.duration<=0)return;
    const at=c.start+(midpoint?c.duration/2:0);
    this.dispatchEvent(new CustomEvent("timeline-sample-select",{detail:at,bubbles:true,composed:true}));
  }
  private appendPhase(i:number,j:number){
    if(this.locked||!this.tracks[i]?.clips[j])return;
    const clips=this.tracks[i].clips;
    if(clips.some(c=>!Number.isFinite(c.start+c.duration)||c.start<0||c.duration<=0))return;
    const end=Math.max(...clips.map(c=>c.start+c.duration));
    const copy=structuredClone(clips[j]);copy.start=end;
    if(!Number.isFinite(end+copy.duration)||end+copy.duration<=end)return;
    this.edit(ts=>ts[i].clips.push(copy));
    this.selected=i+"/"+clips.length;
  }
  private renderOverview(duration:number,unit:string){
    const count=this.tracks.reduce((n,t)=>n+t.clips.length,0);
    return html`<section class="phase-overview" aria-label="Showablauf">
      <h4>Showablauf</h4>
      <p><strong>${duration.toFixed(2)} ${unit}</strong> · ${this.tracks.length} Lichtspuren · ${count} Zeitabschnitte · ${this.loop?"Wiederholung":"Einmalige Show"}</p>
      <p>Wähle eine Lichtspur für die beteiligten Leuchten und füge Zeitabschnitte hinzu. Mehrere Spuren dürfen parallel laufen. Überlappungen werden in der Reihenfolge des Editors gemischt; Lücken enthalten keinen eigenen Lichtabschnitt.</p>
      ${this.tracks.map((t,i)=>html`<div class="phase-track"><strong>${t.name||"Lichtspur "+(i+1)}</strong><small>${t.devices===undefined?"Alle ausgewählten Leuchten":t.devices.map(id=>this.lamps.find(l=>l.id===id)?.name??"Nicht in Auswahl").join(", ")||"Keine Leuchten ausgewählt"}</small>
        ${t.clips.length?[...t.clips.entries()].sort((a,b)=>a[1].start-b[1].start||a[0]-b[0]).map(([j,c])=>html`<div class="phase-row"><div><strong>${this.effectName(c.layer.effect.kind)}</strong><small>${Number.isFinite(c.start+c.duration)&&c.start>=0&&c.duration>0?c.start.toFixed(2)+" – "+(c.start+c.duration).toFixed(2)+" "+unit:"Zeitwerte prüfen"} · ${Math.round(c.layer.effect.brightness*100)} % · Ein/Ausblendung ${c.fade_in}/${c.fade_out} ${unit}</small></div><button ?disabled=${this.locked} @click=${()=>this.selectPhase(i,j)}>Abschnitt bearbeiten</button></div>`):html`<p>Noch kein Zeitabschnitt.</p>`}
      </div>`)}
      ${!count?html`<p>Beginne mit einer Lichtspur. Es wird noch kein Licht ausgegeben.</p>`:""}
    </section>`;
  }
  private dragStart(e:PointerEvent,i:number,j:number,total:number){
    if(this.locked||!e.isPrimary||e.button!==0||this.drag)return;
    const bar=e.currentTarget as HTMLElement, lane=bar.parentElement, clip=this.tracks[i]?.clips[j];
    if(!lane||!clip||!Number.isFinite(clip.start+clip.duration)||clip.duration<=0)return;
    const width=lane.getBoundingClientRect().width;
    if(width<=0)return;
    this.selected=i+"/"+j;
    this.drag={pointer:e.pointerId,bar,tracks:this.tracks,i,j,x:e.clientX,start:clip.start,duration:clip.duration,total,width,next:clip.start};
    bar.setPointerCapture(e.pointerId);
  }
  private dragMove(e:PointerEvent){
    const d=this.drag;
    if(!d||e.pointerId!==d.pointer)return;
    if(this.locked||this.tracks!==d.tracks){this.dragEnd(e,false);return;}
    // The ruler is fixed for the gesture. Numeric editing can extend the end.
    d.next=Math.max(0,Math.min(Math.max(0,d.total-d.duration),Math.round((d.start+(e.clientX-d.x)*d.total/d.width)*10)/10));
    d.bar.style.transform="translateX("+((d.next-d.start)/d.total*d.width)+"px)";
  }
  private dragEnd(e:PointerEvent,commit:boolean){
    const d=this.drag;
    if(!d||e.pointerId!==d.pointer)return;
    this.drag=undefined;d.bar.style.transform="";
    if(d.bar.hasPointerCapture(e.pointerId))d.bar.releasePointerCapture(e.pointerId);
    if(commit&&!this.locked&&this.tracks===d.tracks&&Math.abs(e.clientX-d.x)>3&&d.next!==d.start)this.setClip(d.i,d.j,c=>c.start=d.next);
  }
  disconnectedCallback(){
    if(this.drag){this.drag.bar.style.transform="";this.drag=undefined;}
    super.disconnectedCallback();
  }
  private hex(rgb:number[]){return "#"+rgb.map(v=>Math.round(255*(v<=.0031308?12.92*v:1.055*Math.pow(v,1/2.4)-.055)).toString(16).padStart(2,"0")).join("");}
  private rgb(hex:string){return [1,3,5].map(i=>{const v=parseInt(hex.slice(i,i+2),16)/255;return v<=.04045?v/12.92:Math.pow((v+.055)/1.055,2.4);});}
  render(){
    const duration=this.tracks.reduce((d,t)=>t.clips.reduce((n,c)=>Math.max(n,Number.isFinite(c.start+c.duration)?c.start+c.duration:0),d),0);
    const total=duration||1;
    const unit=this.timing.tempo_map?"beat":"s";
    const hasTimingContent=this.tracks.some(t=>t.clips.length>0)||!!this.timing.markers?.length;
    const [i,j]=this.selected.split("/").map(Number),clip=this.selected?this.tracks[i]?.clips[j]:undefined;
    // Dynamic options are inserted after the select value binding on first render.
    // Bind option.selected too, so opening a saved non-default clip reflects its model.
    return html`<section aria-label="Timeline editor"><h3>${this.tr("Zeitablauf gestalten","Timeline Studio")}</h3><p>${this.tr("Plane Lichtphasen und Übergänge. Änderungen bleiben im Entwurf. Die Vorschau berechnet nur Zielwerte.","Tracks and clips mix bottom to top in list order. No output until explicit start. Drag within the ruler (0.1 "+unit+" snap); numeric editing can extend the timeline. Effect periods remain in seconds.")}</p>
    ${this.guided?this.renderOverview(duration,unit):""}
    <label>${this.tr("Zeiteinheit","Timebase")} <select aria-label=${this.tr("Zeiteinheit","Timeline timebase")} .value=${this.timing.tempo_map?"beats":"seconds"} ?disabled=${this.locked||hasTimingContent} @change=${(e:Event)=>this.changeTiming((e.target as HTMLSelectElement).value==="beats"?{tempo_map:[{beat:0,bpm:120}]}:{})}><option value="seconds">${this.tr("Sekunden","Seconds")}</option><option value="beats">${this.tr("Musikalische Schläge","Musical beats")}</option></select></label>
    ${hasTimingContent?html`<p>${this.tr("Zeiteinheit bleibt bei vorhandenen Abschnitten oder Markern unverändert.","Timebase is fixed while clips or markers exist to avoid reinterpreting authored timing.")}</p>`:""}
    ${this.timing.tempo_map?html`<h3>Tempo map</h3><p>Beat zero and strictly increasing tempo changes. This is authored tempo, not detected audio synchronization.</p>
    ${this.timing.tempo_map.map((p,i)=>html`<div class="key"><label>Beat <input aria-label=${"Tempo "+(i+1)+" beat"} type="number" min="0" step="any" .value=${String(p.beat)} ?disabled=${this.locked||i===0} @change=${(e:Event)=>this.editTiming(t=>t.tempo_map![i].beat=(e.target as HTMLInputElement).valueAsNumber)}></label><label>BPM <input aria-label=${"Tempo "+(i+1)+" BPM"} type="number" min="0" step="any" .value=${String(p.bpm)} ?disabled=${this.locked} @change=${(e:Event)=>this.editTiming(t=>t.tempo_map![i].bpm=(e.target as HTMLInputElement).valueAsNumber)}></label><button ?disabled=${this.locked||i===0} @click=${()=>this.editTiming(t=>t.tempo_map!.splice(i,1))}>Remove tempo</button></div>`)}
    <button ?disabled=${this.locked||(this.timing.tempo_map.at(-1)?.beat??0)>=duration} @click=${()=>this.editTiming(t=>{const last=t.tempo_map!.at(-1)!;t.tempo_map!.push({beat:Math.min(duration,last.beat+4),bpm:last.bpm});})}>Add tempo change</button>`:""}
    <h3>${this.tr("Zeitmarken","Markers")}</h3>
    ${(this.timing.markers??[]).map((m,i)=>html`<div class="key"><label>Name <input aria-label=${"Marker "+(i+1)+" name"} .value=${m.name} ?disabled=${this.locked} @change=${(e:Event)=>this.editTiming(t=>t.markers![i].name=(e.target as HTMLInputElement).value)}></label><label>Position (${unit}) <input aria-label=${"Marker "+(i+1)+" time"} type="number" min="0" step="any" .value=${String(m.time)} ?disabled=${this.locked} @change=${(e:Event)=>this.editTiming(t=>t.markers![i].time=(e.target as HTMLInputElement).valueAsNumber)}></label><button ?disabled=${this.locked} @click=${()=>this.editTiming(t=>t.markers!.splice(i,1))}>Remove marker</button></div>`)}
    <button ?disabled=${this.locked||!duration||(this.timing.markers?.at(-1)?.time??-1)>=duration} @click=${()=>this.editTiming(t=>{const ms=t.markers??=[];ms.push({time:ms.length?Math.min(duration,ms.at(-1)!.time+1):0,name:"Marker "+(ms.length+1)});})}>${this.tr("Zeitmarke hinzufügen","Add marker")}</button>
    ${!validTiming(this.timing,duration)?html`<p role="alert">Tempo points and markers must be valid, ordered and within the timeline.</p>`:""}
    <label class="inline"><input type="checkbox" .checked=${this.loop} ?disabled=${this.locked} @change=${(e:Event)=>this.change(this.tracks,(e.target as HTMLInputElement).checked)}> ${this.tr("Show wiederholen","Loop timeline")}</label>
    <p>${this.tr("Gesamtdauer","Duration")}: ${duration.toFixed(2)} ${unit}. ${this.tr("Verhalten am Ende unterhalb der Zeitachse einstellen.","Set an explicit end action below the timeline.")}</p>
    <div class="ruler">${[0,.25,.5,.75,1].map(f=>html`<span>${(total*f).toFixed(1)} ${unit}</span>`)}</div>
    ${this.tracks.map((t,ti)=>html`<article><label>${this.tr("Name der Lichtspur","Track name")} <input aria-label=${this.tr("Lichtspur "+(ti+1)+" Name","Track "+(ti+1)+" name")} .value=${t.name} ?disabled=${this.locked} @change=${(e:Event)=>this.edit(ts=>ts[ti].name=(e.target as HTMLInputElement).value)}></label>
      <p>${this.tr("Leuchten","Targets")}: ${t.devices===undefined?this.tr("Alle ausgewählten Leuchten","All selected lamps"):t.devices.length+this.tr(" bestimmte Leuchten"," specific lamps")}</p>
      <button ?disabled=${this.locked||(!this.lamps.length&&t.devices===undefined)} @click=${()=>this.edit(ts=>{if(ts[ti].devices===undefined)ts[ti].devices=this.lamps.map(l=>l.id);else delete ts[ti].devices;})}>${t.devices===undefined?this.tr("Leuchten dieser Spur wählen","Choose track lamps"):this.tr("Alle Leuchten der Show verwenden","Use all track lamps")}</button>
      ${t.devices!==undefined?html`<div class="actions" aria-label=${"Track "+(ti+1)+" lamp targets"}>${[...this.lamps,...t.devices.filter(id=>!this.lamps.some(l=>l.id===id)).map(id=>({id,name:"Outside selection: "+id}))].map(l=>html`<button aria-label=${"Track "+(ti+1)+" target "+l.name} aria-pressed=${t.devices?.includes(l.id)===true} ?disabled=${this.locked} @click=${()=>this.edit(ts=>{const ds=ts[ti].devices??[];ts[ti].devices=ds.includes(l.id)?ds.filter(d=>d!==l.id):[...ds,l.id];})}>${l.name}</button>`)}</div>`:""}
      <div class="lane" aria-label=${"Track "+(ti+1)+" time ruler"}>${t.clips.map((c,ci)=>html`<div class="cliprow"><button type="button" class="clipbar" aria-label=${"Move clip "+(ti+1)+"/"+(ci+1)} title="Drag to move in time; numeric editing can extend the ruler" ?disabled=${this.locked} style=${"margin-inline-start:"+Math.min(100,Math.max(0,c.start/total*100||0))+"%;width:"+Math.min(100,Math.max(0,c.duration/total*100||0))+"%"} @pointerdown=${(e:PointerEvent)=>this.dragStart(e,ti,ci,total)} @pointermove=${(e:PointerEvent)=>this.dragMove(e)} @pointerup=${(e:PointerEvent)=>{this.dragMove(e);this.dragEnd(e,true);}} @pointercancel=${(e:PointerEvent)=>this.dragEnd(e,false)} @lostpointercapture=${(e:PointerEvent)=>this.dragEnd(e,false)} @click=${()=>this.selected=ti+"/"+ci}></button></div>`)}</div>
      <div class="actions">${t.clips.map((c,ci)=>html`<button aria-pressed=${this.selected===ti+"/"+ci} ?disabled=${this.locked} @click=${()=>this.selectPhase(ti,ci)}>${this.tr("Abschnitt","Clip")} ${ci+1}: ${this.effectName(c.layer.effect.kind)} · ${c.start} ${unit}</button>`)}
        <button ?disabled=${this.locked} @click=${()=>this.addClip(ti)}>${this.tr("Zeitabschnitt hinzufügen","Add clip")}</button>
        <button aria-label=${"Move track "+(ti+1)+" earlier"} ?disabled=${this.locked||ti===0} @click=${()=>this.trackMove(ti,-1)}>Earlier</button>
        <button aria-label=${"Move track "+(ti+1)+" later"} ?disabled=${this.locked||ti===this.tracks.length-1} @click=${()=>this.trackMove(ti,1)}>Later</button>
        <button aria-label=${"Remove track "+(ti+1)} ?disabled=${this.locked} @click=${()=>{this.edit(ts=>ts.splice(ti,1));this.selected="";}}>Remove track</button></div></article>`)}
    <button ?disabled=${this.locked} @click=${()=>this.edit(t=>t.push({name:this.tr("Lichtspur ","Track ")+(t.length+1),clips:[]}))}>${this.tr("Lichtspur hinzufügen","Add track")}</button>
    ${clip?html`<article id="phase-inspector" tabindex="-1"><h3>${this.tr("Zeitabschnitt bearbeiten","Clip inspector")} · ${i+1}/${j+1}</h3>
      <label>${this.tr("Lichteffekt des Abschnitts","Clip effect")} <select aria-label=${this.tr("Lichteffekt des Abschnitts","Clip effect")} .value=${clip.layer.effect.kind} ?disabled=${this.locked} @change=${(e:Event)=>this.setClip(i,j,c=>{const leaf=c.layer.effect;leaf.kind=(e.target as HTMLSelectElement).value;if(leaf.kind==="white"){leaf.color=[1,1,1];leaf.kelvin=3000;}else delete leaf.kelvin;})}>${["static","white","rainbow","scanner","pulse","audio_spectrum","audio_beat"].map(k=>html`<option value=${k} .selected=${k===clip.layer.effect.kind}>${this.effectName(k)}</option>`)}</select></label>
      ${(["start","duration","fade_in","fade_out"] as const).map(k=>html`<label>${this.tr(({start:"Beginn",duration:"Dauer",fade_in:"Einblenden",fade_out:"Ausblenden"})[k],k)} (${unit}) <input aria-label=${this.tr(({start:"Beginn",duration:"Dauer",fade_in:"Einblenden",fade_out:"Ausblenden"})[k],"Clip "+k)} type="number" step="any" min="0" .value=${String(clip[k])} ?disabled=${this.locked} @change=${(e:Event)=>this.setClip(i,j,c=>c[k]=(e.target as HTMLInputElement).valueAsNumber)}></label>`)}
      ${this.guided?html`<p>Ein- und Ausblendung ändern die Deckkraft innerhalb dieses Zeitabschnitts. Sie sind kein automatischer Übergang zwischen verschiedenen Spuren.</p>
      <div class="actions"><button ?disabled=${this.locked||!Number.isFinite(clip.duration)||clip.duration<=0} @click=${()=>this.setClip(i,j,c=>{c.fade_in=c.fade_out=Math.min(1,c.duration/2);})}>Sanft ein- und ausblenden</button><button ?disabled=${this.locked} @click=${()=>this.setClip(i,j,c=>{c.fade_in=c.fade_out=0;})}>Ohne Blenden</button></div>
      <div class="actions"><button ?disabled=${this.locked||!this.sampleAllowed||!!this.timing.tempo_map||!Number.isFinite(clip.start+clip.duration)||clip.start<0||clip.duration<=0} @click=${()=>this.phaseSample(i,j,false)}>Beginn als Prüfpunkt wählen</button><button ?disabled=${this.locked||!this.sampleAllowed||!!this.timing.tempo_map||!Number.isFinite(clip.start+clip.duration)||clip.start<0||clip.duration<=0} @click=${()=>this.phaseSample(i,j,true)}>Mitte als Prüfpunkt wählen</button></div>
      ${!this.sampleAllowed||this.timing.tempo_map?html`<p>Direkte Prüfpunkte nur für Sekunden-Zeitabläufe ohne Audio oder gespeicherten Lichtweg. Andere Prüfungen bleiben im vorhandenen Prüfbereich verfügbar.</p>`:""}`:""}
      ${(["period_seconds","brightness","width"] as const).map(k=>html`<label>${this.tr(({period_seconds:"Effektperiode (s)",brightness:"Helligkeit (0–1)",width:"Lauflichtbreite (0–1)"})[k],k)} <input aria-label=${this.tr(({period_seconds:"Effektperiode",brightness:"Abschnittshelligkeit",width:"Lauflichtbreite"})[k],"Clip "+k)} type="number" step="any" .value=${String(clip.layer.effect[k])} ?disabled=${this.locked} @change=${(e:Event)=>this.setClip(i,j,c=>c.layer.effect[k]=(e.target as HTMLInputElement).valueAsNumber)}></label>`)}
      ${clip.layer.effect.kind==="white"?html`<label>White temperature (K) <input aria-label="Clip Kelvin" type="number" min="1700" max="6500" step="1" .value=${String(clip.layer.effect.kelvin)} ?disabled=${this.locked} @input=${(e:Event)=>this.setClip(i,j,c=>c.layer.effect.kelvin=(e.target as HTMLInputElement).valueAsNumber)}></label>`:html`<label>Colour <input aria-label="Clip colour" type="color" .value=${this.hex(clip.layer.effect.color)} ?disabled=${this.locked} @input=${(e:Event)=>this.setClip(i,j,c=>c.layer.effect.color=this.rgb((e.target as HTMLInputElement).value))}></label>`}
      <label>Opacity <input aria-label="Clip opacity" type="number" min="0" max="1" step="any" .value=${String(clip.layer.opacity)} ?disabled=${this.locked} @change=${(e:Event)=>this.setClip(i,j,c=>c.layer.opacity=(e.target as HTMLInputElement).valueAsNumber)}></label>
      <label>Blend <select aria-label="Clip blend" .value=${clip.layer.blend} ?disabled=${this.locked} @change=${(e:Event)=>this.setClip(i,j,c=>c.layer.blend=(e.target as HTMLSelectElement).value as Clip["layer"]["blend"])}>${["over","add","max"].map(k=>html`<option value=${k} .selected=${k===clip.layer.blend}>${k}</option>`)}</select></label>
      <h3>Opacity keyframes</h3><p>Clip-local ${unit}; increasing times, outgoing curve.</p>
      ${clip.keyframes.map((k,ki)=>html`<div class="key"><label>Time <input aria-label=${"Key "+(ki+1)+" time"} type="number" min="0" step="any" .value=${String(k.time)} ?disabled=${this.locked} @change=${(e:Event)=>this.setClip(i,j,c=>c.keyframes[ki].time=(e.target as HTMLInputElement).valueAsNumber)}></label>
        <label>Value <input aria-label=${"Key "+(ki+1)+" value"} type="number" min="0" max="1" step="any" .value=${String(k.value)} ?disabled=${this.locked} @change=${(e:Event)=>this.setClip(i,j,c=>c.keyframes[ki].value=(e.target as HTMLInputElement).valueAsNumber)}></label>
        <label>Curve <select aria-label=${"Key "+(ki+1)+" curve"} .value=${k.curve} ?disabled=${this.locked} @change=${(e:Event)=>this.setClip(i,j,c=>c.keyframes[ki].curve=(e.target as HTMLSelectElement).value as Key["curve"])}>${["linear","hold","smooth"].map(v=>html`<option value=${v} .selected=${v===k.curve}>${v}</option>`)}</select></label>
        <button aria-label=${"Remove key "+(ki+1)} ?disabled=${this.locked} @click=${()=>this.setClip(i,j,c=>c.keyframes.splice(ki,1))}>Remove</button></div>`)}
      <div class="actions"><button ?disabled=${this.locked||(clip.keyframes.at(-1)?.time??-1)>=clip.duration} @click=${()=>this.setClip(i,j,c=>{const last=c.keyframes.at(-1)?.time;c.keyframes.push({time:last===undefined?0:Math.min(c.duration,last+1),value:1,curve:"linear"});})}>Add keyframe</button>
      <button ?disabled=${this.locked} @click=${()=>this.edit(ts=>{const c=structuredClone(ts[i].clips[j]);c.start+=c.duration;ts[i].clips.splice(j+1,0,c);this.selected=i+"/"+(j+1);})}>${this.tr("Abschnitt direkt danach duplizieren","Duplicate clip after original")}</button>
      ${this.guided?html`<button ?disabled=${this.locked||this.tracks[i].clips.some(c=>!Number.isFinite(c.start+c.duration)||c.start<0||c.duration<=0)} @click=${()=>this.appendPhase(i,j)}>Abschnitt ans Spurende kopieren</button>`:""}
      <button ?disabled=${this.locked||j===0} @click=${()=>this.clipMove(i,j,-1)}>Earlier priority</button><button ?disabled=${this.locked||j===this.tracks[i].clips.length-1} @click=${()=>this.clipMove(i,j,1)}>Later priority</button>
      <button ?disabled=${this.locked} @click=${()=>{this.edit(t=>t[i].clips.splice(j,1));this.selected="";}}>Remove clip</button></div>
    </article>`:html`<p>${this.tr("Wähle einen Zeitabschnitt, um Effekte und Übergänge einzustellen.","Select a clip to edit timing and keys.")}</p>`}
    </section>`;
  }
  static styles=css`
    :host{display:block;min-inline-size:0;color:var(--primary-text-color);font:inherit}
    *,*::before,*::after{box-sizing:border-box}
    section,article{min-inline-size:0;border:1px solid var(--divider-color,#777);border-radius:8px;padding:12px;margin-block:8px}
    label{display:block;min-inline-size:0;margin-block:6px;overflow-wrap:anywhere}
    input:not([type=checkbox]),select{display:block;width:100%;min-width:0;min-height:44px;background:var(--card-background-color,#292929);color:var(--primary-text-color);border:1px solid var(--divider-color,#777);border-radius:5px;padding:8px;font:inherit}
    button{min-height:44px;min-width:44px;max-width:100%;white-space:normal;overflow-wrap:anywhere;color:var(--primary-text-color);background:var(--card-background-color,#292929);border:1px solid var(--divider-color,#777);border-radius:6px;padding:8px;font:inherit}
    button[aria-pressed=true]{border:2px solid var(--primary-color,#448aff)}
    .inline{display:flex;align-items:center;gap:8px;min-height:44px}.actions{display:flex;flex-wrap:wrap;gap:6px}
    .ruler{display:flex;justify-content:space-between;font-size:.75rem;gap:3px;flex-wrap:wrap}
    .lane{min-height:22px;border-inline:1px solid var(--divider-color,#777);background:var(--secondary-background-color,#383838);margin-block:8px;min-width:0}
    .cliprow{min-width:0;padding-block:2px}.clipbar{display:block;height:44px;min-width:0;min-height:44px;margin-block:0;padding:0;background:var(--primary-color,#448aff);border-radius:4px;max-width:100%;touch-action:none;cursor:grab}.clipbar:active{cursor:grabbing}
    .key{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,100px),1fr));align-items:end;gap:6px}
    .phase-overview{padding:10px}
    .phase-overview h4{margin:0 0 8px}
    .phase-track{display:grid;gap:6px;border-block-start:1px solid var(--divider-color,#777);padding-block:10px;overflow-wrap:anywhere}
    .phase-row{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;padding:8px;border-radius:6px;background:var(--secondary-background-color,#383838)}
    .phase-row>div{flex:1 1 11rem;min-inline-size:0}
    .phase-row small,.phase-track>small{display:block;color:var(--secondary-text-color);overflow-wrap:anywhere}
    #phase-inspector{scroll-margin-block-start:12px}
    :focus-visible{outline:2px solid var(--primary-color,#448aff);outline-offset:2px}
    button:disabled{opacity:.5}
  `;
}
if (!customElements.get("lightcadence-timeline")) customElements.define("lightcadence-timeline",TimelineEditor);
