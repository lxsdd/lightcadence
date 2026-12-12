import {test} from "node:test";
import assert from "node:assert/strict";
import {chromium} from "playwright";
const base="http://127.0.0.1:17843";
await test("synthetic persistent library survives engine container restart",async()=>{
 const browser=await chromium.launch({headless:true});
 try {
  const page=await browser.newPage({viewport:{width:800,height:900}});
  await page.goto(base);
  await page.getByText("Connected",{exact:true}).waitFor();
  const selectByText=(label,text)=>page.getByLabel(label,{exact:true}).selectOption({label:text});
  const click=name=>page.getByRole("button",{name,exact:true}).click();
  await page.getByText("No active shows.",{exact:false}).waitFor();
  await click("Open floorplan editor");
  await selectByText("Saved floor","Synthetic studio floor");
  assert.equal(await page.getByLabel("Floor name",{exact:true}).inputValue(),"Synthetic studio floor");
  await click("Open calibration assistant");
  await page.getByLabel("Calibration lamp",{exact:true}).selectOption("sim-rgb");
  await selectByText("Load existing profile","SYNTHETIC correction");
  await page.getByText("Colour anchors: 1; brightness anchors: 1; white anchors: 0",{exact:true}).waitFor();
  await click("Hide calibration");
  await page.getByText("Private scene draft workspace",{exact:true}).click();
  await selectByText("Saved inactive draft","Imported scene matrix");
  assert.equal(await page.getByLabel("d2 Brightness (1–255)",{exact:true}).inputValue(),"150");
  await selectByText("Saved scene","Synthetic colour study timeline");
  await page.getByRole("button",{name:"Clip 1: pulse · 0 s",exact:true}).waitFor();
  await page.getByRole("button",{name:"Clip 1: pulse · 0 s",exact:true}).click();
  assert.equal(await page.getByLabel("Clip duration",{exact:true}).inputValue(),"5");
  assert.equal(await page.getByLabel("Clip effect",{exact:true}).inputValue(),"pulse");
  await click("Validate whole prepared effect");
  await page.getByText("Prepared effect clear of declared CT exclusions for all elapsed times.",{exact:true}).waitFor();
  await selectByText("Saved scene","Synthetic 104-clip review");
  await page.getByRole("button",{name:"Move clip 4/26",exact:true}).waitFor();
  assert.equal(await page.getByRole("button",{name:/^Move clip \d+\/\d+$/}).count(),104);
  assert.equal(await page.getByRole("heading",{name:/Clip inspector/}).count(),0);
  const loaded=await page.evaluate(()=>{const t=document.querySelector("lightcadence-panel").shadowRoot.querySelector("lightcadence-timeline");return {tracks:t.tracks,timing:t.timing,loop:t.loop};});
  assert.equal(loaded.loop,false);
  assert.deepEqual(loaded.timing.markers,[{time:300,name:"Synthetic cue begins"},{time:360,name:"Synthetic cue ends"}]);
  for(const [i,t] of loaded.tracks.entries()){
    assert.deepEqual(t.devices,[i%2?"sim-reference":"sim-rgb"]);
    assert.equal(t.clips.length,26);
    for(const [j,c] of t.clips.entries()){
      assert.equal(c.start,j*30);assert.equal(c.duration,j===25?150:30);
      assert.deepEqual(c.keyframes,[{time:0,value:.25,curve:"linear"},{time:c.duration,value:.5,curve:"smooth"}]);
      assert.deepEqual(c.layer.effect.color,[1,.5,.1]);
      assert.equal(c.layer.blend,j===25?"max":"over");
    }
  }
  await click("Move clip 4/26");
  assert.equal(await page.getByLabel("Clip blend",{exact:true}).inputValue(),"max");
  assert.equal(await page.getByLabel("Key 2 curve",{exact:true}).inputValue(),"smooth");
  assert.equal(await page.getByLabel("Timeline end action",{exact:true}).inputValue(),"stop");
  await click("Validate whole prepared effect");
  await page.getByText("Complete timeline duration: 900.000 s.",{exact:true}).waitFor();
  await page.getByText("No active shows.",{exact:false}).waitFor();
 }finally{await browser.close();}
});
