import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';
const bundle=await readFile(new URL('../../custom_components/lightcadence/frontend/panel.js',import.meta.url),'utf8');
const names=['lightcadence-floorplan','lightcadence-timeline','lightcadence-calibration','lightcadence-scene-drafts','lightcadence-local-audio','lightcadence-dj-meter','lightcadence-panel','lightcadence-ha-panel','lightcadence-simulation-panel'];
// Execute the actual compiled statements, not a reimplementation of the guard.
const lines=bundle.split('\n').filter(line=>line.includes('customElements.define("lightcadence-'));
assert.equal(lines.length,names.length);
const constructors=lines.map(line=>line.match(/customElements\.define\("([^\"]+)",\s*(\w+)\);/)).map(match=>({name:match[1],ctor:match[2]}));
assert.deepEqual(constructors.map(row=>row.name),names);
function scenario(preexisting,repeat){
 const registry=new Map(),calls=[];const customElements={get:name=>registry.get(name),define(name,ctor){if(registry.has(name))throw new Error('CustomElementRegistry duplicate '+name);registry.set(name,ctor);calls.push(name);}};
 for(const name of preexisting)customElements.define(name,class{});
 const existing=new Map(registry);calls.length=0;
 function run(){const context={customElements};for(const row of constructors)context[row.ctor]=class{};vm.runInNewContext(lines.join('\n'),context);}
 run();const first=new Map(registry);
 for(let i=0;i<repeat;i++)run();
 assert.deepEqual([...registry.keys()].sort(),[...names].sort());
 assert.deepEqual(calls,names.filter(n=>!preexisting.includes(n)));
 for(const name of names)assert.equal(registry.get(name),first.get(name));
 for(const name of preexisting)assert.equal(registry.get(name),existing.get(name));
}
await test('fresh registration',()=>scenario([],0));
await test('repeated evaluation in same custom-element registry',()=>scenario([],1));
await test('three repeated evaluations preserve constructor identity',()=>scenario([],3));
for(const name of names)await test('partial registry retains '+name,()=>scenario([name],1));
await test('full existing registry remains unchanged',()=>scenario(names,1));
