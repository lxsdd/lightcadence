import {LitElement,html,css,nothing} from "lit";
import {styleMap} from "lit/directives/style-map.js";

type Source={id:string;name:string;status:"waiting"|"live"|"lost";sequence?:number;age_seconds?:number|null;rms?:number|null;bands:number[]|null;response_bands?:number[]|null;meter_peak_bands?:number[]|null;meter_peak_response_bands?:number[]|null;meter_peak_rms?:number|null;bpm:number|null;beat_count:number;observed_pulse?:number};
type Reply={schema_version:1;instance_id:string;audio_sources:Source[]};
type Reader=(entry:string)=>Promise<Reply>;
const PERIOD=125,STALE=750;
function validUnit(value:unknown):value is number{return typeof value==="number"&&Number.isFinite(value)&&value>=0&&value<=1;}
function validBands(v:unknown){return v===null||(Array.isArray(v)&&v.length===3&&v.every(validUnit));}
function validate(row:Source){
  return typeof row?.id==="string"&&typeof row.name==="string"&&["waiting","live","lost"].includes(row.status)&&validBands(row.bands)&&
    (row.response_bands===undefined||validBands(row.response_bands))&&
    (row.meter_peak_bands===undefined||validBands(row.meter_peak_bands))&&
    (row.meter_peak_response_bands===undefined||validBands(row.meter_peak_response_bands))&&
    (row.meter_peak_rms==null||validUnit(row.meter_peak_rms))&&validUnit(row.observed_pulse)&&
    Number.isSafeInteger(row.beat_count)&&row.beat_count>=0&&
    (row.rms==null||validUnit(row.rms))&&(row.bpm===null||typeof row.bpm==="number"&&Number.isFinite(row.bpm)&&row.bpm>0)&&
    (row.age_seconds==null||typeof row.age_seconds==="number"&&Number.isFinite(row.age_seconds)&&row.age_seconds>=0);
}
function db(value:number){return value<=0?"−∞ dBFS":Math.round(20*Math.log10(value))+" dBFS";}
function dbScale(value:number){return value<=0?0:Math.max(0,Math.min(1,(20*Math.log10(value)+60)/60));}

