import {test} from "node:test";
import assert from "node:assert/strict";
import {chromium} from "playwright";
function tone(){
 const samples=48000*8,buf=Buffer.alloc(44+samples*2);
 buf.write("RIFF",0);buf.writeUInt32LE(buf.length-8,4);buf.write("WAVEfmt ",8);buf.writeUInt32LE(16,16);
 buf.writeUInt16LE(1,20);buf.writeUInt16LE(1,22);buf.writeUInt32LE(48000,24);buf.writeUInt32LE(96000,28);
 buf.writeUInt16LE(2,32);buf.writeUInt16LE(16,34);buf.write("data",36);buf.writeUInt32LE(samples*2,40);
 for(let i=0;i<samples;i++)buf.writeInt16LE(Math.round(10000*Math.sin(i*2*Math.PI*100/48000)),44+i*2);
 return buf;
}
await test("explicit local audio playback reaches original engine analyzer and show",async()=>{
 const browser=await chromium.launch({headless:true});
 try {
  const page=await browser.newPage({viewport:{width:390,height:844}});page.setDefaultTimeout(15000);
  await page.goto("http://127.0.0.1:17843");await page.getByText("Connected",{exact:true}).waitFor();
  await page.locator("#audio-file").setInputFiles({name:"synthetic-tone.wav",mimeType:"audio/wav",buffer:tone()});
  await page.getByRole("button",{name:"Play local audio file",exact:true}).click();
  await page.getByText("Local file playing.",{exact:false}).waitFor();
  await page.getByLabel("Effect",{exact:true}).selectOption("audio_spectrum");
  await page.waitForFunction(()=>{const p=document.querySelector("lightcadence-panel");return p?.snapshot?.audio_sources?.some(s=>s.status==="live"&&s.bands?.[0]>s.bands?.[1]);});
  const source=await page.evaluate(()=>document.querySelector("lightcadence-panel").snapshot.audio_sources[0].id);
  await page.getByLabel("Audio source",{exact:true}).selectOption(source);
  await page.getByLabel("Zone name",{exact:true}).fill("Synthetic audio study");
  await page.getByRole("checkbox",{name:/SIM RGB/}).first().check();
  await page.getByRole("button",{name:"Start simulated show",exact:true}).click();
  await page.getByRole("heading",{name:"Synthetic audio study",exact:true}).waitFor();
  await page.getByRole("button",{name:"Stop local audio",exact:true}).click();
  await page.getByText("Local audio stopped; source released.",{exact:true}).waitFor();
  await page.getByRole("button",{name:"Stop show",exact:true}).click();
  await page.getByText("No active shows.",{exact:false}).waitFor();
  const rejected=await page.evaluate(async id=>{
    try{await document.querySelector("lightcadence-panel").hass.callWS({type:"lightcadence/workbench_audio",entry_id:"synthetic-workbench",payload:{op:"frame",source_id:id,sequence:0,pcm:"bad"}});return false;}
    catch(e){return e.code==="invalid_request";}
  },source);
  assert.equal(rejected,true);
 }finally{await browser.close();}
});
