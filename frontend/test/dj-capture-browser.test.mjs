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
const browser=await chromium.launch();
try{
 for(const width of [1280,390])await test('DJ capture explicit start, independently stop, reattach panel '+width,async()=>{
  const page=await browser.newPage({viewport:{width,height:850}});
  try{
   await page.goto('http://127.0.0.1:'+server.address().port);
   await page.evaluate(async()=>{
    await customElements.whenDefined('lightcadence-ha-panel');
    const capture={phase:'idle',broker_state:'idle',cleanup:'confirmed',capture_stopped:true};
    const state={schema_version:1,instance_id:'fixture',output_mode:'physical_candidate',physical_output_enabled:true,hardware_qualified:false,enrolled_devices:[],sessions:[],targets:{},library:{revision:1,zones:[],scenes:[],persistent:true,fault:false},audio_sources:[]};
    const calls=[];window.djFixture={calls,capture};const hass={callWS:async msg=>{
     if(msg.type==='lightcadence/catalog')return {schema_version:1,entries:['primary'],physical_output_enabled:true,lights:[]};
     if(msg.type==='lightcadence/state')return structuredClone(state);
     if(msg.type==='lightcadence/dj_capture'){
      let p=msg.payload;if(p.op!=='status')calls.push(p);
      if(p.op==='start'){Object.assign(capture,{phase:'running',broker_state:'busy',source_id:'line',capture_stopped:false});}
      if(p.op==='stop'){Object.assign(capture,{phase:'idle',broker_state:'idle',source_id:undefined,capture_stopped:true});}
      return structuredClone(capture);
     }
     throw Error('unexpected '+msg.type);
    }};
    window.djFixture.hass=hass;document.querySelector('lightcadence-ha-panel').hass=hass;
   });
   let main=page.locator('lightcadence-ha-panel');await main.getByText('Verbunden',{exact:true}).waitFor();
   await main.getByRole('button',{name:'Musik',exact:true}).click();
   await main.getByRole('button',{name:'DJ-Eingang starten'}).waitFor();
   assert.equal(await page.evaluate(()=>window.djFixture.calls.length),0);
   await main.getByRole('button',{name:'DJ-Eingang starten'}).click();
   await main.getByText('Verbunden · still',{exact:true}).waitFor();
   await page.evaluate(()=>{const old=document.querySelector('lightcadence-ha-panel');const replacement=document.createElement('lightcadence-ha-panel');replacement.hass=window.djFixture.hass;old.replaceWith(replacement);});
   main=page.locator('lightcadence-ha-panel');await main.getByText('Verbunden',{exact:true}).waitFor();
   await main.getByRole('button',{name:'Musik',exact:true}).click();
   await main.getByText('Verbunden · still',{exact:true}).waitFor();
   await main.getByRole('button',{name:'DJ-Eingang stoppen'}).click();
   await main.getByText('Bereit',{exact:true}).waitFor();
   assert.deepEqual(await page.evaluate(()=>window.djFixture.calls),[{op:'start',profile:'dj_usb',consent:true},{op:'stop'}]);
  }finally{await page.close();}
 });
}finally{await browser.close();await new Promise(r=>server.close(r));}