export class DJMeter extends LitElement {
  static properties={entry:{attribute:false},instance:{attribute:false},reader:{attribute:false},active:{type:Boolean},sources:{attribute:false},
    samples:{state:true},received:{state:true},mode:{state:true},unavailable:{state:true},reason:{state:true},measuredRate:{state:true}};
  declare entry:string;declare instance:string;declare reader?:Reader;declare active:boolean;declare sources:Source[];
  declare samples?:Source[];declare received:number;declare mode:"response"|"raw";declare unavailable:boolean;declare reason:string;declare measuredRate:number;
  private generation=0;private inFlight=false;private timer?:number;private expires?:number;private sampleTimes:number[]=[];private failures=0;
  private get enabled(){return this.active&&this.isConnected&&document.visibilityState==="visible"&&!!this.reader&&!!this.entry&&!!this.instance&&this.sources.length>0;}
  private visibility=()=>{this.reset();this.schedule(0);};
  constructor(){super();this.entry="";this.instance="";this.active=false;this.sources=[];this.received=0;this.mode="response";this.unavailable=false;this.reason="Warte auf erste schnelle Antwort";this.measuredRate=0;}
  connectedCallback(){super.connectedCallback();document.addEventListener("visibilitychange",this.visibility);this.schedule(0);}
  disconnectedCallback(){document.removeEventListener("visibilitychange",this.visibility);this.reset();super.disconnectedCallback();}
  protected updated(changed:Map<PropertyKey,unknown>){
    if(changed.has("active")||changed.has("entry")||changed.has("instance")||changed.has("reader")){
      this.reset();this.schedule(0);
    }else if(changed.has("sources")&&this.enabled&&!this.inFlight&&this.timer===undefined)this.schedule(0);
    else if(changed.has("sources")&&!this.sources.length)this.reset();
  }
  private reset(){this.generation++;window.clearTimeout(this.timer);window.clearTimeout(this.expires);this.timer=undefined;this.expires=undefined;this.samples=undefined;this.received=0;this.unavailable=false;this.reason="Warte auf erste schnelle Antwort";this.measuredRate=0;this.sampleTimes=[];this.failures=0;}
  private schedule(delay:number){
    if(!this.enabled||this.inFlight||this.timer!==undefined)return;
    this.timer=window.setTimeout(()=>{this.timer=undefined;void this.poll();},delay);
  }
  private async poll(){
    if(!this.enabled||this.inFlight)return;
    const generation=this.generation,entry=this.entry,instance=this.instance,read=this.reader!,start=performance.now();
    this.inFlight=true;
    if(!this.samples){
      window.clearTimeout(this.expires);
      this.expires=window.setTimeout(()=>{
        if(generation===this.generation&&this.inFlight){this.unavailable=true;this.reason="Schnelle Antwort dauert länger als 750 ms";}
      },STALE);
    }
    try{
      const payload=await read(entry);
      if(generation!==this.generation||!this.enabled||entry!==this.entry||instance!==this.instance)return;
      if(performance.now()-start>STALE){this.reason="Schnelle Antwort zu alt";throw Error("meter_stale");}
      if(payload?.schema_version!==1||payload.instance_id!==instance||!Array.isArray(payload.audio_sources)||!payload.audio_sources.every(validate)||
         new Set(payload.audio_sources.map(s=>s.id)).size!==payload.audio_sources.length){this.reason="Schnelle Antwort unvollständig oder falsche Engine";throw Error("meter_invalid");}
      // Telemetry updates only this little widget. It never replaces the
      // authoritative parent state used by command ownership/admission.
      this.samples=payload.audio_sources;this.received=performance.now();this.unavailable=false;this.reason="";this.failures=0;
      this.sampleTimes=[...this.sampleTimes.filter(t=>this.received-t<=2000),this.received].slice(-16);
      const span=this.received-this.sampleTimes[0];this.measuredRate=this.sampleTimes.length>1&&span>0?(this.sampleTimes.length-1)*1000/span:0;
      window.clearTimeout(this.expires);
      this.expires=window.setTimeout(()=>{
        if(generation===this.generation){this.samples=undefined;this.received=0;this.unavailable=true;this.reason="Keine frische schnelle Antwort";this.measuredRate=0;this.sampleTimes=[];}
      },STALE);
    }catch(error){
      if(generation===this.generation){
        this.samples=undefined;this.received=0;this.unavailable=true;this.measuredRate=0;this.sampleTimes=[];this.failures++;
        // Only fixed diagnostic labels, never arbitrary HA response text.
        if(!(error instanceof Error&&["meter_stale","meter_invalid"].includes(error.message))){
          const code=typeof error==="object"&&error!==null&&"code" in error?error.code:undefined;
          this.reason=code==="audio_meter_busy"?"Schnelle Anzeige ist ausgelastet":
                      code==="audio_unavailable"?"Schnelle Anzeige nicht erreichbar":
                      code==="unauthorized"?"Schnelle Anzeige nicht autorisiert":"Schnelle Abfrage fehlgeschlagen";
        }
      }
    }finally{
      this.inFlight=false;
      // Do not queue or parallelize, even across a hung or replaced workspace.
      // Persistent read failures back off rather than flooding HA/capture.
      const period=this.failures?Math.min(2000,500*2**Math.min(2,this.failures-1)):PERIOD;
      this.schedule(Math.max(0,period-(performance.now()-start)));
    }
  }
  static styles=css`
    :host{display:block;color:var(--primary-text-color);min-inline-size:0;container:meter / inline-size}
    *,*::before,*::after{box-sizing:border-box}
    .monitor{border:1px solid var(--divider-color,#888);border-radius:12px;padding:12px;display:grid;gap:8px;min-inline-size:0;line-height:1.3}
    .header{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:8px}
    .header label{font-size:.875em;display:flex;align-items:center;gap:6px;min-inline-size:0}
    p{margin:0}
    select{font:inherit;background:var(--card-background-color,#202735);color:var(--primary-text-color,#eef1f5);border:1px solid var(--divider-color,#888);border-radius:7px;padding:6px;max-inline-size:100%}
    article{display:grid;gap:6px;min-inline-size:0}
    .monitor-status{display:block;min-block-size:2lh;line-height:1.35;overflow-wrap:anywhere;color:var(--secondary-text-color,#bec5cf)}
    .source-title{min-inline-size:0;overflow-wrap:anywhere;line-height:1.3;min-block-size:2lh}
    .source-title strong{display:block}
    .bands{display:grid;grid-template-columns:3.6em minmax(0,1fr) 12ch;gap:6px 8px;align-items:center;font-size:.95em}
    .bar{position:relative;background:var(--divider-color,#596273);block-size:11px;border-radius:6px;overflow:hidden}
    .bar i{display:block;inline-size:100%;block-size:100%;transform-origin:left center;transition:transform 115ms linear;background:var(--primary-color,#237db8)}
    .beat{display:inline-block;inline-size:13px;block-size:13px;vertical-align:-1px;margin-inline:0 6px;border-radius:50%;background:var(--primary-color,#237db8);transition:opacity 95ms linear}
    .values{font-size:.9em;font-variant-numeric:tabular-nums;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px 10px}
    .values>span{min-inline-size:0;min-block-size:2lh;overflow-wrap:anywhere}
    .meter-explainer{display:block;min-block-size:2lh}
    output{text-align:end;font-variant-numeric:tabular-nums;display:grid;align-content:center;min-block-size:2.4em;white-space:nowrap}
    output small{display:block;color:var(--secondary-text-color,#bec5cf);font-size:.82em;white-space:nowrap}
    @container meter (min-width:650px){.monitor-status{min-block-size:1lh}.values>span,.meter-explainer{min-block-size:1lh}}
    @container meter (max-width:500px){
      .values{grid-template-columns:minmax(0,1fr);gap:2px}
      .values>span{min-block-size:1lh}
      .monitor-status{min-block-size:3lh}
      .source-title{min-block-size:2lh}
    }
    @container meter (max-width:280px){
      .header{grid-template-columns:minmax(0,1fr)}
      .header label{justify-content:space-between}
      .monitor-status{min-block-size:4lh}
      .source-title{min-block-size:3lh}
      .bands{grid-template-columns:3.3em minmax(0,1fr) 11ch;gap:6px}
      .meter-explainer{min-block-size:3lh}
    }
    @media(prefers-reduced-motion:reduce){.bar i,.beat{transition:none}}
  `;
  private renderSource(s:Source,fast:boolean){
    const live=s.status==="live",raw=s.bands,peakRaw=s.meter_peak_bands??raw;
    const responsePeak=s.meter_peak_response_bands??s.response_bands;
    const showResponse=this.mode==="response"&&!!responsePeak;
    const response=showResponse?responsePeak:peakRaw;
    const level=live&&validUnit(s.rms)?db(s.rms)+" RMS":"—";
    const text=live?(s.rms==null?"Audio verbunden":s.rms<.001?"Audio verbunden · Stille":"Signal aktiv"):s.status==="waiting"?"Warte auf Audio":"Signal fehlt";
    // Pulse is exactly the server's measured current envelope, not inferred
    // from estimated BPM, no client metronome or fabricated replay.
    const pulse=fast&&live&&validUnit(s.observed_pulse)?s.observed_pulse:0;
    return html`<article><p class="source-title"><strong>${s.name}</strong> ${fast?text:"Letzter Status: "+text}</p>
      <div class="values"><span>Pegel momentan: ${level}</span><span>Tempo (geschätzt): ${live&&s.bpm?s.bpm+" BPM":"—"}</span><span><i class="beat" aria-hidden="true" style=${styleMap({opacity:String(.12+.88*pulse)})}></i>Beats: ${s.beat_count}</span></div>
      <small class="meter-explainer">${s.meter_peak_bands?"Gemessene 250-ms-Bandspitzen · kein künstliches Signal":"Momentanwerte"}</small>
      <div class="bands">${["Bass","Mitten","Höhen"].map((name,i)=>{
        const measured=raw?.[i],peak=peakRaw?.[i],value=response?.[i];
        const shown=live&&validUnit(value)?showResponse?value:dbScale(value):0;
        const label=live&&validUnit(value)?showResponse?Math.round(value*100)+"%":db(value):"—";
        return html`<span>${name}</span><div class="bar" role="meter" aria-label=${name} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${Math.round(shown*100)} aria-valuetext=${label} title=${validUnit(measured)?"Rohpegel momentan: "+db(measured):"Kein gemessener Pegel"}><i style=${styleMap({transform:"scaleX("+shown+")"})}></i></div><output>${label}${showResponse&&live&&validUnit(peak)?html`<small>Roh: ${db(peak)}</small>`:nothing}</output>`;
      })}</div></article>`;
  }
  protected render(){
    if(!this.active)return nothing;
    // The full state can still supply an explicitly marked slow fallback.
    // On fast-channel loss do not reuse cached pulse or call the display live.
    const fast=!!this.samples&&performance.now()-this.received<=STALE;
    const rows=fast?this.samples!:this.sources;
    return html`<section class="monitor" aria-label="Musiksignal Live-Anzeige"><div class="header"><strong>Musiksignal</strong><label>Anzeige <select aria-label="Pegelanzeige" .value=${this.mode} @change=${(e:Event)=>{this.mode=(e.target as HTMLSelectElement).value==="raw"?"raw":"response";}}><option value="response">Lichtreaktion</option><option value="raw">Rohpegel (dBFS)</option></select></label></div>
      <small class="monitor-status">${fast?("Live · "+(this.measuredRate>0?this.measuredRate.toFixed(1)+" Messwerte/s":"Messrate wird ermittelt")):
        this.unavailable?"Schnelle Anzeige nicht verfügbar · "+this.reason.replace(/^Schnelle Anzeige /,"").replace(/^Schnelle /,"")+" · letzter Gesamtstatus":
        "Gesamtstatus · bis 2/s · "+(document.visibilityState!=="visible"?"Tab im Hintergrund":!this.reader||!this.entry||!this.instance?"Schnelle Verbindung nicht eingerichtet":this.sources.length?this.reason:"Warte auf Quelle")}</small>
      ${rows.length?rows.map(s=>this.renderSource(s,fast)):html`<p>Keine Musikquelle verbunden.</p>`}
    </section>`;
  }
}
if(!customElements.get("lightcadence-dj-meter"))customElements.define("lightcadence-dj-meter",DJMeter);
