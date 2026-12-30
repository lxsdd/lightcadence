import {test} from 'node:test';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
const bundle=await readFile(new URL('../../custom_components/lightcadence/frontend/panel.js',import.meta.url));
const server=createServer((req,res)=>{
 if(req.url==='/panel.js'){res.setHeader('Content-Type','text/javascript');res.end(bundle);}
 else {res.setHeader('Content-Type','text/html');res.end('<!doctype html><meta name="viewport" content="width=device-width"><script type="module" src="/panel.js"></script><lightcadence-ha-panel></lightcadence-ha-panel>');}
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const origin='http://127.0.0.1:'+server.address().port;
const browser=await chromium.launch({headless:true,...(process.env.BROWSER_EXECUTABLE?{executablePath:process.env.BROWSER_EXECUTABLE,args:['--no-sandbox']}: {})});
async function open(viewport){
 const page=await browser.newPage({viewport});
 page.setDefaultTimeout(5000);
 const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.goto(origin);
 await page.evaluate(async()=>{
  await customElements.whenDefined('lightcadence-ha-panel');
  const el=document.querySelector('lightcadence-ha-panel');
  const lamps=[{id:'a',entity_id:'light.a',name:'Couchtisch Fixture',available:true,area_id:'wohn',area_name:'Wohnzimmer',transport:{kind:'yeelight_tcp',interval_seconds:.1,ct_min_kelvin:1700,ct_max_kelvin:6500},observation:{source:'ha_cache',status:'cached_kelvin',power:true,kelvin:2700,brightness:163}}];
  const state={schema_version:1,instance_id:'fixture',output_mode:'physical_candidate',physical_output_enabled:true,hardware_qualified:false,audio_meter:true,enrolled_devices:['a'],sessions:[],targets:{},library:{revision:1,zones:[],scenes:[],persistent:true,fault:false},audio_sources:[{id:'line',name:'Line-In (DJ-Audio)',kind:'ha_line_input',status:'live',rms:.12,bpm:128,bands:[.6,.3,.2],response_bands:[.6,.3,.2],meter_peak_bands:[.7,.1,.02],meter_peak_response_bands:[.8,.4,.3],beat_count:18}]};
  const f=window.praxis={calls:[],writes:0,state,readError:false,meterFail:false};
  el.hass={callWS:async msg=>{if(msg.type==='lightcadence/dj_capture')return {phase:'idle',broker_state:'unavailable',cleanup:'confirmed'};
   if(msg.type==='lightcadence/audio_meter'){if(f.meterFail)throw {code:'unauthorized'};return {schema_version:1,instance_id:'fixture',audio_sources:state.audio_sources.map(a=>({...a,observed_pulse:.6}))};}
   if(msg.type==='lightcadence/catalog')return {schema_version:1,entries:['primary'],physical_output_enabled:true,lights:lamps};
   const p=msg.payload;if(!p)return structuredClone(state);
   f.calls.push(structuredClone(p));
   if(p.op==='manual_set'){
    if(p.recheck_only){if(f.readError)throw Error('read unavailable');return {...structuredClone(state),manual_recheck:{request_id:p.request_id,device_id:p.device_id,matches:false,observation:{device_id:p.device_id,state:{power:true,kelvin:2700,target:{red:1,green:1,blue:1,brightness:.64}}}}};}
    f.writes++;state.manual_receipts={a:{request_id:p.request_id,op:p.op,outcome:'unconfirmed'}};return {...structuredClone(state),manual_result:'unconfirmed'};
   }
   if(p.op==='start'){state.sessions=[{id:'music',zone_id:p.zone_id,phase:'running',revision:1,generation:1,devices:p.devices,effect:{...p.effect,...p.effect.dj_visual},mix:{master:1,groups:[{gain:1,muted:false,solo:false}]}}];autoState();}
   else if(p.op==='dj_spectrum_control'){assertRevision(p);state.sessions[0].revision++;Object.assign(state.sessions[0].effect,p.tuning,{spectrum_palette:p.palette});autoState();}
   else if(p.op==='mix_control'){assertRevision(p);state.sessions[0].revision++;state.sessions[0].mix.master=p.value;}
   else if(p.op==='stop'){assertRevision(p);state.sessions[0].phase='stopped';state.sessions[0].revision++;}
   return structuredClone(state);
  }};
  function autoState(){
   const row=state.sessions[0],seconds=row.effect.variation_seconds;
   if(!seconds){delete row.auto_dj;return;}
   row.auto_dj={rendered:true,source_live:true,phase_index:2,phase_count:9,palette:"golden_groove",focus:"mid",motion:"scanner",
       previous_palette:"neon_rave",previous_motion:"spectrum",transition_progress:1,seconds_to_next:Math.min(37,seconds),
       next_palette:"midnight_galaxy",next_focus:"high",next_motion:"beat_glow",interval_seconds:seconds};
  }
  function assertRevision(p){if(p.revision!==state.sessions[0].revision||p.instance_id!==state.instance_id)throw Error('stale fixture');}
 });
 const main=page.locator('lightcadence-ha-panel');
 await main.getByText('Verbunden',{exact:true}).waitFor();
 return {page,main,errors,nav:main.getByRole('navigation',{name:'Funktionsbereiche'})};
}

async function boxes(page){
 return page.evaluate(()=>{
  const root=document.querySelector('lightcadence-ha-panel').shadowRoot;
  const meter=root.querySelector('lightcadence-dj-meter').shadowRoot;
  const box=el=>{const r=el.getBoundingClientRect();return [r.x,r.y,r.width,r.height].map(v=>Math.round(v*10)/10);};
  return {meter:box(meter.querySelector('.monitor')), bands:box(meter.querySelector('.bands')),
   bars:[...meter.querySelectorAll('.bar')].map(box),values:box(meter.querySelector('.values')),
   live:box(root.querySelector('.music-live')),stop:box(root.querySelector('.dj-live-heading button')),
   controls:box(root.querySelector('.dj-live-controls')),brightness:box(root.querySelector('.dj-brightness input')),
   response:box(root.querySelector('.dj-response_gain input')),palette:box(root.querySelector('.dj-palette select')),period:box(root.querySelector('.dj-period input')),
   horizontal:document.documentElement.scrollWidth>window.innerWidth,
   overflow:[...root.querySelectorAll("*"),...meter.querySelectorAll("*")].filter(el=>(el.getBoundingClientRect().right>window.innerWidth+.5||el.scrollWidth>el.clientWidth+1)&&el.getBoundingClientRect().width>0).map(el=>[el.tagName,el.className,el.textContent.slice(0,100),box(el),el.scrollWidth,el.clientWidth]).slice(0,15)};
 });
}
try{
 for(const width of [1280,768,390,320])await test('stable DJ monitor and controls at '+width+'px',async()=>{
  const {page,main,nav,errors}=await open({width,height:900});
  try{
   await nav.getByRole('button',{name:'Musik',exact:true}).click();
   const direct=main.getByRole('region',{name:'DJ-Leuchten direkt auswählen'});
   await direct.getByLabel('DJ: Couchtisch Fixture',{exact:true}).check();
   await direct.getByLabel('Auto-DJ-Modus und Wechselintervall').selectOption('60');
   await direct.getByRole('button',{name:'Farbshow starten',exact:true}).click();
   const live=main.getByRole('region',{name:'Laufende Musikshows'});
   const phase=live.getByRole('region',{name:'Auto-DJ Engine-Phase'});
   const meter=main.locator('lightcadence-dj-meter');
   await phase.getByText('Auto-DJ · Phase 2/9',{exact:true}).waitFor();
   await meter.getByText(/Live · /).waitFor();
   await page.waitForTimeout(500);
   await page.evaluate(()=>window.scrollTo(0,0));
   const initial=await boxes(page);
   if(process.env.LAYOUT_SCREENSHOTS&&[1280,390].includes(width))await page.screenshot({path:process.env.LAYOUT_SCREENSHOTS+'/layout-'+width+'-normal.png',fullPage:true});
   const variants=[
    {rms:1,bpm:206.8,count:123456,bands:[0,.000001,1],p:[1,.99,0],transition:.1,remaining:9,next:'neon_rave',focus:'mid',motion:'spectrum'},
    {rms:0,bpm:null,count:1234567,bands:[0,0,0],p:[0,0,0],transition:1,remaining:59,next:'midnight_galaxy',focus:'high',motion:'beat_glow'},
    {rms:null,bpm:null,count:0,bands:null,p:null,transition:.8,remaining:1,next:'golden_groove',focus:'bass',motion:'scanner',status:'lost'},
    {rms:.043,bpm:136.2,count:99,bands:[.001,.002,.003],p:[.03,.04,.05],transition:1,remaining:45,next:'midnight_galaxy',focus:'high',motion:'beat_glow',fail:true},
   ];
   const samples=[initial];
   for(let i=0;i<variants.length;i++){
    const v=variants[i];
    await page.evaluate(v=>{const f=window.praxis,a=f.state.audio_sources[0],phase=f.state.sessions[0].auto_dj;
      Object.assign(a,{rms:v.rms,bpm:v.bpm,beat_count:v.count,bands:v.bands,response_bands:v.p,meter_peak_bands:v.bands,meter_peak_response_bands:v.p,status:v.status||'live'});
      Object.assign(phase,{phase_index:3+v.i,transition_progress:v.transition,seconds_to_next:v.remaining,palette:v.next,focus:v.focus,motion:v.motion,source_live:v.status!=='lost'});
      f.meterFail=!!v.fail;
    },{...v,i});
    await phase.getByText('Auto-DJ · Phase '+(3+i)+'/9',{exact:true}).waitFor();
    await meter.getByText('Beats: '+v.count,{exact:true}).waitFor();
    await page.waitForTimeout(200);
    samples.push(await boxes(page));
    if(process.env.LAYOUT_SCREENSHOTS&&[1280,390].includes(width)&&i===2)await page.screenshot({path:process.env.LAYOUT_SCREENSHOTS+'/layout-'+width+'-lost.png',fullPage:true});
   }
   if(!process.env.LAYOUT_BASELINE){
    // A user mode switch changes semantics, not card geometry.
    await meter.getByLabel('Pegelanzeige').selectOption('raw');
    await meter.getByRole('meter',{name:'Bass'}).getAttribute('aria-valuetext');
    samples.push(await boxes(page));
    await meter.getByLabel('Pegelanzeige').selectOption('response');
    // Pending engine status must preserve the same phase card footprint.
    await page.evaluate(()=>window.praxis.state.sessions[0].auto_dj.rendered=false);
    await phase.getByText('Berechnung der ersten Phase läuft.',{exact:true}).waitFor();
    samples.push(await boxes(page));
    await page.evaluate(()=>delete window.praxis.state.sessions[0].auto_dj);
    await phase.getByText('Bestätigten Engine-Status abwarten.',{exact:true}).waitFor();
    samples.push(await boxes(page));
    // No implicit browser-file disclosure on signal loss during a show.
    const file=main.locator('.music-file');
    assert.equal(await file.evaluate(e=>e.open),false);
    await file.locator('summary').click();
    assert.equal(await file.evaluate(e=>e.open),true);
    assert.equal((await boxes(page)).horizontal,false);
    await file.locator('summary').click();
   }
   const maxDelta=(key,j)=>Math.max(...samples.map(s=>Math.abs(s[key][j]-initial[key][j])));
   const report={width,meterHeight:maxDelta('meter',3),barsX:Math.max(...samples.flatMap(s=>s.bars.map((r,j)=>Math.abs(r[0]-initial.bars[j][0])))),barsWidth:Math.max(...samples.flatMap(s=>s.bars.map((r,j)=>Math.abs(r[2]-initial.bars[j][2])))),barsY:Math.max(...samples.flatMap(s=>s.bars.map((r,j)=>Math.abs(r[1]-initial.bars[j][1])))),stopY:maxDelta('stop',1),controlsY:maxDelta('controls',1),brightnessY:maxDelta('brightness',1),paletteY:maxDelta('palette',1),periodY:maxDelta('period',1),horizontal:samples.some(s=>s.horizontal),samples};
   console.log('LAYOUT_REPORT '+JSON.stringify(report));
   assert.deepEqual(errors,[]);
   if(!process.env.LAYOUT_BASELINE){
    assert.ok(report.meterHeight<=1,JSON.stringify(report));
    assert.ok(report.barsWidth<=1,JSON.stringify(report));
    for(const key of ["barsX","barsY","stopY","controlsY","brightnessY","paletteY","periodY"])assert.ok(report[key]<=1,key+" "+JSON.stringify(report));
    assert.equal(report.horizontal,false);
    assert.ok(await live.getByLabel('Live-Intensität: Musik · Direktauswahl').isEnabled());
   }
  }finally{await page.close();}
 });
}finally{await browser.close();await new Promise(r=>server.close(r));}
