import {test} from 'node:test';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
const bundle=await readFile(process.env.REVIEW_BUNDLE??new URL('../../custom_components/lightcadence/frontend/panel.js',import.meta.url));
const server=createServer((req,res)=>{
 if(req.url==='/panel.js'){res.setHeader('Content-Type','text/javascript');res.end(bundle);}
 else{res.setHeader('Content-Type','text/html');res.end('<!doctype html><meta name="viewport" content="width=device-width"><script type="module" src="/panel.js"></script><lightcadence-ha-panel></lightcadence-ha-panel>');}
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const browser=await chromium.launch();
const wav=Buffer.alloc(44+48000*2*16);
wav.write("RIFF",0);wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(48000,24);wav.writeUInt32LE(96000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(wav.length-44,40);
async function setup(page){
 await page.goto('http://127.0.0.1:'+server.address().port);
 await page.evaluate(async()=>{
  await customElements.whenDefined('lightcadence-ha-panel');
  const state={schema_version:1,instance_id:'fixture',output_mode:'physical_candidate',physical_output_enabled:true,hardware_qualified:false,enrolled_devices:[],sessions:[],targets:{},library:{revision:1,zones:[],scenes:[],persistent:true,fault:false},audio_sources:[]};
  const capture={phase:'idle',broker_state:'idle',cleanup:'confirmed',capture_stopped:true};
  const f=window.audioStatusFixture={state,capture,calls:[],frames:0,fail:false,entry:'primary',rejectedCatalog:false};
  const hass={callWS:async msg=>{
   if(msg.type==='lightcadence/catalog')return {schema_version:f.rejectedCatalog?2:1,entries:[f.entry],physical_output_enabled:true,lights:[]};
   if(msg.type==='lightcadence/state'){if(f.fail)throw {code:'engine_error'};return structuredClone(state);}
   if(msg.type==='lightcadence/dj_capture'){
    assertEntry(msg.entry_id,f.entry);const p=msg.payload;if(p.op!=='status')f.calls.push(p);
    if(p.op==='start')Object.assign(capture,{phase:'running',broker_state:'busy',source_id:'line',capture_stopped:false});
    if(p.op==='stop')Object.assign(capture,{phase:'idle',broker_state:'idle',source_id:undefined,capture_stopped:true});
    return structuredClone(capture);
   }
   if(msg.type==='lightcadence/browser_audio'){
    const p=msg.payload;f.calls.push({op:p.op,sequence:p.sequence});
    if(p.op==='open'){state.audio_sources=[{id:'file',name:'Lokale Musikdatei',kind:'browser_file',status:'live',rms:0,bands:[0,0,0],response_bands:[0,0,0],bpm:null,beat_count:0}];return {source_id:'file'};}
    if(p.op==='frame'){if(atob(p.pcm).length!==4096)throw Error('wrong PCM');f.frames++;return {accepted:true};}
    if(p.op==='close'){state.audio_sources=[];return {closed:true};}
   }
   throw Error('unexpected '+msg.type);
  }};
  function assertEntry(actual,expected){if(actual!==expected)throw Error('entry mismatch');}
  document.querySelector('lightcadence-ha-panel').hass=hass;
 });
 const main=page.locator('lightcadence-ha-panel');
 await main.getByText('Verbunden',{exact:true}).waitFor();
 await main.getByRole('button',{name:'Musik',exact:true}).click();
 await main.getByRole('button',{name:'DJ-Eingang starten'}).waitFor();
 return main;
}
async function startFile(page,main){
 const player=main.locator('lightcadence-local-audio');
 await player.getByLabel('Musikdatei',{exact:true}).setInputFiles({name:'silence.wav',mimeType:'audio/wav',buffer:wav});
 await player.getByRole('button',{name:'Musik abspielen',exact:true}).click();
 await page.waitForFunction(()=>window.audioStatusFixture.frames>=3);
 return player;
}
async function offline(page,main){
 await page.evaluate(()=>window.audioStatusFixture.fail=true);
 await main.getByText('Verbindung zur Engine fehlt. Die angezeigten Quellen sind zuletzt bekannte Werte.',{exact:true}).waitFor();
}
try{
 await test('local file status read failure independent of confirmed PCM',async()=>{
  const page=await browser.newPage();
  try{
   const main=await setup(page),player=await startFile(page,main);await offline(page,main);
   if(process.env.BASELINE_REPRO){
    await player.getByText('Musikzuführung beendet. Lichtshows bleiben separat steuerbar.',{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.audioStatusFixture.calls.filter(p=>p.op==='close').length),1);
    console.log('BASELINE_R34: healthy PCM stopped because unrelated state read failed');
   }else{
    const before=await page.evaluate(()=>window.audioStatusFixture.frames);
    await page.waitForFunction(n=>window.audioStatusFixture.frames>=n+8,before);
    assert.equal(await player.getByRole('button',{name:'Musik abspielen',exact:true}).isDisabled(),true);
    assert.equal(await player.getByRole('button',{name:'Musik beenden',exact:true}).isEnabled(),true);
    assert.equal(await page.evaluate(()=>window.audioStatusFixture.calls.filter(p=>p.op==='close').length),0);
    await player.getByRole('button',{name:'Musik beenden',exact:true}).click();
    await player.getByText('Musik beendet. Lichtshow bei Bedarf separat beenden.',{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.audioStatusFixture.calls.filter(p=>p.op==='close').length),1);
    assert.equal(await player.getByRole('button',{name:'Musik abspielen',exact:true}).isDisabled(),true);
   }
  }finally{await page.close();}
 });
 await test('Line-In stop independent of failed global state read',async()=>{
  const page=await browser.newPage({viewport:{width:390,height:844}});
  try{
   const main=await setup(page),card=main.locator('article[aria-label="DJ-Line-In (UCA202)"]');
   await main.getByRole('button',{name:'DJ-Eingang starten'}).click();
   await card.getByText('PCM bestätigt · Pegelstatus fehlt',{exact:true}).waitFor();
   await offline(page,main);
   const stop=main.getByRole('button',{name:'DJ-Eingang stoppen'});
   if(process.env.BASELINE_REPRO){
    assert.equal(await stop.isDisabled(),true);console.log('BASELINE_R34: healthy Line-In Stop disabled by unrelated state read');
   }else{
    assert.equal(await stop.isEnabled(),true);await stop.click();
    await card.getByText('Bereit',{exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.audioStatusFixture.calls),[{op:'start',profile:'dj_usb',consent:true},{op:'stop'}]);
    assert.equal(await main.getByRole('button',{name:'DJ-Eingang starten'}).isDisabled(),true);
   }
  }finally{await page.close();}
 });
 if(!process.env.BASELINE_REPRO){
  for(const kind of ['new instance','changed entry','rejected workspace']){
   await test('actual '+kind+' still stops local file, no automatic reopen',async()=>{
    const page=await browser.newPage();
    try{
     const main=await setup(page),player=await startFile(page,main);
     await page.evaluate(kind=>{
      const f=window.audioStatusFixture;
      if(kind==='new instance')f.state.instance_id='replacement';
      if(kind==='changed entry')f.entry='replacement';
      if(kind==='rejected workspace')f.rejectedCatalog=true;
     },kind);
     if(kind!=='new instance')await main.getByRole('button',{name:'Audioquellen aktualisieren'}).click();
     await player.getByText('Musikzuführung beendet. Lichtshows bleiben separat steuerbar.',{exact:true}).waitFor();
     assert.deepEqual(await page.evaluate(()=>window.audioStatusFixture.calls.filter(p=>p.op!=='frame').map(p=>p.op)),['open','close']);
    }finally{await page.close();}
   });
  }
 }
}finally{await browser.close();await new Promise(r=>server.close(r));}
