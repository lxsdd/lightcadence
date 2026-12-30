import {test} from 'node:test';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
import {readFile} from 'node:fs/promises';
const bundle=await readFile(new URL('../../custom_components/lightcadence/frontend/panel.js',import.meta.url),'utf8');
const names=['lightcadence-floorplan','lightcadence-timeline','lightcadence-calibration','lightcadence-scene-drafts','lightcadence-local-audio','lightcadence-dj-meter','lightcadence-panel','lightcadence-ha-panel','lightcadence-simulation-panel'];
const path=process.env.LC_CHROMIUM_PATH;
const browser=await chromium.launch({headless:true,...(path?{executablePath:path}:{}),args:['--no-sandbox']});
async function scenario(preexisting,repeat){
  const page=await browser.newPage();
  try{
    const result=await page.evaluate(async({bundle,names,preexisting,repeat})=>{
      const load=async()=>{const url=URL.createObjectURL(new Blob([bundle],{type:'text/javascript'}));try{await import(url);}finally{URL.revokeObjectURL(url);}};
      for(const name of preexisting) customElements.define(name,class extends HTMLElement{});
      const existing=Object.fromEntries(preexisting.map(name=>[name,customElements.get(name)]));
      await load();
      const first=Object.fromEntries(names.map(name=>[name,customElements.get(name)]));
      for(let i=0;i<repeat;i++) await load();
      return {registered:names.filter(name=>typeof customElements.get(name)==='function'),
        preserved:names.every(name=>customElements.get(name)===first[name]),
        existingPreserved:preexisting.every(name=>first[name]===existing[name]),
        constructors:names.every(name=>document.createElement(name) instanceof first[name])};
    },{bundle,names,preexisting,repeat});
    assert.deepEqual(result,{registered:names,preserved:true,existingPreserved:true,constructors:true});
  }finally{await page.close();}
}
try{
 await test('fresh document registers all nine product elements',()=>scenario([],0));
 await test('same bundle evaluated through two distinct module URLs',()=>scenario([],1));
 await test('three repeated module evaluations preserve all constructors',()=>scenario([],3));
 for(const name of names) await test('partial registry retains '+name+' and loads remaining tags',()=>scenario([name],1));
}finally{await browser.close();}
