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
  const state={schema_version:1,instance_id:'fixture',output_mode:'physical_candidate',physical_output_enabled:true,hardware_qualified:false,enrolled_devices:['a'],sessions:[],targets:{},library:{revision:1,zones:[],scenes:[],persistent:true,fault:false},audio_sources:[{id:'line',name:'Line-In (DJ-Audio)',kind:'ha_line_input',status:'live',rms:.12,bpm:128,bands:[.6,.3,.2],beat_count:18}]};
  const f=window.praxis={calls:[],writes:0,state,readError:false};
  el.hass={callWS:async msg=>{if(msg.type==='lightcadence/dj_capture')return {phase:'idle',broker_state:'unavailable',cleanup:'confirmed'};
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
try{
 for(const name of ['neon_rave','golden_groove','midnight_galaxy'])await test('DJ preset picker '+name,async()=>{
  const {page,main,nav,errors}=await open({width:390,height:844});
  try{
   await nav.getByRole('button',{name:'Musik',exact:true}).click();
   const direct=main.getByRole('region',{name:'DJ-Leuchten direkt auswählen'});
   await direct.getByLabel('DJ: Couchtisch Fixture',{exact:true}).check();
   await direct.getByLabel('DJ-Farbstil').selectOption(name);
   assert.deepEqual(await page.evaluate(()=>window.praxis.calls),[]);
   await direct.getByRole('button',{name:'Farbshow starten',exact:true}).click();
   const live=main.getByRole('region',{name:'Laufende Musikshows'});
   await live.getByRole('button',{name:'Musiklicht stoppen',exact:true}).waitFor();
   const p=await page.evaluate(()=>window.praxis.calls[0]);
   assert.equal(p.effect.spectrum_palette,name);assert.equal(p.effect.kind,'audio_spectrum');assert.equal(p.stop_policy,'restore');assert.deepEqual(p.devices,['a']);
   await live.getByLabel('Auto-DJ-Modus und Wechselintervall').selectOption('60');
   await page.waitForFunction(()=>window.praxis.state.sessions[0].effect.variation_seconds===60);
   const phase=live.getByRole('region',{name:'Auto-DJ Engine-Phase'});
   await phase.getByText('Auto-DJ · Phase 2/9',{exact:true}).waitFor();
   await phase.getByText(/Nächster Wechsel in 37 s/).waitFor();
   assert.equal(await live.getByLabel('Gespeicherter manueller DJ-Farbstil').isDisabled(),true);
   assert.equal(await live.getByLabel('Gespeicherter manueller DJ-Farbstil').inputValue(),name);
   assert.equal(await live.getByLabel('DJ-Lichtbewegung').isDisabled(),true);
   if(name==="neon_rave"&&process.env.R32_SCREENSHOT_DIR)await page.screenshot({path:process.env.R32_SCREENSHOT_DIR+"/R32-Mobile-Auto-DJ.png",fullPage:true});
   // No browser-generated countdown: a static fixture value remains exact.
   await page.waitForTimeout(1100);
   await phase.getByText(/Nächster Wechsel in 37 s/).waitFor();
   await page.evaluate(()=>window.praxis.state.sessions[0].auto_dj.seconds_to_next=22);
   await phase.getByText(/Nächster Wechsel in 22 s/).waitFor();
   await live.getByLabel('Auto-DJ-Modus und Wechselintervall').selectOption('0');
   await phase.waitFor({state:'detached'});
   assert.equal(await live.getByLabel('Aktiver DJ-Farbstil').inputValue(),name);
   assert.equal(await live.getByLabel('Aktiver DJ-Farbstil').isEnabled(),true);
   assert.equal(await live.getByLabel('DJ-Lichtbewegung').isEnabled(),true);
   await live.getByLabel('Aktiver DJ-Farbstil').selectOption('classic');
   await page.waitForFunction(()=>window.praxis.state.sessions[0].effect.spectrum_palette===null);
   assert.equal(await page.evaluate(()=>window.praxis.calls.filter(p=>p.op==='start').length),1);
   await live.getByRole('button',{name:'Musiklicht stoppen',exact:true}).click();
   await live.waitFor({state:'detached'});assert.deepEqual(errors,[]);
  }finally{await page.close();}
 });
 await test('explicit Auto-DJ prestart mode does not write or start until user presses start',async()=>{
  const {page,main,nav,errors}=await open({width:1280,height:850});
  try{
   await nav.getByRole('button',{name:'Musik',exact:true}).click();
   const direct=main.getByRole('region',{name:'DJ-Leuchten direkt auswählen'});
   await direct.getByLabel('DJ: Couchtisch Fixture',{exact:true}).check();
   await direct.getByLabel('DJ-Farbstil').selectOption('midnight_galaxy');
   await direct.getByLabel('Auto-DJ-Modus und Wechselintervall').selectOption('30');
   assert.equal(await direct.getByLabel('DJ-Farbstil').isDisabled(),true);
   assert.deepEqual(await page.evaluate(()=>window.praxis.calls),[]);
   await direct.getByRole('button',{name:'Farbshow starten',exact:true}).click();
   const live=main.getByRole('region',{name:'Laufende Musikshows'});
   await live.getByRole('region',{name:'Auto-DJ Engine-Phase'}).getByText(/Nächster Wechsel in 30 s/).waitFor();
   if(process.env.R32_SCREENSHOT_DIR)await page.screenshot({path:process.env.R32_SCREENSHOT_DIR+"/R32-Desktop-Auto-DJ.png",fullPage:true});
   const start=await page.evaluate(()=>window.praxis.calls[0]);
   assert.equal(start.effect.dj_visual.variation_seconds,30);assert.equal(start.effect.spectrum_palette,'midnight_galaxy');
   await live.getByLabel('Auto-DJ-Modus und Wechselintervall').selectOption('15');
   await live.getByRole('region',{name:'Auto-DJ Engine-Phase'}).getByText(/Nächster Wechsel in 15 s/).waitFor();
   assert.equal(await page.evaluate(()=>window.praxis.state.sessions[0].id),'music');
   assert.equal(await page.evaluate(()=>window.praxis.calls.filter(p=>p.op==='start').length),1);
   await live.getByRole('button',{name:'Musiklicht stoppen',exact:true}).click();
   await live.waitFor({state:'detached'});assert.deepEqual(errors,[]);
  }finally{await page.close();}
 });
}finally{await browser.close();await new Promise(r=>server.close(r));}
