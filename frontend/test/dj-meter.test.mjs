import {test} from 'node:test';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
const bundle=await readFile(new URL('../../custom_components/lightcadence/frontend/panel.js',import.meta.url));
const server=createServer((req,res)=>{
 if(req.url==='/panel.js'){res.setHeader('Content-Type','text/javascript');res.end(bundle);}
 else{res.setHeader('Content-Type','text/html');res.end('<!doctype html><meta name="viewport" content="width=device-width"><script type="module" src="/panel.js"></script><lightcadence-ha-panel></lightcadence-ha-panel>');}
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const browser=await chromium.launch({headless:true,...(process.env.BROWSER_EXECUTABLE?{executablePath:process.env.BROWSER_EXECUTABLE,args:['--no-sandbox']}: {})});
try{
 for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
  await test('exact built primary panel: separate measured telemetry, display switch, read fences '+viewport.width,async()=>{
   const page=await browser.newPage({viewport});page.setDefaultTimeout(5000);const errors=[];page.on('pageerror',e=>errors.push(e.message));
   try{
    await page.goto('http://127.0.0.1:'+server.address().port);
    await page.evaluate(async()=>{
     await customElements.whenDefined('lightcadence-ha-panel');
     const el=document.querySelector('lightcadence-ha-panel');
     const source={id:'line',name:'Line-In (DJ-Audio)',kind:'ha_line_input',status:'live',rms:.1,bpm:136,bands:[.1,.02,.005],response_bands:[.4,.15,0],beat_count:18,age_seconds:.01,sequence:101};
     const state={schema_version:1,instance_id:'fixture',output_mode:'physical_candidate',physical_output_enabled:true,hardware_qualified:false,enrolled_devices:['a'],sessions:[],targets:{},library:{revision:1,zones:[],scenes:[],persistent:true,fault:false},audio_meter:true,audio_sources:[source]};
     const lamp={id:'a',entity_id:'light.a',name:'Couchtisch Fixture',available:true,area_id:'wohn',area_name:'Wohnzimmer',transport:{kind:'yeelight_tcp',interval_seconds:.1,ct_min_kelvin:1700,ct_max_kelvin:6500},observation:{source:'ha_cache',status:'cached_kelvin',power:true,kelvin:2700,brightness:163}};
     const f=window.fixture={calls:[],stateReads:[],meterReads:[],inFlight:0,maxConcurrent:0,source,state,hang:false,wrong:false,pulse:.7};
     el.hass={callWS:async msg=>{
      if(msg.type==='lightcadence/catalog')return {schema_version:1,entries:['primary'],physical_output_enabled:true,lights:[lamp]};
      if(msg.type==='lightcadence/dj_capture')return {phase:'idle',broker_state:'unavailable',cleanup:'confirmed'};
      if(msg.type==='lightcadence/audio_meter'){
       f.meterReads.push(performance.now());f.inFlight++;f.maxConcurrent=Math.max(f.maxConcurrent,f.inFlight);
       try{
        if(f.hang)await new Promise(resolve=>f.release=resolve);
        await new Promise(resolve=>setTimeout(resolve,12));
        return {schema_version:1,instance_id:f.wrong?'old':'fixture',audio_sources:[{...structuredClone(source),observed_pulse:f.pulse}]};
       }finally{f.inFlight--;}
      }
      if(!msg.payload){f.stateReads.push(performance.now());return structuredClone(state);}
      const p=msg.payload;f.calls.push(structuredClone(p));
      if(p.op==='start')state.sessions=[{id:'m',zone_id:p.zone_id,phase:'running',revision:1,devices:p.devices,effect:p.effect,mix:{master:1,groups:[{gain:1,muted:false,solo:false}]}}];
      if(p.op==='stop')state.sessions[0].phase='stopped';
      return structuredClone(state);
     }};
    });
    const main=page.locator('lightcadence-ha-panel');await main.getByText('Verbunden',{exact:true}).waitFor();
    await page.waitForTimeout(300);
    assert.equal(await page.evaluate(()=>window.fixture.meterReads.length),0);
    const nav=main.getByRole('navigation',{name:'Funktionsbereiche'});
    await nav.getByRole('button',{name:'Musik',exact:true}).click();
    const meter=main.locator('lightcadence-dj-meter');
    await meter.getByText(/Live · (Messrate wird ermittelt|[\d.]+ Messwerte\/s)/).waitFor();
    const times=await page.evaluate(()=>({meter:window.fixture.meterReads.length,state:window.fixture.stateReads.length}));
    await page.waitForTimeout(1010);
    const counts=await page.evaluate(()=>({meter:window.fixture.meterReads.length,state:window.fixture.stateReads.length,max:window.fixture.maxConcurrent}));
    assert.ok(counts.meter-times.meter>=6&&counts.meter-times.meter<=10,JSON.stringify({times,counts}));assert.ok(counts.state-times.state<=3);assert.equal(counts.max,1);
    assert.equal(await meter.getByRole('meter',{name:'Bass'}).getAttribute('aria-valuenow'),'40');
    assert.equal(await meter.getByText(/Beats: 18/).count(),1);
    assert.ok(await meter.locator('.beat').evaluate(el=>parseFloat(el.style.opacity)>.12));
    await meter.getByLabel('Pegelanzeige').selectOption('raw');
    assert.equal(await meter.getByRole('meter',{name:'Bass'}).getAttribute('aria-valuetext'),'-20 dBFS');
    assert.equal(await page.evaluate(()=>window.fixture.calls.length),0);
    await page.evaluate(()=>{window.fixture.source.rms=0;window.fixture.source.bands=[0,0,0];window.fixture.source.response_bands=[0,0,0];window.fixture.pulse=0});
    await meter.getByText(/Audio verbunden · Stille/).waitFor();
    assert.equal(await meter.getByRole('meter',{name:'Bass'}).getAttribute('aria-valuenow'),'0');
    // UI control still admits using full exact state, not the fast meter.
    const direct=main.getByRole('region',{name:'DJ-Leuchten direkt auswählen'});
    await direct.getByLabel('DJ: Couchtisch Fixture',{exact:true}).check();
    await main.getByRole('button',{name:'Beat-Akzente starten',exact:true}).click();
    const live=main.getByRole('region',{name:'Laufende Musikshows'});await live.getByText('Musik · Direktauswahl',{exact:true}).waitFor();
    const start=await page.evaluate(()=>window.fixture.calls[0]);assert.equal(start.effect.audio_source,'line');assert.equal(start.stop_policy,'restore');
    await live.getByRole('button',{name:'Musiklicht stoppen',exact:true}).click();await live.waitFor({state:'detached'});
    assert.deepEqual(await page.evaluate(()=>window.fixture.calls.map(x=>x.op)),['start','stop']);
    // Stuck request cannot create parallel polling; stale pulse is suppressed.
    await page.evaluate(()=>window.fixture.hang=true);
    await page.waitForFunction(()=>window.fixture.release);
    const before=await page.evaluate(()=>window.fixture.meterReads.length);
    await page.waitForTimeout(900);
    await meter.getByText(/Schnelle Anzeige nicht verfügbar/).waitFor();
    assert.equal(await page.evaluate(()=>window.fixture.meterReads.length),before);
    assert.equal(await meter.locator('.beat').evaluate(el=>el.style.opacity),'0.12');
    // Leave view then release old request: no new read and no stale apply.
    await main.getByRole('button',{name:'Zur Übersicht',exact:true}).click();
    await page.evaluate(()=>{window.fixture.hang=false;window.fixture.wrong=true;window.fixture.release()});
    await page.waitForTimeout(400);
    assert.equal(await page.evaluate(()=>window.fixture.meterReads.length),before);
    assert.deepEqual(errors,[]);
   }finally{await page.close();}
  });
 }
}finally{await browser.close();await new Promise(r=>server.close(r));}
