import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';
import ts from 'typescript';
const src=await readFile(new URL('../src/panel.ts',import.meta.url),'utf8');
const parsed=ts.createSourceFile('panel.ts',src,ts.ScriptTarget.ESNext,true);
const globals=parsed.statements.filter(n=>ts.isVariableStatement(n)&&n.declarationList.declarations.some(x=>['DJ_PALETTES','DJ_TUNING_DEFAULT','DJ_TUNING_RANGES','DJ_CUSTOM_DEFAULT'].includes(x.name.getText(parsed)))||ts.isFunctionDeclaration(n)&&['knownDJPalette','knownDJTuning','knownDJColors'].includes(n.name?.text));
const panel=parsed.statements.find(n=>ts.isClassDeclaration(n)&&n.members.some(m=>ts.isMethodDeclaration(m)&&m.name.getText(parsed)==='startDirectMusic'));
const method=panel.members.find(m=>ts.isMethodDeclaration(m)&&m.name.getText(parsed)==='startDirectMusic');
const live=panel.members.find(m=>ts.isMethodDeclaration(m)&&m.name.getText(parsed)==='djVisualAction');
const additional=panel.members.filter(m=>ts.isMethodDeclaration(m)&&['validDJBeatColor','djBeatColorAction','fromHex'].includes(m.name.getText(parsed)));assert.equal(globals.length,7);assert.equal(additional.length,3);assert.ok(method&&live);
const raw=globals.map(n=>n.getText(parsed)).join('\n')+'\nclass Fixture { '+method.getText(parsed)+'\n'+live.getText(parsed)+'\n'+additional.map(m=>m.getText(parsed)).join('\n')+' }\n globalThis.Fixture=Fixture;';
const js=ts.transpileModule(raw,{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
function fixture(choice='classic'){
 const context={requestId:()=>"req"};vm.runInNewContext(js,context);const f=new context.Fixture();
 const expected={source:'line',instance:'instance',entry:'entry',rows:[{id:'a',binding:'a'},{id:'b',binding:'b'}]};
 Object.assign(f,{musicDirectChoice:expected,musicIntensity:63,djPalette:choice,djBeatColor:[.45,.02,.9],djTuning:{response_gain:2.5,base_light:.08,beat_emphasis:.35,variation_seconds:0},sends:[],directMusicProblem:()=>'',send(payload){this.sends.push(JSON.parse(JSON.stringify(payload)));}});return{f,expected};
}
function start(f,expected,kind='audio_spectrum'){f.startDirectMusic('line','instance','entry',expected,kind);return f.sends[0];}
await test('classic quick start uses explicit visual tuning without palette',()=>{const{f,expected}=fixture();const p=start(f,expected);assert.deepEqual(p.effect,{kind:'audio_spectrum',dj_visual:{response_gain:2.5,base_light:.08,beat_emphasis:.35,variation_seconds:0},period_seconds:4,brightness:.63,color:[1,1,1],width:.25,audio_source:'line'});assert.deepEqual(p.devices,['a','b']);assert.equal(p.stop_policy,'restore');});
for(const name of ['neon_rave','golden_groove','midnight_galaxy'])await test('explicit next-show preset '+name,()=>{const{f,expected}=fixture(name);const p=start(f,expected);assert.equal(p.effect.spectrum_palette,name);assert.deepEqual(p.devices,['a','b']);assert.equal(p.stop_policy,'restore');assert.equal(p.effect.brightness,.63);assert.equal(f.sends.length,1);});
await test('beat accents unchanged even if palette chosen',()=>{const{f,expected}=fixture('neon_rave');const p=start(f,expected,'audio_beat');assert.equal(p.effect.kind,'audio_beat');assert.deepEqual(p.effect.color,[.45,.02,.9]);assert.equal('spectrum_palette'in p.effect,false);assert.equal('dj_visual'in p.effect,false);});
await test('invalid palette never writes',()=>{for(const bad of ['__proto__','constructor','garbage',null,{}]){const{f,expected}=fixture(bad);assert.equal(start(f,expected),undefined);assert.equal(f.sends.length,0);}});
await test('stale target and changed instance fence unchanged',()=>{const{f,expected}=fixture('neon_rave');assert.equal(start(f,{...expected}),undefined);f.directMusicProblem=()=>"changed";assert.equal(start(f,expected),undefined);assert.equal(f.sends.length,0);});
await test('invalid intensity does not dispatch',()=>{const{f,expected}=fixture('neon_rave');f.musicIntensity=101;assert.equal(start(f,expected),undefined);});

function active(){const{f}=fixture();const s={id:'running',revision:4,phase:'running',devices:['a','b'],effect:{kind:'audio_spectrum',spectrum_palette:'neon_rave',response_gain:2.5,base_light:.08,beat_emphasis:.35,variation_seconds:0}};Object.assign(f,{snapshot:{instance_id:'instance',sessions:[s]},view:'audio',online:true,busy:false});return{f,s};}
await test('live response update carries exact revision without restarting',()=>{const{f,s}=active();f.djVisualAction('instance',s,'response_gain',3.3);assert.deepEqual(f.sends,[{op:'dj_spectrum_control',instance_id:'instance',session_id:'running',revision:4,palette:'neon_rave',tuning:{response_gain:3.3,base_light:.08,beat_emphasis:.35,variation_seconds:0}}]);});
await test('live palette changes to classic, no membership writes',()=>{const{f,s}=active();f.djVisualAction('instance',s,'palette','classic');assert.equal(f.sends[0].palette,null);assert.equal(f.sends[0].session_id,'running');assert.equal('devices'in f.sends[0],false);});
await test('live variation between real-band interpretations',()=>{const{f,s}=active();f.djVisualAction('instance',s,'variation_seconds',90);assert.equal(f.sends[0].tuning.variation_seconds,90);});
await test('invalid tuning/old instance/revision/unknown key never writes',()=>{const{f,s}=active();for(const [key,value] of [['response_gain',99],['variation_seconds',1],['variation_seconds',15.5],['palette','__proto__'],['foo',1]])f.djVisualAction('instance',s,key,value);f.djVisualAction('wrong',s,'response_gain',2);f.djVisualAction('instance',{...s,revision:0},'response_gain',2);assert.equal(f.sends.length,0);});

await test('live beat colour changes same exact session using linear sRGB conversion',()=>{const{f,s}=active();s.effect.kind='audio_beat';f.djBeatColorAction('instance',s,'#00ffff');assert.deepEqual(f.sends,[{op:'dj_beat_color',instance_id:'instance',session_id:'running',revision:4,color:[0,1,1]}]);});
await test('no invalid, black, stale, offline or spectrum colour command',()=>{const{f,s}=active();f.djBeatColorAction('instance',s,'#00ffff');s.effect.kind='audio_beat';for(const val of ['#000000','nothex','#1234'])f.djBeatColorAction('instance',s,val);f.djBeatColorAction('instance',{...s,revision:0},'#00ffff');f.online=false;f.djBeatColorAction('instance',s,'#00ffff');assert.equal(f.sends.length,0);});

await test('live custom colors and scanner preserve same session',()=>{const{f,s}=active();f.djVisualAction('instance',s,'motion_style','scanner');assert.equal(f.sends[0].tuning.motion_style,'scanner');f.sends=[];f.djVisualAction('instance',s,'palette','custom');assert.equal(f.sends[0].palette,'custom');assert.equal(f.sends[0].tuning.custom_colors.length,3);f.sends=[];f.djVisualAction('instance',s,'custom_colors',[[1,0,0],[0,1,0],[0,0,1]]);assert.deepEqual(f.sends[0].tuning.custom_colors,[[1,0,0],[0,1,0],[0,0,1]]);assert.equal(f.sends[0].session_id,'running');});
