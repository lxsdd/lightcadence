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
  await click("Validate whole prepared effect");
  await page.getByText("Prepared effect clear of declared CT exclusions for all elapsed times.",{exact:true}).waitFor();
  await page.getByText("No active shows.",{exact:false}).waitFor();
 }finally{await browser.close();}
});
