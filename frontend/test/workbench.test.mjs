import {test} from "node:test";
import assert from "node:assert/strict";
import {chromium} from "playwright";
const base="http://127.0.0.1:17843";
const get=async path=>{const r=await fetch(base+path);assert.equal(r.status,200);return Buffer.from(await r.arrayBuffer());};
const choose=async (page,label,id)=>page.getByLabel(label,{exact:true}).selectOption(id);
const click=async (page,name)=>page.getByRole("button",{name,exact:true}).click();
const fill=async (page,label,value)=>page.getByLabel(label,{exact:true}).fill(value);
const details=async (page,summary)=>{const s=page.getByText(summary,{exact:true});if(!(await s.evaluate(el=>el.parentElement.open)))await s.click();};
const checkConnected=async page=>page.getByText("Connected",{exact:true}).waitFor();
const option=async (page,label)=>{const el=page.getByLabel(label,{exact:true});await el.locator("option").nth(1).waitFor({state:"attached"});return el.locator("option").nth(1).getAttribute("value");};

await test("original panel and engine synthetic end-to-end workspace",async()=>{
 const browser=await chromium.launch({headless:true});
 try {
  const page=await browser.newPage({viewport:{width:1280,height:900}});
  page.setDefaultTimeout(15000);
  await page.goto(base);await checkConnected(page);
  await page.getByText("Synthetic local workbench",{exact:true}).waitFor();
  assert.equal((await fetch(base+"/rpc",{method:"POST",headers:{"Content-Type":"application/json",Origin:"https://example.invalid"},body:"{}"})).status,403);
  assert.equal((await fetch(base+"/rpc",{method:"POST",headers:{"Content-Type":"application/json",Origin:base},body:"{}"})).status,403);
  await click(page,"Open floorplan editor");await click(page,"Local schematic import");
  for(const [label,file,mime] of [["Architecture SVG","floor.svg","image/svg+xml"],["Position JSON","positions.json","application/json"],["Shape mapping JSON file","mapping.json","application/json"]]){
    await page.getByLabel(label,{exact:true}).setInputFiles({name:file,mimeType:mime,buffer:await get("/examples/"+file)});
  }
  await click(page,"Review schematic without scale");
  await page.getByRole("img",{name:"Unscaled schematic preview"}).waitFor();
  await fill(page,"Imported floor name","Synthetic studio floor");await fill(page,"Meters per SVG unit","0.1");
  await click(page,"Prepare imported draft");await click(page,"Confirm imported device identities");await click(page,"Save floor");
  await page.getByText("Floor library updated.",{exact:true}).waitFor();
  const floor=await option(page,"Saved floor");await choose(page,"Saved floor",floor);
  await click(page,"Open calibration assistant");
  await choose(page,"Calibration reference","sim-reference");await choose(page,"Calibration lamp","sim-rgb");
  await fill(page,"Calibration goal colour","#ffb070");await fill(page,"Calibration command colour","#e0a060");
  await fill(page,"Profile name","SYNTHETIC correction");
  await click(page,"Start comparison");
  await click(page,"Record colour point");await click(page,"Record brightness point");
  await click(page,"Save calibration profile");await page.getByText("Library updated — no lamp commands sent",{exact:true}).waitFor();
  await click(page,"Calculate common-goal HA targets");await page.getByLabel("Common-goal HA targets").waitFor();
  await click(page,"Prepare A — uncorrected");await click(page,"Apply comparison targets");
  await click(page,"Prepare B — calibrated");await click(page,"Apply comparison targets");
  await click(page,"Stop show");await page.getByText("No active shows.",{exact:false}).waitFor();
  await click(page,"Hide calibration");
  await details(page,"Private scene draft workspace");
  await page.getByLabel("Private handoff JSON",{exact:true}).setInputFiles({name:"scenes.json",mimeType:"application/json",buffer:await get("/examples/scenes.json")});
  await click(page,"Prepare private scene draft");await page.getByText("Inactive draft prepared — originals retained; save explicitly.",{exact:true}).waitFor();
  for(const [key,id] of [["d1","sim-reference"],["d2","sim-rgb"],["d3","sim-tuya"]])await choose(page,key+" registry binding",id);
  await fill(page,"d2 Brightness (1–255)","150");
  await click(page,"Review edited scene targets");await page.getByText("Draft reviewed — no lamp or scene changed.",{exact:true}).waitFor();
  await page.getByRole("button",{name:"Original scene targets",exact:true}).click();
  await page.getByRole("button",{name:"Calibrated scene targets",exact:true}).click();
  await click(page,"Save inactive scene draft");await page.getByText("Inactive draft saved.",{exact:true}).waitFor();
  const saved=await option(page,"Saved inactive draft");
  await page.close();
  const mobile=await browser.newPage({viewport:{width:390,height:844}});
  mobile.setDefaultTimeout(15000);await mobile.goto(base);await checkConnected(mobile);
  await details(mobile,"Private scene draft workspace");await choose(mobile,"Saved inactive draft",saved);
  assert.equal(await mobile.getByLabel("d2 Brightness (1–255)",{exact:true}).inputValue(),"150");
  await click(mobile,"Review edited scene targets");await mobile.getByText("Draft reviewed — no lamp or scene changed.",{exact:true}).waitFor();
  await click(mobile,"Replace timeline with ON goals");
  assert.equal(await mobile.getByLabel("Effect",{exact:true}).inputValue(),"timeline");
  await mobile.getByRole("button",{name:"Clip 1: static · 0 s",exact:true}).first().click();
  await choose(mobile,"Clip effect","pulse");
  await click(mobile,"Validate whole prepared effect");
  await mobile.getByText("Prepared effect clear of declared CT exclusions for all elapsed times.",{exact:true}).waitFor();
  await fill(mobile,"Clip duration","5");
  await mobile.getByLabel("Clip duration",{exact:true}).press("Tab");
  await mobile.getByText("Prepared effect or library changed — validate again.",{exact:true}).waitFor();
  await click(mobile,"Undo timeline edit");
  assert.equal(await mobile.getByLabel("Clip duration",{exact:true}).inputValue(),"4");
  await click(mobile,"Redo timeline edit");
  assert.equal(await mobile.getByLabel("Clip duration",{exact:true}).inputValue(),"5");
  await click(mobile,"Duplicate clip after original");
  await mobile.getByRole("button",{name:"Clip 2: pulse · 5 s",exact:true}).waitFor();
  await click(mobile,"Undo timeline edit");
  await click(mobile,"Validate whole prepared effect");
  await mobile.getByText("Complete timeline duration: 5.000 s.",{exact:true}).waitFor();
  await click(mobile,"Save new scene");
  await mobile.getByText("Library updated — no lamp commands sent",{exact:true}).waitFor();
  await fill(mobile,"Review sample seconds","1");await click(mobile,"Review saved scene sample");
  await mobile.getByText("Clear of declared CT exclusions for the whole effect",{exact:false}).waitFor();
  const scene=await option(mobile,"Saved scene");
  assert.equal(await mobile.getByLabel("Saved scene",{exact:true}).inputValue(),scene);
  await click(mobile,"Start simulated show");await mobile.getByRole("progressbar",{name:"Timeline playhead"}).waitFor();
  await click(mobile,"Pause timeline");
  await click(mobile,"Seek to start");
  await click(mobile,"Resume timeline");
  await click(mobile,"Stop show");await mobile.getByText("No active shows.",{exact:false}).waitFor();
  await mobile.close();
  const reopened=await browser.newPage();await reopened.goto(base);await checkConnected(reopened);
  await choose(reopened,"Saved scene",scene);
  assert.equal(await reopened.getByLabel("Effect",{exact:true}).inputValue(),"timeline");
  await reopened.getByRole("button",{name:"Clip 1: pulse · 0 s",exact:true}).waitFor();
  await reopened.getByRole("button",{name:"Clip 1: pulse · 0 s",exact:true}).click();
  // The earlier matrix import determines the track index; do not assume that
  // the unique pulse clip occupies track 1. Capture the actual selected clip.
  const inspector=reopened.getByRole("heading",{name:/^Clip inspector · \d+\/\d+$/});
  await inspector.waitFor();
  const previousInspector=await inspector.innerText();
  const selectedKind=await reopened.evaluate(()=>{const t=document.querySelector("lightcadence-panel").shadowRoot.querySelector("lightcadence-timeline");const [i,j]=t.selected.split("/").map(Number);return t.tracks[i].clips[j].layer.effect.kind;});
  assert.equal(selectedKind,"pulse");
  assert.equal(await reopened.getByLabel("Clip effect",{exact:true}).inputValue(),"pulse");
  // Public synthetic stress fixture: 104 authored clips, exact two-lamp masks,
  // full 900 s duration and explicit 300/360 s cue boundaries. No owner data.
  const tracks=Array.from({length:4},(_,i)=>({name:"Synthetic track "+i,devices:[i%2?"second":"first"],
    clips:Array.from({length:26},(_,j)=>({start:j*30,duration:j===25?150:30,fade_in:0,fade_out:0,
      layer:{effect:{kind:"static",period_seconds:4,brightness:.5,color:[1,.5,.1],width:.25},opacity:1,blend:j===25?"max":"over"},
      keyframes:[{time:0,value:.25,curve:"linear"},{time:j===25?150:30,value:.5,curve:"smooth"}]}))}));
  const effect={kind:"timeline",period_seconds:4,brightness:1,color:[1,1,1],width:.25,loop:false,auto_end:true,
    markers:[{time:300,name:"Synthetic cue begins"},{time:360,name:"Synthetic cue ends"}],tracks};
  const candidate={id:"large",name:"Synthetic 104-clip review",duration_s:900,loop:false,devices:["first","second"],
    effect,stop_policy:"restore",physical_admission:false};
  const reviewFile={schema:"lightcadence.local-effects-review.v1",status:"UNBOUND_REVIEW_ONLY_DO_NOT_SAVE_OR_START",
    device_keys:{first:{entity_id:"light.sim_rgb",registry_id:"sim-rgb"},second:{entity_id:"light.sim_reference",registry_id:"sim-reference"}},
    shows:[{...candidate,id:"wrong-duration",duration_s:901},candidate]};
  await details(reopened,"Import local inactive timeline candidates");
  await reopened.getByLabel("Local timeline review JSON",{exact:true}).setInputFiles({name:"synthetic-large.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(reviewFile))});
  await choose(reopened,"Timeline candidate","wrong-duration");
  await click(reopened,"Confirm exact matches and replace timeline editor");
  await reopened.getByText("Candidate rejected or changed; editor unchanged.",{exact:false}).waitFor();
  assert.equal(await reopened.getByLabel("Scene name",{exact:true}).inputValue(),"Synthetic colour study timeline");
  await inspector.waitFor();
  assert.equal(await inspector.innerText(),previousInspector);
  assert.equal(await reopened.getByLabel("Clip effect",{exact:true}).inputValue(),"pulse");
  await choose(reopened,"Timeline candidate","large");
  await click(reopened,"Confirm exact matches and replace timeline editor");
  await reopened.getByText("Inactive timeline staged — no start or save. Review the exact zone and save explicitly.",{exact:true}).waitFor();
  assert.equal(await reopened.getByRole("heading",{name:/Clip inspector/}).count(),0);
  assert.equal(await reopened.getByRole("button",{name:/^Move clip \d+\/\d+$/}).count(),104);
  assert.equal(await reopened.getByLabel("Timeline end action",{exact:true}).inputValue(),"stop");
  await reopened.getByText("No active shows.",{exact:false}).waitFor();
  const expected=tracks.map(t=>({...t,devices:t.devices.map(k=>k==="first"?"sim-rgb":"sim-reference")}));
  const readTimeline=page=>page.evaluate(()=>{const t=document.querySelector("lightcadence-panel").shadowRoot.querySelector("lightcadence-timeline");return {tracks:t.tracks,timing:t.timing,loop:t.loop};});
  const expectedTimeline={tracks:expected,timing:{markers:effect.markers},loop:false};
  assert.deepEqual(await readTimeline(reopened),expectedTimeline);
  await click(reopened,"Save new zone");
  await reopened.getByText("Library updated — no lamp commands sent",{exact:true}).waitFor();
  const savedZone=await reopened.getByLabel("Saved zone",{exact:true}).inputValue();
  assert.ok(savedZone);
  assert.equal(savedZone,await reopened.evaluate(()=>document.querySelector("lightcadence-panel").selectedZone));
  await click(reopened,"Validate whole prepared effect");
  await reopened.getByText("Complete timeline duration: 900.000 s.",{exact:true}).waitFor();
  await click(reopened,"Save new scene");
  await reopened.getByText("Library updated — no lamp commands sent",{exact:true}).waitFor();
  const sceneSelect=reopened.getByLabel("Saved scene",{exact:true});
  const savedOption=sceneSelect.locator("option").filter({hasText:"Synthetic 104-clip review"});
  await savedOption.waitFor({state:"attached"});
  const persistedId=await savedOption.getAttribute("value");
  const largeScene=await sceneSelect.inputValue();
  assert.ok(persistedId&&persistedId!==scene);
  assert.equal(await reopened.evaluate(()=>document.querySelector("lightcadence-panel").selectedScene),persistedId);
  assert.equal(largeScene,persistedId);
  assert.equal(await reopened.getByLabel("Saved zone",{exact:true}).inputValue(),savedZone);
  await reopened.close();
  const largeMobile=await browser.newPage({viewport:{width:390,height:844}});
  await largeMobile.goto(base);await checkConnected(largeMobile);
  await choose(largeMobile,"Saved scene",largeScene);
  await largeMobile.getByRole("button",{name:"Move clip 4/26",exact:true}).waitFor();
  assert.equal(await largeMobile.getByRole("button",{name:/^Move clip \d+\/\d+$/}).count(),104);
  assert.deepEqual(await readTimeline(largeMobile),expectedTimeline);
  await largeMobile.getByRole("button",{name:"Move clip 4/26",exact:true}).click();
  assert.equal(await largeMobile.getByLabel("Clip duration",{exact:true}).inputValue(),"150");
  assert.equal(await largeMobile.getByLabel("Clip blend",{exact:true}).inputValue(),"max");
  assert.equal(await largeMobile.getByLabel("Key 2 curve",{exact:true}).inputValue(),"smooth");
  await largeMobile.getByRole("button",{name:"Move clip 4/25",exact:true}).click();
  assert.equal(await largeMobile.getByLabel("Clip blend",{exact:true}).inputValue(),"over");
  await largeMobile.getByRole("button",{name:"Move clip 4/26",exact:true}).click();
  assert.equal(await largeMobile.getByLabel("Clip blend",{exact:true}).inputValue(),"max");
  assert.deepEqual(await readTimeline(largeMobile),expectedTimeline);
  assert.equal(await largeMobile.getByLabel("Timeline end action",{exact:true}).inputValue(),"stop");
  assert.equal(await largeMobile.evaluate(()=>{const p=document.querySelector("lightcadence-panel");return p.shadowRoot.querySelector("main").scrollWidth<=p.clientWidth+1;}),true);
  await largeMobile.getByText("No active shows.",{exact:false}).waitFor();
  await largeMobile.close();
 }finally{await browser.close();}
});
