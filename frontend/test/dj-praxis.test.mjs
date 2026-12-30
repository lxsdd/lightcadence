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
  const state={schema_version:1,instance_id:'fixture',output_mode:'physical_candidate',physical_output_enabled:true,hardware_qualified:false,enrolled_devices:['a'],sessions:[],targets:{},library:{revision:1,zones:[{id:'wohn',name:'Wohnzimmer',revision:1,devices:['a']}],scenes:[],persistent:true,fault:false},audio_sources:[{id:'line',name:'Line-In (DJ-Audio)',kind:'ha_line_input',status:'live',rms:.12,bpm:128,bands:[.6,.3,.2],beat_count:18}]};
  const f=window.praxis={calls:[],writes:0,state,readError:false};
  el.hass={callWS:async msg=>{if(msg.type==='lightcadence/dj_capture')return {phase:'idle',broker_state:'unavailable',cleanup:'confirmed'};
   if(msg.type==='lightcadence/catalog')return {schema_version:1,entries:['primary'],physical_output_enabled:true,lights:lamps};
   const p=msg.payload;if(!p)return structuredClone(state);
   f.calls.push(structuredClone(p));
   if(p.op==='manual_set'){
    if(p.recheck_only){if(f.readError)throw Error('read unavailable');return {...structuredClone(state),manual_recheck:{request_id:p.request_id,device_id:p.device_id,matches:false,observation:{device_id:p.device_id,state:{power:true,kelvin:2700,target:{red:1,green:1,blue:1,brightness:.64}}}}};}
    f.writes++;state.manual_receipts={a:{request_id:p.request_id,op:p.op,outcome:'unconfirmed'}};return {...structuredClone(state),manual_result:'unconfirmed'};
   }
   if(p.op==='start'){state.sessions=[{id:'music',zone_id:p.zone_id,phase:'running',revision:1,generation:1,devices:p.devices,effect:p.effect,mix:{master:1,groups:[{gain:1,muted:false,solo:false}]}}];}
   else if(p.op==='dj_intensity'){assertRevision(p);state.sessions[0].revision++;state.sessions[0].effect.brightness=p.brightness;state.sessions[0].mix.master=1;}
   else if(p.op==='stop'){assertRevision(p);state.sessions[0].phase='stopped';state.sessions[0].revision++;}
   return structuredClone(state);
  }};
  function assertRevision(p){if(p.revision!==state.sessions[0].revision||p.instance_id!==state.instance_id)throw Error('stale fixture');}
 });
 const main=page.locator('lightcadence-ha-panel');
 await main.getByText('Verbunden',{exact:true}).waitFor();
 return {page,main,errors,nav:main.getByRole('navigation',{name:'Funktionsbereiche'})};
}
try{
for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
 await test('actual built panel: uncertainty recovery '+viewport.width,async()=>{
  const {page,main,nav,errors}=await open(viewport);
  try{
   await nav.getByRole('button',{name:'Licht steuern',exact:true}).click();
   await main.getByLabel('Leuchte',{exact:true}).selectOption('a');
   const ct=main.getByRole('button',{name:'Weißlicht',exact:true});await ct.click();
   await main.getByRole('button',{name:'Neutralweiß',exact:true}).click();
   const panel=main.locator('.manual-resolution');
   await panel.getByRole('button',{name:'Lichtzustand neu lesen'}).waitFor();
   assert.equal(await main.getByLabel('Leuchtenhelligkeit (%)',{exact:true}).isDisabled(),true);
   assert.equal(await panel.locator('details').count(),0);
   await page.evaluate(()=>window.praxis.readError=true);
   await panel.getByRole('button',{name:'Lichtzustand neu lesen'}).click();
   await page.waitForFunction(()=>window.praxis.calls.length===2);
   await panel.getByRole('button',{name:'Lichtzustand neu lesen'}).waitFor();
   await page.evaluate(()=>window.praxis.readError=false);
   await panel.getByRole('button',{name:'Lichtzustand neu lesen'}).click();
   await panel.waitFor({state:'detached'});
   await main.getByRole('status').filter({hasText:'Aktueller Lichtzustand gelesen'}).waitFor();
   assert.equal(await main.getByLabel('Leuchtenhelligkeit (%)',{exact:true}).inputValue(),'64');
   assert.equal(await main.getByLabel('Leuchtenhelligkeit (%)',{exact:true}).isEnabled(),true);
   const cmds=await page.evaluate(()=>window.praxis.calls);
   assert.equal(cmds.length,3);assert.equal(cmds[1].recheck_only,true);assert.equal(cmds[2].recheck_only,true);
   assert.equal(cmds[0].request_id,cmds[2].request_id);assert.equal(await page.evaluate(()=>window.praxis.writes),1);
   await main.getByRole('button',{name:'Tageslicht',exact:true}).click();
   await panel.getByRole('button',{name:'Anfrage verwerfen'}).click();
   await panel.waitFor({state:'detached'});
   assert.equal(await page.evaluate(()=>window.praxis.writes),2);
   assert.equal(await main.getByLabel('Leuchtenhelligkeit (%)',{exact:true}).isEnabled(),true);
   assert.equal(await main.locator('.session-bar').evaluate(el=>getComputedStyle(el).position),'static');
  assert.deepEqual(errors,[]);
  }finally{await page.close();}
 });
 await test('actual built panel: DJ signal to start, live gain and stop '+viewport.width,async()=>{
  const {page,main,nav,errors}=await open(viewport);
  try{
   // Other app views remain intact. Music is opened by explicit selection.
   await nav.getByRole('button',{name:'Musik',exact:true}).click();
   await main.getByText('Line-In (DJ-Audio)',{exact:true}).waitFor();
   await main.getByText('Signal aktiv',{exact:true}).waitFor();
   await main.getByText(/Pegel: -18 dBFS RMS/).waitFor();
   await main.getByRole('region',{name:'DJ-Leuchten direkt auswählen'}).getByRole('button',{name:'Wohnzimmer · 1',exact:true}).click();
   const slider=main.getByLabel('Musikshow Helligkeit');
   await slider.evaluate(el=>{el.value='70';el.dispatchEvent(new Event('input',{bubbles:true}));});
   assert.deepEqual(await page.evaluate(()=>window.praxis.calls),[]);
   await main.getByRole('button',{name:'Beat-Akzente starten',exact:true}).click();
   const live=main.getByRole('region',{name:'Laufende Musikshows'});
   await live.getByText('Musik · Direktauswahl',{exact:true}).waitFor();
   assert.equal(await main.locator('section[aria-labelledby=audio]').isVisible(),true);
   assert.equal(await main.locator('section[aria-labelledby=running]').isVisible(),false);
   const start=await page.evaluate(()=>window.praxis.calls[0]);assert.equal(start.effect.brightness,.7);assert.equal(start.effect.kind,'audio_beat');assert.equal(start.effect.audio_source,'line');assert.equal(start.stop_policy,'restore');
   const liveSlider=live.getByLabel('Live-Intensität: Musik · Direktauswahl');assert.equal(await liveSlider.inputValue(),'70');
   await liveSlider.evaluate(el=>{el.value='35';el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));});
   await page.waitForFunction(()=>window.praxis.state.sessions[0].effect.brightness===.35);
   await page.evaluate(()=>window.praxis.state.audio_sources[0].rms=0);
   await main.getByRole('button',{name:'Audioquellen aktualisieren',exact:true}).click();
   await live.getByText(/Audio verbunden · Stille/).waitFor();
   await page.evaluate(()=>window.praxis.state.audio_sources[0].status='lost');
   await main.getByRole('button',{name:'Audioquellen aktualisieren',exact:true}).click();
   await live.getByText(/Signal fehlt · Ersatzlicht/).waitFor();
   await live.getByRole('button',{name:'Musiklicht stoppen',exact:true}).click();
   await live.waitFor({state:'detached'});
   assert.deepEqual(await page.evaluate(()=>window.praxis.calls.map(x=>x.op)),['start','dj_intensity','stop']);
   assert.equal(await main.locator('section[aria-labelledby=audio]').isVisible(),true);
  assert.deepEqual(errors,[]);
  }finally{await page.close();}
 });
}
}finally{await browser.close();await new Promise(r=>server.close(r));}
