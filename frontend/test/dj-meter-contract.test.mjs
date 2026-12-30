/** Isolated actual TypeScript class execution. No hardware/network/browser binary required. */
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

import vm from 'node:vm';
const source=await readFile(new URL('../src/dj-meter.ts',import.meta.url),'utf8');
const prepared=source.replace(/^import .*?;\n/gm,'').replace('export class DJMeter','class DJMeter')+'\nglobalThis.DJMeter=DJMeter;';
let code;
try{const {transformSync}=await import('esbuild');code=transformSync(prepared,{loader:'ts',format:'iife',target:'es2022'}).code;}
catch(error){if(error.code!=='ERR_MODULE_NOT_FOUND')throw error;const {stripTypeScriptTypes}=await import('node:module');code=stripTypeScriptTypes(prepared,{mode:'transform'});}
function context(){
 let now=0,timerId=0;const callbacks=new Map(), listeners=new Map(), registry=new Map();
 class LitElement{constructor(){this.isConnected=true;}connectedCallback(){}disconnectedCallback(){}}
 const flat=(x)=>Array.isArray(x)?x.map(flat).join(''):x==null?'':typeof x==='object'?JSON.stringify(x):String(x);
 const template=(s,...v)=>s.map((x,i)=>x+(i<v.length?flat(v[i]):'')).join('');
 const document={visibilityState:'visible',addEventListener:(name,fn)=>listeners.set(name,fn),removeEventListener:(name)=>listeners.delete(name)};
 const sandbox={LitElement,html:template,css:template,nothing:null,styleMap:x=>JSON.stringify(x),document,
  customElements:{get:name=>registry.get(name),define:(name,klass)=>{assert.ok(!registry.has(name));registry.set(name,klass);}},
  performance:{now:()=>now},window:{setTimeout:(fn,delay)=>{const id=++timerId;callbacks.set(id,{fn,at:now+delay});return id;},clearTimeout:id=>callbacks.delete(id)}};
 vm.createContext(sandbox);vm.runInContext(code,sandbox);
 const meter=new sandbox.DJMeter();meter.entry='primary';meter.instance='fixture';meter.sources=[row()];meter.active=true;
 async function advance(ms){
  const end=now+ms;
  for(;;){
   const next=[...callbacks].filter(([,v])=>v.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];if(!next)break;
   now=next[1].at;callbacks.delete(next[0]);next[1].fn();await Promise.resolve();await Promise.resolve();await Promise.resolve();
  }
  now=end;await Promise.resolve();
 }
 return {meter,advance,document,listeners,callbacks,registry};
}
function row(extra={}){return {id:'line',name:'DJ',status:'live',rms:.1,bands:[.1,.02,.005],response_bands:[.4,.15,0],bpm:136,beat_count:18,observed_pulse:.7,age_seconds:.01,sequence:101,...extra};}
function response(s=row(),instance='fixture'){return {schema_version:1,instance_id:instance,audio_sources:[s]};}
test('actual class fast telemetry 8 Hz and single in flight',async()=>{
 const c=context();let n=0;c.meter.reader=async entry=>{assert.equal(entry,'primary');n++;return response();};
 c.meter.connectedCallback();await c.advance(1000);assert.equal(n,9);assert.equal(c.meter.samples[0].beat_count,18);
 assert.match(c.meter.render(),/Live · 8.0 Messwerte\/s/);assert.match(c.meter.render(),/Beats: 18/);
 assert.match(c.meter.render(),/"transform":"scaleX\(0.4\)"/);
 assert.match(c.meter.render(),/"opacity":"0.736"/);
});
test('measured peak catches brief high burst even when instantaneous frame is silent',async()=>{
 const c=context();c.meter.reader=async()=>response(row({rms:0,bands:[0,0,0],response_bands:[0,0,0],meter_peak_bands:[.02,.004,.1],meter_peak_response_bands:[.123,0,.309],meter_peak_rms:.1,observed_pulse:0}));c.meter.connectedCallback();await c.advance(1);
 const rendered=c.meter.render();assert.match(rendered,/250-ms-Bandspitzen/);assert.match(rendered,/Pegel momentan: −∞ dBFS RMS/);assert.match(rendered,/31%/);assert.match(rendered,/Roh: -20 dBFS/);assert.match(rendered,/Roh: -48 dBFS/);
 assert.equal(c.meter.samples[0].bands[2],0);assert.match(rendered,/"opacity":"0.12"/);
});
test('raw display switch changes only presentation, accurate dBFS',async()=>{
 const c=context();c.meter.reader=async()=>response();c.meter.connectedCallback();await c.advance(1);
 const prev=c.meter.samples;c.meter.mode='raw';assert.match(c.meter.render(),/-20 dBFS/);assert.equal(c.meter.samples,prev);
});
test('hung read initial stale marked, no request queue or retry until settle',async()=>{
 const c=context();let n=0,resolve;c.meter.reader=()=>{n++;return new Promise(r=>resolve=r);};c.meter.connectedCallback();await c.advance(1000);
 assert.equal(n,1);assert.match(c.meter.render(),/Schnelle Anzeige nicht verfügbar/);assert.match(c.meter.render(),/"opacity":"0.12"/);
 resolve(response());await c.advance(5);assert.equal(c.meter.samples,undefined); // >750ms reply cannot become newly measured
});
test('hidden document and inactive music view stop polling',async()=>{
 const c=context();let n=0;c.meter.reader=async()=>{n++;return response();};c.meter.connectedCallback();await c.advance(250);const before=n;
 c.document.visibilityState='hidden';c.listeners.get('visibilitychange')();await c.advance(1000);assert.equal(n,before);
 c.document.visibilityState='visible';c.listeners.get('visibilitychange')();await c.advance(250);assert.ok(n>before);
 c.meter.active=false;c.meter.updated(new Map([['active',true]]));const stopped=n;await c.advance(1000);assert.equal(n,stopped);assert.equal(c.meter.render(),null);
});
test('wrong instance and malformed/duplicate rows never display fast telemetry',async()=>{
 for(const bad of [response(row(),'other'),response(row({observed_pulse:1.9})),{...response(),audio_sources:[row(),row()]}]){
  const c=context();c.meter.reader=async()=>bad;c.meter.connectedCallback();await c.advance(1);
  assert.equal(c.meter.samples,undefined);assert.equal(c.meter.unavailable,true);assert.match(c.meter.render(),/letzter Gesamtstatus/);
 }
});
test('source loss and silence do not retain measured pulse or level',async()=>{
 const c=context();let r=response();c.meter.reader=async()=>r;c.meter.connectedCallback();await c.advance(1);
 r=response(row({rms:0,bands:[0,0,0],response_bands:[0,0,0],observed_pulse:0}));await c.advance(125);
 assert.match(c.meter.render(),/Audio verbunden · Stille/);assert.match(c.meter.render(),/"opacity":"0.12"/);
 r=response(row({status:'lost',rms:null,bands:null,response_bands:null,bpm:null,observed_pulse:0}));await c.advance(125);
 assert.match(c.meter.render(),/Signal fehlt/);assert.match(c.meter.render(),/"transform":"scaleX\(0\)"/);
});
test('old workspace request is fenced; disconnect removes timer and listener',async()=>{
 const c=context();let resolve,n=0;c.meter.reader=()=>{n++;return new Promise(r=>resolve=r);};c.meter.connectedCallback();await c.advance(1);
 c.meter.instance='new';c.meter.updated(new Map([['instance','fixture']]));await c.advance(250);assert.equal(n,1);resolve(response());
 await c.advance(1);assert.equal(c.meter.samples,undefined);c.meter.isConnected=false;c.meter.disconnectedCallback();await c.advance(1000);
 assert.equal(c.listeners.size,0);assert.equal(c.callbacks.size,0);
});

test('safe fallback diagnosis, no repeated 8Hz failing reads; successful recovery',async()=>{
 const c=context();let n=0,fail=true;c.meter.reader=async()=>{n++;if(fail)throw {code:"audio_meter_busy",message:"sensitive secret"};return response();};
 c.meter.connectedCallback();await c.advance(1000);assert.equal(n,2);assert.match(c.meter.render(),/ausgelastet/);assert.doesNotMatch(c.meter.render(),/sensitive secret/);
 fail=false;await c.advance(1000);assert.ok(n>2);assert.match(c.meter.render(),/Live ·/);
});
test('wrong instance and timeout explain fixed labels without peer content',async()=>{
 const c=context();c.meter.reader=async()=>response(row(),'other');c.meter.connectedCallback();await c.advance(1);
 assert.match(c.meter.render(),/falsche Engine/);
 const d=context();d.meter.reader=()=>new Promise(()=>{});d.meter.connectedCallback();await d.advance(751);
 assert.match(d.meter.render(),/länger als 750 ms/);
});
