import {test} from "node:test";
import assert from "node:assert/strict";
import {chromium} from "playwright";
import {createServer} from "node:http";
import {readFile} from "node:fs/promises";
const bundle=await readFile(new URL("../../custom_components/lightcadence/frontend/panel.js",import.meta.url));
const server=createServer((req,res)=>{
  if(req.url==="/panel.js"){res.setHeader("Content-Type","text/javascript");res.end(bundle);return;}
  res.setHeader("Content-Type","text/html");res.end('<!doctype html><meta name="viewport" content="width=device-width"><script type="module" src="/panel.js"></script><lightcadence-panel></lightcadence-panel>');
});
await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
const origin="http://127.0.0.1:"+server.address().port;
const browser=await chromium.launch({headless:true});
const openExpert=async main=>{const d=main.locator("nav details.expert-nav");if(!await d.evaluate(el=>el.open))await d.locator("summary").click();};
try {
  for(const viewport of [{width:1280,height:900},{width:390,height:844}]) {
    await test("production Lit preview path "+viewport.width,async()=>{
      const page=await browser.newPage({viewport});
      const errors=[];page.on("pageerror",e=>errors.push(e.message));
      await page.goto(origin);
      await page.evaluate(async()=>{
        await customElements.whenDefined("lightcadence-panel");
        const el=document.querySelector("lightcadence-panel");
        window.fixture={calls:[],sessions:[],targets:{},fail:false};
        const f=window.fixture;
        const snapshot=()=>({schema_version:1,instance_id:"synthetic",output_mode:"preview",physical_output_enabled:false,sessions:structuredClone(f.sessions),targets:structuredClone(f.targets)});
        window.syntheticHA={callWS:async msg=>{
          f.calls.push(structuredClone(msg));
          if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:["a","b"].map(id=>({id,name:"Lamp "+id,entity_id:"light."+id,available:true,area_id:null,observation:{source:"ha_cache",status:id==="a"?"cached_rgb":"incomplete_rgb",power:id==="a",color_mode:"rgb",rgb:id==="a"?[64,128,255]:null,brightness:id==="a"?120:null}}))};
          if(msg.type==="lightcadence/state")return snapshot();
          const p=msg.payload;
          if(f.fail){f.fail=false;throw {code:"device_conflict"};}
          if(p.op==="start"){
            f.sessions.push({id:p.request_id,zone_id:p.zone_id,phase:"running",revision:1,devices:p.devices,effect:p.effect});
            for(const id of p.devices)f.targets[id]={target:{red:1,green:0,blue:0,brightness:1}};
          }else{
            const s=f.sessions.find(s=>s.id===p.session_id);
            if(s.revision!==p.revision)throw {code:"stale_revision"};
            if(p.op==="detach"){s.devices=s.devices.filter(id=>id!==p.device_id);delete f.targets[p.device_id];s.revision++;}
            else{s.devices.forEach(id=>delete f.targets[id]);s.phase="stopped";s.devices=[];s.revision++;}
          }
          return snapshot();
        }};
        el.hass=window.syntheticHA;
      });
      await page.getByText("Connected",{exact:true}).waitFor();
      await page.getByText("On · RGB cached (HA cache, not device feedback)",{exact:true}).waitFor();
      await page.getByText("Off · Incomplete RGB (HA cache, not device feedback)",{exact:true}).waitFor();
      await page.getByRole("textbox",{name:"Zone name"}).fill("Zone A");
      await page.getByRole("checkbox").nth(0).check();
      await page.getByRole("checkbox").nth(1).check();
      await page.getByRole("button",{name:"Start preview"}).click();
      await page.getByRole("heading",{name:"Zone A"}).waitFor();
      assert.equal(await page.locator(".swatch").count(),2);
      await page.getByRole("button",{name:"Detach"}).first().click();
      await page.waitForFunction(()=>document.querySelector("lightcadence-panel").shadowRoot.querySelectorAll(".swatch").length===1);
      assert.equal(await page.evaluate(()=>window.fixture.calls.filter(x=>x.payload?.op==="detach").at(-1).payload.revision),1);
      // Use the released lamp in a different, independent zone.
      await page.getByRole("textbox",{name:"Zone name"}).fill("Zone B");
      await page.getByRole("checkbox").first().check();
      await page.getByRole("button",{name:"Start preview"}).click();
      await page.getByRole("heading",{name:"Zone B"}).waitFor();
      assert.equal(await page.getByRole("button",{name:"Stop preview"}).count(),2);
      // Replace the view with another client; it must not issue a second start.
      await page.evaluate(()=>{const el=document.createElement("lightcadence-panel");el.hass=window.syntheticHA;document.querySelector("lightcadence-panel").replaceWith(el);});
      await page.getByRole("heading",{name:"Zone A"}).waitFor();
      assert.equal(await page.evaluate(()=>window.fixture.calls.filter(x=>x.payload?.op==="start").length),2);
      await page.locator("article").filter({has:page.getByRole("heading",{name:"Zone A"})}).getByRole("button",{name:"Stop preview"}).click();
      await page.getByRole("heading",{name:"Zone B"}).waitFor();
      await page.getByRole("button",{name:"Stop preview"}).click();
      await page.getByText("No active previews.",{exact:false}).waitFor();
      await page.getByRole("textbox",{name:"Zone name"}).fill("Zone C");
      await page.getByRole("checkbox").first().check();
      await page.evaluate(()=>window.fixture.fail=true);
      await page.getByRole("button",{name:"Start preview"}).click();
      await page.getByRole("status").filter({hasText:"already belongs"}).waitFor();
      assert.equal(await page.getByRole("heading",{name:"Zone C"}).count(),0);
      assert.equal(await page.evaluate(()=>document.querySelector("lightcadence-panel").shadowRoot.querySelector("main").scrollWidth<=innerWidth),true);
      assert.deepEqual(errors,[]);
      await page.close();
    });
  }
  await test("Yeelight quota review is read-only and rejects stale instance",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.quotaCalls=[];window.quotaInstance="quota-engine";window.quotaStatus="diagnostic_only";
      el.hass={callWS:async msg=>{
        window.quotaCalls.push(msg);
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:true,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.type==="lightcadence/quota_maintenance")return {instance_id:window.quotaInstance,provider_status:"diagnostic_only",provider_version_reviewed:"1.2.0",quota_maintenance_review:{automatic_restart_enabled:false,devices:{a:{provider_status:"provider_reported",uptime_status:"reported_maintenance_due",reported_uptime_seconds:3888000,sample_age_seconds:10,native_quota_rejections:0,native_quota_hold_seconds:0,maintenance_blockers:["restart_not_authorized"],reboot_authorized:false}}}};
        return {schema_version:1,instance_id:"quota-engine",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a"],sessions:[],targets:{},quota_monitor:window.quotaStatus==="diagnostic_only"?{status:"diagnostic_only",automatic_restart_enabled:false,review_age_seconds:10,fleet_plan:{mode:"diagnostic_plan_only",automatic_restart_enabled:false,reviewed_at:1,window_open:false,counts:{preventive_due:1,overflow_attention:0,unknown:0},preventive_review_order:["a"],overflow_attention:[],devices:{}}}:{status:window.quotaStatus,automatic_restart_enabled:false},communication_budgets:{a:{attempts:0,local_limit:144,window_seconds:60,reserved:0,remaining:144,rejected:0,native_device_limit:144,native_connection_limit:60,external_reserve:0,control_headroom:5,continuous_limit:139}}};
      }};
    });
    await page.getByText("Yeelight quota maintenance",{exact:true}).click();
    await page.getByText("Automatic cache review: diagnostic only · 10 s since review",{exact:true}).waitFor();
    await page.getByText("Priority review: Lamp A",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Review quota maintenance"}).click();
    await page.getByText("reported maintenance due · provider reported",{exact:true}).waitFor();
    await page.getByText("Restart blocked at review: restart not authorized",{exact:true}).waitFor();
    await page.getByText("Historical manual review · no restart authorized",{exact:true}).waitFor();
    await page.evaluate(()=>window.quotaStatus="stale_review");
    await page.getByText("Automatic cache review: stale review",{exact:true}).waitFor();
    assert.equal(await page.getByText("Priority review: Lamp A",{exact:true}).count(),0);
    await page.getByText("Historical manual evidence — not a current maintenance plan. Provider at review: diagnostic only",{exact:true}).waitFor();
    await page.evaluate(()=>window.quotaStatus="review_unavailable");
    await page.getByText("Automatic cache review: review unavailable",{exact:true}).waitFor();
    assert.equal(await page.getByText("Priority review: Lamp A",{exact:true}).count(),0);
    assert.equal(await page.evaluate(()=>window.quotaCalls.filter(x=>x.type==="lightcadence/physical").length),0);
    await page.evaluate(()=>window.quotaInstance="old-engine");
    await page.getByRole("button",{name:"Review quota maintenance"}).click();
    await page.getByText("Maintenance evidence unavailable — no action taken",{exact:true}).waitFor();
    assert.equal(await page.getByText("reported maintenance due · provider reported",{exact:true}).count(),0);
    await page.close();
  });
  await test("local maintenance hold panel requires explicit unused cancellation",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.holdCalls=[];
      const s={schema_version:1,instance_id:"hold-engine",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a"],sessions:[],targets:{},maintenance_supported_devices:["a"],maintenance_holds:[]};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:true,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.payload){window.holdCalls.push(structuredClone(msg.payload));if(msg.payload.op==="maintenance_hold")s.maintenance_holds=[{device_id:"a",record_id:"hold-id",phase:"reserved_no_dispatch",binding_matches:true}];if(msg.payload.op==="maintenance_cancel_unused")s.maintenance_holds=[];}
        return structuredClone(s);
      }};
    });
    await page.getByText("Local maintenance reservation · 0 active",{exact:true}).click();
    await page.getByRole("button",{name:"Reserve Lamp A for maintenance (no restart)"}).click();
    await page.getByText("Local maintenance reserved — no restart sent",{exact:true}).waitFor();
    assert.equal(await page.getByRole("checkbox").first().isDisabled(),true);
    await page.getByRole("button",{name:"Cancel unused reservation",exact:true}).click();
    assert.equal(await page.evaluate(()=>window.holdCalls.length),1);
    await page.getByRole("button",{name:"Keep reservation",exact:true}).click();
    await page.getByRole("button",{name:"Cancel unused reservation",exact:true}).click();
    await page.getByRole("button",{name:"Confirm unused reservation cancellation",exact:true}).click();
    await page.getByText("Unused reservation cancelled — not a reboot verification",{exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.holdCalls),[{op:"maintenance_hold",instance_id:"hold-engine",device_id:"a"},{op:"maintenance_cancel_unused",instance_id:"hold-engine",device_id:"a",record_id:"hold-id",no_restart_attempted:true}]);
    assert.equal(await page.getByRole("checkbox").first().isDisabled(),false);
    await page.close();
  });
  await test("physical candidate uses separate command with current instance",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.physicalCalls=[];
      const s={schema_version:1,instance_id:"physical-instance",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a","missing"],sessions:[],targets:{}};
      el.hass={callWS:async msg=>{
        window.physicalCalls.push(structuredClone(msg));
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:true,enrollment:[{id:"a",entity_id:"light.a",name:"Lamp A",status:"registered",shared_ha_device:false,observation:{source:"ha_cache",status:"cached_kelvin",power:true,color_mode:"color_temp",rgb:null,brightness:100,kelvin:3200}},{id:"missing",entity_id:null,name:null,status:"missing_registry",shared_ha_device:false,observation:null}],lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.type==="lightcadence/physical" && msg.payload.op==="start")s.sessions=[{id:"show",zone_id:msg.payload.zone_id,phase:"running",revision:1,devices:["a"],effect:msg.payload.effect}];
        if(msg.type==="lightcadence/physical" && msg.payload.op==="stop")s.sessions=[];
        if(msg.type==="lightcadence/physical" && ["manual_set","manual_off"].includes(msg.payload.op)){
          s.sessions=[];return {...structuredClone(s),manual_result:msg.payload.op==="manual_set"?"confirmed":"unconfirmed"};
        }
        return structuredClone(s);
      }};
    });
    await page.getByText("Hardware test workspace",{exact:true}).waitFor();
    await page.getByText("Enrollment diagnostics · 2 enrolled · 1 need review",{exact:true}).click();
    await page.getByText("missing · Missing registry entry",{exact:true}).waitFor();
    await page.getByText("On · Kelvin cached · 3200 K (HA cache, not device feedback)",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.physicalCalls.filter(x=>x.payload).length),0);
    await page.getByText("Enrollment diagnostics · 2 enrolled · 1 need review",{exact:true}).click();
    await page.getByRole("textbox",{name:"Zone name"}).fill("Test zone");
    await page.getByRole("checkbox").check();
    await page.getByLabel("Stop behaviour").selectOption("hold");
    await page.getByRole("button",{name:"Start hardware test"}).click();
    await page.getByRole("heading",{name:"Test zone"}).waitFor();
    await page.getByRole("button",{name:"Stop show"}).click();
    await page.getByText("No active shows.",{exact:false}).waitFor();
    await page.getByLabel("Manual lamp",{exact:true}).selectOption("a");
    await page.getByLabel("Manual colour").fill("#4080ff");
    await page.getByLabel("Manual brightness (%)").fill("71");
    await page.getByRole("button",{name:"Apply colour and turn on"}).click();
    await page.getByRole("status").filter({hasText:"Manual state readback confirmed"}).waitFor();
    await page.getByRole("button",{name:"Turn off lamp"}).click();
    await page.getByRole("status").filter({hasText:"Manual outcome unconfirmed"}).waitFor();
    const calls=await page.evaluate(()=>window.physicalCalls.filter(x=>x.payload));
    assert.deepEqual(calls.map(x=>[x.type,x.payload.op,x.payload.instance_id]),["start","stop","manual_set","manual_off"].map(op=>["lightcadence/physical",op,"physical-instance"]));
    assert.equal(calls[0].payload.stop_policy,"hold");
    assert.deepEqual(calls[2].payload.state,{power:true,rgb:[64,128,255],brightness_pct:71});
    assert.equal(calls[3].payload.device_id,"a");
    await page.close();
  });
  await test("recovery blocks new commands and requires explicit decision",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.recoveryCalls=[];window.recoveryRebound=false;
      const s={schema_version:1,instance_id:"restarted",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a"],sessions:[],targets:{},recovery_required:[{device_id:"a",record_id:"record",original:{power:true,target:{red:1,green:0,blue:0,brightness:.5}},policy:"restore",binding_matches:true}]};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:true,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.payload){window.recoveryCalls.push(structuredClone(msg));s.recovery_required=[];return {...structuredClone(s),manual_result:"confirmed"};}
        return window.recoveryRebound?{...structuredClone(s),recovery_required:[{...s.recovery_required[0],device_id:"old-id",binding_matches:false}]}:structuredClone(s);
      }};
    });
    await page.getByRole("heading",{name:"Recovery required",exact:true}).waitFor();
    assert.equal(await page.getByRole("checkbox").isDisabled(),true);
    await page.getByLabel("Manual lamp",{exact:true}).selectOption("a");
    assert.equal(await page.getByRole("button",{name:"Turn off lamp"}).isDisabled(),true);
    assert.equal(await page.evaluate(()=>window.recoveryCalls.length),0);
    await page.evaluate(()=>window.recoveryRebound=true);
    await page.getByText("Unresolved recovery binding — new starts and manual actions are blocked for all enrolled lamps. Restore the original enrollment identity before continuing.",{exact:true}).waitFor();
    assert.equal(await page.getByRole("checkbox").isDisabled(),true);
    assert.equal(await page.getByRole("button",{name:"Turn off lamp"}).isDisabled(),true);
    assert.equal(await page.getByRole("button",{name:"Keep current state"}).isDisabled(),true);
    await page.evaluate(()=>window.recoveryRebound=false);
    await page.getByText("Identity will be rechecked",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Keep current state"}).click();
    await page.getByRole("status").filter({hasText:"Recovery resolved"}).waitFor();
    assert.equal(await page.getByRole("checkbox").isDisabled(),false);
    const calls=await page.evaluate(()=>window.recoveryCalls);
    assert.deepEqual(calls.map(x=>x.payload),[{op:"recover",instance_id:"restarted",device_id:"a",record_id:"record",decision:"keep"}]);
    await page.close();
  });
  await test("responsive HA content surface resizes without viewport changes",async()=>{
    const page=await browser.newPage({viewport:{width:1920,height:1400}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      document.body.style.margin="0";
      const el=document.querySelector("lightcadence-panel");
      const parent=document.createElement("div");
      parent.id="ha-content";
      document.body.append(parent);parent.append(el);
      const lights=Array.from({length:3},(_,i)=>({id:String(i),name:"Long lamp "+("identifier".repeat(8))+i,entity_id:"light.synthetic_"+i,available:true,area_id:null}));
      const snapshot={schema_version:1,instance_id:"layout-test",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{}};
      el.hass={callWS:async msg=>msg.type==="lightcadence/catalog"?{schema_version:1,entries:["entry"],physical_output_enabled:false,lights}:snapshot};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    for(const [width,height] of [[1600,1200],[1100,950],[800,850],[680,900],[390,844],[320,640],[900,420],[620,420],[1600,1200]]){
      const rect=await page.evaluate(async ([w,h])=>{
        const parent=document.querySelector("#ha-content");
        parent.style.width=w+"px";parent.style.height=h+"px";
        await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
        const el=parent.firstElementChild,root=el.shadowRoot;
        const box=q=>{const x=root.querySelector(q).getBoundingClientRect();return {x:x.x,y:x.y,w:x.width,h:x.height,b:x.bottom,r:x.right};};
        return {host:el.getBoundingClientRect().toJSON(),main:box("main"),left:box("section[aria-labelledby=setup]"),right:box(".right-stack"),workspace:box(".workspace"),scrollWidth:root.querySelector("main").scrollWidth,clientWidth:root.querySelector("main").clientWidth,innerScroll:[...root.querySelectorAll("main,.workspace,section,.right-stack")].some(x=>["auto","scroll","hidden","clip"].includes(getComputedStyle(x).overflowY))};
      },[width,height]);
      assert.ok(Math.abs(rect.host.width-width)<1,JSON.stringify(rect));
      assert.ok(Math.abs(rect.main.w-width)<1,JSON.stringify(rect));
      assert.ok(rect.main.h>=height-1,JSON.stringify(rect));
      assert.ok(rect.scrollWidth<=rect.clientWidth+1,JSON.stringify(rect));
      assert.equal(rect.innerScroll,false);
      if(width>760){
        assert.ok(Math.abs(rect.left.y-rect.right.y)<1,JSON.stringify(rect));
        assert.ok(Math.abs(rect.left.b-rect.right.b)<1,JSON.stringify(rect));
        assert.ok(rect.left.r<rect.right.x,JSON.stringify(rect));
      }else{
        assert.ok(rect.left.b<rect.right.y,JSON.stringify(rect));
        assert.ok(Math.abs(rect.left.x-rect.right.x)<1,JSON.stringify(rect));
        assert.ok(Math.abs(rect.left.w-rect.right.w)<1,JSON.stringify(rect));
      }
    }
    await page.close();
  });
  await test("audio source selection and loss in original panel",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.audioCalls=[];
      const s={schema_version:1,instance_id:"audio",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{},audio_sources:[{id:"pcm",name:"Local PCM",status:"live",bands:[.4,.2,.1],bpm:120,beat_count:4,kind:"pulse_monitor",clock_mapping:"local_read_monotonic",read_to_engine_seconds:.015,transport_jitter_seconds:.002}]};
      window.audioFixture=s;
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.payload){window.audioCalls.push(structuredClone(msg.payload));s.sessions=[{id:"show",zone_id:msg.payload.zone_id,phase:"running",revision:1,devices:["a"],effect:msg.payload.effect}];}
        return structuredClone(s);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByText("Digital monitor · Local read clock · Read-to-engine 15 ms · Transport jitter 2 ms",{exact:true}).waitFor();
    await page.getByRole("textbox",{name:"Zone name"}).fill("Music");
    await page.getByRole("checkbox").check();
    await page.getByLabel("Effect",{exact:true}).selectOption("audio_spectrum");
    assert.equal(await page.getByRole("button",{name:"Start preview"}).isDisabled(),true);
    await page.evaluate(()=>{window.audioFixture.audio_sources[0].status="waiting";});
    await page.getByRole("option",{name:"Local PCM · waiting"}).waitFor({state:"attached"});
    await page.getByLabel("Audio source",{exact:true}).selectOption("pcm");
    assert.equal(await page.getByRole("button",{name:"Start preview"}).isDisabled(),true);
    await page.getByText("A new audio show requires an active PCM signal.",{exact:true}).waitFor();
    await page.evaluate(()=>{window.audioFixture.audio_sources[0].status="lost";});
    await page.getByRole("option",{name:"Local PCM · lost"}).waitFor({state:"attached"});
    assert.equal(await page.getByRole("button",{name:"Start preview"}).isDisabled(),true);
    assert.equal(await page.evaluate(()=>window.audioCalls.length),0);
    await page.evaluate(()=>{window.audioFixture.audio_sources[0].status="live";});
    await page.getByRole("option",{name:"Local PCM · live"}).waitFor({state:"attached"});
    await page.getByRole("button",{name:"Start preview"}).click();
    await page.getByRole("heading",{name:"Music",exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.audioCalls[0].effect.audio_source),"pcm");
    await page.evaluate(()=>{window.audioFixture.audio_sources[0].status="lost";window.audioFixture.audio_sources[0].bands=null;window.audioFixture.audio_sources[0].bpm=null;});
    await page.getByText("Source lost — fading to ambient",{exact:false}).waitFor();
    assert.equal(await page.evaluate(()=>window.audioCalls.length),1);
    await page.close();
  });
  await test("library explicit save and load in original mobile panel",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.libraryCalls=[];
      const s={schema_version:1,instance_id:"library",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{},library:{revision:0,zones:[],scenes:[],persistent:true,fault:false}};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.payload){const p=msg.payload;window.libraryCalls.push(structuredClone(p));
          if(p.op==="library_save"){s.library[p.kind].push({...p.value,id:p.kind==="zones"?"zone1":"scene1",revision:1});s.library.revision++;}
          if(p.op==="start")s.sessions=[{id:"show",zone_id:p.zone_id,phase:"running",revision:1,devices:p.devices,effect:p.effect}];
        }
        return structuredClone(s);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByRole("textbox",{name:"Zone name"}).fill("Test zone");
    await page.getByRole("checkbox").check();
    await page.getByRole("button",{name:"Save new zone"}).click();
    await page.getByLabel("Saved zone",{exact:true}).selectOption("zone1");
    await page.getByLabel("Scene name",{exact:true}).fill("Test scene");
    await page.getByLabel("Effect",{exact:true}).selectOption("scanner");
    await page.getByRole("button",{name:"Save new scene"}).click();
    await page.getByLabel("Saved scene",{exact:true}).selectOption("scene1");
    assert.equal(await page.getByLabel("Effect",{exact:true}).inputValue(),"scanner");
    assert.equal(await page.evaluate(()=>window.libraryCalls.length),2);
    await page.getByRole("button",{name:"Start preview"}).click();
    await page.getByRole("heading",{name:"Test zone",exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.libraryCalls.map(x=>x.op)),["library_save","library_save","start"]);
    await page.close();
  });
  await test("floor drawing and spatial start use original panel",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.spatialCalls=[];
      const state={schema_version:1,instance_id:"spatial",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{},library:{revision:1,zones:[{id:"zone",name:"Synthetic zone",devices:["a","b"]}],scenes:[],floorplans:[],spatial_paths:[],persistent:false,fault:false}};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:["a","b"].map(id=>({id,name:"Lamp "+id,entity_id:"light."+id,available:true,area_id:null}))};
        if(msg.payload){const p=msg.payload;window.spatialCalls.push(structuredClone(p));if(p.kind==="floorplans"){state.library.floorplans=[{...p.value,id:"floor",revision:1}];state.library.revision++;state.library.spatial_paths=[{floorplan_id:"floor",path_id:"path",name:"Test path",zone_id:"zone",positions:{a:0,b:.8},missing:[]}];}else if(p.op==="start"){state.sessions=[{id:"show",zone_id:p.zone_id,phase:"running",revision:1,devices:p.devices,effect:p.effect}];}}
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Open floorplan editor"}).click();
    await page.getByLabel("Floor name",{exact:true}).fill("Test floor");
    await page.getByLabel("Geometry name",{exact:true}).fill("Room");
    const surface=page.locator('svg[aria-label="Floor drawing surface"]');
    await surface.scrollIntoViewIfNeeded();
    const rect=await surface.boundingBox();
    for(const [x,y] of [[.2,.2],[.8,.2],[.8,.8],[.2,.8]])await page.mouse.click(rect.x+rect.width*x,rect.y+rect.height*y);
    await page.getByRole("button",{name:"Finish geometry"}).click();
    await page.getByRole("button",{name:"Undo",exact:true}).click();
    await page.getByRole("button",{name:"Redo",exact:true}).click();
    await page.getByLabel("Selected geometry",{exact:true}).selectOption({label:"Room"});
    await page.getByLabel("Vertex 1 X",{exact:true}).fill("1.5");
    await page.getByLabel("Vertex 1 X",{exact:true}).press("Tab");
    await page.getByRole("button",{name:"Zoom in",exact:true}).click();
    const zoomed=(await surface.getAttribute("viewBox")).split(" ").map(Number);
    assert.deepEqual(zoomed,[2.5,2,5,4]);
    await page.getByRole("button",{name:"Pan mode",exact:true}).click();
    await surface.scrollIntoViewIfNeeded();
    const box=await surface.boundingBox();
    await page.mouse.move(box.x+box.width*.5,box.y+box.height*.5);
    await page.mouse.down();
    await page.mouse.move(box.x+box.width*.75,box.y+box.height*.5,{steps:4});
    await page.mouse.up();
    const moved=(await surface.getAttribute("viewBox")).split(" ").map(Number);
    assert.ok(moved[0]<zoomed[0]);
    assert.equal(await page.getByRole("button",{name:"Finish geometry"}).isDisabled(),true);
    await page.getByRole("button",{name:"Pan right",exact:true}).click();
    assert.ok(Number((await surface.getAttribute("viewBox")).split(" ")[0])>moved[0]);
    await page.getByRole("button",{name:"Grid",exact:true}).click();
    assert.equal(await page.getByRole("button",{name:"Grid",exact:true}).getAttribute("aria-pressed"),"false");
    await page.getByRole("button",{name:"Fit floor",exact:true}).click();
    assert.equal(await surface.getAttribute("viewBox"),"0 0 10 8");
    await page.getByRole("button",{name:"Pan mode",exact:true}).click();
    await page.getByRole("button",{name:"Insert vertex after 1",exact:true}).click();
    await page.getByLabel("Vertex 5 X",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Remove vertex 2",exact:true}).click();
    assert.equal(await page.getByLabel("Vertex 5 X",{exact:true}).count(),0);
    await page.getByLabel("Selected geometry name",{exact:true}).fill("Renamed room");
    await page.getByLabel("Selected geometry name",{exact:true}).press("Tab");
    assert.equal(await page.evaluate(()=>window.spatialCalls.length),0);
    await page.getByRole("button",{name:"Save floor",exact:true}).click();
    await page.getByText("Floor library updated.",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.spatialCalls[0].value.features[0].name),"Renamed room");
    assert.equal(await page.evaluate(()=>window.spatialCalls[0].value.features[0].points.length),4);
    assert.equal(await page.evaluate(()=>window.spatialCalls[0].value.features[0].points[0][0]),1.5);
    await page.getByRole("button",{name:"Hide floorplan editor"}).click();
    await page.getByLabel("Saved zone",{exact:true}).selectOption("zone");
    await page.getByLabel("Spatial effect path",{exact:true}).selectOption("floor/path");
    await page.getByRole("button",{name:"Start preview"}).click();
    await page.getByRole("heading",{name:"Synthetic zone",exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.spatialCalls.at(-1).positions),{a:0,b:.8});
    await page.close();
  });
  await test("layer stack editing, order and explicit start",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.layerCalls=[];
      const state={schema_version:1,instance_id:"layers",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{}};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.payload){window.layerCalls.push(structuredClone(msg.payload));state.sessions=[{id:"show",zone_id:msg.payload.zone_id,phase:"running",revision:1,devices:["a"],effect:msg.payload.effect}];}
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByLabel("Zone name",{exact:true}).fill("Layers");
    await page.getByRole("checkbox").check();
    await page.getByLabel("Effect",{exact:true}).selectOption("layered");
    assert.equal(await page.getByRole("button",{name:"Start preview"}).isDisabled(),true);
    await page.getByRole("button",{name:"Add layer"}).click();
    await page.getByRole("button",{name:"Add layer"}).click();
    await page.getByLabel("Layer 2 effect",{exact:true}).selectOption("scanner");
    await page.getByLabel("Layer 2 blend",{exact:true}).selectOption("add");
    await page.getByRole("button",{name:"Move layer 2 down"}).click();
    assert.equal(await page.getByLabel("Layer 1 effect",{exact:true}).inputValue(),"scanner");
    assert.equal(await page.evaluate(()=>window.layerCalls.length),0);
    await page.getByRole("button",{name:"Start preview"}).click();
    await page.getByRole("heading",{name:"Layers",exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.layerCalls[0].effect.layers.map(l=>[l.effect.kind,l.blend])),[["scanner","add"],["static","over"]]);
    await page.close();
  });
  await test("timeline tracks clips keyframes and original explicit start",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.timelineCalls=[];
      const state={schema_version:1,instance_id:"timeline",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{}};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.payload){const p=msg.payload;window.timelineCalls.push(structuredClone(p));
          if(p.op==="start")state.sessions=[{id:"show",zone_id:p.zone_id,phase:"running",revision:1,devices:["a"],effect:p.effect,timeline:{duration:6,playhead:2,ended:false,loop:true,paused:false}}];
          else if(p.op==="timeline_control"){const s=state.sessions[0];if(p.revision!==s.revision)throw {code:"stale_revision"};s.revision++;if(p.action==="seek")s.timeline.playhead=p.position;else s.timeline.paused=p.action==="pause";}
        }
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByLabel("Zone name",{exact:true}).fill("Timeline test");
    await page.getByRole("checkbox").check();
    await page.getByLabel("Effect",{exact:true}).selectOption("timeline");
    assert.equal(await page.getByRole("button",{name:"Start preview"}).isDisabled(),true);
    await page.getByRole("button",{name:"Add track",exact:true}).click();
    await page.getByRole("button",{name:"Add clip",exact:true}).click();
    await page.getByLabel("Clip duration",{exact:true}).fill("6");
    await page.getByLabel("Clip duration",{exact:true}).press("Tab");
    await page.getByRole("button",{name:"Add keyframe",exact:true}).click();
    await page.getByLabel("Key 1 value",{exact:true}).fill(".2");
    await page.getByLabel("Key 1 value",{exact:true}).press("Tab");
    await page.getByRole("button",{name:"Add clip",exact:true}).click();
    const bar=page.getByRole("button",{name:"Move clip 1/2",exact:true});
    await bar.scrollIntoViewIfNeeded();
    const bounds=await bar.boundingBox();
    await page.mouse.move(bounds.x+bounds.width/2,bounds.y+bounds.height/2);
    await page.mouse.down();await page.mouse.move(bounds.x+bounds.width/2-30,bounds.y+bounds.height/2,{steps:4});await page.mouse.up();
    const moved=Number(await page.getByLabel("Clip start",{exact:true}).inputValue());
    assert.ok(moved>=0&&moved<6);
    await page.getByRole("button",{name:"Remove clip",exact:true}).click();
    assert.equal(await page.evaluate(()=>window.timelineCalls.length),0);
    await page.getByRole("button",{name:"Start preview"}).click();
    await page.getByRole("heading",{name:"Timeline test",exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.timelineCalls[0].effect.tracks[0].clips[0].duration),6);
    assert.equal(await page.evaluate(()=>window.timelineCalls[0].effect.tracks[0].clips[0].keyframes[0].value),.2);
    await page.getByText("Timeline · 2.00 / 6.00 s · Looping",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Pause timeline",exact:true}).click();
    await page.getByText("Timeline · 2.00 / 6.00 s · Paused",{exact:true}).waitFor();
    await page.getByLabel("Seek to seconds",{exact:true}).fill("4");
    await page.getByRole("button",{name:"Seek timeline",exact:true}).click();
    await page.getByText("Timeline · 4.00 / 6.00 s · Paused",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Resume timeline",exact:true}).click();
    await page.getByText("Timeline · 4.00 / 6.00 s · Looping",{exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.timelineCalls.slice(1).map(p=>[p.action,p.revision,p.instance_id])),[["pause",1,"timeline"],["seek",2,"timeline"],["resume",3,"timeline"]]);
    await page.close();
  });
  await test("track targets and explicit one-shot end action",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.maskCalls=[];
      const state={schema_version:1,instance_id:"masks",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{}};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:["a","b"].map(id=>({id,name:"Lamp "+id,entity_id:"light."+id,available:true,area_id:null}))};
        if(msg.payload){const p=msg.payload;window.maskCalls.push(structuredClone(p));state.sessions=[{id:"show",zone_id:p.zone_id,phase:"running",revision:1,devices:p.devices,effect:p.effect}];}
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByLabel("Zone name",{exact:true}).fill("Masked timeline");
    await page.getByRole("checkbox").nth(0).check();
    await page.getByRole("checkbox").nth(1).check();
    await page.getByLabel("Effect",{exact:true}).selectOption("timeline");
    await page.getByRole("button",{name:"Add track",exact:true}).click();
    await page.getByRole("button",{name:"Add clip",exact:true}).click();
    await page.getByRole("button",{name:"Choose track lamps",exact:true}).click();
    await page.getByRole("button",{name:"Track 1 target Lamp b",exact:true}).click();
    assert.equal(await page.getByRole("button",{name:"Start preview"}).isDisabled(),true);
    await page.getByRole("button",{name:"Add track",exact:true}).click();
    await page.getByRole("button",{name:"Add clip",exact:true}).nth(1).click();
    await page.getByRole("button",{name:"Choose track lamps",exact:true}).click();
    await page.getByRole("button",{name:"Track 2 target Lamp a",exact:true}).click();
    await page.getByLabel("Loop timeline",{exact:true}).uncheck();
    await page.getByLabel("Timeline end action",{exact:true}).selectOption("stop");
    assert.equal(await page.evaluate(()=>window.maskCalls.length),0);
    await page.getByRole("button",{name:"Start preview"}).click();
    await page.getByRole("heading",{name:"Masked timeline",exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.maskCalls[0].effect.tracks.map(t=>t.devices)),[["a"],["b"]]);
    assert.equal(await page.evaluate(()=>window.maskCalls[0].effect.auto_end),true);
    await page.close();
  });
  await test("live mixer sends current revision and instance on mobile",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.mixCalls=[];
      const state={schema_version:1,instance_id:"mix",output_mode:"preview",physical_output_enabled:false,targets:{},sessions:[{id:"show",zone_id:"Mix test",phase:"running",revision:1,devices:["a"],effect:{kind:"layered",layers:[{effect:{kind:"static"}},{effect:{kind:"scanner"}}]},mix:{master:1,groups:[{gain:1,muted:false,solo:false},{gain:1,muted:false,solo:false}]}}]};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.payload){const p=msg.payload;window.mixCalls.push(structuredClone(p));const s=state.sessions[0];
          if(p.action==="master")s.mix.master=p.value;
          if(p.action==="mute")s.mix.groups[p.index].muted=p.value;
          if(p.action==="solo")s.mix.groups[p.index].solo=p.value;
          s.revision++;}
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByText("Live mixer",{exact:true}).click();
    await page.getByRole("button",{name:"Mute 1",exact:true}).click();
    await page.getByRole("button",{name:"Unmute 1",exact:true}).waitFor();
    await page.getByRole("button",{name:"Solo 2",exact:true}).click();
    await page.getByRole("button",{name:"Clear solo 2",exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.mixCalls.map(p=>[p.action,p.index,p.revision,p.instance_id])),[["mute",0,1,"mix"],["solo",1,2,"mix"]]);
    await page.close();
  });
  await test("musical timebase tempo map and marker seek through original panel",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.tempoCalls=[];
      const state={schema_version:1,instance_id:"tempo",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{}};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.payload){const p=msg.payload;window.tempoCalls.push(structuredClone(p));
          if(p.op==="start")state.sessions=[{id:"show",zone_id:p.zone_id,phase:"running",revision:1,devices:p.devices,effect:p.effect,timeline:{duration:6,playhead:0,ended:false,loop:true,beat:0,duration_beats:8,markers:[{name:"Bridge",time:4,seconds:2}]}}];
          else if(p.op==="timeline_control"){state.sessions[0].revision++;state.sessions[0].timeline.playhead=p.position;}
        }
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByLabel("Zone name",{exact:true}).fill("Musical timeline");
    await page.getByRole("checkbox").check();
    await page.getByLabel("Effect",{exact:true}).selectOption("timeline");
    await page.getByLabel("Timeline timebase",{exact:true}).selectOption("beats");
    await page.getByRole("button",{name:"Add track",exact:true}).click();
    await page.getByRole("button",{name:"Add clip",exact:true}).click();
    await page.getByLabel("Clip duration",{exact:true}).fill("8");
    await page.getByLabel("Clip duration",{exact:true}).press("Tab");
    assert.equal(await page.getByLabel("Timeline timebase",{exact:true}).isDisabled(),true);
    await page.getByRole("button",{name:"Add tempo change",exact:true}).click();
    await page.getByLabel("Tempo 2 BPM",{exact:true}).fill("60");
    await page.getByLabel("Tempo 2 BPM",{exact:true}).press("Tab");
    await page.getByRole("button",{name:"Add marker",exact:true}).click();
    await page.getByLabel("Marker 1 name",{exact:true}).fill("Bridge");
    await page.getByLabel("Marker 1 time",{exact:true}).fill("4");
    await page.getByLabel("Marker 1 time",{exact:true}).press("Tab");
    await page.getByRole("button",{name:"Start preview"}).click();
    await page.getByRole("heading",{name:"Musical timeline",exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.tempoCalls[0].effect.tempo_map),[{beat:0,bpm:120},{beat:4,bpm:60}]);
    assert.deepEqual(await page.evaluate(()=>window.tempoCalls[0].effect.markers),[{time:4,name:"Bridge"}]);
    await page.getByRole("button",{name:"Seek marker: Bridge",exact:true}).click();
    await page.waitForFunction(()=>window.tempoCalls.length===2);
    assert.equal(await page.evaluate(()=>window.tempoCalls[1].position),2);
    await page.close();
  });
  await test("native HA scene inspection and explicit import in original panel",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.nativeCalls=[];
      const s={schema_version:1,instance_id:"native-import",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{},library:{revision:0,zones:[],scenes:[],persistent:true,fault:false}};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.type==="lightcadence/ha_scenes")return [{id:"native-a",name:"Native RGB",entity_id:"scene.rgb",native:true},{id:"external",name:"External",entity_id:"scene.external",native:false}];
        if(msg.type==="lightcadence/ha_scene_inspect")return {scene_id:"native-a",entity_id:"scene.rgb",name:"Native RGB",fingerprint:"fingerprint",importable:true,targets:[{device_id:"a",entity_id:"light.a",rgb:[32,64,128],brightness:100}],problems:[]};
        if(msg.type==="lightcadence/ha_scene_import"){window.nativeCalls.push(structuredClone(msg));s.library.revision++;return structuredClone(s);}
        if(msg.payload)window.nativeCalls.push(structuredClone(msg));
        return structuredClone(s);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByText("Import native HA scene",{exact:true}).click();
    await page.getByRole("button",{name:"Load HA scenes",exact:true}).click();
    await page.getByLabel("Native HA scene",{exact:true}).selectOption("native-a");
    await page.getByRole("button",{name:"Inspect saved targets",exact:true}).click();
    await page.getByText("All targets supported",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.nativeCalls.length),0);
    await page.getByLabel("Imported scene name",{exact:true}).fill("Local copy");
    await page.getByRole("button",{name:"Import new local scene",exact:true}).click();
    await page.getByText("New local zone and scene imported — no HA scene or lamp changed",{exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.nativeCalls),[{type:"lightcadence/ha_scene_import",entry_id:"entry",scene_id:"native-a",fingerprint:"fingerprint",name:"Local copy",revision:0,instance_id:"native-import"}]);
    await page.close();
  });

  await test("primary overview opens native scene review directly without activation",async()=>{
    for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      const errors=[];page.on("pageerror",e=>errors.push(e.message));
      await page.goto(origin);
      await page.evaluate(async()=>{
        await customElements.whenDefined("lightcadence-ha-panel");
        document.querySelector("lightcadence-panel")?.remove();
        const el=document.createElement("lightcadence-ha-panel");
        const state={schema_version:1,instance_id:"native-primary",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a"],sessions:[],targets:{},library:{revision:1,zones:[],scenes:[],persistent:true,fault:false}};
        const ctx=window.nativePrimary={calls:[],state};
        const lamp={id:"a",name:"Reference A",entity_id:"light.a",available:true,transport:{kind:"chroma_v2",interval_seconds:.1}};
        el.hass={callWS:async msg=>{
          if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:[lamp]};
          if(msg.type==="lightcadence/ha_scenes"){ctx.calls.push(structuredClone(msg));return [{id:"native-a",name:"Reference scene",entity_id:"scene.reference",native:true},{id:"external",name:"External",entity_id:"scene.external",native:false}];}
          if(msg.type==="lightcadence/ha_scene_inspect"){ctx.calls.push(structuredClone(msg));return {scene_id:"native-a",entity_id:"scene.reference",name:"Reference scene",fingerprint:"reference",importable:true,targets:[{device_id:"a",entity_id:"light.a",rgb:[32,64,128],brightness:100}],problems:[]};}
          if(msg.type==="lightcadence/ha_scene_import"){ctx.calls.push(structuredClone(msg));state.library.revision++;return structuredClone(state);}
          if(msg.payload)ctx.calls.push(structuredClone(msg));
          return structuredClone(state);
        }};
        document.body.append(el);
      });
      const main=page.locator("lightcadence-ha-panel");
      await main.getByText("Verbunden",{exact:true}).waitFor();
      const nav=main.getByRole("navigation",{name:"Funktionsbereiche"});
      assert.equal(await nav.getByRole("button",{name:"Musik",exact:true}).isVisible(),true);
      assert.equal(await nav.getByRole("button",{name:"Kalibrierung",exact:true}).isVisible(),false);
      await nav.locator("details.expert-nav > summary").click();
      assert.equal(await nav.getByRole("button",{name:"Kalibrierung",exact:true}).isVisible(),true);
      await nav.getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
      await main.getByRole("button",{name:"HA-Szenen anzeigen",exact:true}).click();
      const review=main.locator("#native-ha-scenes");
      await review.getByLabel("Home-Assistant-Szene",{exact:true}).locator('option[value="native-a"]').waitFor({state:"attached"});
      assert.equal(await review.isVisible(),true);
      // Verify the actual HTML option disabled property, not the generic
      // Playwright enabled-state interpretation of an option element.
      assert.equal(await review.locator('option[value="external"]').evaluate(el=>el.disabled),true);
      await review.getByLabel("Home-Assistant-Szene",{exact:true}).evaluate(el=>{el.value="external";el.dispatchEvent(new Event("change",{bubbles:true}));});
      assert.equal(await review.getByRole("button",{name:"Gespeicherte Lichtwerte prüfen",exact:true}).isDisabled(),true);
      assert.deepEqual(await page.evaluate(()=>window.nativePrimary.calls.map(x=>x.type)),["lightcadence/ha_scenes"]);
      await review.getByLabel("Home-Assistant-Szene",{exact:true}).selectOption("native-a");
      await review.getByRole("button",{name:"Gespeicherte Lichtwerte prüfen",exact:true}).click();
      await review.getByText("Alle Ziele unterstützt",{exact:true}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.nativePrimary.calls.map(x=>x.type)),["lightcadence/ha_scenes","lightcadence/ha_scene_inspect"]);
      await review.getByLabel("Name der neuen Lichtstimmung",{exact:true}).fill("Independent copy");
      await review.getByRole("button",{name:"Als Lichtstimmung übernehmen",exact:true}).click();
      await page.waitForFunction(()=>window.nativePrimary.calls.length===3);
      assert.deepEqual(await page.evaluate(()=>window.nativePrimary.calls[2]),{type:"lightcadence/ha_scene_import",entry_id:"primary",scene_id:"native-a",fingerprint:"reference",name:"Independent copy",revision:1,instance_id:"native-primary"});
      assert.deepEqual(errors,[]);
      await page.close();
    }
  });

  await test("full native scene review preserves off and blocks partial export",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");window.sceneReviewCalls=[];
      const state={schema_version:1,instance_id:"review",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a","b"],sessions:[],targets:{},library:{revision:0,zones:[{id:"zone",name:"Living",revision:1,devices:["a","b"]}],scenes:[],calibrations:[],floorplans:[{id:"floor",name:"Synthetic floor",revision:1,width:10,height:8,features:[{id:"lamp-a",kind:"lamp",name:"Placed A",points:[[2,2]],device_id:"a",zone_id:null}]}],persistent:true,fault:false},calibration_bindings:{a:{model:"synthetic",firmware:"1",transport:"chroma_v2"},b:{model:"synthetic",firmware:"1",transport:"chroma_v2"}},calibration_coverage:{revision:0,fault:false,devices:{a:{profile:null,related:false,rgb_capable:true,native_white:false,rgb_anchors:0,brightness_anchors:0,white_goals_kelvin:[],missing_rgb_goals:[],missing_brightness_pct:[],model_exclusions:0,device_exclusions:0,compatible_drafts:0,incompatible_drafts:0}},unmatched_profiles:[],missing_device_drafts:0}};
      window.sceneReviewState=state;
      state.library.scenes=[{id:"saved",name:"Saved static",revision:1,zone_id:"zone",stop_policy:"restore",effect:{kind:"static",period_seconds:4,brightness:.5,color:[1,0,0],width:.25}}];
      if(!state.library.spatial_paths)state.library.spatial_paths=[];
      window.sceneReviewComplete=false;window.sceneReviewBaseline=false;
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:true,lights:["a","b"].map(id=>({id,name:"Lamp "+id,entity_id:"light."+id,available:true,area_id:null}))};
        if(msg.type==="lightcadence/ha_scenes")return [{id:"scene",name:"Mixed",entity_id:"scene.mixed",native:true}];
        if(msg.type==="lightcadence/ha_scene_inspect")return {scene_id:"scene",entity_id:"scene.mixed",name:"Mixed",fingerprint:"fingerprint",importable:false,targets:[],problems:[],projection_targets:[{device_id:"a",entity_id:"light.a",original:{state:"on",rgb_color:[255,100,60],brightness:128},raw:{rgb:[255,100,60],brightness:128/255}},{device_id:"b",entity_id:"light.b",original:{state:"off"},raw:{state:"off"}}],projection_problems:[]};
        if(msg.type==="lightcadence/ha_scene_project"){window.sceneReviewCalls.push(structuredClone(msg));const complete=window.sceneReviewComplete;return {instance_id:"review",revision:0,fingerprint:"fingerprint",complete,problems:[],targets:{a:complete?{status:"projected",ha:{state:"on",rgb_color:[255,120,60],brightness:120},profile:{id:"p",revision:2,name:"Warm",scope:"device"},comparison_blocked:window.sceneReviewBaseline?null:"Raw target unavailable"}:{status:"blocked",reason:"Record RGB white anchors"},b:{status:"off_preserved",ha:{state:"off"},off_comparison_supported:true}}};}
        if(msg.type==="lightcadence/ha_scene_compare"){window.sceneReviewCalls.push(structuredClone(msg));state.sessions=[{id:"scene-ab",zone_id:"Scene A/B comparison (on targets only)",phase:"running",revision:1,generation:1,devices:msg.on_only?["a"]:["a","b"],effect:{kind:"static"},comparison:{reference:null,variant:"A",targets:{a:{red:1,green:.1,blue:.1,brightness:.5},...(msg.on_only?{}:{b:{red:0,green:0,blue:0,brightness:0,power_off:true}})}}}];}
        if(msg.payload?.op==="scene_review"){window.sceneReviewCalls.push(structuredClone(msg));const p=msg.payload;return {...structuredClone(state),saved_scene_review:{instance_id:"review",library_revision:0,scene_id:"saved",scene_revision:1,scene_name:"Saved static",floorplan_id:null,path_id:null,elapsed:p.elapsed,audio_fallback:false,sample_clear:true,compatibility:{scope:"declared_native_ct_exclusions",clear:false,covers_live_mixer:true,covers_all_elapsed:true,hardware_qualified:false,devices:{a:{status:"potential_overlap",reasons:["Whole-effect envelope intersects excluded native CT range"],ranges:[{mode:"kelvin",native_kelvin:3100,positive_pct_min:1,positive_pct_max:40,excluded_pct:[20],start:1,end:2}]}}},targets:{a:{nominal:{red:1,green:0,blue:0,brightness:.5},corrected:{red:0,green:1,blue:0,brightness:.4},position:0,status:"sample_not_excluded",owner:null,recovery_required:false}}}};}
        if(msg.payload?.op==="calibration_scene_switch"){window.sceneReviewCalls.push(structuredClone(msg));state.sessions[0].comparison.variant=msg.payload.variant;state.sessions[0].revision++;state.sessions[0].generation++;}
        if(msg.payload?.op==="stop"){window.sceneReviewCalls.push(structuredClone(msg));state.sessions=[];}
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByText("Import native HA scene",{exact:true}).click();
    await page.getByRole("button",{name:"Load HA scenes",exact:true}).click();
    await page.getByLabel("Native HA scene",{exact:true}).selectOption("scene");
    await page.getByRole("button",{name:"Inspect saved targets",exact:true}).click();
    await page.getByRole("button",{name:"Preview calibrated HA targets",exact:true}).click();
    await page.getByText("Complete scene proposal blocked — resolve all unsupported targets. No partial scene export.",{exact:true}).waitFor();
    assert.equal(await page.getByLabel("Calibrated HA scene targets",{exact:true}).count(),0);
    await page.evaluate(()=>window.sceneReviewComplete=true);
    await page.getByRole("button",{name:"Preview calibrated HA targets",exact:true}).click();
    await page.getByLabel("Calibrated HA scene targets",{exact:true}).waitFor();
    const proposal=JSON.parse(await page.getByLabel("Calibrated HA scene targets",{exact:true}).inputValue());
    assert.deepEqual(proposal["light.b"],{state:"off"});
    assert.deepEqual(proposal["light.a"].rgb_color,[255,120,60]);
    await page.getByRole("button",{name:"Open floorplan editor",exact:true}).click();
    await page.getByLabel("Saved floor",{exact:true}).selectOption("floor");
    await page.getByRole("button",{name:"Original scene targets",exact:true}).click();
    await page.getByText("Placed A: RGB 255, 100, 60 · 50%",{exact:false}).waitFor();
    await page.getByRole("button",{name:"Calibrated scene targets",exact:true}).click();
    await page.getByText("Placed A: RGB 255, 120, 60 · 47%",{exact:false}).waitFor();
    await page.getByText("Lamp b: scene target not placed on this floor",{exact:true}).waitFor();
    await page.getByLabel("Selected geometry",{exact:true}).selectOption("lamp-a");
    await page.getByRole("button",{name:"Prepare selected lamp for calibration",exact:true}).click();
    await page.getByRole("button",{name:"Use selected floor lamp",exact:true}).click();
    assert.equal(await page.getByLabel("Calibration lamp",{exact:true}).inputValue(),"a");
    await page.getByLabel("Floor name",{exact:true}).fill("Unsaved floor");
    assert.equal(await page.getByRole("button",{name:"Prepare selected lamp for calibration",exact:true}).isDisabled(),true);
    await page.getByText("Scene review unavailable — use current saved geometry and refresh the scene projection.",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Discard draft / reload",exact:true}).click();
    assert.deepEqual(await page.evaluate(()=>window.sceneReviewCalls.map(m=>[m.type,m.fingerprint,m.revision])),[["lightcadence/ha_scene_project","fingerprint",0],["lightcadence/ha_scene_project","fingerprint",0]]);
    assert.equal(await page.getByRole("button",{name:"Start A/B comparison — ON targets only",exact:true}).isDisabled(),true);
    assert.equal(await page.getByRole("button",{name:"Start A/B comparison — including OFF targets",exact:true}).isDisabled(),true);
    await page.evaluate(()=>window.sceneReviewBaseline=true);
    await page.getByRole("button",{name:"Preview calibrated HA targets",exact:true}).click();
    await page.getByRole("button",{name:"Start A/B comparison — ON targets only",exact:true}).click();
    await page.getByText("Scene comparison A · 0/1 current transport submissions (not optical confirmation)",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.sceneReviewCalls.at(-1).on_only),true);
    await page.getByRole("button",{name:"Apply B — calibrated",exact:true}).click();
    await page.getByText("Scene comparison B · 0/1 current transport submissions (not optical confirmation)",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.sceneReviewCalls.at(-1).payload.revision),1);
    await page.evaluate(()=>{const old=document.querySelector("lightcadence-panel");const panel=document.createElement("lightcadence-panel");panel.hass=old.hass;old.replaceWith(panel);});
    await page.getByText("Scene comparison B · 0/1 current transport submissions (not optical confirmation)",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.sceneReviewCalls.length),5);
    await page.getByRole("button",{name:"Stop show",exact:true}).click();
    await page.getByText("No active shows.",{exact:false}).waitFor();
    await page.getByText("Import native HA scene",{exact:true}).click();
    await page.getByRole("button",{name:"Load HA scenes",exact:true}).click();
    await page.getByLabel("Native HA scene",{exact:true}).selectOption("scene");
    await page.getByRole("button",{name:"Inspect saved targets",exact:true}).click();
    await page.getByRole("button",{name:"Preview calibrated HA targets",exact:true}).click();
    await page.getByRole("button",{name:"Start A/B comparison — including OFF targets",exact:true}).click();
    await page.getByText("Scene comparison A · 0/2 current transport submissions (not optical confirmation)",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.sceneReviewCalls.at(-1).on_only),false);
    await page.getByRole("button",{name:"Stop show",exact:true}).click();
    await page.getByText("No active shows.",{exact:false}).waitFor();
    await page.getByLabel("Saved scene",{exact:true}).selectOption("saved");
    await page.getByLabel("Review sample seconds",{exact:true}).fill("1");
    await page.getByRole("button",{name:"Review saved scene sample",exact:true}).click();
    await page.getByText("Saved static · 1 s · Sample not excluded",{exact:false}).waitFor();
    await page.getByText("Whole-effect admission blocked.",{exact:false}).waitFor();
    await page.getByText("3100 K · 1–40% conservative native range",{exact:false}).waitFor();
    assert.equal(await page.evaluate(()=>window.sceneReviewCalls.at(-1).payload.op),"scene_review");
    await page.getByLabel("Review sample seconds",{exact:true}).fill("2");
    assert.equal(await page.getByText("Saved static · 1 s · Sample not excluded",{exact:false}).count(),0);
    await page.close();
  });

  await test("explicit Kelvin scene roundtrip and timeline editing in the real mobile panel",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const el=document.querySelector("lightcadence-panel");
      window.whiteCalls=[];
      const state={schema_version:1,instance_id:"white-scene",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{},library:{revision:0,zones:[],scenes:[],persistent:true,fault:false}};
      el.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
        if(msg.payload){const p=msg.payload;window.whiteCalls.push(structuredClone(p));
          if(p.op==="library_save"){state.library[p.kind].push({...p.value,id:p.kind==="zones"?"zone1":"scene1",revision:1});state.library.revision++;}
          if(p.op==="start"){state.sessions=[{id:"show",zone_id:p.zone_id,phase:"running",revision:1,devices:p.devices,effect:p.effect}];state.targets={a:{target:{red:1,green:1,blue:1,brightness:p.effect.brightness,...(p.effect.kind==="white"?{kelvin:p.effect.kelvin}:{})}}};}
          if(p.op==="stop"){state.sessions=[];state.targets={};}
        }
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByLabel("Zone name",{exact:true}).fill("White zone");
    await page.getByRole("checkbox").first().check();
    await page.getByRole("button",{name:"Save new zone",exact:true}).click();
    await page.getByLabel("Saved zone",{exact:true}).selectOption("zone1");
    await page.getByLabel("Scene name",{exact:true}).fill("Warm scene");
    await page.getByLabel("Effect",{exact:true}).selectOption("white");
    const kelvin=page.getByLabel("White temperature (K)",{exact:true});
    await kelvin.fill("7000");
    assert.equal(await page.getByRole("button",{name:"Save new scene",exact:true}).isDisabled(),true);
    assert.equal(await page.getByRole("button",{name:"Start preview",exact:true}).isDisabled(),true);
    await kelvin.fill("3150");
    await page.getByRole("button",{name:"Save new scene",exact:true}).click();
    await page.getByLabel("Effect",{exact:true}).selectOption("scanner");
    await page.getByLabel("Saved scene",{exact:true}).selectOption("scene1");
    assert.equal(await page.getByLabel("Effect",{exact:true}).inputValue(),"white");
    assert.equal(await kelvin.inputValue(),"3150");
    await page.getByRole("button",{name:"Start preview",exact:true}).click();
    await page.getByText("Lamp A · 3150 K",{exact:true}).waitFor();
    const commands=await page.evaluate(()=>window.whiteCalls);
    assert.equal(commands[1].value.effect.kelvin,3150);
    assert.deepEqual(commands[1].value.effect.color,[1,1,1]);
    assert.equal(commands[2].effect.kelvin,3150);
    await page.getByRole("button",{name:"Stop preview",exact:true}).click();
    await page.getByText("No active previews.",{exact:false}).waitFor();
    await page.getByLabel("Zone name",{exact:true}).fill("White timeline");
    await page.getByRole("checkbox").first().check();
    await page.getByLabel("Effect",{exact:true}).selectOption("timeline");
    await page.getByRole("button",{name:"Add track",exact:true}).click();
    await page.getByRole("button",{name:"Add clip",exact:true}).click();
    await page.getByLabel("Clip effect",{exact:true}).selectOption("white");
    await page.getByLabel("Clip Kelvin",{exact:true}).fill("3600");
    await page.getByLabel("Clip Kelvin",{exact:true}).press("Tab");
    await page.getByLabel("Clip effect",{exact:true}).selectOption("static");
    assert.equal(await page.getByLabel("Clip Kelvin",{exact:true}).count(),0);
    await page.getByLabel("Clip effect",{exact:true}).selectOption("white");
    await page.getByLabel("Clip Kelvin",{exact:true}).fill("3700");
    await page.getByLabel("Clip Kelvin",{exact:true}).press("Tab");
    await page.getByRole("button",{name:"Start preview",exact:true}).click();
    await page.getByRole("heading",{name:"White timeline",exact:true}).waitFor();
    const last=await page.evaluate(()=>window.whiteCalls.at(-1));
    assert.equal(last.effect.tracks[0].clips[0].layer.effect.kelvin,3700);
    assert.deepEqual(last.effect.tracks[0].clips[0].layer.effect.color,[1,1,1]);
    assert.deepEqual(errors,[]);
    await page.close();
  });
  await test("calibration assistant compares and saves raw visual anchors on mobile",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const panel=document.querySelector("lightcadence-panel");
      const binding={model:"synthetic",firmware:"1",transport:"chroma_v2"};
      const state={schema_version:1,instance_id:"calibration",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a","b","c"],sessions:[],targets:{},calibration_bindings:{a:{...binding,transport:"yeelight_tcp"},b:binding,c:binding},library:{revision:0,zones:[],scenes:[],calibrations:[],calibration_drafts:[],persistent:true,fault:false}};
      window.calibrationCalls=[];window.calibrationState=state;state.transport_status={};
      const coverageRow={profile:null,related:false,rgb_capable:true,native_white:false,rgb_anchors:0,brightness_anchors:0,white_goals_kelvin:[],missing_rgb_goals:[[255,255,255]],missing_brightness_pct:[25,50,75],model_exclusions:0,device_exclusions:0,compatible_drafts:0,incompatible_drafts:0};
      state.calibration_coverage={revision:0,fault:false,devices:{a:{...coverageRow,native_white:true},b:coverageRow,c:coverageRow},unmatched_profiles:[],missing_device_drafts:0};
      const linear=v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;};
      panel.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:true,lights:["a","b","c"].map(id=>({id,name:"Lamp "+id,entity_id:"light."+id,available:true,area_id:null,...(id==="a"?{transport:{kind:"yeelight_tcp",ct_min_kelvin:2700,ct_max_kelvin:6500}}:{})}))};
        if(msg.payload){const p=msg.payload;window.calibrationCalls.push(structuredClone(p));
          if(p.op==="calibration_start")state.sessions=[{id:"compare",zone_id:"Calibration comparison",phase:"running",revision:1,generation:1,devices:p.devices,effect:{kind:"static"},comparison:{reference:p.reference,targets:{}}}];
          if(p.op==="calibration_adjust"){state.sessions[0].revision++;state.sessions[0].generation++;}
          if(p.op==="calibration_start"||p.op==="calibration_adjust")state.sessions[0].comparison.targets=Object.fromEntries(Object.entries(p.targets).map(([id,t])=>[id,t.kelvin?{red:1,green:1,blue:1,brightness:t.brightness,kelvin:t.kelvin}:{red:linear(t.rgb[0]),green:linear(t.rgb[1]),blue:linear(t.rgb[2]),brightness:t.brightness}]));
          if(p.op==="calibration_start"||p.op==="calibration_adjust"){const a=state.sessions[0];state.transport_status=Object.fromEntries(a.devices.map(id=>[id,{session_id:a.id,generation:a.generation,outcome:"submitted_unverified"}]));if(p.op==="calibration_adjust")state.transport_status.b.generation--;}
          if(p.op==="library_save"){state.library.revision++;if(p.kind==="calibration_drafts"){state.library.calibration_drafts=[{id:"draft",revision:1,...p.value}];}else{state.library.calibrations=[{id:"profile",revision:(state.library.calibrations[0]?.revision??0)+1,...p.value}];}}
          if(p.op==="library_delete"&&p.kind==="calibration_drafts"){state.library.revision++;state.library.calibration_drafts=[];}
          if(p.op==="calibration_project")return {...structuredClone(state),calibration_projection:{instance_id:"calibration",revision:state.library.revision,targets:{a:{ha:{state:"on",rgb_color:[255,255,255],brightness:128},native:{},corrected:{red:1,green:1,blue:1,brightness:.5}},b:{ha:{state:"on",rgb_color:[240,245,255],brightness:128},native:{},corrected:{red:linear(240),green:linear(245),blue:1,brightness:.5}}}}};
          if(p.op==="stop"){state.sessions=[];}
        }return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Open calibration assistant"}).click();
    await page.getByText("Calibration coverage · 0 individual · 0 model · 3 no profile",{exact:true}).click();
    await page.getByText("No matching active profile",{exact:true}).first().waitFor();
    assert.equal(await page.evaluate(()=>window.calibrationCalls.length),0);
    await page.getByLabel("Calibration reference",{exact:true}).selectOption("a");
    await page.getByLabel("Calibration lamp",{exact:true}).selectOption("b");
    await page.getByRole("button",{name:"Start comparison",exact:true}).click();
    await page.getByRole("button",{name:"Apply comparison targets",exact:true}).waitFor();
    await page.getByLabel("Calibration command colour",{exact:true}).fill("#f0f5ff");
    await page.getByRole("button",{name:"Apply comparison targets",exact:true}).click();
    await page.getByText("Waiting for current-generation transport submission — recording blocked.",{exact:true}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Record colour point",exact:true}).isDisabled(),true);
    await page.evaluate(()=>{const s=window.calibrationState;s.transport_status.b={session_id:"compare",generation:s.sessions[0].generation,outcome:"transport_error"};});
    await page.getByText("Transport error — recording blocked. Inspect both lamps and stop safely.",{exact:true}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Record brightness point",exact:true}).isDisabled(),true);
    await page.evaluate(()=>{window.calibrationState.transport_status.b.outcome="deduplicated_unverified";});
    await page.getByText("Transport submitted — visually check both lamps before recording.",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Record colour point",exact:true}).click();
    await page.getByRole("button",{name:"Record brightness point",exact:true}).click();
    await page.getByLabel("Profile name",{exact:true}).fill("Visual correction");
    await page.getByRole("button",{name:"Save calibration profile",exact:true}).click();
    await page.getByText("Library updated — no lamp commands sent",{exact:true}).waitFor();
    const calls=await page.evaluate(()=>window.calibrationCalls);
    assert.deepEqual(calls.map(p=>p.op),["calibration_start","calibration_adjust","library_save"]);
    assert.equal(calls[1].revision,1);
    assert.deepEqual(calls[2].value.points,[{goal:[255,255,255],command:[240,245,255]}]);
    await page.getByLabel("Profile name",{exact:true}).fill("Updated visual correction");
    await page.getByRole("button",{name:"Save calibration profile",exact:true}).click();
    await page.getByText("Library updated — no lamp commands sent",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.calibrationCalls.at(-1).id),"profile");
    assert.equal(await page.evaluate(()=>window.calibrationCalls.at(-1).revision),1);
    const beforeReconnect=await page.evaluate(()=>window.calibrationCalls.length);
    await page.evaluate(()=>{const old=document.querySelector("lightcadence-panel");const panel=document.createElement("lightcadence-panel");panel.hass=old.hass;old.replaceWith(panel);});
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Open calibration assistant"}).click();
    await page.getByRole("button",{name:"Resume comparison: Lamp a / Lamp b",exact:true}).click();
    await page.getByText("Transport submitted — visually check both lamps before recording.",{exact:true}).waitFor();
    assert.equal(await page.getByLabel("Calibration command colour",{exact:true}).inputValue(),"#f0f5ff");
    assert.equal(await page.evaluate(()=>window.calibrationCalls.length),beforeReconnect);
    await page.getByLabel("Load existing profile",{exact:true}).selectOption("profile");
    assert.equal(await page.getByLabel("Profile name",{exact:true}).inputValue(),"Updated visual correction");
    await page.getByRole("button",{name:"Calculate common-goal HA targets"}).click();
    await page.getByLabel("Common-goal HA targets",{exact:true}).waitFor();
    assert.ok((await page.getByLabel("Common-goal HA targets",{exact:true}).inputValue()).includes("light.b"));
    const beforeStage=await page.evaluate(()=>window.calibrationCalls.length);
    await page.getByRole("button",{name:"Prepare A — uncorrected",exact:true}).click();
    assert.equal(await page.getByLabel("Calibration command colour",{exact:true}).inputValue(),"#ffffff");
    assert.equal(await page.getByRole("button",{name:"Record colour point",exact:true}).isDisabled(),true);
    await page.getByRole("button",{name:"Prepare B — calibrated",exact:true}).click();
    assert.equal(await page.getByLabel("Calibration command colour",{exact:true}).inputValue(),"#f0f5ff");
    assert.equal(await page.evaluate(()=>window.calibrationCalls.length),beforeStage);
    await page.getByText("Fine RGB adjustment · #F0F5FF",{exact:true}).click();
    const red=page.getByLabel("Fine Red command",{exact:true});
    await red.focus();await red.press("ArrowRight");
    assert.equal(await page.getByLabel("Calibration command colour",{exact:true}).inputValue(),"#f1f5ff");
    assert.equal(await page.getByLabel("Fine Green command",{exact:true}).inputValue(),"245");
    assert.equal(await page.getByLabel("Fine Blue command",{exact:true}).inputValue(),"255");
    assert.equal(await page.getByRole("button",{name:"Record colour point",exact:true}).isDisabled(),true);
    assert.equal(await page.evaluate(()=>window.calibrationCalls.length),beforeStage);
    await red.press("ArrowLeft");
    assert.equal(await page.getByLabel("Calibration command colour",{exact:true}).inputValue(),"#f0f5ff");
    await page.getByLabel("Calibration goal colour",{exact:true}).fill("#fff0e0");
    await page.getByLabel("Common-goal HA targets",{exact:true}).waitFor({state:"detached"});
    await page.getByLabel("Calibration goal colour",{exact:true}).fill("#ffffff");
    await page.getByRole("button",{name:"Stop show",exact:true}).click();
    await page.getByText("No active shows.",{exact:false}).waitFor();
    await page.getByLabel("Native Kelvin comparison",{exact:true}).check();
    await page.getByLabel("Calibration reference",{exact:true}).selectOption("a");
    await page.getByRole("button",{name:"Start comparison",exact:true}).click();
    await page.getByText("Transport submitted — visually check both lamps before recording.",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Record white point",exact:true}).click();
    await page.getByText("white anchors: 1",{exact:false}).waitFor();
    const white=await page.evaluate(()=>window.calibrationCalls.at(-1));
    assert.deepEqual(white.targets.a,{kelvin:3000,brightness:.5});
    assert.deepEqual(white.targets.b,{rgb:[240,245,255],brightness:.5});
    await page.getByRole("button",{name:"Stop show",exact:true}).click();
    await page.getByText("No active shows.",{exact:false}).waitFor();
    await page.getByLabel("Native Kelvin comparison",{exact:true}).uncheck();
    await page.getByLabel("Calibration lamp",{exact:true}).selectOption("a");
    await page.getByLabel("Profile name",{exact:true}).fill("Synthetic CT exclusion");
    await page.getByRole("button",{name:"Add CT exclusion",exact:true}).click();
    assert.equal(await page.getByRole("button",{name:"Save calibration profile",exact:true}).isDisabled(),true);
    for(const [k,v] of Object.entries({kelvin_min:3000,kelvin_max:3200,brightness_min:20,brightness_max:30}))await page.getByLabel("Exclusion 1 "+k,{exact:true}).fill(String(v));
    await page.getByRole("button",{name:"Save calibration profile",exact:true}).click();
    await page.getByText("Library updated — no lamp commands sent",{exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.calibrationCalls.at(-1).value.excluded_ct),[{kelvin_min:3000,kelvin_max:3200,brightness_min:20,brightness_max:30}]);
    await page.getByLabel("Calibration lamp",{exact:true}).selectOption("b");
    await page.getByLabel("Calibration reference",{exact:true}).selectOption("a");
    const beforeGuide=await page.evaluate(()=>window.calibrationCalls.length);
    await page.getByText("Guided calibration · 0 / 9 anchors recorded",{exact:true}).click();
    await page.getByRole("button",{name:"Prepare Warm RGB",exact:true}).click();
    assert.equal(await page.getByLabel("Calibration goal colour",{exact:true}).inputValue(),"#ffb070");
    assert.equal(await page.evaluate(()=>window.calibrationCalls.length),beforeGuide);
    assert.equal(await page.getByRole("button",{name:"Record colour point",exact:true}).isDisabled(),true);
    await page.getByRole("button",{name:"Start comparison",exact:true}).click();
    await page.getByText("Transport submitted — visually check both lamps before recording.",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Record colour point",exact:true}).click();
    await page.getByText("Guided calibration · 1 / 9 anchors recorded",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Prepare next missing anchor",exact:true}).click();
    assert.equal(await page.getByLabel("Calibration goal colour",{exact:true}).inputValue(),"#ffffff");
    assert.equal(await page.getByRole("button",{name:"Record colour point",exact:true}).isDisabled(),true);
    assert.equal(await page.evaluate(()=>window.calibrationCalls.length),beforeGuide+1);
    await page.getByRole("button",{name:"Stop show",exact:true}).click();
    await page.getByText("No active shows.",{exact:false}).waitFor();
    const beforeReferenceChange=await page.evaluate(()=>window.calibrationCalls.length);
    await page.getByLabel("Profile name",{exact:true}).fill("Reference-bound correction");
    await page.getByLabel("Calibration reference",{exact:true}).selectOption("c");
    await page.getByText("Reference changed — existing measurements belong to the previous reference.",{exact:false}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Save calibration profile",exact:true}).isDisabled(),true);
    assert.equal(await page.getByRole("button",{name:"Record colour point",exact:true}).isDisabled(),true);
    await page.getByLabel("Calibration reference",{exact:true}).selectOption("a");
    await page.getByText("Reference changed — existing measurements belong to the previous reference.",{exact:false}).waitFor({state:"detached"});
    assert.equal(await page.getByRole("button",{name:"Save calibration profile",exact:true}).isDisabled(),false);
    assert.equal(await page.evaluate(()=>window.calibrationCalls.length),beforeReferenceChange);
    await page.getByLabel("Native Kelvin comparison",{exact:true}).check();
    await page.getByLabel("Calibration reference",{exact:true}).selectOption("a");
    const beforeWhiteGuide=await page.evaluate(()=>window.calibrationCalls.length);
    const rgbSeed=await page.getByLabel("Calibration command colour",{exact:true}).inputValue();
    await page.getByRole("button",{name:"Prepare White 4600 K",exact:true}).click();
    assert.equal(await page.getByLabel("Calibration goal Kelvin",{exact:true}).inputValue(),"4600");
    assert.equal(await page.getByLabel("Calibration command colour",{exact:true}).inputValue(),rgbSeed);
    assert.equal(await page.evaluate(()=>window.calibrationCalls.length),beforeWhiteGuide);
    await page.getByLabel("Profile name",{exact:true}).fill("Incomplete warm profile");
    await page.getByText("Saved calibration drafts · 0",{exact:true}).click();
    await page.getByRole("button",{name:"Save inactive draft",exact:true}).click();
    await page.getByText("Library updated — no lamp commands sent",{exact:true}).waitFor();
    await page.getByText("Saved calibration drafts · 1",{exact:true}).waitFor();
    const checkpoint=await page.evaluate(()=>window.calibrationCalls.at(-1));
    assert.equal(checkpoint.kind,"calibration_drafts");assert.equal(checkpoint.value.targets.a.kelvin,4600);
    assert.deepEqual(checkpoint.value.profile.points,[{goal:[255,176,112],command:[255,176,112]}]);
    const afterSave=await page.evaluate(()=>window.calibrationCalls.length);
    await page.evaluate(()=>{const old=document.querySelector("lightcadence-panel");const panel=document.createElement("lightcadence-panel");panel.hass=old.hass;old.replaceWith(panel);});
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Open calibration assistant"}).click();
    await page.getByText("Saved calibration drafts · 1",{exact:true}).click();
    await page.getByRole("button",{name:"Reopen draft: Incomplete warm profile (Lamp a / Lamp b)",exact:true}).click();
    assert.equal(await page.getByLabel("Calibration goal Kelvin",{exact:true}).inputValue(),"4600");
    assert.equal(await page.getByLabel("Profile name",{exact:true}).inputValue(),"Incomplete warm profile");
    await page.getByText("Colour anchors: 1; brightness anchors: 0; white anchors: 0",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.calibrationCalls.length),afterSave);
    await page.getByLabel("Native Kelvin comparison",{exact:true}).uncheck();
    await page.getByLabel("Calibration reference",{exact:true}).selectOption("c");
    await page.getByText("Reference changed — existing measurements belong to the previous reference.",{exact:false}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Save inactive draft",exact:true}).isDisabled(),true);
    assert.equal(await page.getByRole("button",{name:"Save calibration profile",exact:true}).isDisabled(),true);
    await page.getByLabel("Native Kelvin comparison",{exact:true}).check();
    await page.getByLabel("Calibration reference",{exact:true}).selectOption("a");
    assert.equal(await page.evaluate(()=>window.calibrationCalls.length),afterSave);
    await page.getByRole("button",{name:"Save inactive draft",exact:true}).click();
    await page.getByText("Library updated — no lamp commands sent",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.calibrationCalls.at(-1).id),"draft");
    await page.getByRole("button",{name:"Delete saved draft",exact:true}).click();
    await page.getByText("Saved calibration drafts · 0",{exact:true}).waitFor();
    assert.deepEqual(errors,[]);
    await page.close();
  });

  await test("individual calibration starts from saved model without changing shared profile",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const panel=document.querySelector("lightcadence-panel");
      const binding={model:"synthetic",firmware:"1",transport:"yeelight_tcp"};
      const model={id:"model",revision:1,name:"Shared model",selector:binding,
        points:[{goal:[255,255,255],command:[240,245,255]}],brightness:[{goal:.5,command:.4}],minimum:.01,
        white_points:[{goal:3000,command:3100}],excluded_ct:[{kelvin_min:3400,kelvin_max:3600,brightness_min:10,brightness_max:20}]};
      const state={schema_version:1,instance_id:"fork",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,
        enrolled_devices:["a","b"],sessions:[],targets:{},calibration_bindings:{a:binding,b:binding},
        library:{revision:1,zones:[],scenes:[],calibrations:[model],calibration_drafts:[],persistent:true,fault:false}};
      window.forkCalls=[];window.forkState=state;window.originalModel=structuredClone(model);
      panel.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:true,
          lights:["a","b"].map(id=>({id,name:"Lamp "+id,entity_id:"light."+id,available:true,area_id:null,
            transport:{kind:"yeelight_tcp",ct_min_kelvin:2700,ct_max_kelvin:6500}}))};
        if(msg.payload){const p=structuredClone(msg.payload);window.forkCalls.push(p);
          if(p.op==="library_save"&&p.kind==="calibrations"){state.library.revision++;state.library.calibrations.push({id:"individual",revision:1,...p.value});}
        }return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Open calibration assistant"}).click();
    await page.getByLabel("Calibration reference",{exact:true}).selectOption("a");
    await page.getByLabel("Calibration lamp",{exact:true}).selectOption("b");
    await page.getByLabel("Load existing profile",{exact:true}).selectOption("model");
    await page.getByLabel("Profile name",{exact:true}).fill("Unsaved model edit");
    await page.getByRole("button",{name:"Remove colour point",exact:true}).click();
    await page.getByRole("button",{name:"Copy saved model to individual profile",exact:true}).click();
    assert.equal(await page.getByLabel("Profile name",{exact:true}).inputValue(),"Shared model — Lamp b");
    assert.equal(await page.getByLabel("Load existing profile",{exact:true}).inputValue(),"");
    await page.getByText("Colour anchors: 1; brightness anchors: 1; white anchors: 1",{exact:true}).waitFor();
    assert.equal(await page.getByLabel("Exclusion 1 kelvin_min",{exact:true}).count(),0);
    assert.equal(await page.evaluate(()=>window.forkCalls.length),0);
    await page.getByRole("button",{name:"Save calibration profile",exact:true}).click();
    await page.getByText("Library updated — no lamp commands sent",{exact:true}).waitFor();
    const receipt=await page.evaluate(()=>({calls:window.forkCalls,model:window.forkState.library.calibrations[0],original:window.originalModel}));
    assert.equal(receipt.calls.length,1);const p=receipt.calls[0];
    assert.equal(p.id,null);assert.equal(p.revision,1);assert.equal(p.value.selector.device_id,"b");
    assert.deepEqual(p.value.points,receipt.original.points);assert.deepEqual(p.value.brightness,receipt.original.brightness);
    assert.deepEqual(p.value.white_points,receipt.original.white_points);
    assert.equal(p.value.excluded_ct,undefined);assert.deepEqual(receipt.model,receipt.original);
    await page.getByLabel("Load existing profile",{exact:true}).selectOption("model");
    assert.equal(await page.getByRole("button",{name:"Copy saved model to individual profile",exact:true}).isDisabled(),true);
    await page.getByLabel("Calibration lamp",{exact:true}).selectOption("a");
    await page.getByLabel("Load existing profile",{exact:true}).selectOption("model");
    await page.evaluate(()=>window.forkState.library.revision++);
    await page.getByText("Library changed: reload the profile or start a new draft.",{exact:false}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Copy saved model to individual profile",exact:true}).isDisabled(),true);
    assert.equal(await page.evaluate(()=>window.forkCalls.length),1);
    assert.deepEqual(errors,[]);
    await page.close();
  });

  await test("schematic source review requires neither metric scale nor registry and cannot write",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const panel=document.querySelector("lightcadence-panel");window.schematicCalls=[];
      const state={schema_version:1,instance_id:"schematic",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{},library:{revision:0,zones:[],scenes:[],floorplans:[],spatial_paths:[],persistent:false,fault:false}};
      panel.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights:[]};
        if(msg.payload)window.schematicCalls.push(structuredClone(msg.payload));
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Open floorplan editor"}).click();
    await page.getByRole("button",{name:"Local schematic import"}).click();
    const svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="10 20 100 80"><rect x="10" y="20" width="100" height="80"/><line x1="10" y1="20" x2="110" y2="20"/></svg>';
    const positions={schema:"spatial-position-review.v1",coordinate_system:{viewBox:[10,20,100,80],units:"schematic_svg_units",measured:false},furniture:[],devices:[{number:1,name:"Synthetic light",zone:"Zone",entity_id:"light.synthetic",related_entity_ids:["light.related"],x:50,y:50,confirmed:true}]};
    const mapping=[{index:1,kind:"room",name:"Room"},{index:2,kind:"wall",name:"Wall"}];
    await page.getByLabel("Architecture SVG").setInputFiles({name:"test.svg",mimeType:"image/svg+xml",buffer:Buffer.from(svg)});
    await page.getByLabel("Position JSON").setInputFiles({name:"test.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(positions))});
    await page.getByLabel("Shape mapping JSON file").setInputFiles({name:"mapping.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(mapping))});
    await page.getByRole("button",{name:"Review schematic without scale"}).click();
    await page.getByText("Schematic review ready — source units only. No registry binding, draft or command.",{exact:true}).waitFor();
    const preview=page.getByRole("img",{name:"Unscaled schematic preview"});
    assert.equal(await preview.getAttribute("viewBox"),"10 20 100 80");
    assert.equal(await preview.locator("g.geometry").count(),3);
    await page.getByText("3 geometry items · 1 light positions · 1 related identities · 1 zones. Source units only; no measured scale or registry confirmation.",{exact:true}).waitFor();
    assert.equal(await page.getByLabel("Meters per SVG unit").inputValue(),"");
    assert.equal(await page.getByRole("button",{name:"Save floor",exact:true}).isDisabled(),true);
    assert.equal(await page.evaluate(()=>window.schematicCalls.length),0);
    await page.getByRole("button",{name:"Prepare imported draft"}).click();
    await page.getByText("Set explicit positive schematic scale",{exact:true}).waitFor();
    await page.getByLabel("Meters per SVG unit").fill("0.1");
    await page.getByRole("button",{name:"Prepare imported draft"}).click();
    await page.getByText("Unresolved or duplicate light identity: light.synthetic",{exact:true}).waitFor();
    await page.getByLabel("Shape mapping JSON",{exact:true}).fill(JSON.stringify(mapping.slice(0,1)));
    assert.equal(await preview.count(),0);
    await page.getByRole("button",{name:"Review schematic without scale"}).click();
    await page.getByText("Classify or explicitly ignore every SVG shape",{exact:true}).waitFor();
    assert.equal(await preview.count(),0);
    assert.equal(await page.getByRole("button",{name:"Save floor",exact:true}).isDisabled(),true);
    assert.equal(await page.evaluate(()=>window.schematicCalls.length),0);
    await page.close();
  });

  await test("local schematic import preserves confirmed aliases and makes no commands before save",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const panel=document.querySelector("lightcadence-panel");window.importCalls=[];
      const lights=["a","b","alias"].map(id=>({id,name:"Lamp "+id,entity_id:"light."+id,available:id!=="b",area_id:null}));window.importLights=lights;
      const state={schema_version:1,instance_id:"import",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{},library:{revision:0,zones:[],scenes:[],floorplans:[],spatial_paths:[],persistent:false,fault:false}};
      panel.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights};
        if(msg.payload){const p=msg.payload;window.importCalls.push(structuredClone(p));const {new_zones,...floor}=p.value;state.library.zones=new_zones;state.library.floorplans=[{...floor,id:"floor",revision:1}];state.library.revision++;}
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Open floorplan editor"}).click();
    await page.getByRole("button",{name:"Local schematic import"}).click();
    const svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="10 20 100 80"><rect x="10" y="20" width="100" height="80"/><line x1="10" y1="20" x2="110" y2="20"/></svg>';
    const source={schema:"spatial-position-review.v1",coordinate_system:{viewBox:[10,20,100,80],units:"schematic_svg_units",measured:false},furniture:[{name:"Table",path:"M20 30H30V40H20Z"}],devices:[{number:1,name:"Screen",zone:"Zone",entity_id:"light.a",related_entity_ids:["light.alias"],x:50,y:50,confirmed:true},{number:2,name:"Strip",zone:"Zone",entity_id:"light.b",kind:"strip",points:[[60,60],[90,60]],confirmed:true}]};
    await page.getByLabel("Architecture SVG").setInputFiles({name:"test.svg",mimeType:"image/svg+xml",buffer:Buffer.from(svg)});
    await page.getByLabel("Position JSON").setInputFiles({name:"test.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(source))});
    await page.getByLabel("Imported floor name").fill("Imported floor");
    await page.getByLabel("Meters per SVG unit").fill("0.1");
    await page.getByLabel("Shape mapping JSON",{exact:true}).fill(JSON.stringify([{index:1,kind:"room",name:"Room"}]));
    await page.getByRole("button",{name:"Prepare imported draft"}).click();
    await page.getByText("Classify or explicitly ignore every SVG shape",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.importCalls.length),0);
    await page.getByLabel("Shape mapping JSON",{exact:true}).fill(JSON.stringify([{index:1,kind:"room",name:"Room"},{index:2,kind:"wall",name:"Wall"}]));
    await page.getByLabel("Position JSON").setInputFiles({name:"duplicate.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(source).replace('"entity_id":"light.a"','"entity_id":"light.b","entity_id":"light.a"'))});
    await page.getByRole("button",{name:"Prepare imported draft"}).click();
    await page.getByText("Duplicate JSON object key",{exact:true}).waitFor();
    source.devices[0].registry_id="wrong";
    await page.getByLabel("Position JSON").setInputFiles({name:"wrong.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(source))});
    await page.getByRole("button",{name:"Prepare imported draft"}).click();
    await page.getByText("Stable registry identity mismatch: light.a",{exact:true}).waitFor();
    source.devices[0].registry_id="a";source.devices[0].related_registry_ids=["alias"];
    await page.getByLabel("Position JSON").setInputFiles({name:"confirmed.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(source))});
    await page.getByRole("button",{name:"Prepare imported draft"}).click();
    await page.getByText("Draft prepared — review geometry and save explicitly. No commands sent.",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Select on floor",exact:true}).click();
    await page.getByRole("button",{name:"Select Screen",exact:true}).press("Enter");
    assert.equal(await page.getByLabel("Zone name",{exact:true}).inputValue(),"Screen");
    assert.equal(await page.evaluate(()=>window.importCalls.length),0);
    await page.getByRole("button",{name:"HA cached states"}).click();
    await page.getByText("Strip: Unavailable / missing",{exact:true}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Save floor",exact:true}).isDisabled(),true);
    await page.getByRole("button",{name:"Confirm imported device identities",exact:true}).click();
    await page.evaluate(()=>window.importLights[0].entity_id="light.reassigned");
    await page.getByRole("button",{name:"Refresh",exact:true}).click();
    await page.getByText("Imported identity review is stale — discard and re-import against the current registry.",{exact:true}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Save floor",exact:true}).isDisabled(),true);
    await page.evaluate(()=>window.importLights[0].entity_id="light.a");
    await page.getByRole("button",{name:"Refresh",exact:true}).click();
    await page.getByText("Imported device identities confirmed.",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Save floor",exact:true}).click();
    await page.getByText("Floor library updated.",{exact:true}).waitFor();
    const calls=await page.evaluate(()=>window.importCalls);
    assert.equal(calls.length,1);assert.deepEqual(calls[0].identity_review,[{id:"a",entity_id:"light.a"},{id:"alias",entity_id:"light.alias"},{id:"b",entity_id:"light.b"}]);const v=calls[0].value;
    assert.deepEqual([v.width,v.height],[10,8]);
    assert.deepEqual(v.features[0].points,[[4,3]]);
    assert.deepEqual(v.features[0].related_device_ids,["alias"]);
    assert.deepEqual(v.new_zones[0].devices,["a","b"]);
    assert.equal(v.features.filter(f=>f.kind==="strip").length,1);
    assert.equal(await page.getByText("Related light entities are represented with their primary device on the floor, not as separate show targets.",{exact:true}).count(),1);
    await page.getByLabel("Saved floor",{exact:true}).selectOption("floor");
    await page.getByRole("button",{name:"Select on floor",exact:true}).click();
    // Selection mode may already be active after loading. Explicitly activate it if needed.
    if(await page.getByRole("button",{name:"Select on floor",exact:true}).getAttribute("aria-pressed")==="false")await page.getByRole("button",{name:"Select on floor",exact:true}).click();
    await page.getByRole("button",{name:"Select Room",exact:true}).press("Enter");
    assert.equal(await page.getByLabel("Zone name",{exact:true}).inputValue(),"Room");
    assert.equal(await page.evaluate(()=>window.importCalls.length),1);
    await page.close();
  });

  await test("reviewed nominal scene goal stages calibration without applying corrected commands",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const panel=document.querySelector("lightcadence-panel");window.sceneCalibrationCalls=[];
      const lights=["a","b"].map(id=>({id,entity_id:"light."+id,name:"Lamp "+id,available:true,area_id:null,
        transport:{kind:"yeelight_tcp",ct_min_kelvin:2700,ct_max_kelvin:6500}}));
      const binding={model:"synthetic",firmware:"1",transport:"yeelight_tcp"};
      const goal={state:"on",color_mode:"rgb",rgb_color:[255,100,0],brightness:102};
      const draft={id:"draft",revision:1,name:"Synthetic matrix",source_schema:"lightcadence-authored-scene.v1",
        devices:[{key:"one",entity_id:"light.b",source_registry_id:"b",related_entity_ids:[],binding:{id:"b",entity_id:"light.b"}}],
        scenes:[{key:"scene",name:"Synthetic evening",original:{one:null},targets:{one:goal}}]};
      const state={schema_version:1,instance_id:"scene-calibration",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,
        enrolled_devices:["a","b"],calibration_bindings:{a:binding,b:binding},sessions:[],targets:{},
        library:{revision:1,zones:[],scenes:[],scene_drafts:[draft],calibrations:[],persistent:true,fault:false}};
      const linear=v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;};
      panel.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:true,lights};
        const p=msg.payload;if(p){window.sceneCalibrationCalls.push(structuredClone(p));
          if(p.op==="scene_draft_review"){
            const g=p.value.scenes[0].targets.one;
            const nominal=g?.state==="on"?(g.color_mode==="color_temp"?
              {red:1,green:1,blue:1,kelvin:g.color_temp_kelvin,brightness:g.brightness/255}:
              {red:linear(g.rgb_color[0]),green:linear(g.rgb_color[1]),blue:linear(g.rgb_color[2]),brightness:g.brightness/255}):null;
            return {...structuredClone(state),scene_draft_review:{instance_id:state.instance_id,revision:1,
              scene_key:"scene",name:"Synthetic evening",complete:false,comparison_ready:false,hardware_qualified:false,
              targets:{one:{original:null,goal:g,device_id:"b",nominal,status:"blocked",reason:"Synthetic projection unavailable",
                ha:{state:"on",rgb_color:[1,2,3],brightness:9}}}}};
          }
        }return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByText("Private scene draft workspace",{exact:true}).click();
    await page.getByLabel("Saved inactive draft",{exact:true}).selectOption("draft");
    const prepare=page.getByRole("button",{name:"Prepare reviewed goal for calibration",exact:true});
    const review=page.getByRole("button",{name:"Review edited scene targets",exact:true});
    assert.equal(await prepare.count(),0);
    await review.click();await prepare.click();
    await page.getByRole("button",{name:"Use reviewed scene goal",exact:true}).waitFor();
    await page.getByLabel("one Brightness (1–255)",{exact:true}).fill("103");
    assert.equal(await prepare.count(),0);
    assert.equal(await page.getByRole("button",{name:"Use reviewed scene goal",exact:true}).count(),0);
    await page.getByLabel("one Brightness (1–255)",{exact:true}).fill("102");
    await review.click();await prepare.click();
    await page.getByRole("button",{name:"Use reviewed scene goal",exact:true}).click();
    assert.equal(await page.getByLabel("Calibration lamp",{exact:true}).inputValue(),"b");
    assert.equal(await page.getByLabel("Calibration reference",{exact:true}).inputValue(),"");
    assert.equal(await page.getByLabel("Calibration goal colour",{exact:true}).inputValue(),"#ff6400");
    assert.equal(await page.getByLabel("Calibration command colour",{exact:true}).inputValue(),"#ff6400");
    assert.equal(await page.getByLabel("Reference brightness (%)",{exact:true}).inputValue(),"40");
    assert.equal(await page.getByRole("button",{name:"Start comparison",exact:true}).isDisabled(),true);
    await page.getByLabel("Calibration reference",{exact:true}).selectOption("a");
    assert.equal(await page.getByRole("button",{name:"Start comparison",exact:true}).isDisabled(),false);
    assert.deepEqual(await page.evaluate(()=>window.sceneCalibrationCalls.map(p=>p.op)),["scene_draft_review","scene_draft_review"]);
    await page.getByLabel("one target mode",{exact:true}).selectOption("off");
    await review.click();await page.getByText("Draft reviewed — no lamp or scene changed.",{exact:true}).waitFor();
    assert.equal(await prepare.count(),0);
    assert.deepEqual(await page.evaluate(()=>window.sceneCalibrationCalls.map(p=>p.op)),["scene_draft_review","scene_draft_review","scene_draft_review"]);
    assert.deepEqual(errors,[]);
    await page.close();
  });

  await test("new static scene batch edit and complete inactive proposal",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const panel=document.querySelector("lightcadence-panel");window.newSceneCalls=[];
      const lights=["a","b","c"].map(id=>({id,entity_id:"light."+id,name:id,available:true,area_id:null}));
      const state={schema_version:1,instance_id:"new-scene",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{},
        library:{revision:0,zones:[],scenes:[],scene_drafts:[],persistent:true,fault:false}};
      panel.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights};
        const p=msg.payload;if(p){window.newSceneCalls.push(structuredClone(p));
          if(p.op==="scene_draft_create"){
            const devices=p.bindings.map((b,i)=>({key:"light-"+(i+1),entity_id:b.entity_id,related_entity_ids:[],source_registry_id:b.id,binding:b}));
            const original=Object.fromEntries(devices.map(d=>[d.key,null]));
            return {...structuredClone(state),prepared_scene_draft:{name:p.name,source_schema:"lightcadence-authored-scene.v1",devices,scenes:[{key:"scene",name:p.name,original,targets:structuredClone(original)}]}};
          }
          if(p.op==="scene_draft_review"){
            const scene=p.value.scenes[0],targets=Object.fromEntries(p.value.devices.map(d=>[d.key,{original:null,goal:scene.targets[d.key],device_id:d.binding.id,status:scene.targets[d.key]?"preview_only":"unchanged",ab_status:"blocked"}]));
            const nominal_entities=Object.fromEntries(p.value.devices.filter(d=>scene.targets[d.key]!==null).map(d=>[d.binding.entity_id,scene.targets[d.key]]));
            return {...structuredClone(state),scene_draft_review:{instance_id:state.instance_id,revision:0,scene_key:"scene",name:scene.name,complete:false,comparison_ready:false,hardware_qualified:false,targets,nominal_entities,native_entities:null}};
          }
        }
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByText("Private scene draft workspace",{exact:true}).click();
    await page.getByText("Create a new static scene",{exact:true}).click();
    await page.getByLabel("New static scene name",{exact:true}).fill("Evening");
    for(const id of ["a","b","c"])await page.getByLabel("Add light."+id+" to new scene",{exact:true}).check();
    await page.getByRole("button",{name:"Prepare new static scene",exact:true}).click();
    await page.getByText("New inactive scene prepared — all goals unchanged; save explicitly.",{exact:true}).waitFor();
    await page.getByText("Batch edit selected lights",{exact:true}).click();
    await page.getByLabel("light-1 select for batch edit",{exact:true}).check();
    await page.getByLabel("light-2 select for batch edit",{exact:true}).check();
    await page.getByRole("button",{name:"Set selected lights OFF",exact:true}).click();
    assert.equal(await page.getByLabel("light-1 target mode",{exact:true}).inputValue(),"off");
    assert.equal(await page.getByLabel("light-2 target mode",{exact:true}).inputValue(),"off");
    assert.equal(await page.getByLabel("light-3 target mode",{exact:true}).inputValue(),"unchanged");
    await page.getByRole("button",{name:"Undo draft edit",exact:true}).click();
    assert.equal(await page.getByLabel("light-1 target mode",{exact:true}).inputValue(),"unchanged");
    await page.getByRole("button",{name:"Redo draft edit",exact:true}).click();
    await page.getByRole("button",{name:"Review edited scene targets",exact:true}).click();
    await page.getByText("Read-only scene proposal",{exact:true}).click();
    assert.deepEqual(JSON.parse(await page.getByLabel("Nominal scene entities JSON",{exact:true}).inputValue()),{"light.a":{"state":"off"},"light.b":{"state":"off"}});
    assert.equal(await page.getByLabel("Calibrated scene entities JSON",{exact:true}).count(),0);
    await page.getByLabel("light-3 target mode",{exact:true}).selectOption("off");
    assert.equal(await page.getByLabel("Nominal scene entities JSON",{exact:true}).count(),0);
    assert.deepEqual(await page.evaluate(()=>window.newSceneCalls.map(x=>x.op)),["scene_draft_create","scene_draft_review"]);
    await page.close();
  });

  await test("private scene draft import edit review persistence and responsive workspace",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const panel=document.querySelector("lightcadence-panel");window.draftCalls=[];
      const lights=[{id:"a",entity_id:"light.a",name:"Synthetic A",available:true,area_id:null}];
      const goal={state:"on",color_mode:"hs",hs_color:[120,50],brightness:100};
      const value={name:"Draft",source_schema:"lightcadence-handoff.v1",
        devices:[{key:"one",entity_id:"light.a",related_entity_ids:[],source_registry_id:null,binding:null},
                 {key:"two",entity_id:"light.b",related_entity_ids:[],source_registry_id:null,binding:null}],
        scenes:[{key:"s",name:"Scene",original:{one:goal,two:null},targets:{one:structuredClone(goal),two:null}}]};
      const state={schema_version:1,instance_id:"draft",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{},
        library:{revision:0,zones:[],scenes:[],scene_drafts:[],persistent:true,fault:false}};
      panel.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights};
        const p=msg.payload;if(p){window.draftCalls.push(structuredClone(p));
          if(p.op==="scene_draft_prepare")return {...structuredClone(state),prepared_scene_draft:structuredClone(value)};
          if(p.op==="scene_draft_review")return {...structuredClone(state),scene_draft_review:{instance_id:"draft",revision:p.revision,scene_key:p.scene_key,name:"Scene",complete:false,comparison_ready:false,hardware_qualified:false,targets:{one:{original:goal,goal:p.value.scenes[0].targets.one,device_id:"a",status:"preview_only",ab_status:"nominal_only",ab_reason:"No native transport projection"},two:{original:null,goal:null,device_id:null,status:"unchanged",ab_status:"unchanged"}}}};
          if(p.op==="library_save"){state.library.revision++;state.library.scene_drafts=[{...structuredClone(p.value),id:"saved-draft",revision:1}];}
        }
        return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByText("Private scene draft workspace",{exact:true}).click();
    const source={schema:"lightcadence-handoff.v1",status:"LOCAL_PRIVATE_REVIEW_ONLY_NOT_LIBRARY_IMPORT",devices:[],native_scenes:[],scene_matrix:[],private_other:"not sent"};
    await page.getByLabel("Private handoff JSON",{exact:true}).setInputFiles({name:"synthetic.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(source))});
    await page.getByText("Private source loaded locally — prepare to validate.",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.draftCalls.length),0);
    await page.getByRole("button",{name:"Prepare private scene draft",exact:true}).click();
    await page.getByText("Inactive draft prepared — originals retained; save explicitly.",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>Object.hasOwn(window.draftCalls[0].document,"private_other")),false);
    await page.getByRole("button",{name:"Stage exact HA registry matches",exact:true}).click();
    await page.getByText("1 exact registry matches staged; 1 unresolved or ambiguous. Review and save explicitly.",{exact:true}).waitFor();
    assert.equal(await page.getByLabel("one registry binding",{exact:true}).inputValue(),"a");
    assert.equal(await page.getByLabel("two registry binding",{exact:true}).inputValue(),"");
    await page.getByRole("button",{name:"Undo draft edit",exact:true}).click();
    assert.equal(await page.getByLabel("one registry binding",{exact:true}).inputValue(),"");
    await page.getByRole("button",{name:"Redo draft edit",exact:true}).click();
    assert.equal(await page.getByLabel("one registry binding",{exact:true}).inputValue(),"a");
    assert.equal(await page.evaluate(()=>window.draftCalls.length),1);
    const brightness=page.getByLabel("one Brightness (1–255)",{exact:true});
    const undo=page.getByRole("button",{name:"Undo draft edit",exact:true}),redo=page.getByRole("button",{name:"Redo draft edit",exact:true});
    await brightness.fill("140");
    await undo.click();assert.equal(await brightness.inputValue(),"100");
    await redo.click();assert.equal(await brightness.inputValue(),"140");
    await page.getByLabel("Show scene lights",{exact:true}).selectOption("unresolved");
    assert.equal(await brightness.count(),0);
    assert.equal(await page.getByLabel("two registry binding",{exact:true}).count(),1);
    await page.getByLabel("Show scene lights",{exact:true}).selectOption("changed");
    assert.equal(await page.getByLabel("two registry binding",{exact:true}).count(),0);
    await page.getByRole("button",{name:"Restore all original targets in this scene",exact:true}).click();
    assert.equal(await brightness.count(),0);
    await undo.click();assert.equal(await brightness.inputValue(),"140");
    await page.getByLabel("Show scene lights",{exact:true}).selectOption("all");
    assert.equal(await page.evaluate(()=>window.draftCalls.length),1);
    await page.getByRole("button",{name:"Review edited scene targets",exact:true}).click();
    await page.getByText("Draft reviewed — no lamp or scene changed.",{exact:true}).waitFor();
    await page.getByText("Physical A/B not established — inspect per-light reasons. Visual floor comparison remains read-only.",{exact:true}).waitFor();
    await page.getByText("A/B: nominal_only — No native transport projection",{exact:true}).waitFor();
    await page.getByLabel("one Brightness (1–255)",{exact:true}).fill("141");
    assert.equal(await page.getByText("Incomplete or nominal-only proposal",{exact:false}).count(),0);
    assert.equal(await redo.isDisabled(),true);
    await undo.click();assert.equal(await brightness.inputValue(),"140");
    assert.equal(await page.getByText("Incomplete or nominal-only proposal",{exact:false}).count(),0);
    await redo.click();assert.equal(await brightness.inputValue(),"141");
    await page.getByRole("button",{name:"Save inactive scene draft",exact:true}).click();
    await page.getByText("Inactive draft saved.",{exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.draftCalls.map(p=>p.op)),["scene_draft_prepare","scene_draft_review","library_save"]);
    const stored=await page.evaluate(()=>window.draftCalls.at(-1).value.scenes[0]);
    assert.equal(stored.original.one.brightness,100);assert.equal(stored.targets.one.brightness,141);
    await page.getByLabel("Saved inactive draft",{exact:true}).selectOption("");
    await page.getByLabel("Saved inactive draft",{exact:true}).selectOption("saved-draft");
    assert.equal(await page.getByLabel("one Brightness (1–255)",{exact:true}).inputValue(),"141");
    assert.equal(await undo.isDisabled(),true);assert.equal(await redo.isDisabled(),true);
    await brightness.fill("142");await undo.click();
    assert.equal(await brightness.inputValue(),"141");
    assert.equal(await page.getByRole("button",{name:"Save inactive scene draft",exact:true}).isDisabled(),true);
    await redo.click();await brightness.fill("143");assert.equal(await redo.isDisabled(),true);
    assert.equal(await page.evaluate(()=>window.draftCalls.length),3);
    for(const width of [390,820,1280]){
      await page.setViewportSize({width,height:844});
      assert.equal(await page.evaluate(()=>{const e=document.querySelector("lightcadence-panel").shadowRoot.querySelector("lightcadence-scene-drafts");return e.scrollWidth<=e.clientWidth+1;}),true);
    }
    await page.close();
  });
  await test("local candidate import exact participant list and original validation before staging",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const panel=document.querySelector("lightcadence-panel");window.localCalls=[];
      const lights=["a","b"].map(id=>({id,entity_id:"light."+id,name:id,available:true,area_id:null}));
      const state={schema_version:1,instance_id:"local-import",output_mode:"preview",physical_output_enabled:false,sessions:[],targets:{},
        library:{revision:0,zones:[],scenes:[],scene_drafts:[],persistent:true,fault:false}};
      panel.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:false,lights};
        const p=msg.payload;if(p){window.localCalls.push(structuredClone(p));
          if(p.op==="effect_template_review")return {...state,effect_template_review:{instance_id:state.instance_id,revision:0,valid:true,duration_seconds:900,hardware_qualified:false,...(p.sample_elapsed===undefined?{}:{sample:{elapsed:p.sample_elapsed,positions:"ordered_devices",hardware_qualified:false,targets:{a:{nominal:{red:1,green:.5,blue:.1,brightness:.6},status:"preview_only"}}}})}};
        }
        return structuredClone(state);
      }};
    });
    const leaf={kind:"static",period_seconds:4,brightness:1,color:[1,.5,.1],width:.25};
    const track=k=>({name:k,devices:[k],clips:[{start:0,duration:900,fade_in:0,fade_out:0,layer:{effect:leaf,opacity:1,blend:"add"},keyframes:[{time:0,value:.2,curve:"linear"},{time:300,value:.6,curve:"linear"},{time:360,value:.4,curve:"linear"},{time:900,value:.2,curve:"linear"}]}]});
    const show=(id,devices)=>({id,name:id,duration_s:900,loop:false,stop_policy:"restore",physical_admission:false,devices,effect:{kind:"timeline",period_seconds:4,brightness:1,color:[1,1,1],width:.25,loop:false,auto_end:true,markers:[{time:300,name:"Cue"}],tracks:devices.map(track)}});
    const timed=show("timed",["one","two"]);
    timed.art_direction={clock_binding:null,suggested_wall_clock_start:"2030-01-02T03:00:00+01:00"};
    timed.effect.markers=[{time:300,name:"03:05 · Cue"},{time:360,name:"03:06 · End cue"}];
    const mismatch=structuredClone(timed);mismatch.id="wrong-cue";mismatch.effect.markers[0].name="03:04 · Cue";
    const badDate=structuredClone(timed);badDate.id="bad-date";badDate.art_direction.suggested_wall_clock_start="2030-02-30T03:00:00+01:00";
    const looped=structuredClone(timed);looped.id="looped";looped.loop=true;looped.effect.loop=true;
    const beats=structuredClone(timed);beats.id="beat-clock";beats.effect.tempo_map=[{beat:0,bpm:120}];
    const rollover=structuredClone(timed);rollover.id="date-rollover";rollover.art_direction.suggested_wall_clock_start="2030-01-02T23:55:00+01:00";rollover.effect.markers=[{time:300,name:"00:00 · Cue"},{time:360,name:"00:01 · End cue"}];
    const file={schema:"lightcadence.local-effects-review.v1",status:"UNBOUND_REVIEW_ONLY_DO_NOT_SAVE_OR_START",
      device_keys:{one:{entity_id:"light.a",registry_id:null},two:{entity_id:"light.b",registry_id:"b"},three:{entity_id:"light.c",registry_id:null}},
      shows:[show("missing",["one","two","three"]),show("explicit",["one","two"]),timed,mismatch,badDate,looped,beats,rollover]};
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByText("Import local inactive timeline candidates",{exact:true}).click();
    await page.getByLabel("Local timeline review JSON",{exact:true}).setInputFiles({name:"synthetic.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(file))});
    await page.getByLabel("Timeline candidate",{exact:true}).selectOption("missing");
    assert.equal(await page.getByRole("button",{name:"Confirm exact matches and replace timeline editor",exact:true}).isDisabled(),true);
    assert.deepEqual(await page.evaluate(()=>window.localCalls),[]);
    const choice=page.getByLabel("Timeline candidate",{exact:true});
    await choice.selectOption("timed");
    const clock=page.getByRole("region",{name:"Source clock review"});
    await clock.getByText("Suggested start: 2030-01-02T03:00:00+01:00",{exact:true}).waitFor();
    await clock.getByText("Nominal end: 2030-01-02T03:15:00+01:00",{exact:true}).waitFor();
    await clock.getByText("300s · 03:05 · Cue · 2030-01-02T03:05:00+01:00",{exact:true}).waitFor();
    await choice.selectOption("wrong-cue");
    await clock.getByText("Clock suggestion blocked: Clock-labelled marker disagrees with source start",{exact:true}).waitFor();
    await choice.selectOption("bad-date");
    await clock.getByText("Clock suggestion blocked: Invalid calendar date or clock time",{exact:true}).waitFor();
    await choice.selectOption("looped");
    await clock.getByText("Clock suggestion blocked: Clock review requires a one-shot auto-end restore timeline",{exact:true}).waitFor();
    await choice.selectOption("beat-clock");
    await clock.getByText("Clock suggestion blocked: Beat-based markers require native tempo conversion before clock review",{exact:true}).waitFor();
    await choice.selectOption("date-rollover");
    await clock.getByText("300s · 00:00 · Cue · 2030-01-03T00:00:00+01:00",{exact:true}).waitFor();
    await clock.getByText("Nominal end: 2030-01-03T00:10:00+01:00",{exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>window.localCalls),[]);
    await choice.selectOption("explicit");
    assert.equal(await clock.count(),0);
    await page.getByRole("button",{name:"Confirm exact matches and replace timeline editor",exact:true}).click();
    await page.getByText("Inactive timeline staged — no start or save. Review the exact zone and save explicitly.",{exact:true}).waitFor();
    const calls=await page.evaluate(()=>window.localCalls);
    assert.equal(calls.length,1);assert.equal(calls[0].op,"effect_template_review");
    assert.deepEqual(calls[0].devices,["a","b"]);
    assert.deepEqual(calls[0].effect.tracks.map(t=>t.devices),[["a"],["b"]]);
    assert.deepEqual(calls[0].effect.markers,[{time:300,name:"Cue"}]);assert.equal(calls[0].effect.auto_end,true);
    const sample=page.getByLabel("Timeline sample seconds",{exact:true});
    await sample.fill("300");
    await page.getByRole("button",{name:"Validate whole prepared effect",exact:true}).click();
    const result=page.getByRole("region",{name:"Prepared timeline sample"});
    await result.getByText("Timeline sample · 300 s",{exact:true}).waitFor();
    await result.getByText("Nominal: 60% · linear RGB 1.000, 0.500, 0.100",{exact:true}).waitFor();
    await sample.fill("360");assert.equal(await result.count(),0);
    await sample.fill("-1");assert.equal(await page.getByRole("button",{name:"Validate whole prepared effect",exact:true}).isDisabled(),true);
    assert.deepEqual(await page.evaluate(()=>window.localCalls.map(p=>[p.op,p.sample_elapsed??null])),[["effect_template_review",null],["effect_template_review",300]]);
    await page.close();
  });
  await test("native HA simulation uses only isolated command route",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-panel");
      const panel=document.querySelector("lightcadence-panel");window.simCalls=[];
      const light={id:"sim-a",entity_id:"light.a",name:"SIM A",available:true,area_id:null};
      const state={schema_version:1,instance_id:"native-sim",output_mode:"simulation",simulation_only:true,physical_output_enabled:false,hardware_qualified:false,enrolled_devices:["sim-a"],sessions:[],targets:{},
        library:{revision:0,zones:[],scenes:[],scene_drafts:[],persistent:true,fault:false},calibration_bindings:{"sim-a":{model:"synthetic",firmware:"1",transport:"yeelight_tcp"}}};
      panel.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["sim-entry"],physical_output_enabled:false,simulation_only:true,native_simulation:true,private_reference:true,lights:[light],spatial_lights:[light]};
        if(msg.payload){window.simCalls.push(structuredClone(msg));const p=msg.payload;
          if(p.op==="start")state.sessions=[{id:"s",zone_id:p.zone_id,phase:"running",revision:0,devices:p.devices,effect:p.effect}];
          if(p.op==="stop")state.sessions[0].phase="stopped";
        }return structuredClone(state);
      }};
    });
    await page.getByText("Connected",{exact:true}).waitFor();
    await page.getByText("Isolated HA simulation",{exact:true}).waitFor();
    assert.equal(await page.getByRole("button",{name:"Review quota maintenance",exact:true}).count(),0);
    assert.equal(await page.getByRole("button",{name:"Load HA scenes",exact:true}).count(),0);
    await page.getByLabel("Zone name",{exact:true}).fill("Virtual study");
    await page.getByLabel(/SIM A/).check();
    await page.getByRole("button",{name:"Start simulated show",exact:true}).click();
    await page.getByRole("button",{name:"Stop show",exact:true}).click();
    await page.getByText("No active shows.",{exact:false}).waitFor();
    const calls=await page.evaluate(()=>window.simCalls);
    assert.deepEqual(calls.map(x=>[x.type,x.payload.op,x.payload.instance_id]),[["lightcadence/simulation","start","native-sim"],["lightcadence/simulation","stop","native-sim"]]);
    assert.deepEqual(calls[0].payload.devices,["sim-a"]);
    assert.deepEqual(errors,[]);
    await page.close();
  });
  await test("German quickstart and explicit Teststudio prepare/start/stop in built panel",async()=>{
    for(const viewport of [{width:1280,height:850},{width:820,height:900},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      await page.goto(origin);
      await page.evaluate(async()=>{
        await customElements.whenDefined("lightcadence-panel");
        const el=document.querySelector("lightcadence-panel");
        window.studioCalls=[];
        window.studioFailure="known";
        const s={schema_version:1,instance_id:"studio-instance",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a"],sessions:[],targets:{},library:{revision:1,zones:[],scenes:[],persistent:true,fault:false},calibration_bindings:{a:{model:"color4",firmware:"synthetic",transport:"chroma_v2"}},trial_templates:[{id:"blue-shifted",fps:25,brightness:.25,duration_seconds:24,curve:"shifted_linear"}]};
        el.hass={callWS:async msg=>{
          if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["entry"],physical_output_enabled:true,lights:[{id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null}]};
          if(msg.payload){window.studioCalls.push(structuredClone(msg.payload));const p=msg.payload;
            if(p.op==="trial_prepare")return {...s,trial_preparation:{template:p.template,library_revision:1,device_io:false,request:{op:"start",instance_id:s.instance_id,request_id:p.request_id,zone_id:"color4-comparison",devices:p.devices,positions:{a:.5},effect:{kind:"timeline"},trial_fps:25,stop_policy:"restore"}}};
            if(p.op==="start"){
              if(window.studioFailure==="known")throw {code:"admission_refused",message:JSON.stringify({admission_failures:[{participant:0,phase:"state_read",reason:"native_quota_rejected"}]})};
              if(window.studioFailure==="malformed")throw {code:"admission_refused",message:JSON.stringify({admission_failures:[{participant:99,phase:"state_read",reason:"native_quota_rejected"}]})};
              s.sessions=[{id:"show",zone_id:p.zone_id,phase:"running",revision:1,devices:["a"],effect:p.effect}];s.trial_frame_rates={show:25};
            }
            if(p.op==="stop")s.sessions=[];
          }
          return structuredClone(s);
        }};
      });
      await page.getByText("Connected",{exact:true}).waitFor();
      await page.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Teststudio",exact:false}).click();
      const studio=page.locator("#teststudio");
      await studio.getByRole("checkbox").check();
      await studio.getByLabel("Vergleichsvorlage").selectOption("blue-shifted");
      assert.equal(await studio.getByRole("button",{name:"Test ausdrücklich starten"}).isDisabled(),true);
      await studio.getByRole("button",{name:"Vergleich vorbereiten"}).click();
      await studio.getByText("Vorbereitet: 1 Leuchten · 25 FPS · automatische Wiederherstellung nach Ablauf.").waitFor();
      assert.deepEqual(await page.evaluate(()=>window.studioCalls.map(x=>x.op)),["trial_prepare"]);
      await studio.getByRole("button",{name:"Test ausdrücklich starten"}).click();
      await page.getByText(/Start abgelehnt — keine neue Show gestartet.*Lamp A.*Quota-Überschreitung/).waitFor();
      assert.equal(await studio.getByRole("button",{name:"Test ausdrücklich starten"}).isDisabled(),true);
      await page.evaluate(()=>window.studioFailure="malformed");
      await studio.getByRole("button",{name:"Vergleich vorbereiten"}).click();
      await studio.getByText("Vorbereitet: 1 Leuchten · 25 FPS · automatische Wiederherstellung nach Ablauf.").waitFor();
      await studio.getByRole("button",{name:"Test ausdrücklich starten"}).click();
      await studio.getByRole("button",{name:"Gleiche Testanfrage prüfen"}).waitFor();
      await page.getByText("Engine unavailable or request failed. Refresh to reconcile the server state.",{exact:true}).waitFor();
      await page.evaluate(()=>window.studioFailure=null);
      await studio.getByRole("button",{name:"Gleiche Testanfrage prüfen"}).click();
      await page.getByRole("button",{name:"Beenden: color4-comparison"}).click();
      const commands=await page.evaluate(()=>window.studioCalls);
      assert.deepEqual(commands.map(x=>x.op),["trial_prepare","start","trial_prepare","start","start","stop"]);
      assert.deepEqual(commands[3],commands[4]);
      await page.evaluate(()=>{
        const el=document.querySelector("lightcadence-panel");
        el.studioResult={id:"show",requested_fps:25,duration_seconds:24,active_seconds:24,
          stop_reason:"auto_end",measurement_complete:true,restore_confirmed_by_engine:true,
          cadence_assessable:true,transport_clean:true,participants:1,shared_sequence_count:0,
          observed_sequence_count:2,max_shared_send_offset_ms:null,
          devices:{a:{captured:2,max_gap_ms:40,p95_gap_ms:40,wire_values_complete:true,
          frames:[],renewals:[],counters:{},window_timing:{start_gap_ms:100,end_gap_ms:23860,max_gap_ms:23860}}}};
      });
      await studio.getByText(/Gesamtlaufzeit-Lücke 23860\.0 ms/).waitFor();
      await studio.getByText(/Gemeinsame Sequenzen 0 von 2/).waitFor();
      await page.evaluate(()=>{
        const el=document.querySelector("lightcadence-panel");
        const old=structuredClone(el.studioResult);
        delete old.devices.a.window_timing;
        el.studioResult=old;
      });
      await studio.getByText(/Gesamtlaufzeit-Lücke nicht erfasst/).waitFor();
      await page.close();
    }
  });
  await test("native primary starts at overview, navigates focused views and opens optional simulation only explicitly",async()=>{
    for(const viewport of [{width:1280,height:850},{width:820,height:900},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      const pageErrors=[];page.on("pageerror",e=>pageErrors.push(e.message));
      await page.goto(origin);
      await page.evaluate(async()=>{
        await customElements.whenDefined("lightcadence-ha-panel");
        document.querySelector("lightcadence-panel")?.remove();
        window.focusCalls=[];window.focusNativeTargets={};window.focusStarts=[];
        const el=document.createElement("lightcadence-ha-panel");
        const lamp={id:"a",name:"Reference A",entity_id:"light.a",available:true,area_id:"living",area_name:"Wohnzimmer",transport:{kind:"chroma_v2",interval_seconds:.1,ct_min_kelvin:1700,ct_max_kelvin:6500}};
        const other={...lamp,id:"b",name:"Reference B",entity_id:"light.b",area_id:"bedroom",area_name:"Schlafzimmer",observation:{source:"ha_cache",status:"cached_rgb",power:true,rgb:[32,64,128],brightness:102}};
        const missing={id:"t",name:"Tresen",entity_id:"light.tresen",available:true,area_id:"living",area_name:"Wohnzimmer",platform:"tuya_local"};
        const s={schema_version:1,instance_id:"focused",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a","b"],sessions:[],targets:{},library:{revision:1,zones:[{id:"zone",name:"Wohnzimmer",revision:1,devices:["a"]}],scenes:[{id:"scene",name:"Sofalicht",revision:1,zone_id:"zone",effect:{kind:"static",period_seconds:4,brightness:.5,color:[1,.5,0],width:.25},stop_policy:"restore"}],floorplans:[],calibrations:[],persistent:true,fault:false},calibration_bindings:{a:{model:"color4",firmware:"synthetic",transport:"chroma_v2"},b:{model:"color4",firmware:"synthetic",transport:"chroma_v2"}}};
        window.focusLampA=lamp;
        window.focusState=s;window.focusStartUncertain=false;window.focusStartRefusal=null;window.focusStopPending=false;window.focusManualResult="confirmed";window.focusCatalogMode="normal";
        el.hass={callWS:async msg=>{
          window.focusCalls.push(structuredClone(msg));
          if(msg.workspace==="simulation")throw new Error("No simulation configured");
          if(msg.type==="lightcadence/catalog"){
            const lights=window.focusCatalogMode==="missing"?[lamp]:window.focusCatalogMode==="rebound"?[lamp,{...other,entity_id:"light.b_rebound"}]:window.focusCatalogMode==="ct"?[lamp,{...other,observation:{source:"ha_cache",status:"cached_kelvin",power:true,kelvin:3000,brightness:102}}]:[lamp,other];
            // Exercise the previously deployed real HA projection, not an
            // accidentally enriched synthetic spatial list.
            return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:structuredClone(lights),spatial_lights:structuredClone([lamp,other,missing].map(({transport,...row})=>row))};
          }
          if(["manual_set","manual_off","manual_on","manual_brightness"].includes(msg.payload?.op)){
            window.focusStarts.push({id:msg.payload.device_id,op:msg.payload.op,at:performance.now()});
            const reply=structuredClone(s);
            if(window.focusManualHold===true||window.focusManualHold===msg.payload.device_id)
              await new Promise(resolve=>window.focusManualRelease=resolve);
            if(window.focusManualResult==="wrong-instance")
              return {...reply,instance_id:"unexpected-engine",manual_result:"confirmed"};
            if(window.focusManualResult==="uncertain")throw {code:"engine_error"};
            const p=msg.payload;
            if(p.recheck_only){
              const native=window.focusNativeTargets[p.device_id]??{rgb:[32,64,128],power:true,brightness_pct:40};
              const toLinear=v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;};
              const rgb=native.kelvin?[1,1,1]:native.rgb.map(toLinear);
              // Read only: use a device-side fixture observation, not the resend target.
              const observation={device_id:p.device_id,state:{power:native.power??true,kelvin:native.kelvin??null,target:{red:rgb[0],green:rgb[1],blue:rgb[2],brightness:(native.brightness_pct??40)/100}}};
              return {...reply,manual_recheck:{request_id:p.request_id,device_id:p.device_id,matches:false,observation}};
            }
            if(window.focusManualResult==="confirmed"&&p.op==="manual_set")window.focusNativeTargets[p.device_id]=structuredClone(p.state);
            if(window.focusManualResult==="confirmed"&&p.op==="manual_brightness"){
              const native=window.focusNativeTargets[p.device_id]??{rgb:[32,64,128],power:true};
              const toLinear=v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;};
              const rgb=native.kelvin?[1,1,1]:native.rgb.map(toLinear);
              window.focusNativeTargets[p.device_id]={...native,power:true,brightness_pct:p.brightness_pct};
              return {...reply,manual_result:"confirmed",manual_observation:{device_id:p.device_id,state:{power:true,kelvin:native.kelvin??null,target:{red:rgb[0],green:rgb[1],blue:rgb[2],brightness:p.brightness_pct/100}}}};
            }
            return {...reply,manual_result:window.focusManualResult};
          }
          if(msg.payload?.op==="start"){const p=msg.payload;s.sessions=[{id:"editor-show",zone_id:p.zone_id,phase:"running",revision:1,generation:1,devices:p.devices,effect:p.effect}];}
          if(msg.payload?.op==="calibration_start"){const p=msg.payload;const toLinear=v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;};s.sessions=[{id:"comparison",zone_id:"Calibration comparison",phase:"running",revision:1,generation:1,devices:p.devices,effect:{kind:"static"},comparison:{reference:p.reference,targets:Object.fromEntries(Object.entries(p.targets).map(([id,t])=>[id,{red:toLinear(t.rgb[0]),green:toLinear(t.rgb[1]),blue:toLinear(t.rgb[2]),brightness:t.brightness}]))}}];s.transport_status=Object.fromEntries(p.devices.map(id=>[id,{session_id:"comparison",generation:1,outcome:"submitted_unverified"}]));}
          if(msg.payload?.op==="scene_start"){const p=msg.payload;if(window.focusStartUncertain)throw {code:"engine_error"};if(window.focusStartRefusal==="known")throw {code:"admission_refused",message:JSON.stringify({admission_failures:[{participant:0,phase:"state_read",reason:"native_quota_rejected"}]})};if(window.focusStartRefusal==="malformed")throw {code:"admission_refused",message:JSON.stringify({admission_failures:[{participant:99,phase:"state_read",reason:"native_quota_rejected"}]})};if(window.focusStartRefusal==="conflict")throw {code:"device_conflict"};const scene=s.library.scenes.find(r=>r.id===p.scene_id);s.sessions=[{id:"played",zone_id:scene.zone_id,phase:"running",revision:1,generation:1,devices:p.devices,effect:scene.effect,scene_origin:{scene_id:scene.id,scene_revision:scene.revision,scene_name:scene.name}}];}
          if(msg.payload?.op==="stop")s.sessions=s.sessions.map(row=>row.id===msg.payload.session_id?{...row,revision:row.revision+1,phase:window.focusStopPending?"stopping":"stopped"}:row);
          return structuredClone(s);
        }};
        document.body.append(el);
      });
      const main=page.locator("lightcadence-ha-panel");
      // A prior success message can remain visible during the per-lamp cooldown.
      // Wait for this gesture's actual WS submission before checking its result.
      const waitForWrites=async count=>{
        await page.waitForFunction(n=>window.focusCalls.filter(x=>x.payload).length>=n,count);
        await main.evaluate(el=>el.updateComplete);
        assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),count);
      };
      await main.getByText("Verbunden",{exact:true}).waitFor();
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).waitFor();
      await main.getByRole("heading",{name:"Dein Licht im Überblick"}).waitFor();
      assert.equal(await main.locator("section[aria-labelledby=setup]").isVisible(),false);
      const nav=main.getByRole("navigation",{name:"Funktionsbereiche"});
      assert.equal(await main.locator(".home-summary .light-card").count(),0);
      await main.locator(".home-summary").getByRole("button",{name:"Wohnzimmer",exact:false}).click();
      assert.equal(await main.locator(".home-summary .light-card").count(),2);
      await main.locator(".home-summary").getByText("Tresen",{exact:true}).waitFor();
      await main.locator(".home-summary").getByText("Noch nicht in LightCadence aufgenommen",{exact:true}).waitFor();
      await main.locator(".home-summary").getByRole("button",{name:"Geräteübersicht",exact:true}).click();
      await main.locator(".device-page").getByText("Tresen",{exact:true}).waitFor();
      assert.equal(await main.locator(".home-summary").count(),0);
      assert.equal(await nav.getByRole("button",{name:"Geräte verwalten",exact:false}).getAttribute("aria-current"),"page");
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      await nav.getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
      const sceneCard=main.locator(".home-summary .scene-card");
      // A blocked saved scene explains its state without preventing a
      // read-only inspection. No command is emitted on either navigation.
      await page.evaluate(()=>window.focusState.sessions=[{id:"other",zone_id:"Andere Show",phase:"running",revision:1,devices:["a"],effect:{kind:"static"}}]);
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await sceneCard.getByText(/bereits zu einer aktiven Wiedergabe/).waitFor();
      assert.equal(await sceneCard.getByRole("button",{name:"Einschalten: Sofalicht",exact:true}).isDisabled(),true);
      await sceneCard.getByRole("button",{name:"Details ansehen",exact:true}).click();
      const play=main.locator("#play");
      await page.evaluate(()=>window.focusState.sessions=[]);
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await play.getByRole("heading",{name:"Sofalicht",exact:true}).waitFor();
      assert.equal(await main.locator("section[aria-labelledby=setup]").isVisible(),false);
      await play.getByText("Ursprüngliches Licht wiederherstellen",{exact:true}).waitFor();
      await play.getByText("Reference A",{exact:true}).waitFor();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),0);
      // A stale saved selection cannot silently play a modified scene.
      await page.evaluate(()=>window.focusState.library.revision++);
      await play.getByText("Die gespeicherte Lichtstimmung hat sich geändert. Bitte erneut auswählen.",{exact:true}).waitFor();
      assert.equal(await play.getByRole("button",{name:"Lichtstimmung einschalten"}).isDisabled(),true);
      await play.getByRole("button",{name:"Zurück zur Auswahl"}).click();
      await sceneCard.getByRole("button",{name:"Details ansehen",exact:true}).click();
      await page.evaluate(()=>window.focusState.sessions=[{id:"other",zone_id:"Andere Show",phase:"running",revision:1,devices:["a"],effect:{kind:"static"}}]);
      await play.getByText("Mindestens eine Leuchte gehört bereits zu einer aktiven Wiedergabe. Beende diese zuerst.",{exact:true}).waitFor();
      assert.equal(await play.getByRole("button",{name:"Lichtstimmung einschalten"}).isDisabled(),true);
      await page.evaluate(()=>{window.focusState.sessions=[];window.focusStartRefusal="known";});
      await play.getByRole("button",{name:"Lichtstimmung einschalten"}).click();
      const refusal=play.locator(".scene-refusal");
      await refusal.getByText("Lichtstimmung konnte nicht gestartet werden.").waitFor();
      await refusal.getByText(/Reference A.*Quota-Überschreitung/).waitFor();
      assert.equal(await play.getByRole("button",{name:"Gleiche Anfrage prüfen"}).count(),0);
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="scene_start").length),1);
      await refusal.getByRole("button",{name:"Gerätestatus aktualisieren"}).click();
      await page.evaluate(()=>window.focusStartRefusal="malformed");
      await play.getByRole("button",{name:"Lichtstimmung einschalten"}).click();
      await play.getByRole("button",{name:"Gleiche Anfrage prüfen",exact:true}).waitFor();
      await play.getByRole("button",{name:"Zurück zur Auswahl"}).click();
      await main.getByRole("button",{name:"Offene Lichtstimmungsanfrage prüfen"}).click();
      await page.evaluate(()=>window.focusStartRefusal="conflict");
      await play.getByRole("button",{name:"Gleiche Anfrage prüfen",exact:true}).click();
      await main.locator(".toolbar").getByText(/bereits belegt/).waitFor();
      await play.getByRole("button",{name:"Gleiche Anfrage prüfen",exact:true}).waitFor();
      await page.evaluate(()=>window.focusStartRefusal=null);
      await play.getByRole("button",{name:"Gleiche Anfrage prüfen",exact:true}).click();
      await main.getByRole("heading",{name:"Aktive Wiedergaben · 1",exact:true}).waitFor();
      const starts=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="scene_start").map(x=>x.payload));
      assert.equal(starts.length,4);assert.notEqual(starts[0].request_id,starts[1].request_id);assert.deepEqual(starts[1],starts[2]);assert.deepEqual(starts[2],starts[3]);assert.equal(starts[0].scene_id,"scene");
      assert.deepEqual(starts[0].devices,["a"]);assert.equal(starts[0].library_revision,2);assert.equal(starts[0].effect,undefined);
      await nav.getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
      await sceneCard.getByText("Läuft",{exact:true}).waitFor();
      assert.equal(await sceneCard.getByRole("button",{name:"Einschalten: Sofalicht",exact:true}).count(),0);
      await page.evaluate(()=>window.focusStopPending=true);
      await sceneCard.getByRole("button",{name:"Lichtstimmung beenden: Sofalicht",exact:true}).click();
      await main.getByText("Beenden noch nicht abgeschlossen. Prüfe die Leuchten und versuche das Beenden erneut.",{exact:true}).waitFor();
      await sceneCard.getByText("Beenden ausstehend",{exact:true}).waitFor();
      await page.evaluate(()=>window.focusStopPending=false);
      await sceneCard.getByRole("button",{name:"Lichtstimmung beenden: Sofalicht",exact:true}).click();
      await nav.getByRole("button",{name:"Aktive Wiedergaben",exact:true}).click();
      await main.getByText("Wiedergabe beendet. Das gewählte Verhalten beim Beenden ist abgeschlossen (keine optische Bestätigung).",{exact:true}).waitFor();
      await main.getByRole("heading",{name:"Aktive Wiedergaben · 0",exact:true}).waitFor();
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      await nav.getByRole("button",{name:"Räume",exact:true}).click();
      await main.locator(".home-summary").getByRole("button",{name:"Wohnzimmer",exact:false}).click();
      await main.locator(".home-summary").getByRole("button",{name:"Licht einstellen",exact:true}).click();
      assert.equal(await main.getByLabel("Leuchte",{exact:true}).inputValue(),"a");
      // Selecting a lamp is read-only. Changing the colour is now an explicit light command.
      assert.equal(await main.getByLabel("Leuchtenfarbe",{exact:true}).inputValue(),"#ffffff");
      await main.getByLabel("Leuchte",{exact:true}).selectOption("b");
      assert.equal(await main.getByLabel("Leuchtenfarbe",{exact:true}).inputValue(),"#204080");
      assert.equal(await main.getByLabel("Leuchtenhelligkeit (%)",{exact:true}).inputValue(),"40");
      await main.getByLabel("Leuchte",{exact:true}).selectOption("a");
      assert.equal(await main.getByLabel("Leuchtenfarbe",{exact:true}).inputValue(),"#ffffff");
      assert.equal(await main.getByLabel("Leuchtenhelligkeit (%)",{exact:true}).inputValue(),"50");
      await main.getByRole("button",{name:"Weißlicht",exact:true}).click();
      assert.equal(await main.getByLabel("Farbtemperatur (K)").isVisible(),false);
      assert.equal(await main.getByRole("button",{name:"Weißlicht anwenden",exact:true}).count(),0);
      assert.equal(await main.locator("section[aria-labelledby=library]").isVisible(),false);
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).map(x=>x.payload.op)),["scene_start","scene_start","scene_start","scene_start","stop","stop"]);
      await main.getByRole("button",{name:"Warmweiß",exact:true}).click();
      await waitForWrites(7);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.find(x=>x.payload?.op==="manual_set").payload.state),{power:true,kelvin:2700,brightness_pct:50});
      await page.evaluate(()=>window.focusManualResult="unconfirmed");
      await main.getByLabel("Weißlichtregler",{exact:true}).evaluate(el=>{el.value="2800";el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));});
      await waitForWrites(8);
      await main.getByRole("status").filter({hasText:"Gerätezustand nicht bestätigt. Prüfe die Leuchte vor einer neuen Änderung."}).waitFor();
      // Even a delivered but unconfirmed write must not permit an overlapping show.
      const editor=main.locator("section[aria-labelledby=setup]");
      await openExpert(main);
      await nav.getByRole("button",{name:"Effekte und Shows",exact:false}).click();
      await editor.getByLabel("Gruppenname",{exact:true}).fill("Geplante Show");
      await editor.locator("label.lamp").filter({hasText:"Reference A"}).getByRole("checkbox").check();
      await editor.locator("label.lamp").filter({hasText:"Reference B"}).getByRole("checkbox").check();
      assert.equal(await editor.getByRole("button",{name:"Lichtshow starten",exact:true}).isDisabled(),true);
      await editor.getByText("Offene Lichtänderung zuerst prüfen.",{exact:true}).waitFor();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="start").length),0);
      await page.evaluate(()=>window.focusCatalogMode="missing");
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await editor.getByText("Teilnehmer fehlen oder ihre Zuordnung hat sich geändert. Auswahl ausdrücklich prüfen und bestätigen.",{exact:true}).waitFor();
      assert.equal(await editor.getByRole("button",{name:"Lichtshow starten",exact:true}).isDisabled(),true);
      await editor.getByRole("button",{name:"Aus Auswahl entfernen: b",exact:true}).click();
      await editor.getByRole("button",{name:"Aktuelle Teilnehmer ausdrücklich bestätigen",exact:true}).click();
      assert.equal(await editor.getByRole("button",{name:"Lichtshow starten",exact:true}).isDisabled(),true);
      await main.getByRole("button",{name:"Offene Lichtänderung prüfen",exact:true}).click();
      await main.getByRole("button",{name:"Anfrage verwerfen",exact:true}).click();
      await openExpert(main);
      await nav.getByRole("button",{name:"Effekte und Shows",exact:false}).click();
      await editor.getByRole("button",{name:"Lichtshow starten",exact:true}).click();
      await main.getByRole("button",{name:"Beenden: Geplante Show",exact:true}).click();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="start").map(x=>x.payload.devices)),[["a"]]);
      await page.evaluate(()=>{window.focusCatalogMode="normal";window.focusManualResult="uncertain";});
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await nav.getByRole("button",{name:"Licht steuern",exact:false}).click();
      // A show invalidates the historical target. Returning to the same
      // binding with unknown native state retains the chosen white editor,
      // but does not restore the stale target or send a device command.
      await page.waitForFunction(()=>document.querySelector("lightcadence-ha-panel").manualDirectReady);
      assert.equal(await main.getByRole("button",{name:"Weißlicht",exact:true}).getAttribute("aria-pressed"),"true");
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),10);
      await main.getByRole("button",{name:"Warmweiß",exact:true}).click();
      await main.getByRole("button",{name:"Lichtzustand neu lesen",exact:true}).waitFor();
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      await main.getByRole("button",{name:"Offene Lichtänderung prüfen",exact:true}).click();
      assert.equal(await main.getByRole("button",{name:"Anfrage verwerfen",exact:true}).isDisabled(),false);
      await page.evaluate(()=>window.focusManualResult="confirmed");
      await main.getByRole("button",{name:"Lichtzustand neu lesen",exact:true}).click();
      await waitForWrites(12);
      await main.getByRole("status").filter({hasText:"Aktueller Lichtzustand gelesen"}).waitFor();
      const manualRequests=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="manual_set").map(x=>x.payload));
      assert.equal(manualRequests.length,4);assert.deepEqual({...manualRequests[2],recheck_only:true},manualRequests[3]);
      if(!await nav.locator("details.expert-nav").evaluate(el=>el.open))await nav.getByText("Gestalten, einrichten & Diagnose",{exact:true}).click();
      await openExpert(main);
      await nav.getByRole("button",{name:"Kalibrierung",exact:false}).click();
      await main.getByRole("heading",{name:"Farben und Weißlicht abstimmen"}).waitFor();
      await main.getByLabel("Referenzleuchte",{exact:true}).selectOption("a");
      assert.equal(await main.getByRole("button",{name:"Vergleich starten",exact:true}).isDisabled(),true);
      await main.getByText("Wähle zwei Leuchten aus.",{exact:true}).waitFor();
      const cal=main.locator("lightcadence-calibration");
      await cal.getByLabel("Vergleichsleuchte",{exact:true}).selectOption("b");
      assert.equal(await cal.getByRole("button",{name:"Kalibrierungsprofil speichern / aktivieren"}).isDisabled(),true);
      await cal.getByRole("button",{name:"Warmes Licht",exact:true}).click();
      await cal.getByText("Vorbereitet: Warmes Licht.",{exact:false}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).map(x=>x.payload.op)),["scene_start","scene_start","scene_start","scene_start","stop","stop","manual_set","manual_set","start","stop","manual_set","manual_set"]);
      assert.equal(await cal.getByRole("button",{name:"Farbpunkt festhalten"}).isDisabled(),true);
      await cal.getByRole("button",{name:"Vergleich starten",exact:true}).click();
      await cal.getByText("Ausgabe gesendet – beide Leuchten visuell prüfen, erst dann Messpunkt festhalten.",{exact:true}).waitFor();
      assert.equal(await cal.getByRole("button",{name:"Helligkeitspunkt festhalten"}).isDisabled(),true);
      await cal.getByRole("button",{name:"Farbpunkt festhalten"}).click();
      assert.equal(await cal.getByRole("button",{name:"Kalibrierungsprofil speichern / aktivieren"}).isDisabled(),true);
      // Simulate the original snapshot after a cooperating manual takeover.
      await page.evaluate(()=>{const row=window.focusState.sessions.find(s=>s.id==="comparison");const detached=window.innerWidth<500?"a":"b";row.devices=row.devices.filter(d=>d!==detached);row.detached=[detached];row.revision++;delete row.comparison.targets[detached];});
      await cal.getByText("Eine Leuchte wurde manuell übernommen.",{exact:false}).waitFor();
      assert.equal(await cal.getByRole("button",{name:"Vergleich starten",exact:true}).isDisabled(),true);
      assert.equal(await cal.getByRole("button",{name:"Farbpunkt festhalten"}).isDisabled(),true);
      assert.equal(await cal.getByRole("button",{name:"Kalibrierungsprofil speichern / aktivieren"}).isDisabled(),true);
      await page.evaluate(()=>window.focusStopPending=true);
      await cal.getByRole("button",{name:"Vergleich beenden und Licht wiederherstellen"}).click();
      await cal.getByRole("button",{name:"Wiederherstellung erneut prüfen"}).waitFor();
      assert.equal(await cal.getByRole("button",{name:"Kalibrierungsprofil speichern / aktivieren"}).isDisabled(),true);
      await page.evaluate(()=>window.focusStopPending=false);
      await cal.getByRole("button",{name:"Wiederherstellung erneut prüfen"}).click();
      await cal.getByRole("button",{name:"Vergleich starten",exact:true}).waitFor();
      assert.equal(await cal.getByLabel("Vergleichsleuchte",{exact:true}).isDisabled(),true);
      assert.equal(await cal.getByRole("button",{name:"Kalibrierungsprofil speichern / aktivieren"}).isDisabled(),false);
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-2).map(x=>x.payload.op)),["stop","stop"]);
      assert.equal(await main.locator("section[aria-labelledby=manual]").isVisible(),false);
      if(!await nav.locator("details.expert-nav").evaluate(el=>el.open))await nav.getByText("Gestalten, einrichten & Diagnose",{exact:true}).click();
      await openExpert(main);
      await nav.getByRole("button",{name:"Grundriss",exact:false}).click();
      assert.equal(await page.evaluate(()=>window.focusCalls.some(x=>x.workspace==="simulation")),false);
      await main.getByRole("button",{name:"Optionale virtuelle Vorschau"}).click();
      await main.locator("lightcadence-simulation-panel").getByText("Disconnected",{exact:true}).waitFor();
      assert.equal(await main.locator("section[aria-labelledby=manual]").isVisible(),false);
      await main.getByRole("button",{name:"Zurück zum Grundriss"}).click();
      assert.equal(await main.locator("#simulation").isVisible(),false);
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).map(x=>x.payload.op)),["scene_start","scene_start","scene_start","scene_start","stop","stop","manual_set","manual_set","start","stop","manual_set","manual_set","calibration_start","stop","stop"]);
      await openExpert(main);
      await nav.getByRole("button",{name:"Effekte und Shows",exact:false}).click();
      await editor.getByLabel("Gruppenname",{exact:true}).fill("Identitätsprüfung");
      await editor.locator("label.lamp").filter({hasText:"Reference A"}).getByRole("checkbox").check();
      await editor.locator("label.lamp").filter({hasText:"Reference B"}).getByRole("checkbox").check();
      await page.evaluate(()=>window.focusCatalogMode="rebound");
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await editor.getByText("Teilnehmer fehlen oder ihre Zuordnung hat sich geändert. Auswahl ausdrücklich prüfen und bestätigen.",{exact:true}).waitFor();
      assert.equal(await editor.getByRole("button",{name:"Lichtshow starten",exact:true}).isDisabled(),true);
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="start").length),1);
      await page.evaluate(()=>window.focusCatalogMode="normal");
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await editor.getByText("light.b · Available",{exact:false}).waitFor();
      await editor.getByRole("button",{name:"Aktuelle Teilnehmer ausdrücklich bestätigen",exact:true}).click();
      await nav.getByRole("button",{name:"Licht steuern",exact:false}).click();
      await page.evaluate(()=>window.focusManualResult="uncertain");
      await main.getByRole("button",{name:"Ausschalten",exact:true}).click();
      await main.getByRole("button",{name:"Lichtzustand neu lesen",exact:true}).waitFor();
      await page.evaluate(()=>{window.focusState.instance_id="new-engine";window.focusState.sessions=[];window.focusState.recovery_required=[];});
      await main.getByText("Die Anfrage gehört zu einer früheren Engine.",{exact:false}).waitFor();
      assert.equal(await main.getByRole("button",{name:"Lichtzustand neu lesen",exact:true}).isDisabled(),true);
      await openExpert(main);
      await nav.getByRole("button",{name:"Effekte und Shows",exact:false}).click();
      assert.equal(await editor.getByRole("button",{name:"Lichtshow starten",exact:true}).isDisabled(),true);
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="start").length),1);
      await main.getByRole("button",{name:"Offene Lichtänderung prüfen",exact:true}).click();
      await main.getByRole("button",{name:"Anfrage verwerfen",exact:true}).click();
      await openExpert(main);
      await nav.getByRole("button",{name:"Effekte und Shows",exact:false}).click();
      assert.equal(await editor.getByRole("button",{name:"Lichtshow starten",exact:true}).isDisabled(),true);
      await editor.getByRole("button",{name:"Aktuelle Teilnehmer ausdrücklich bestätigen",exact:true}).click();
      await editor.getByRole("button",{name:"Lichtshow starten",exact:true}).click();
      await main.getByRole("button",{name:"Beenden: Identitätsprüfung",exact:true}).click();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="start").map(x=>x.payload.devices)),[["a"],["a","b"]]);
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="manual_off").length),1);
      await page.evaluate(()=>window.focusManualResult="confirmed");
      // Start on the real overview: all lamps are already visible; selection is read-only.
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      await main.getByRole("button",{name:/Alle Leuchten/}).click();
      const before=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length);
      await main.locator(".light-card").filter({hasText:"Reference B"}).getByRole("button",{name:"Licht einstellen"}).click();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),before);
      await main.getByRole("button",{name:"Blau",exact:true}).click();
      await waitForWrites(before+1);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      const direct=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload);
      assert.equal(direct.device_id,"b");assert.equal(direct.instance_id,"new-engine");
      assert.deepEqual(direct.state,{power:true,rgb:[64,128,255],brightness_pct:40});
      assert.equal(direct.expected_entity_id,"light.b");assert.equal(direct.require_unleased,true);
      assert.equal(await main.getByRole("button",{name:"Farbe anwenden",exact:true}).count(),0);
      await main.getByLabel("Leuchtenfarbe",{exact:true}).fill("#22aa44");
      await waitForWrites(before+2);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.state),{power:true,rgb:[34,170,68],brightness_pct:40});
      const wheel=main.locator(".manual-wheel");
      await wheel.click({position:{x:100,y:20}});
      await waitForWrites(before+3);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      const wheelTarget=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.state.rgb);
      assert.equal(wheelTarget.length,3);assert.notDeepEqual(wheelTarget,[34,170,68]);
      // Three independent gestures, each with a prompt reply. Allow slight clock quantisation.
      const gestureStarts=await page.evaluate(()=>window.focusStarts.filter(r=>r.id==="b"&&r.op==="manual_set").slice(-3));
      assert.equal(gestureStarts.length,3);
      assert.ok(gestureStarts.slice(1).every((r,i)=>r.at-gestureStarts[i].at>=195),JSON.stringify(gestureStarts));
      await page.evaluate(()=>window.focusManualResult="unconfirmed");
      await main.getByLabel("Leuchtenhelligkeit (%)",{exact:true}).evaluate(el=>{el.value="60";el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));});
      await waitForWrites(before+4);
      await main.getByRole("button",{name:"Lichtzustand neu lesen",exact:true}).waitFor();
      assert.equal(await main.getByLabel("Leuchtenfarbe",{exact:true}).isDisabled(),true);
      assert.equal(await main.getByRole("group",{name:"Direkte Farbauswahl"}).count(),0);
      const last=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload);
      assert.equal(last.op,"manual_brightness");assert.equal(last.device_id,"b");
      assert.equal(last.brightness_pct,60);assert.equal("state" in last,false);
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),before+4);
      await page.evaluate(()=>window.focusManualResult="confirmed");
      await main.getByRole("button",{name:"Lichtzustand neu lesen",exact:true}).click();
      await waitForWrites(before+5);
      await main.getByRole("status").filter({hasText:"Aktueller Lichtzustand gelesen"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).at(-1).payload),{...last,recheck_only:true});
      assert.deepEqual(await page.evaluate(()=>window.focusNativeTargets.b.rgb),wheelTarget);
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      await main.getByRole("button",{name:"Ausschalten: Reference B",exact:true}).click();
      await waitForWrites(before+6);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.op),"manual_off");
      assert.equal(await main.locator(".home-summary").isVisible(),true);
      await main.getByRole("button",{name:"Einschalten: Reference B",exact:true}).click();
      await waitForWrites(before+7);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.op),"manual_on");
      assert.equal(await main.locator(".home-summary").isVisible(),true);
      const scenesBefore=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="scene_start").length);
      await nav.getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
      await main.getByRole("button",{name:"Einschalten: Sofalicht",exact:true}).click();
      await main.getByRole("heading",{name:"Aktive Wiedergaben · 1",exact:true}).waitFor();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="scene_start").length),scenesBefore+1);
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      await nav.getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
      await sceneCard.getByText("Läuft",{exact:true}).waitFor();
      assert.equal(await sceneCard.getByRole("button",{name:"Einschalten: Sofalicht",exact:true}).count(),0);
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="scene_start").length),scenesBefore+1);
      await sceneCard.getByRole("button",{name:"Lichtstimmung beenden: Sofalicht",exact:true}).click();
      await nav.getByRole("button",{name:"Räume",exact:true}).click();
      await main.getByRole("button",{name:/Alle Leuchten/}).click();
      const group=main.getByRole("region",{name:"Leuchten gemeinsam steuern"});
      const groupBefore=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length);
      await main.getByLabel("Gemeinsam steuern: Reference A",{exact:true}).check();
      await main.getByLabel("Gemeinsam steuern: Reference B",{exact:true}).check();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),groupBefore);
      await group.getByRole("button",{name:"Weißlicht",exact:true}).click();
      await group.getByRole("button",{name:"Farbe",exact:true}).click();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),groupBefore);
      await group.getByRole("button",{name:"Gruppe: Blau",exact:true}).click();
      await main.getByRole("region",{name:"Live-Lichtregie"}).waitFor();
      const groupStart=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload);
      assert.equal(groupStart.op,"start");assert.deepEqual(groupStart.devices,["a","b"]);
      assert.equal(groupStart.stop_policy,"restore");assert.equal(groupStart.effect.brightness,.5);
      assert.deepEqual(groupStart.effect.color,[0,0,1]);
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),groupBefore+1);
      await main.getByRole("button",{name:"Beenden: Gemeinsames Licht",exact:true}).click();
      await main.getByRole("heading",{name:"Aktive Wiedergaben · 0",exact:true}).waitFor();
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      const search=main.getByLabel("Leuchten in der Übersicht suchen");
      const quickBefore=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length);
      await search.fill("Reference B");
      assert.equal(await main.locator(".home-summary .light-card").count(),1);
      const dim=main.getByLabel("Helligkeit: Reference B",{exact:true});
      await page.evaluate(()=>window.focusManualHold=true);
      await dim.evaluate(el=>{el.value="71";el.dispatchEvent(new Event("input",{bubbles:true}));});
      await page.waitForFunction(n=>window.focusCalls.filter(x=>x.payload).length===n+1,quickBefore);
      assert.equal(await dim.isDisabled(),false);
      await dim.evaluate(el=>{el.value="72";el.dispatchEvent(new Event("input",{bubbles:true}));el.value="73";el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));});
      assert.equal(await dim.evaluate(el=>el.parentElement.querySelector("output").value),"73%");
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),quickBefore+1);
      await page.evaluate(()=>{window.focusManualHold=false;window.focusManualRelease();});
      await page.waitForFunction(n=>window.focusCalls.filter(x=>x.payload).length===n+2,quickBefore);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),quickBefore+2);
      const quick=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload);
      assert.equal(quick.op,"manual_brightness");assert.equal(quick.device_id,"b");assert.equal(quick.brightness_pct,73);
      assert.deepEqual(await page.evaluate(()=>window.focusNativeTargets.b.rgb),wheelTarget);
      assert.equal(await main.locator(".home-summary").isVisible(),true);
      await main.locator(".light-card").filter({hasText:"Reference B"}).locator(".lamp-advanced > summary").click();
      const colour=main.getByLabel("Farbe: Reference B",{exact:true});
      // Wait for the previous command to release the real control, then
      // complete exactly one native color-change gesture without Playwright
      // attempting to refill while the command intentionally disables it.
      try{await main.locator('input[aria-label="Farbe: Reference B"]:enabled').waitFor({timeout:5000});}
      catch(error){
        const diagnostic=await main.evaluate(async el=>{let renderError;try{await el.updateComplete;}catch(e){renderError=String(e);}const card=[...el.shadowRoot.querySelectorAll(".light-card")].find(x=>x.textContent.includes("Reference B"));
          return {renderError,block:card?.dataset.controlBlock,colourDisabled:card?.querySelector('input[type="color"]')?.disabled,brightnessDisabled:card?.querySelector('input[type="range"]')?.disabled,
            busy:el.busy,online:el.online,pendingManual:el.pendingManual?.op,pendingStart:el.pendingStart?.op,status:el.status,instance:el.snapshot?.instance_id,
            sessions:el.snapshot?.sessions?.map(s=>({phase:s.phase,devices:s.devices})),epoch:el.epoch,refreshing:el.refreshing};});
        throw Error("Inline colour did not unlock: "+JSON.stringify(diagnostic),{cause:error});
      }
      await colour.evaluate(el=>{if(el.disabled)throw Error("colour still locked");el.value="#ff6600";el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));});
      await waitForWrites(quickBefore+3);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      const directColour=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload);
      assert.deepEqual(directColour.state,{power:true,rgb:[255,102,0],brightness_pct:73});
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),quickBefore+3);
      await main.getByRole("button",{name:"Farbkreis: Reference B",exact:true}).click();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),quickBefore+3);
      await main.getByLabel("Reference B: Farbton",{exact:true}).evaluate(el=>{el.value="120";el.dispatchEvent(new Event("change",{bubbles:true}));});
      await waitForWrites(quickBefore+4);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.state),{power:true,rgb:[0,255,0],brightness_pct:73});
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),quickBefore+4);
      assert.equal(await main.locator(".home-summary").isVisible(),true);
      await main.getByRole("button",{name:"Suche zurücksetzen",exact:true}).click();
      assert.equal(await main.locator(".home-summary .light-card").count(),3);
      assert.equal(await main.getByLabel("Helligkeit: Reference A",{exact:true}).count(),1);
      assert.equal(await main.getByLabel("Helligkeit: Tresen",{exact:true}).count(),0);
      assert.equal(await main.getByLabel("Farbe: Reference A",{exact:true}).count(),1);
      assert.equal(await main.getByLabel("Farbe: Tresen",{exact:true}).count(),0);
      // A catalog update changes the observed mode, not the available controls.
      // Both controls remain mounted and the CT slider still streams.
      await page.evaluate(()=>window.focusCatalogMode="ct");
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      const ct=main.getByLabel("Weißlicht: Reference B",{exact:true});
      await ct.waitFor();
      assert.equal(await ct.inputValue(),"3000");
      assert.equal(await main.getByLabel("Farbe: Reference B",{exact:true}).count(),1);
      const ctBefore=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length);
      await page.evaluate(()=>window.focusManualHold=true);
      await ct.evaluate(el=>{el.value="3400";el.dispatchEvent(new Event("input",{bubbles:true}));});
      await page.waitForFunction(n=>window.focusCalls.filter(x=>x.payload).length===n+1,ctBefore);
      assert.equal(await ct.isDisabled(),false);
      await ct.evaluate(el=>{el.value="3450";el.dispatchEvent(new Event("input",{bubbles:true}));el.value="3500";el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));});
      assert.equal(await ct.evaluate(el=>el.parentElement.querySelector("output").value),"Neutralweiß");
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),ctBefore+1);
      await page.evaluate(()=>{window.focusManualHold=false;window.focusManualRelease();});
      await page.waitForFunction(n=>window.focusCalls.filter(x=>x.payload).length===n+2,ctBefore);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.state),{power:true,kelvin:3500,brightness_pct:40});
      await main.locator('input[aria-label="Weißlicht: Reference B"]:enabled').waitFor();
      await ct.evaluate(el=>{el.value="3600";el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));});
      await waitForWrites(ctBefore+3);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.state),{power:true,kelvin:3600,brightness_pct:40});
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),ctBefore+3);
      await main.getByRole("button",{name:"Reference B: Tageslicht",exact:true}).click();
      await waitForWrites(ctBefore+4);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.state),{power:true,kelvin:5000,brightness_pct:40});
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),ctBefore+4);
      await main.evaluate(el=>el.updateComplete);
      // The first drag sample is sent before release; only the newest queued
      // sample survives while its first physical reply is outstanding.
      await main.locator(".light-card").filter({hasText:"Reference B"}).getByRole("button",{name:"Licht einstellen"}).click();
      await page.evaluate(()=>{window.focusManualHold=true;});
      const drag=main.getByLabel("Leuchtenhelligkeit (%)",{exact:true});
      const dragBefore=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="manual_brightness").length);
      await drag.evaluate(el=>{el.value="51";el.dispatchEvent(new Event("input",{bubbles:true}));});
      await page.waitForFunction(n=>window.focusCalls.filter(x=>x.payload?.op==="manual_brightness").length===n+1,dragBefore);
      assert.equal(await drag.isDisabled(),false);
      await drag.evaluate(el=>{for(const n of [52,53,54,67]){el.value=String(n);el.dispatchEvent(new Event("input",{bubbles:true}));}el.dispatchEvent(new Event("change",{bubbles:true}));});
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="manual_brightness").length),dragBefore+1);
      await page.evaluate(()=>{window.focusManualHold=false;window.focusManualRelease();});
      await page.waitForFunction(n=>window.focusCalls.filter(x=>x.payload?.op==="manual_brightness").length===n+2,dragBefore);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      const lastDrag=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload?.op==="manual_brightness").slice(-2).map(x=>x.payload.brightness_pct));
      assert.deepEqual(lastDrag,[51,67]);
      assert.deepEqual(await page.evaluate(()=>window.focusNativeTargets.b),{power:true,kelvin:5000,brightness_pct:67});
      await main.evaluate(el=>el.updateComplete);
      // Everyday controls remain visible even with CT or unknown power state.
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      const quickB=main.locator(".light-card").filter({hasText:"Reference B"});
      const quickA=main.locator(".light-card").filter({hasText:"Reference A"});
      const quickMissing=main.locator(".light-card").filter({hasText:"Tresen"});
      for(const card of [quickA,quickB]){const advanced=card.locator(".lamp-advanced");if(!await advanced.evaluate(el=>el.open))await advanced.locator("summary").click();}
      const modeBefore=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length);
      assert.equal(await quickMissing.getByRole("group",{name:"Direkte Farben: Tresen"}).count(),0);
      assert.equal(await quickMissing.getAttribute("data-enrolled"),"false");
      assert.equal(await quickB.getByLabel("Farbe: Reference B",{exact:true}).isVisible(),true);
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),modeBefore);
      await quickB.getByRole("button",{name:"Direkt Rot: Reference B",exact:true}).click();
      await waitForWrites(modeBefore+1);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.state),{power:true,rgb:[255,0,0],brightness_pct:67});
      assert.equal(await quickA.getByLabel("Farbe: Reference A",{exact:true}).isVisible(),true);
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),modeBefore+1);
      // Unknown cache state still offers explicit power without inventing a colour.
      await quickA.getByRole("button",{name:"Einschalten: Reference A",exact:true}).click();
      await waitForWrites(modeBefore+2);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.op),"manual_on");
      await quickA.getByRole("button",{name:"Direkt Blau: Reference A",exact:true}).click();
      await waitForWrites(modeBefore+3);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      const explicitCold=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload);
      assert.equal(explicitCold.device_id,"a");
      assert.deepEqual(explicitCold.state,{power:true,rgb:[0,0,255],brightness_pct:50});
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),modeBefore+3);
      // Changing mode must not replace the input or drop the last drag value.
      await main.locator('input[aria-label="Farbe: Reference B"]:enabled').waitFor();
      await page.evaluate(()=>window.focusManualHold=true);
      const stablePicker=quickB.getByLabel("Farbe: Reference B",{exact:true});
      await stablePicker.evaluate(el=>{window.stablePicker=el;el.value="#336699";el.dispatchEvent(new Event("input",{bubbles:true}));});
      await page.waitForFunction(n=>window.focusCalls.filter(x=>x.payload).length===n+4,modeBefore);
      assert.equal(await stablePicker.evaluate(el=>el===window.stablePicker&&!el.disabled),true);
      await stablePicker.evaluate(el=>{el.value="#224488";el.dispatchEvent(new Event("input",{bubbles:true}));el.value="#884422";el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));});
      await page.evaluate(()=>{window.focusManualHold=false;window.focusManualRelease();});
      await page.waitForFunction(n=>window.focusCalls.filter(x=>x.payload).length===n+5,modeBefore);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload.state.rgb),[136,68,34]);
      await quickB.getByRole("button",{name:"Ausschalten: Reference B",exact:true}).click();
      await waitForWrites(modeBefore+6);
      await quickB.getByRole("button",{name:"Einschalten: Reference B",exact:true}).click();
      await waitForWrites(modeBefore+7);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-2).map(x=>x.payload.op)),["manual_off","manual_on"]);
      assert.equal(await main.locator(".home-summary").isVisible(),true);
      // A new HA cached observation is not a new identity. An idle open
      // editor follows it without sending a command or needing reselection.
      await quickB.getByRole("button",{name:"Licht einstellen"}).click();
      const manualSection=main.locator("section[aria-labelledby=manual]");
      const externalBefore=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length);
      await page.evaluate(()=>{
        window.focusCatalogMode="normal";
        window.focusNativeTargets.b={power:true,rgb:[32,64,128],brightness_pct:40};
      });
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await manualSection.getByLabel("Leuchtenfarbe",{exact:true}).waitFor();
      await page.waitForFunction(()=>{const el=document.querySelector("lightcadence-ha-panel");return !el.refreshing&&el.manualObservation===el.manualObservationKey;});
      assert.equal(await manualSection.getByLabel("Leuchtenfarbe",{exact:true}).inputValue(),"#204080");
      assert.equal(await manualSection.getByLabel("Leuchtenhelligkeit (%)",{exact:true}).inputValue(),"40");
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),externalBefore);
      await manualSection.getByLabel("Leuchtenhelligkeit (%)",{exact:true}).evaluate(el=>{el.value="62";el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));});
      await page.waitForFunction(n=>window.focusCalls.filter(x=>x.payload).length===n+1,externalBefore);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      const dimAfterExternal=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).at(-1).payload);
      assert.equal(dimAfterExternal.op,"manual_brightness");assert.equal(dimAfterExternal.device_id,"b");
      assert.equal(dimAfterExternal.brightness_pct,62);assert.equal("state" in dimAfterExternal,false);
      assert.deepEqual(await page.evaluate(()=>window.focusNativeTargets.b),{power:true,rgb:[32,64,128],brightness_pct:62});
      // A different HA entity is not a cache refresh: retain the identity
      // fence and do not send a command to the rebound lamp.
      await page.evaluate(()=>window.focusCatalogMode="rebound");
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await page.waitForFunction(()=>{const el=document.querySelector("lightcadence-ha-panel");return !el.refreshing&&!el.manualSelectionMatches;});
      assert.equal(await manualSection.getByLabel("Leuchtenhelligkeit (%)",{exact:true}).isDisabled(),true);
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),externalBefore+1);
      // Owner regression: an uncertain colour on A must not lock B.
      await page.evaluate(()=>{window.focusCatalogMode="normal";window.focusManualResult="uncertain";});
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      await main.locator('input[aria-label="Farbe: Reference A"]:enabled').waitFor();
      const isolationBefore=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length);
      await quickA.getByRole("button",{name:"Direkt Rot: Reference A",exact:true}).click();
      await waitForWrites(isolationBefore+1);
      await quickA.getByRole("button",{name:"Offene Änderung prüfen: Reference A",exact:true}).waitFor();
      assert.equal(await quickA.getByLabel("Farbe: Reference A",{exact:true}).isDisabled(),true);
      assert.equal(await quickB.getByLabel("Farbe: Reference B",{exact:true}).isDisabled(),false);
      await page.evaluate(()=>window.focusManualResult="confirmed");
      await quickB.getByRole("button",{name:"Direkt Blau: Reference B",exact:true}).click();
      await waitForWrites(isolationBefore+2);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.equal(await quickA.getByLabel("Farbe: Reference A",{exact:true}).isDisabled(),true);
      assert.equal(await quickB.getByLabel("Farbe: Reference B",{exact:true}).isDisabled(),false);
      await quickA.getByRole("button",{name:"Offene Änderung prüfen: Reference A",exact:true}).click();
      await main.getByRole("button",{name:"Lichtzustand neu lesen",exact:true}).click();
      await waitForWrites(isolationBefore+3);
      await main.getByRole("status").filter({hasText:"Aktueller Lichtzustand gelesen"}).waitFor();
      const isolated=await page.evaluate(n=>window.focusCalls.filter(x=>x.payload).slice(n).map(x=>x.payload),isolationBefore);
      assert.equal(isolated.length,3);assert.equal(isolated[0].device_id,"a");assert.equal(isolated[1].device_id,"b");assert.deepEqual(isolated[2],{...isolated[0],recheck_only:true});
      // A late exact readback in the existing polling snapshot resolves the
      // request without dispatching the original write again.
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      await page.evaluate(()=>window.focusManualResult="uncertain");
      const lateBefore=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length);
      await quickA.getByRole("button",{name:"Direkt Grün: Reference A",exact:true}).click();
      await waitForWrites(lateBefore+1);
      await main.locator(".toolbar").getByText(/Anfrage nicht bestätigt/).waitFor();
      const late=await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).slice(-1)[0].payload);
      await page.evaluate(p=>window.focusState.manual_receipts={a:{request_id:"wrong-id",op:p.op,outcome:"confirmed"}},late);
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await page.waitForFunction(()=>{const el=document.querySelector("lightcadence-ha-panel");return !el.refreshing&&el.snapshot?.manual_receipts?.a?.request_id==="wrong-id";});
      assert.equal(await quickA.getByLabel("Farbe: Reference A",{exact:true}).isDisabled(),true);
      await page.evaluate(p=>window.focusState.manual_receipts.a={request_id:p.request_id,op:p.op,outcome:"pending"},late);
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await page.waitForFunction(()=>{const el=document.querySelector("lightcadence-ha-panel");return !el.refreshing&&el.snapshot?.manual_receipts?.a?.outcome==="pending";});
      assert.equal(await quickA.getByLabel("Farbe: Reference A",{exact:true}).isDisabled(),true);
      // A newer external HA observation wins over a historical receipt.
      // Settle the original request but do not paint its green target as current.
      await page.evaluate(()=>{
        window.focusLampA.observation={source:"ha_cache",status:"cached_rgb",power:false,rgb:[0,0,255],brightness:102};
      });
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await page.waitForFunction(()=>document.querySelector("lightcadence-ha-panel").catalog.lights.find(l=>l.id==="a").observation?.power===false);
      assert.equal(await quickA.getByLabel("Farbe: Reference A",{exact:true}).isDisabled(),true);
      await page.evaluate(()=>{window.focusState.manual_receipts.a.outcome="confirmed";window.focusManualResult="confirmed";});
      await main.locator('input[aria-label="Farbe: Reference A"]:enabled').waitFor();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),lateBefore+1);
      assert.equal(await quickA.getAttribute("data-power"),"off");
      assert.equal(await quickA.getByRole("button",{name:"Direkt Grün: Reference A",exact:true}).getAttribute("aria-pressed"),"false");
      await page.evaluate(()=>{delete window.focusState.manual_receipts;});
      await quickA.getByRole("button",{name:"Direkt Blau: Reference A",exact:true}).click();
      await waitForWrites(lateBefore+2);
      await main.getByRole("status").filter({hasText:"Gerätezustand durch Rücklesen bestätigt"}).waitFor();
      assert.equal(await page.evaluate(()=>window.focusCalls.filter(x=>x.payload).length),lateBefore+2);
      // While A's actual WS promise is held, B must reach the transport and settle.
      // A's old response must not roll the polled library back.
      const heldBefore=lateBefore+2;
      await page.evaluate(()=>{window.focusManualHold="a";window.focusManualRelease=undefined;});
      await quickA.getByRole("button",{name:"Direkt Rot: Reference A",exact:true}).click();
      await waitForWrites(heldBefore+1);
      await page.waitForFunction(()=>typeof window.focusManualRelease==="function");
      assert.equal(await quickB.getByLabel("Farbe: Reference B",{exact:true}).isDisabled(),false);
      await page.evaluate(()=>{window.focusState.library.revision++;});
      await page.waitForFunction(()=>document.querySelector("lightcadence-ha-panel").snapshot.library.revision===window.focusState.library.revision);
      await quickB.getByRole("button",{name:"Direkt Grün: Reference B",exact:true}).click();
      await waitForWrites(heldBefore+2);
      await page.waitForFunction(()=>window.focusNativeTargets.b.rgb?.[1]===255);
      const held=await page.evaluate(n=>window.focusCalls.filter(x=>x.payload).slice(n).map(x=>x.payload),heldBefore);
      assert.deepEqual(held.map(p=>[p.device_id,p.expected_entity_id,p.require_unleased,p.state.rgb]),
        [["a","light.a",true,[255,0,0]],["b","light.b",true,[0,255,0]]]);
      assert.notEqual(held[0].request_id,held[1].request_id);
      assert.deepEqual(await page.evaluate(()=>window.focusNativeTargets.a.rgb),[0,0,255]);
      await page.evaluate(()=>{window.focusManualHold=false;window.focusManualRelease();});
      await page.waitForFunction(()=>{
        const el=document.querySelector("lightcadence-ha-panel");
        return window.focusNativeTargets.a.rgb[0]===255&&!el.manualPendingFor("a")&&!el.manualPendingFor("b");
      });
      assert.equal(await main.evaluate(el=>el.snapshot.library.revision),await page.evaluate(()=>window.focusState.library.revision));
      assert.equal(await quickB.getByRole("button",{name:"Direkt Grün: Reference B",exact:true}).getAttribute("aria-pressed"),"true");
      await waitForWrites(heldBefore+2);

      // A foreign engine's apparent success cannot settle the request, change
      // the active engine, or generate a success message.
      await page.evaluate(()=>{window.focusManualResult="wrong-instance";});
      await quickB.getByRole("button",{name:"Direkt Orange: Reference B",exact:true}).click();
      await waitForWrites(heldBefore+3);
      await quickB.getByRole("button",{name:"Offene Änderung prüfen: Reference B",exact:true}).waitFor();
      assert.equal(await main.evaluate(el=>el.snapshot.instance_id),"new-engine");
      assert.doesNotMatch(await main.evaluate(el=>el.status),/durch Rücklesen bestätigt/);
      assert.equal(await quickB.getByLabel("Farbe: Reference B",{exact:true}).isDisabled(),true);
      assert.equal(await quickA.getByLabel("Farbe: Reference A",{exact:true}).isDisabled(),false);
      await waitForWrites(heldBefore+3);
      assert.deepEqual(pageErrors,[]);
      await page.close();
    }
  });
  await test("mixed room group keeps neutral fixtures and live colour in one session, blocks rebound or unresolved replay",async()=>{
    for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      try{
        await page.goto(origin);
        await page.evaluate(async()=>{
          await customElements.whenDefined("lightcadence-ha-panel");
          document.querySelector("lightcadence-panel")?.remove();
          const el=document.createElement("lightcadence-ha-panel");
          const a={id:"a",name:"Farblicht",entity_id:"light.a",available:true,area_id:"room",area_name:"Wohnzimmer",transport:{kind:"chroma_v2",interval_seconds:.1}};
          const b={id:"b",name:"Weißlicht",entity_id:"light.b",available:true,area_id:"room",area_name:"Wohnzimmer",transport:{kind:"yeelight_tcp",interval_seconds:.1,white_kelvin:3000}};
          const c={id:"c",name:"Dimmer",entity_id:"light.c",available:true,area_id:"room",area_name:"Wohnzimmer",transport:{kind:"ha_reported_dimmer",interval_seconds:1},setup:{configured:true,configured_transport:"ha_reported_dimmer",ha_channel_connected:true,capabilities:{source:"ha_state",color_modes:["brightness"]}}};
          const state={schema_version:1,instance_id:"mixed",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a","b","c"],sessions:[],targets:{},library:{revision:1,zones:[],scenes:[],persistent:true,fault:false}};
          const ctx=window.mixedGroup={state,lamps:[a,b,c],calls:[],statusPolls:[],uncertain:false};
          el.hass={callWS:async msg=>{
            if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:structuredClone(ctx.lamps)};
            // Only the exact read-only capture-status WS route is excluded
            // from command counts. All other payloads, including capture
            // start/stop, remain subject to the original strict assertions.
            if(msg.type==="lightcadence/dj_capture"&&msg.payload?.op==="status"&&Object.keys(msg.payload).length===1){
              ctx.statusPolls.push(structuredClone(msg));return {phase:"idle",cleanup:"confirmed",broker_state:"idle"};
            }
            if(msg.payload){const p=msg.payload;ctx.calls.push(structuredClone(p));
              if(p.op==="start"){if(ctx.uncertain)throw {code:"engine_error"};state.sessions=[{id:"mixed-group",zone_id:p.zone_id,phase:"running",revision:1,generation:1,devices:p.devices,effect:p.effect}];}
              if(p.op==="live_static"){if(ctx.liveHold)await new Promise(resolve=>ctx.liveRelease=resolve);if(ctx.liveUncertain)throw {code:"engine_error"};const s=state.sessions[0];s.revision++;s.generation++;s.effect={...s.effect,color:p.color,brightness:p.brightness};}
              if(p.op==="stop")state.sessions=[];
            }
            return structuredClone(state);
          }};
          document.body.append(el);
        });
        const main=page.locator("lightcadence-ha-panel"),group=main.getByRole("region",{name:"Leuchten gemeinsam steuern"});
        await main.getByText("Verbunden",{exact:true}).waitFor();
        await main.getByRole("button",{name:/Alle Leuchten/}).click();
        await main.locator(".group-disclosure > summary").click();
        await group.getByRole("button",{name:"Alle freien Leuchten (3)",exact:true}).click();
        assert.equal(await group.getByRole("button",{name:"Farbe",exact:true}).isDisabled(),false);
        assert.equal(await group.getByRole("button",{name:"Weißlicht",exact:true}).getAttribute("aria-pressed"),"true");
        // Filtering the overview must never silently change the group.
        const groupFilter=main.getByRole("searchbox",{name:"Leuchten in der Übersicht suchen"});
        await groupFilter.fill("__no_matching_lamp__");
        await group.getByText(/Auswahl enthält auch Leuchten außerhalb/).waitFor();
        await group.getByText("3 ausgewählt",{exact:true}).waitFor();
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls),[]);
        await groupFilter.fill("");
        await group.getByRole("button",{name:"Farbe",exact:true}).click();
        await group.getByLabel("Gruppenfarbe").waitFor();
        await group.getByRole("button",{name:"Weißlicht",exact:true}).click();
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls),[]);
        await group.getByRole("button",{name:"Neue Show aus Auswahl gestalten",exact:true}).click();
        const editor=main.locator("section[aria-labelledby=setup]");
        await editor.getByLabel("Gruppenname",{exact:true}).waitFor();
        assert.equal(await editor.getByLabel("Gruppenname",{exact:true}).inputValue(),"Gemeinsames Licht");
        assert.equal(await editor.getByLabel("Lichteffekt",{exact:true}).inputValue(),"static");
        assert.equal(await editor.locator("label.lamp input:checked").count(),3);
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls),[]);
        await editor.getByRole("button",{name:"Musikquellen öffnen",exact:true}).click();
        await main.getByRole("heading",{name:"Musikreaktives Licht",exact:true}).waitFor();
        await page.waitForFunction(()=>window.mixedGroup.statusPolls.length>0);
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls),[]);
        await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
        await group.getByRole("button",{name:"Neue Show aus Auswahl gestalten",exact:true}).waitFor();
        await page.evaluate(()=>window.mixedGroup.lamps[1].entity_id="light.rebound");
        await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
        await group.getByText(/Zuordnung hat sich geändert/).waitFor();
        assert.equal(await group.getByRole("button",{name:"Gemeinsames Licht einschalten"}).isDisabled(),true);
        assert.equal(await group.getByLabel("Gruppenhelligkeit").isDisabled(),true);
        assert.equal(await group.getByRole("button",{name:"Neue Show aus Auswahl gestalten",exact:true}).isDisabled(),true);
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls),[]);
        await group.getByRole("button",{name:"Alle freien Leuchten (3)",exact:true}).click();
        await group.getByLabel("Gruppenhelligkeit").evaluate(el=>{
          for(const value of ["31","83"]){el.value=value;el.dispatchEvent(new Event("input",{bubbles:true}));}
        });
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls),[]);
        await group.getByLabel("Gruppenhelligkeit").evaluate(el=>{el.value="45";el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));});
        const live=main.getByRole("region",{name:"Live-Lichtregie"});
        await live.waitFor();
        await live.getByLabel("Live-Farbe").waitFor();
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls[0].effect.neutral_devices),["b","c"]);
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls[0].effect.color),[1,1,1]);
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls[0].devices),["a","b","c"]);
        assert.equal(await page.evaluate(()=>window.mixedGroup.calls[0].effect.brightness),.45);
        assert.equal(await page.evaluate(()=>window.mixedGroup.calls.length),1);
        const slider=live.getByLabel("Live-Helligkeit");
        await page.evaluate(()=>window.mixedGroup.liveHold=true);
        await slider.evaluate(el=>{el.value="0.51";el.dispatchEvent(new Event("input",{bubbles:true}));});
        await page.waitForFunction(()=>window.mixedGroup.calls.length===2);
        assert.equal(await slider.isDisabled(),false);
        await slider.evaluate(el=>{for(const n of ["0.55","0.6","0.7"]){el.value=n;el.dispatchEvent(new Event("input",{bubbles:true}));}el.dispatchEvent(new Event("change",{bubbles:true}));});
        await live.getByText("70%",{exact:true}).waitFor();
        assert.equal(await page.evaluate(()=>window.mixedGroup.calls.length),2);
        await page.evaluate(()=>{window.mixedGroup.liveHold=false;window.mixedGroup.liveRelease();});
        await page.waitForFunction(()=>window.mixedGroup.calls.length===3);
        await main.locator(".toolbar").getByText("Live-Ziel übernommen.",{exact:false}).waitFor();
        await main.evaluate(el=>el.updateComplete);
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls.slice(1).map(p=>[p.revision,p.color,p.brightness])),[[1,[1,1,1],.51],[2,[1,1,1],.7]]);
        await live.getByRole("button",{name:"Blau",exact:true}).click();
        await page.waitForFunction(()=>window.mixedGroup.calls.length===4);
        await live.getByRole("button",{name:"Blau",exact:true,pressed:true}).waitFor();
        await main.locator(".toolbar").getByText("Live-Ziel übernommen.",{exact:false}).waitFor();
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls[3].color),[0,0,1]);
        // An uncertain update may have reached the engine. Discard its
        // queued value rather than silently sending a replacement.
        await page.evaluate(()=>{window.mixedGroup.liveHold=true;window.mixedGroup.liveUncertain=true;});
        await slider.evaluate(el=>{el.value="0.72";el.dispatchEvent(new Event("input",{bubbles:true}));});
        await page.waitForFunction(()=>window.mixedGroup.calls.length===5);
        await slider.evaluate(el=>{el.value="0.8";el.dispatchEvent(new Event("input",{bubbles:true}));});
        await page.evaluate(()=>{window.mixedGroup.liveHold=false;window.mixedGroup.liveRelease();});
        await page.waitForFunction(()=>{const el=document.querySelector("lightcadence-ha-panel");return !el.busy&&!el.liveStream;});
        assert.equal(await page.evaluate(()=>window.mixedGroup.calls.length),5);
        await main.getByRole("button",{name:"Beenden: Gemeinsames Licht",exact:true}).click();
        await main.getByRole("heading",{name:"Aktive Wiedergaben · 0",exact:true}).waitFor();
        await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
        if(!await main.locator(".group-disclosure").evaluate(el=>el.open))await main.locator(".group-disclosure > summary").click();
        await group.getByRole("button",{name:"Alle freien Leuchten (3)",exact:true}).click();
        await page.evaluate(()=>window.mixedGroup.uncertain=true);
        await group.getByLabel("Gruppenhelligkeit").evaluate(el=>{el.value="55";el.dispatchEvent(new Event("input",{bubbles:true}));el.dispatchEvent(new Event("change",{bubbles:true}));});
        await group.getByRole("button",{name:"Gleiche Gruppenanfrage prüfen"}).waitFor();
        await page.evaluate(()=>window.mixedGroup.state.instance_id="replacement");
        await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
        await group.getByText(/früheren Lichtsteuerung/).waitFor();
        assert.equal(await group.getByRole("button",{name:"Gleiche Gruppenanfrage prüfen"}).isDisabled(),true);
        assert.deepEqual(await page.evaluate(()=>window.mixedGroup.calls.map(p=>p.op)),["start","live_static","live_static","live_static","live_static","stop","start"]);
      }finally{await page.close();}
    }
  });
  await test("native common white uses visual presets and revisioned live input",async()=>{
    for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      try{
        await page.goto(origin);
        await page.evaluate(async()=>{
          await customElements.whenDefined("lightcadence-ha-panel");
          document.querySelector("lightcadence-panel")?.remove();
          const el=document.createElement("lightcadence-ha-panel");
          const lamps=["a","b"].map((id,i)=>({id,name:"Fixture "+id,entity_id:"light."+id,available:true,area_id:"room",area_name:"Wohnzimmer",transport:{kind:"yeelight_tcp",interval_seconds:.1,ct_min_kelvin:i?2700:1700,ct_max_kelvin:i?5000:6500}}));
          const state={schema_version:1,instance_id:"white",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a","b"],sessions:[],targets:{},library:{revision:1,zones:[],scenes:[],persistent:true,fault:false}};
          const ctx=window.nativeWhite={state,lamps,calls:[]};
          el.hass={callWS:async msg=>{
            if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:structuredClone(lamps)};
            if(msg.payload){const p=msg.payload;ctx.calls.push(structuredClone(p));
              if(p.op==="start")state.sessions=[{id:"white-group",zone_id:p.zone_id,phase:"running",revision:1,generation:1,devices:p.devices,effect:p.effect}];
              if(p.op==="live_static"){if(ctx.hold)await new Promise(resolve=>ctx.release=resolve);if(ctx.uncertain)throw {code:"engine_error"};const s=state.sessions[0];s.revision++;s.generation++;s.effect={...s.effect,color:p.color,brightness:p.brightness,kelvin:p.kelvin};}
              if(p.op==="stop")state.sessions=[];
            }
            return structuredClone(state);
          }};
          document.body.append(el);
        });
        const main=page.locator("lightcadence-ha-panel"),group=main.getByRole("region",{name:"Leuchten gemeinsam steuern"});
        await main.getByText("Verbunden",{exact:true}).waitFor();
        await main.getByRole("button",{name:/Alle Leuchten/}).click();
        await main.locator(".group-disclosure > summary").click();
        await group.getByRole("button",{name:"Alle freien Leuchten (2)",exact:true}).click();
        await group.getByRole("button",{name:"Weißlicht",exact:true}).click();
        assert.equal(await group.getByRole("button",{name:"Gruppe: Kerzenlicht",exact:true}).count(),0);
        assert.equal(await group.getByRole("button",{name:"Gruppe: Kühlweiß",exact:true}).count(),0);
        assert.deepEqual(await page.evaluate(()=>window.nativeWhite.calls),[]);
        await group.getByRole("button",{name:"Gruppe: Warmweiß",exact:true}).click();
        const live=main.getByRole("region",{name:"Live-Lichtregie"});
        await live.waitFor();
        assert.deepEqual(await page.evaluate(()=>window.nativeWhite.calls.map(p=>[p.op,p.effect?.kind,p.effect?.kelvin,p.stop_policy])),[["start","white",2700,"restore"]]);
        assert.equal(await live.getByLabel("Live-Farbe").count(),0);
        const slider=live.getByLabel("Live-Weißlichtregler");
        await page.evaluate(()=>window.nativeWhite.hold=true);
        await slider.evaluate(el=>{el.value="3400";el.dispatchEvent(new Event("input",{bubbles:true}));});
        await page.waitForFunction(()=>window.nativeWhite.calls.length===2);
        assert.equal(await slider.isDisabled(),false);
        await slider.evaluate(el=>{for(const n of ["3600","4000","4500"]){el.value=n;el.dispatchEvent(new Event("input",{bubbles:true}));}el.dispatchEvent(new Event("change",{bubbles:true}));});
        assert.equal(await page.evaluate(()=>window.nativeWhite.calls.length),2);
        await page.evaluate(()=>{window.nativeWhite.hold=false;window.nativeWhite.release();});
        await page.waitForFunction(()=>window.nativeWhite.calls.length===3);
        await page.waitForFunction(()=>{const el=document.querySelector("lightcadence-ha-panel");return !el.busy&&!el.liveStream;});
        assert.deepEqual(await page.evaluate(()=>window.nativeWhite.calls.slice(1).map(p=>[p.revision,p.kelvin,p.brightness,p.color])),[[1,3400,.5,[1,1,1]],[2,4500,.5,[1,1,1]]]);
        await live.getByLabel("Live-Helligkeit").evaluate(el=>{el.value=".65";el.dispatchEvent(new Event("input",{bubbles:true}));});
        await page.waitForFunction(()=>window.nativeWhite.calls.length===4);
        await page.waitForFunction(()=>{const el=document.querySelector("lightcadence-ha-panel");return !el.busy&&!el.liveStream;});
        assert.deepEqual(await page.evaluate(()=>{const p=window.nativeWhite.calls[3];return [p.revision,p.kelvin,p.brightness]}),[3,4500,.65]);
        await main.getByRole("button",{name:"Beenden: Gemeinsames Licht",exact:true}).click();
        await main.getByRole("heading",{name:"Aktive Wiedergaben · 0",exact:true}).waitFor();
        assert.deepEqual(await page.evaluate(()=>window.nativeWhite.calls.map(p=>p.op)),["start","live_static","live_static","live_static","stop"]);
      }finally{await page.close();}
    }
  });
  await test("primary music entry selects only a live source and white shows use visual draft tones",async()=>{
    for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      try{
        await page.goto(origin);
        await page.evaluate(async()=>{
          await customElements.whenDefined("lightcadence-ha-panel");
          document.querySelector("lightcadence-panel")?.remove();
          const el=document.createElement("lightcadence-ha-panel");
          const lamps=[{id:"a",name:"Fixture A",entity_id:"light.a",available:true,area_id:"room",area_name:"Wohnzimmer",transport:{kind:"yeelight_tcp",interval_seconds:.1,ct_min_kelvin:1700,ct_max_kelvin:6500}},
            {id:"w",name:"Fixture White",entity_id:"light.w",available:true,area_id:"room",area_name:"Wohnzimmer",transport:{kind:"yeelight_tcp",interval_seconds:.1,white_kelvin:2700}}];
          const state={schema_version:1,instance_id:"music",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a","w"],sessions:[],targets:{},audio_sources:[],library:{revision:1,zones:[{id:"room",name:"Wohnzimmer",revision:1,devices:["a"]},{id:"mixed",name:"Wohnzimmer gemischt",revision:1,devices:["a","w"]},{id:"bad",name:"Nicht verfügbar",revision:1,devices:["missing"]}],scenes:[],persistent:true,fault:false}};
          const ctx=window.musicEntry={state,calls:[],hold:false,release:null,nextError:null};
          el.hass={callWS:async msg=>{
            if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:lamps};
            if(msg.type==="lightcadence/dj_capture")return {phase:"idle",broker_state:"unavailable",cleanup:"confirmed"};
            if(msg.payload){const p=msg.payload;ctx.calls.push(structuredClone(p));if(p.op==="start"&&ctx.hold)await new Promise(resolve=>ctx.release=resolve);if(p.op==="start"&&ctx.nextError){const reason=ctx.nextError;ctx.nextError=null;throw reason==="timeout"?new Error("reply missing"):Object.assign(new Error("start refused"),{code:reason});}if(p.op==="start")state.sessions=[{id:"music-show",zone_id:p.zone_id,phase:"running",revision:1,generation:1,devices:p.devices,effect:p.effect}];if(p.op==="stop")state.sessions=[];}
            return structuredClone(state);
          }};
          document.body.append(el);
        });
        const main=page.locator("lightcadence-ha-panel"),nav=main.getByRole("navigation",{name:"Funktionsbereiche"});
        await main.getByText("Verbunden",{exact:true}).waitFor();
        await nav.getByRole("button",{name:"Musik",exact:true}).click();
        await main.getByText("Noch keine Musikquelle verbunden.",{exact:true}).waitFor();
        await page.evaluate(()=>window.musicEntry.state.audio_sources=[{id:"digital",name:"Digital",status:"live",kind:"pulse_monitor",beat_count:4,bpm:120,bands:[.3,.4,.2]},{id:"lost",name:"Disconnected",status:"lost",beat_count:0,bpm:null,bands:null}]);
        await main.getByRole("button",{name:"Audioquellen aktualisieren",exact:true}).click();
        assert.equal(await main.locator("button").filter({hasText:"Erweiterte Show gestalten: Disconnected"}).isDisabled(),true);
        const groupChoice=main.getByLabel("Lichtgruppe für Digital",{exact:true});
        const startColor=main.getByRole("button",{name:"Farbshow starten",exact:true});
        const startBeat=main.getByRole("button",{name:"Beat-Akzente starten",exact:true});
        assert.equal(await startColor.isDisabled(),true);
        await groupChoice.selectOption("mixed");
        const subset=main.getByRole("group",{name:"Teilnahme der Farbleuchten"});
        await subset.getByText("Weißlicht / Dimmer bleiben unverändert (1): Fixture White.",{exact:true}).waitFor();
        assert.equal(await startColor.isDisabled(),true);
        await subset.getByRole("checkbox",{name:"Nur diese Farbleuchten starten"}).check();
        assert.equal(await startColor.isEnabled(),true);
        assert.deepEqual(await page.evaluate(()=>window.musicEntry.calls),[]);
        await startBeat.click();
        await main.getByRole("region",{name:"Laufende Musikshows"}).getByRole("heading",{name:"Musik · Wohnzimmer gemischt · nur Farbleuchten",exact:true}).waitFor();
        const mixed=await page.evaluate(()=>window.musicEntry.calls[0]);
        assert.deepEqual(mixed.devices,["a"]);assert.equal(mixed.effect.kind,"audio_beat");assert.equal(mixed.stop_policy,"restore");
        await main.getByRole("region",{name:"Laufende Musikshows"}).getByRole("button",{name:"Musiklicht stoppen",exact:true}).click();
        await main.getByRole("region",{name:"Laufende Musikshows"}).waitFor({state:"detached"});
        assert.equal(await main.locator("section[aria-labelledby=audio]").isVisible(),true);
        assert.deepEqual(await page.evaluate(()=>window.musicEntry.calls.map(p=>p.op)),["start","stop"]);
        await page.evaluate(()=>window.musicEntry.calls.length=0);
        await nav.getByRole("button",{name:"Musik",exact:true}).click();
        await groupChoice.selectOption("bad");
        assert.equal(await startColor.isDisabled(),true);
        assert.equal(await startBeat.isDisabled(),true);
        assert.deepEqual(await page.evaluate(()=>window.musicEntry.calls),[]);
        await groupChoice.selectOption("room");
        assert.equal(await startColor.isEnabled(),true);
        assert.equal(await startBeat.isEnabled(),true);
        assert.deepEqual(await page.evaluate(()=>window.musicEntry.calls),[]);
        await page.evaluate(()=>window.musicEntry.hold=true);
        await startColor.click();
        await main.getByRole("heading",{name:"Musikstart noch nicht abgeschlossen",exact:true}).waitFor();
        assert.equal(await main.locator("section[aria-labelledby=setup]").isVisible(),false);
        assert.equal(await main.getByRole("button",{name:"Gleiche Musikstartanfrage prüfen",exact:true}).isDisabled(),true);
        await page.waitForFunction(()=>typeof window.musicEntry.release==="function");
        await page.evaluate(()=>{window.musicEntry.hold=false;window.musicEntry.release();});
        await main.getByRole("region",{name:"Laufende Musikshows"}).getByRole("heading",{name:"Musik · Wohnzimmer",exact:true}).waitFor();
        const started=await page.evaluate(()=>window.musicEntry.calls[0]);
        assert.equal(started.op,"start");assert.equal(started.instance_id,"music");assert.deepEqual(started.devices,["a"]);
        assert.deepEqual(started.effect,{kind:"audio_spectrum",period_seconds:4,brightness:.5,color:[1,1,1],width:.25,audio_source:"digital"});
        assert.equal(started.stop_policy,"restore");
        await main.getByRole("region",{name:"Laufende Musikshows"}).getByRole("button",{name:"Musiklicht stoppen",exact:true}).click();
        await main.getByRole("region",{name:"Laufende Musikshows"}).waitFor({state:"detached"});
        assert.equal(await main.locator("section[aria-labelledby=audio]").isVisible(),true);
        assert.deepEqual(await page.evaluate(()=>window.musicEntry.calls.map(p=>p.op)),["start","stop"]);
        await page.evaluate(()=>{window.musicEntry.calls.length=0;window.musicEntry.nextError="timeout";});
        await nav.getByRole("button",{name:"Musik",exact:true}).click();
        await groupChoice.selectOption("room");
        await startColor.click();
        const pending=main.locator("article.music-pending");
        const retry=pending.getByRole("button",{name:"Gleiche Musikstartanfrage prüfen",exact:true});
        await pending.getByText("Betroffene Leuchten: Fixture A.",{exact:true}).waitFor();
        await page.waitForFunction(()=>!document.querySelector("lightcadence-ha-panel").busy);
        assert.equal(await retry.isEnabled(),true);
        await page.evaluate(()=>window.musicEntry.nextError="device_conflict");
        await retry.click();
        await page.waitForFunction(()=>!document.querySelector("lightcadence-ha-panel").busy&&window.musicEntry.calls.length===2);
        assert.deepEqual(await page.evaluate(()=>window.musicEntry.calls[0]),await page.evaluate(()=>window.musicEntry.calls[1]));
        await page.evaluate(()=>window.musicEntry.state.instance_id="music-restarted");
        await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
        await pending.getByText("Die Anfrage gehört zu einer früheren Lichtsteuerung. Prüfe Wiedergaben und tatsächliches Licht.",{exact:true}).waitFor();
        assert.equal(await retry.isDisabled(),true);
        assert.equal(await startColor.isDisabled(),true);
        await pending.getByText("Offene Musikstartanfrage verwerfen",{exact:true}).click();
        const discard=pending.getByRole("button",{name:"Musikstartanfrage bewusst verwerfen",exact:true});
        assert.equal(await discard.isDisabled(),true);
        await pending.getByRole("checkbox",{name:"Ich habe die betroffenen Leuchten und Wiedergaben geprüft."}).check();
        await discard.click();
        await pending.waitFor({state:"detached"});
        assert.equal(await page.evaluate(()=>window.musicEntry.calls.length),2);
        await page.evaluate(()=>window.musicEntry.calls.length=0);
        await main.getByText("Eigene Musikshow gestalten",{exact:true}).first().click();
        await main.getByRole("button",{name:"Erweiterte Show gestalten: Digital",exact:true}).click();
        const editor=main.locator("section[aria-labelledby=setup]");
        await editor.getByLabel("Musikquelle",{exact:true}).waitFor();
        assert.equal(await editor.getByLabel("Musikquelle",{exact:true}).inputValue(),"digital");
        await editor.getByRole("textbox",{name:"Gruppenname",exact:true}).fill("Musikshow");
        await editor.locator("label.lamp input").first().check();
        assert.deepEqual(await page.evaluate(()=>window.musicEntry.calls),[]);
        await page.evaluate(()=>window.musicEntry.state.audio_sources[0].status="lost");
        await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
        await editor.getByText("Für einen neuen Musikshow-Start wird ein aktives Signal benötigt.",{exact:true}).waitFor();
        assert.equal(await editor.getByRole("button",{name:"Lichtshow starten",exact:true}).isDisabled(),true);
        await editor.getByLabel("Lichteffekt",{exact:true}).selectOption("white");
        await editor.getByRole("button",{name:"Show: Warmweiß",exact:true}).click();
        assert.equal(await editor.getByLabel("Show-Weißlichtregler",{exact:true}).inputValue(),"2700");
        assert.deepEqual(await page.evaluate(()=>window.musicEntry.calls),[]);
        await editor.getByRole("button",{name:"Lichtshow starten",exact:true}).click();
        await main.getByRole("heading",{name:"Musikshow",exact:true}).waitFor();
        assert.deepEqual(await page.evaluate(()=>window.musicEntry.calls.map(p=>[p.op,p.effect.kind,p.effect.kelvin,p.stop_policy])),[["start","white",2700,"restore"]]);
      }finally{await page.close();}
    }
  });
  await test("native local music file sends bounded PCM and closes without lamp commands",async()=>{
    for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      try{
        await page.goto(origin);
        await page.evaluate(async()=>{
          await customElements.whenDefined("lightcadence-ha-panel");
          document.querySelector("lightcadence-panel")?.remove();
          const panel=document.createElement("lightcadence-ha-panel");
          const state={schema_version:1,instance_id:"pcm",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:[],sessions:[],targets:{},audio_sources:[],library:{revision:1,zones:[],scenes:[],persistent:true,fault:false}};
          const f=window.nativeFileAudio={calls:[],state,frames:0,stall:false};
          panel.hass={callWS:async msg=>{
            if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:[]};
            if(msg.type==="lightcadence/browser_audio"){
              const p=msg.payload;f.calls.push({op:p.op,sequence:p.sequence});
              if(p.op==="open"){state.audio_sources=[{id:"file",name:"Lokale Musikdatei",kind:"browser_file",status:"waiting",bands:null,bpm:null,beat_count:0}];return {source_id:"file"};}
              if(p.op==="frame"){if(atob(p.pcm).length!==4096)throw Error("frame");f.frames++;if(f.stall)return new Promise(()=>{});state.audio_sources[0].status="live";state.audio_sources[0].bands=[.3,0,0];return {accepted:true};}
              if(p.op==="close"){state.audio_sources=[];return {closed:true};}
            }
            if(msg.payload)throw Error("unexpected light command");
            return structuredClone(state);
          }};
          document.body.append(panel);
        });
        const main=page.locator("lightcadence-ha-panel");
        await main.getByText("Verbunden",{exact:true}).waitFor();
        const nav=main.getByRole("navigation",{name:"Funktionsbereiche"});
        await nav.getByRole("button",{name:"Musik",exact:true}).click();
        const player=main.locator("lightcadence-local-audio");
        const wav=Buffer.alloc(44+48000*2*8);
        wav.write("RIFF",0);wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(48000,24);wav.writeUInt32LE(96000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(wav.length-44,40);
        for(let i=0;i<48000*8;i++)wav.writeInt16LE(Math.round(10000*Math.sin(i*2*Math.PI*94/48000)),44+i*2);
        await player.getByLabel("Musikdatei",{exact:true}).setInputFiles({name:"synthetic.wav",mimeType:"audio/wav",buffer:wav});
        assert.deepEqual(await page.evaluate(()=>window.nativeFileAudio.calls),[]);
        await player.getByRole("button",{name:"Musik abspielen",exact:true}).click();
        await page.waitForFunction(()=>window.nativeFileAudio.frames>=2);
        await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
        await main.getByRole("button",{name:"Musikdatei verwalten",exact:true}).click();
        assert.equal(await player.getByRole("button",{name:"Musik beenden",exact:true}).isEnabled(),true);
        await player.getByRole("button",{name:"Musik beenden",exact:true}).click();
        await player.getByText("Musik beendet. Lichtshow bei Bedarf separat beenden.",{exact:true}).waitFor();
        const calls=await page.evaluate(()=>window.nativeFileAudio.calls);
        assert.equal(calls[0].op,"open");assert.equal(calls.at(-1).op,"close");
        const seq=calls.filter(c=>c.op==="frame").map(c=>c.sequence);assert.ok(seq.every((v,i)=>i===0||v>seq[i-1]));
        await page.evaluate(()=>{window.nativeFileAudio.stall=true;window.nativeFileAudio.calls=[];});
        await player.getByRole("button",{name:"Musik abspielen",exact:true}).click();
        await player.getByText("Musiksignal unterbrochen. Wiedergabe beendet.",{exact:true}).waitFor();
        assert.deepEqual(await page.evaluate(()=>window.nativeFileAudio.calls.map(c=>c.op)),["open","frame","close"]);
        assert.equal(await player.getByRole("button",{name:"Musik abspielen",exact:true}).isEnabled(),true);
      }finally{await page.close();}
    }
  });
  await test("local music player refuses a public-origin page before opening a source",async()=>{
    const page=await browser.newPage();
    try{
      await page.route("http://remote.example.test/**",async route=>{const path=new URL(route.request().url()).pathname;if(path==="/panel.js"){const body=Buffer.from(await (await fetch(origin+"/panel.js")).arrayBuffer());return route.fulfill({status:200,contentType:"text/javascript",body});}return route.fulfill({status:200,contentType:"text/html",body:"<html><body></body></html>"});});
      await page.goto("http://remote.example.test/");
      // Use the identical locally built component without contacting any public host.
      await page.addScriptTag({url:"http://remote.example.test/panel.js",type:"module"});
      await page.evaluate(async()=>{
        await customElements.whenDefined("lightcadence-local-audio");
        const player=document.createElement("lightcadence-local-audio");
        player.available=true;player.instance="synthetic";player.entry="synthetic";player.sender=async()=>{window.remoteAudioOpened=true;return {};};
        document.body.append(player);
      });
      const player=page.locator("lightcadence-local-audio");
      await player.getByText("Für Musikdateien Home Assistant über seine lokale Adresse öffnen.",{exact:true}).waitFor();
      await player.getByLabel("Musikdatei",{exact:true}).setInputFiles({name:"synthetic.wav",mimeType:"audio/wav",buffer:Buffer.from("synthetic")});
      assert.equal(await player.getByRole("button",{name:"Musik abspielen",exact:true}).isDisabled(),true);
      assert.equal(await page.evaluate(()=>window.remoteAudioOpened),undefined);
    }finally{await page.close();}
  });
  await test("primary saved music and reviewed one-shot timing use existing scene contracts",async()=>{
    for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      try{
        await page.goto(origin);
        await page.evaluate(async()=>{
          await customElements.whenDefined("lightcadence-ha-panel");
          document.querySelector("lightcadence-panel")?.remove();
          const panel=document.createElement("lightcadence-ha-panel");
          const light={id:"a",name:"Lamp A",entity_id:"light.a",available:true,area_id:null};
          const leaf={kind:"static",period_seconds:4,brightness:.5,color:[1,.5,.1],width:.25};
          const timeline={...leaf,kind:"timeline",loop:false,auto_end:true,markers:[{time:300,name:"Gold"},{time:360,name:"Finale"}],tracks:[{name:"Track",devices:["a"],clips:[{start:0,duration:900,fade_in:0,fade_out:0,layer:{effect:leaf,opacity:1,blend:"over"},keyframes:[]}]}]};
          const state={schema_version:1,instance_id:"saved",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a"],sessions:[],targets:{},
            audio_sources:[{id:"live-a",name:"Digital A",status:"live",bands:[.1,.2,.3],beat_count:1,bpm:null},{id:"live-b",name:"Digital B",status:"live",bands:[.1,.2,.3],beat_count:1,bpm:null},{id:"lost",name:"Disconnected",status:"lost",bands:null,beat_count:0,bpm:null}],
            library:{revision:1,zones:[{id:"zone",name:"Group",revision:1,devices:["a"]}],scenes:[{id:"music",name:"Saved music",revision:1,zone_id:"zone",effect:{...leaf,kind:"audio_spectrum"},stop_policy:"restore"},{id:"timed",name:"Timed show",revision:1,zone_id:"zone",effect:timeline,stop_policy:"restore"}],persistent:true,fault:false}};
          const f=window.savedWorkflow={state,calls:[],uncertain:true};
          panel.hass={callWS:async msg=>{
            if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:[light]};
            const p=msg.payload;if(p){f.calls.push(structuredClone(p));
              if(p.op==="scene_start"){
                if(f.uncertain){f.uncertain=false;throw {code:"engine_error"};}
                state.sessions=[{id:"playing",zone_id:"zone",phase:"running",revision:1,devices:p.devices,effect:{...leaf,kind:"audio_spectrum",audio_source:p.audio_source},scene_origin:{scene_id:"music",scene_name:"Saved music",scene_revision:1}}];
              }else if(p.op==="stop")state.sessions=[];
              else if(p.op==="scene_review")return {...structuredClone(state),saved_scene_review:{instance_id:state.instance_id,library_revision:state.library.revision,scene_id:"timed",scene_revision:1,scene_name:"Timed show",floorplan_id:null,path_id:null,elapsed:p.elapsed,audio_fallback:false,sample_clear:true,targets:{},content_fingerprint:"c".repeat(64),compatibility:{clear:true,devices:{}}}};
              else throw Error("unexpected command "+p.op);
            }
            return structuredClone(state);
          }};
          document.body.append(panel);
        });
        const main=page.locator("lightcadence-ha-panel");
        await main.getByText("Verbunden",{exact:true}).waitFor();
        await main.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
        await main.getByRole("button",{name:"Musikquelle wählen: Saved music",exact:true}).click();
        const play=main.locator("#play"),start=play.getByRole("button",{name:"Lichtstimmung einschalten",exact:true}),source=play.getByLabel("Musikquelle für Wiedergabe",{exact:true});
        await source.waitFor();
        assert.equal(await start.isDisabled(),true);
        assert.equal(await source.locator('option[value="lost"]').evaluate(el=>el.disabled),true);
        await source.selectOption("live-a");
        assert.deepEqual(await page.evaluate(()=>window.savedWorkflow.calls),[]);
        await page.evaluate(()=>window.savedWorkflow.state.audio_sources[0].status="lost");
        await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
        await play.getByText("Wähle eine Musikquelle mit aktivem Signal.",{exact:true}).waitFor();
        assert.equal(await start.isDisabled(),true);
        await source.selectOption("live-b");
        await start.click();
        await play.getByRole("button",{name:"Gleiche Anfrage prüfen",exact:true}).waitFor();
        assert.equal(await source.isDisabled(),true);
        await play.getByRole("button",{name:"Gleiche Anfrage prüfen",exact:true}).click();
        await main.getByRole("button",{name:"Beenden: Saved music",exact:true}).waitFor();
        const calls=await page.evaluate(()=>window.savedWorkflow.calls);
        assert.equal(calls.length,2);assert.deepEqual(calls[0],calls[1]);assert.equal(calls[0].op,"scene_start");assert.equal(calls[0].audio_source,"live-b");assert.equal(calls[0].scene_id,"music");assert.deepEqual(calls[0].devices,["a"]);assert.equal("effect" in calls[0],false);
        await main.getByRole("button",{name:"Beenden: Saved music",exact:true}).click();
        await openExpert(main);
        await main.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Effekte und Shows",exact:true}).click();
        const editor=main.locator("section[aria-labelledby=setup]");
        await editor.getByLabel("Show laden",{exact:true}).selectOption("timed");
        await editor.getByRole("button",{name:"Review saved scene sample",exact:true}).click();
        const plan=editor.getByRole("region",{name:"Zeitgebundene Show vorbereiten"});
        await plan.getByLabel("Zeitstart mit Zeitzone",{exact:true}).fill("2030-01-02T03:00:00+01:00");
        await plan.getByLabel("Erlaubte Verspätung",{exact:true}).fill("900");
        await plan.getByLabel("Eindeutiger Anlass",{exact:true}).fill("Synthetic occasion");
        assert.equal(await plan.getByLabel("HA-Aktion für Zeitstart",{exact:true}).count(),0);
        await plan.getByLabel("Erlaubte Verspätung",{exact:true}).fill("2");
        const output=await plan.getByLabel("HA-Aktion für Zeitstart",{exact:true}).inputValue();
        assert.ok(output.includes('scene_id: "timed"'));
        assert.ok(output.includes('start_at: "2030-01-02T03:00:00+01:00"'));
        assert.ok(output.includes('latest_start_seconds: 2'));
        assert.ok(output.includes("c".repeat(64)));
        await plan.getByText("Gold: 2030-01-02T03:05:00+01:00",{exact:true}).waitFor();
        assert.deepEqual(await page.evaluate(()=>window.savedWorkflow.calls.map(p=>p.op)),["scene_start","scene_start","stop","scene_review"]);
        await page.evaluate(()=>window.savedWorkflow.state.library.revision++);
        await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
        await plan.waitFor({state:"detached"});
        assert.equal(await editor.getByLabel("HA-Aktion für Zeitstart",{exact:true}).count(),0);
        // The previous start may have executed before an engine restart.
        // Never allow stale retries or silently drop its exact request.
        await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
        await main.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
        await main.getByRole("button",{name:"Musikquelle wählen: Saved music",exact:true}).click();
        await play.getByLabel("Musikquelle für Wiedergabe",{exact:true}).selectOption("live-b");
        await page.evaluate(()=>window.savedWorkflow.uncertain=true);
        await play.getByRole("button",{name:"Lichtstimmung einschalten",exact:true}).click();
        await play.getByRole("button",{name:"Gleiche Anfrage prüfen",exact:true}).waitFor();
        const priorCalls=await page.evaluate(()=>window.savedWorkflow.calls.length);
        await page.evaluate(()=>window.savedWorkflow.state.instance_id="new-engine");
        await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
        await play.getByText(/früheren Lichtsteuerung/).waitFor();
        assert.equal(await play.getByRole("button",{name:"Gleiche Anfrage prüfen",exact:true}).isDisabled(),true);
        await play.getByText("Offene Anfrage verwerfen",{exact:true}).click();
        const discard=play.getByRole("button",{name:"Anfrage bewusst verwerfen",exact:true});
        assert.equal(await discard.isDisabled(),true);
        await play.getByLabel("Ich habe die Wiedergaben und Leuchten geprüft.",{exact:false}).check();
        await discard.click();
        await main.getByRole("heading",{name:"Dein Licht im Überblick"}).waitFor();
        assert.equal(await page.evaluate(()=>window.savedWorkflow.calls.length),priorCalls);
      }finally{await page.close();}
    }
  });
  await test("primary saved show retains path and reviewed content across explicit playback",async()=>{
    for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      await page.goto(origin);
      await page.evaluate(async()=>{
        await customElements.whenDefined("lightcadence-ha-panel");
        document.querySelector("lightcadence-panel")?.remove();
        window.pathCalls=[];
        const panel=document.createElement("lightcadence-ha-panel");
        const lights=["a","b"].map(id=>({id,name:"Lamp "+id,entity_id:"light."+id,available:true,area_id:null}));
        const path={floorplan_id:"floor",path_id:"path",name:"Floor / Path",zone_id:"zone",positions:{a:0,b:.1},missing:[],geometry_fingerprint:"a".repeat(64)};
        const effect={kind:"scanner",period_seconds:4,brightness:.8,color:[1,0,0],width:.25};
        const state={schema_version:1,instance_id:"path-engine",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a","b"],sessions:[],targets:{},
          library:{revision:1,zones:[{id:"zone",name:"Group",revision:1,devices:["a","b"]}],scenes:[{id:"scene",name:"Path show",revision:1,zone_id:"zone",effect,stop_policy:"restore",spatial_path:{floorplan_id:"floor",path_id:"path",geometry_fingerprint:path.geometry_fingerprint}}],spatial_paths:[path],floorplans:[],persistent:true,fault:false}};
        window.pathState=state;
        panel.hass={callWS:async msg=>{
          if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights};
          const p=msg.payload;if(p){window.pathCalls.push(structuredClone(p));
            if(p.op==="scene_review")return {...structuredClone(state),saved_scene_review:{instance_id:state.instance_id,library_revision:state.library.revision,scene_id:"scene",scene_revision:1,scene_name:"Path show",floorplan_id:"floor",path_id:"path",elapsed:p.elapsed,audio_fallback:false,sample_clear:true,targets:{},content_fingerprint:"b".repeat(64)}};
            if(p.op==="library_save"&&p.kind==="scenes"){state.library.revision++;const row=state.library.scenes[0];Object.assign(row,p.value,{revision:row.revision+1,spatial_path:{...p.value.spatial_path,geometry_fingerprint:path.geometry_fingerprint}});}
            if(p.op==="scene_start")state.sessions=[{id:"played",zone_id:"zone",phase:"running",revision:1,devices:p.devices,effect,scene_origin:{scene_id:"scene",scene_name:"Path show",scene_revision:1}}];
            if(p.op==="stop")state.sessions=[];
          }
          return structuredClone(state);
        }};
        document.body.append(panel);
      });
      const main=page.locator("lightcadence-ha-panel");
      await main.getByText("Verbunden",{exact:true}).waitFor();
      const nav=main.getByRole("navigation",{name:"Funktionsbereiche"});
      await openExpert(main);
      await nav.getByRole("button",{name:"Effekte und Shows",exact:false}).click();
      const editor=main.locator("section[aria-labelledby=setup]");
      await editor.getByLabel("Show laden",{exact:true}).selectOption("scene");
      assert.equal(await editor.getByLabel("Spatial effect path",{exact:true}).inputValue(),"floor/path");
      await editor.getByRole("button",{name:"Gespeicherte Show aktualisieren",exact:true}).click();
      await main.getByRole("status").filter({hasText:"Bibliothek aktualisiert"}).waitFor();
      assert.equal(await editor.getByLabel("Spatial effect path",{exact:true}).inputValue(),"floor/path");
      assert.deepEqual(await page.evaluate(()=>window.pathCalls[0].value.spatial_path),{floorplan_id:"floor",path_id:"path"});
      await editor.getByRole("button",{name:"Review saved scene sample",exact:true}).click();
      await editor.getByRole("button",{name:"Geprüfte Lichtstimmung auswählen",exact:true}).click();
      await main.locator("#play").getByText("Start an geprüften Inhaltsstand gebunden.",{exact:true}).waitFor();
      assert.equal(await page.evaluate(()=>window.pathCalls.length),2);
      await main.locator("#play").getByRole("button",{name:"Lichtstimmung einschalten",exact:true}).click();
      await main.getByRole("button",{name:"Beenden: Path show",exact:true}).click();
      assert.equal(await page.evaluate(()=>window.pathCalls.find(p=>p.op==="scene_start").expected_content_fingerprint),"b".repeat(64));
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      await page.evaluate(()=>{window.pathState.library.spatial_paths[0].geometry_fingerprint="c".repeat(64);window.pathState.library.revision++;});
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await main.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
      await main.locator(".home-summary .scene-card").getByRole("button",{name:"Details ansehen",exact:true}).click();
      await main.locator("#play").getByText("Der gespeicherte Lichtweg fehlt oder wurde geändert. Prüfe und speichere die Lichtstimmung erneut.",{exact:true}).waitFor();
      assert.equal(await main.locator("#play").getByRole("button",{name:"Lichtstimmung einschalten",exact:true}).isDisabled(),true);
      assert.equal(await page.evaluate(()=>window.pathCalls.filter(p=>p.op==="scene_start").length),1);
      await page.close();
    }
  });


  await test("primary timeline phase guidance reuses the actual editor and prepares explicit read-only samples",async()=>{
    for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      try{
        await page.goto(origin);
        await page.evaluate(async()=>{
          await customElements.whenDefined("lightcadence-ha-panel");
          document.querySelector("lightcadence-panel")?.remove();
          const panel=document.createElement("lightcadence-ha-panel");
          const light={id:"a",name:"Reference A",entity_id:"light.a",available:true,area_id:null};
          const state={schema_version:1,instance_id:"phase-guide",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a"],sessions:[],targets:{},
            library:{revision:1,zones:[],scenes:[],scene_drafts:[],floorplans:[],persistent:true,fault:false}};
          window.phaseCalls=[];
          panel.hass={callWS:async msg=>{
            if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:[light]};
            const p=msg.payload;
            if(p){
              window.phaseCalls.push(structuredClone(p));
              if(p.op!=="effect_template_review")throw Error("unexpected command "+p.op);
              return {...structuredClone(state),effect_template_review:{instance_id:state.instance_id,revision:1,valid:true,duration_seconds:8,hardware_qualified:false,sample:{elapsed:p.sample_elapsed,positions:"ordered_devices",targets:{a:{nominal:{red:1,green:0,blue:0,brightness:.7},status:"preview_only"}},hardware_qualified:false}}};
            }
            return structuredClone(state);
          }};
          document.body.append(panel);
        });
        const main=page.locator("lightcadence-ha-panel");
        await main.getByText("Verbunden",{exact:true}).waitFor();
        await openExpert(main);
        await main.getByRole("button",{name:"Effekte und Shows",exact:false}).click();
        await main.getByLabel("Lichteffekt",{exact:true}).selectOption("timeline");
        await main.locator(".workspace label.lamp").filter({hasText:"Reference A"}).locator("input").check();
        const tl=main.locator("lightcadence-timeline"),overview=tl.getByRole("region",{name:"Showablauf"});
        await tl.getByRole("button",{name:"Lichtspur hinzufügen",exact:true}).click();
        await tl.getByLabel("Lichtspur 1 Name",{exact:true}).fill("Vorbereitung");
        await tl.getByLabel("Lichtspur 1 Name",{exact:true}).press("Tab");
        await tl.getByRole("button",{name:"Zeitabschnitt hinzufügen",exact:true}).click();
        await tl.getByLabel("Dauer",{exact:true}).fill("2");
        await tl.getByLabel("Dauer",{exact:true}).press("Tab");
        await tl.getByRole("button",{name:"Sanft ein- und ausblenden",exact:true}).click();
        assert.equal(await tl.getByLabel("Einblenden",{exact:true}).inputValue(),"1");
        assert.equal(await tl.getByLabel("Ausblenden",{exact:true}).inputValue(),"1");
        await tl.getByRole("button",{name:"Abschnitt ans Spurende kopieren",exact:true}).click();
        await tl.getByLabel("Dauer",{exact:true}).fill("6");
        await tl.getByLabel("Dauer",{exact:true}).press("Tab");
        await overview.getByText("8.00 s",{exact:true}).waitFor();
        assert.equal(await overview.locator(".phase-row").count(),2);
        await overview.getByRole("button",{name:"Abschnitt bearbeiten",exact:true}).nth(1).click();
        assert.equal(await tl.getByLabel("Beginn",{exact:true}).inputValue(),"2");
        await tl.getByRole("button",{name:"Mitte als Prüfpunkt wählen",exact:true}).click();
        const review=main.getByRole("region",{name:"Vorbereitete Show prüfen"});
        assert.equal(await review.getByLabel("Prüfzeitpunkt (Sekunden)",{exact:true}).inputValue(),"5");
        assert.deepEqual(await page.evaluate(()=>window.phaseCalls),[]);
        await review.getByRole("button",{name:"Gesamte vorbereitete Show prüfen",exact:true}).click();
        await review.getByRole("region",{name:"Berechnete Lichtziele"}).getByText("Berechnete Lichtziele · 5 s",{exact:true}).waitFor();
        const calls=await page.evaluate(()=>window.phaseCalls);
        assert.equal(calls.length,1);assert.equal(calls[0].op,"effect_template_review");assert.equal(calls[0].sample_elapsed,5);
        assert.deepEqual(calls[0].devices,["a"]);
        assert.deepEqual(calls[0].effect.tracks[0].clips.map(c=>[c.start,c.duration,c.fade_in,c.fade_out]),[[0,2,1,1],[2,6,1,1]]);
        await main.getByRole("button",{name:"Zeitablauf rückgängig",exact:true}).click();
        assert.equal(await review.getByRole("region",{name:"Berechnete Lichtziele"}).count(),0);
        await overview.getByText("4.00 s",{exact:true}).waitFor();
        assert.equal(await page.evaluate(()=>window.phaseCalls.length),1);
      }finally{await page.close();}
    }
  });

  await test("primary visual scene designer preserves nominal goals and inactive draft semantics",async()=>{
    for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      await page.goto(origin);
      await page.evaluate(async()=>{
        await customElements.whenDefined("lightcadence-ha-panel");
        document.querySelector("lightcadence-panel")?.remove();
        window.designCalls=[];
        const panel=document.createElement("lightcadence-ha-panel");
        const lights=["a","b","c","d","alias"].map(id=>({id,entity_id:"light."+id,name:"Lamp "+id,available:true,area_id:null}));
        const state={schema_version:1,instance_id:"designer",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a","b","c"],sessions:[],targets:{},
          library:{revision:1,zones:[],scenes:[],scene_drafts:[],floorplans:[{id:"floor",name:"Synthetic floor",revision:1,width:10,height:8,features:[{id:"lamp-a",kind:"lamp",name:"Placed A",points:[[2,2]],device_id:"a",zone_id:null,related_device_ids:["alias"]}]}],persistent:true,fault:false}};
        window.designState=state;
        panel.hass={callWS:async msg=>{
          if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:lights.slice(0,3),spatial_lights:lights};
          const p=msg.payload;if(p){window.designCalls.push(structuredClone(p));
            if(p.op==="scene_draft_create"){
              const devices=p.bindings.map((b,i)=>({key:"light-"+(i+1),entity_id:b.entity_id,related_entity_ids:[],source_registry_id:b.id,binding:b}));
              const original=Object.fromEntries(devices.map(d=>[d.key,null]));
              return {...structuredClone(state),prepared_scene_draft:{name:p.name,source_schema:"lightcadence-authored-scene.v1",devices,scenes:[{key:"scene",name:p.name,original,targets:structuredClone(original)}]}};
            }
            if(p.op==="scene_draft_review"){
              const scene=p.value.scenes[0],targets=Object.fromEntries(p.value.devices.map(d=>[d.key,{original:null,goal:scene.targets[d.key],device_id:d.binding.id,status:scene.targets[d.key]?"preview_only":"unchanged",ab_status:"blocked"}]));
              return {...structuredClone(state),scene_draft_review:{instance_id:state.instance_id,revision:state.library.revision,scene_key:"scene",name:scene.name,complete:false,comparison_ready:false,hardware_qualified:false,targets}};
            }
            if(p.op==="library_save"&&p.kind==="scene_drafts"){
              state.library.revision++;state.library.scene_drafts=[{...structuredClone(p.value),id:"draft",revision:state.library.revision}];
            }
          }
          return structuredClone(state);
        }};
        document.body.append(panel);
      });
      const main=page.locator("lightcadence-ha-panel");
      await main.getByText("Verbunden",{exact:true}).waitFor();
      await main.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
      await main.getByRole("button",{name:"Lichtstimmung gestalten",exact:true}).click();
      const designer=main.locator("lightcadence-scene-drafts").getByRole("region",{name:"Lichtstimmung gestalten"});
      await designer.getByLabel("Name der neuen Lichtstimmung",{exact:true}).fill("Abendlicht");
      assert.equal(await designer.getByLabel("Leuchte auswählen: Lamp alias",{exact:true}).count(),0);
      await designer.getByLabel("Szenenleuchten suchen",{exact:true}).fill("Lamp a");
      assert.equal(await designer.getByLabel("Leuchte auswählen: Lamp b",{exact:true}).count(),0);
      await designer.getByRole("button",{name:"Sichtbare Leuchten auswählen (1)",exact:true}).click();
      await designer.getByLabel("Szenenleuchten suchen",{exact:true}).fill("");
      assert.equal(await designer.getByLabel("Leuchte auswählen: Lamp a",{exact:true}).isChecked(),true);
      for(const id of ["b","c","d"])await designer.getByLabel("Leuchte auswählen: Lamp "+id,{exact:true}).check();
      await designer.getByText("· noch nicht eingerichtet",{exact:true}).waitFor();
      assert.equal(await page.evaluate(()=>window.designCalls.length),0);
      await designer.getByRole("button",{name:"Entwurf gestalten",exact:true}).click();
      await designer.getByText("Entwurf vorbereitet. Alle Leuchten zunächst unverändert.",{exact:true}).waitFor();
      const field=id=>designer.getByLabel("Lamp "+id+" – Licht in dieser Stimmung",{exact:true});
      for(const id of ["a","b","c","d"])assert.equal(await field(id).inputValue(),"unchanged");
      await field("a").selectOption("rgb");
      await designer.getByLabel("Lamp a – Farbe",{exact:true}).fill("#d08040");
      await designer.getByLabel("Lamp a – Helligkeit (%)",{exact:true}).fill("35");
      await field("b").selectOption("color_temp");
      await designer.getByLabel("Lamp b – Farbtemperatur",{exact:true}).fill("3000");
      await field("c").selectOption("off");
      await designer.getByRole("button",{name:"Rückgängig",exact:true}).click();
      assert.equal(await field("c").inputValue(),"unchanged");
      await designer.getByRole("button",{name:"Wiederholen",exact:true}).click();
      assert.equal(await field("c").inputValue(),"off");
      assert.equal(await field("d").inputValue(),"unchanged");
      const batch=designer.locator(".designer-batch");
      await batch.locator("summary").click();
      const copy=batch.getByRole("button",{name:"Zielwerte auf Auswahl übertragen",exact:true});
      const brightness=batch.getByRole("button",{name:"Helligkeit auf Auswahl übertragen",exact:true});
      assert.equal(await copy.isDisabled(),true);
      await batch.getByLabel("Gemeinsam bearbeiten: Lamp c",{exact:true}).check();
      await batch.getByLabel("Gemeinsam bearbeiten: Lamp d",{exact:true}).check();
      assert.equal(await brightness.isDisabled(),true);
      await batch.getByLabel("Zielwerte übernehmen von",{exact:true}).selectOption("light-1");
      await copy.click();
      for(const id of ["c","d"]){
        assert.equal(await field(id).inputValue(),"rgb");
        assert.equal(await designer.getByLabel("Lamp "+id+" – Farbe",{exact:true}).inputValue(),"#d08040");
        assert.equal(await designer.getByLabel("Lamp "+id+" – Helligkeit (%)",{exact:true}).inputValue(),"35");
      }
      await batch.getByLabel("Gemeinsame Helligkeit (%)",{exact:true}).fill("70");
      await batch.getByLabel("Gemeinsame Szenenfarbe",{exact:true}).fill("#2255aa");
      await batch.getByRole("button",{name:"Farbe auf Auswahl setzen",exact:true}).click();
      for(const id of ["c","d"]){
        assert.equal(await designer.getByLabel("Lamp "+id+" – Farbe",{exact:true}).inputValue(),"#2255aa");
        assert.equal(await designer.getByLabel("Lamp "+id+" – Helligkeit (%)",{exact:true}).inputValue(),"70");
      }
      await designer.getByRole("button",{name:"Rückgängig",exact:true}).click();
      // Undo deliberately clears selection; reselect explicitly.
      await batch.getByLabel("Gemeinsam bearbeiten: Lamp c",{exact:true}).check();
      await batch.getByLabel("Gemeinsam bearbeiten: Lamp d",{exact:true}).check();
      await batch.getByLabel("Gemeinsame Szenen-Farbtemperatur",{exact:true}).fill("3200");
      await batch.getByRole("button",{name:"Weißlicht auf Auswahl setzen",exact:true}).click();
      for(const id of ["c","d"]){assert.equal(await field(id).inputValue(),"color_temp");assert.equal(await designer.getByLabel("Lamp "+id+" – Farbtemperatur",{exact:true}).inputValue(),"3200");}
      await designer.getByRole("button",{name:"Rückgängig",exact:true}).click();
      await batch.getByLabel("Gemeinsam bearbeiten: Lamp c",{exact:true}).check();
      await batch.getByLabel("Gemeinsam bearbeiten: Lamp d",{exact:true}).check();
      await brightness.click();
      for(const id of ["c","d"])assert.equal(await designer.getByLabel("Lamp "+id+" – Helligkeit (%)",{exact:true}).inputValue(),"70");
      assert.equal(await designer.getByLabel("Lamp a – Helligkeit (%)",{exact:true}).inputValue(),"35");
      assert.equal(await field("b").inputValue(),"color_temp");
      await designer.getByRole("button",{name:"Rückgängig",exact:true}).click();
      for(const id of ["c","d"])assert.equal(await designer.getByLabel("Lamp "+id+" – Helligkeit (%)",{exact:true}).inputValue(),"35");
      await designer.getByRole("button",{name:"Rückgängig",exact:true}).click();
      assert.equal(await field("c").inputValue(),"off");
      assert.equal(await field("d").inputValue(),"unchanged");
      await batch.getByRole("button",{name:"Alle im Entwurf auswählen",exact:true}).click();
      assert.equal(await brightness.isDisabled(),true);
      await batch.getByRole("button",{name:"Auswahl ausschalten (Entwurf)",exact:true}).click();
      for(const id of ["a","b","c","d"])assert.equal(await field(id).inputValue(),"off");
      await designer.getByRole("button",{name:"Rückgängig",exact:true}).click();
      assert.equal(await field("a").inputValue(),"rgb");
      assert.equal(await field("b").inputValue(),"color_temp");
      assert.equal(await field("c").inputValue(),"off");
      assert.equal(await field("d").inputValue(),"unchanged");
      await batch.locator("summary").click();
      assert.deepEqual(await page.evaluate(()=>window.designCalls.map(p=>p.op)),["scene_draft_create"]);
      await designer.getByRole("button",{name:"Lichtstimmung prüfen",exact:true}).click();
      await designer.getByText("Vorschlag nicht vollständig – Details prüfen. Keine Geräteabnahme.",{exact:true}).waitFor();
      const reviewed=await page.evaluate(()=>window.designCalls.at(-1).value.scenes[0]);
      assert.deepEqual(reviewed.original,{"light-1":null,"light-2":null,"light-3":null,"light-4":null});
      assert.deepEqual(reviewed.targets,{"light-1":{state:"on",color_mode:"rgb",brightness:89,rgb_color:[208,128,64]},"light-2":{state:"on",color_mode:"color_temp",brightness:128,color_temp_kelvin:3000},"light-3":{state:"off"},"light-4":null});
      // Measure the actual enabled production button, not CSS literals.
      const save=designer.getByRole("button",{name:"Speichern und prüfen",exact:true});
      assert.equal(await save.isEnabled(),true);
      for(const accent of ["#03a9f4","#5b9ef5","#ffffff"]){
        const ratio=await save.evaluate((button,accent)=>{
          const host=button.getRootNode().host;
          host.style.setProperty("--primary-color",accent);
          const css=getComputedStyle(button),canvas=document.createElement("canvas");
          canvas.width=canvas.height=1;
          const ctx=canvas.getContext("2d",{willReadFrequently:true});
          const lum=color=>{ctx.clearRect(0,0,1,1);ctx.fillStyle=color;ctx.fillRect(0,0,1,1);const rgb=[...ctx.getImageData(0,0,1,1).data].slice(0,3).map(v=>{const x=v/255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4;});return .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2];};
          const values=[lum(css.color),lum(css.backgroundColor)].sort((a,b)=>b-a);
          host.style.removeProperty("--primary-color");
          return (values[0]+.05)/(values[1]+.05);
        },accent);
        assert.ok(ratio>=4.5,"Primary action contrast "+accent+": "+ratio);
      }
      await save.click();
      await designer.getByText("Entwurf geprüft. Keine Leuchte oder HA-Szene verändert.",{exact:true}).waitFor();
      assert.equal(await designer.getByRole("button",{name:"Entwurf speichern",exact:true}).isDisabled(),true);
      assert.equal(await designer.getByRole("button",{name:"Lichtstimmung bereitstellen",exact:true}).isDisabled(),true);
      const operations=await page.evaluate(()=>window.designCalls);
      assert.deepEqual(operations.map(p=>p.op),["scene_draft_create","scene_draft_review","library_save","scene_draft_review"]);
      assert.equal(operations[3].revision,2);assert.deepEqual(operations[3].value,operations[2].value);
      await field("c").selectOption("unchanged");
      await page.evaluate(()=>window.designState.library.revision++);
      await designer.getByText("Die Bibliothek oder Verbindung hat sich geändert. Lade den Entwurf erneut, bevor du weiterarbeitest.",{exact:true}).waitFor();
      assert.equal(await designer.getByRole("button",{name:"Entwurf speichern",exact:true}).isDisabled(),true);
      assert.equal(await designer.getByRole("button",{name:"Lichtstimmung prüfen",exact:true}).isDisabled(),true);
      assert.equal(await page.evaluate(()=>window.designCalls.length),4);
      await page.close();
    }
  });

  await test("reviewed saved mixed draft is published inactive and quick play uses explicit participants",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-ha-panel");
      document.querySelector("lightcadence-panel")?.remove();
      const p=document.createElement("lightcadence-ha-panel");
      const lights=["a","b","c","d"].map(id=>({id,entity_id:"light."+id,name:"Lamp "+id,available:true,area_id:null}));
      const devices=lights.map((l,i)=>({key:"light-"+(i+1),entity_id:l.entity_id,related_entity_ids:[],source_registry_id:l.id,binding:{id:l.id,entity_id:l.entity_id}}));
      const original=Object.fromEntries(devices.map(d=>[d.key,null]));
      const goals={"light-1":{state:"on",color_mode:"rgb",rgb_color:[255,0,0],brightness:128},"light-2":{state:"on",color_mode:"color_temp",color_temp_kelvin:3000,brightness:128},"light-3":{state:"off"},"light-4":null};
      const draft={name:"Abendlicht",source_schema:"lightcadence-authored-scene.v1",devices,scenes:[{key:"scene",name:"Abendlicht",original,targets:goals}],id:"draft-id",revision:1};
      const state={schema_version:1,instance_id:"mixed-engine",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a","b","c"],sessions:[],targets:{},
                   library:{revision:1,zones:[],scenes:[],scene_drafts:[draft],floorplans:[],persistent:true,fault:false}};
      window.fixedCalls=[];
      p.hass={callWS:async msg=>{
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights};
        const payload=msg.payload;
        if(payload){
          window.fixedCalls.push(structuredClone(payload));
          if(payload.op==="scene_draft_review"){
            const targets=Object.fromEntries(devices.map(d=>[d.key,{original:null,goal:goals[d.key],device_id:d.binding.id,status:goals[d.key]===null?"unchanged":goals[d.key].state==="off"?"off_preserved":"projected",ab_status:"blocked"}]));
            return {...structuredClone(state),scene_draft_review:{instance_id:state.instance_id,revision:state.library.revision,scene_key:"scene",name:"Abendlicht",complete:true,publish_ready:true,fingerprint:"b".repeat(64),targets,hardware_qualified:false}};
          }
          if(payload.op==="scene_draft_publish"){
            state.library.revision++;
            state.library.zones=[{id:"zone-fixed",name:"Abendlicht",revision:1,devices:["a","b","c"]}];
            state.library.scenes=[{id:"fixed-id",name:"Abendlicht",revision:payload.replace_scene_id?2:1,zone_id:"zone-fixed",stop_policy:"restore",draft_source:{draft_id:payload.draft_id,draft_revision:payload.draft_revision,scene_key:payload.scene_key},effect:{kind:"mixed_static",period_seconds:4,brightness:1,color:[1,0,0],width:.25,mixed_targets:{a:{red:1,green:0,blue:0,brightness:.5},b:{red:1,green:1,blue:1,brightness:.5,kelvin:3000},c:{red:0,green:0,blue:0,brightness:0,power_off:true},d:null}}}];
            return {...structuredClone(state),published_scene_id:"fixed-id"};
          }
          if(payload.op==="scene_start"){
            state.sessions=[{id:"active",zone_id:"zone-fixed",revision:1,phase:"running",devices:payload.devices,effect:{kind:"mixed_static"},scene_origin:{scene_id:"fixed-id",scene_revision:1,scene_name:"Abendlicht"}}];
          }
        }
        return structuredClone(state);
      }};
      document.body.append(p);
    });
    const main=page.locator("lightcadence-ha-panel");
    await main.getByText("Verbunden",{exact:true}).waitFor();
    await main.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
      await main.getByRole("button",{name:"Lichtstimmung gestalten",exact:true}).click();
    const designer=main.locator("lightcadence-scene-drafts").getByRole("region",{name:"Lichtstimmung gestalten"});
    await designer.getByLabel("Gespeicherter Entwurf",{exact:true}).selectOption("draft-id");
    const publish=designer.getByRole("button",{name:"Lichtstimmung bereitstellen",exact:true});
    assert.equal(await publish.isDisabled(),true);
    await designer.getByRole("button",{name:"Lichtstimmung prüfen",exact:true}).click();
    await publish.click();
    await designer.locator("p[role=status]:visible").filter({hasText:"Lichtstimmung bereitgestellt. Auf der Übersicht auswählen und ausdrücklich einschalten. Kein Licht geändert."}).waitFor();
    const calls=await page.evaluate(()=>window.fixedCalls);
    assert.deepEqual(calls.map(p=>p.op),["scene_draft_review","scene_draft_publish"]);
    assert.equal(calls[1].draft_id,"draft-id");assert.equal(calls[1].draft_revision,1);assert.equal(calls[1].fingerprint,"b".repeat(64));
    await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
    await main.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
      await main.locator(".home-summary .scene-card").getByRole("button",{name:"Details ansehen",exact:true}).click();
    await main.locator("#play").getByText("Lamp c: Aus",{exact:true}).waitFor();
    await main.locator("#play").getByText("Lamp d: Unverändert",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.fixedCalls.length),2);
    await main.locator("#play").getByRole("button",{name:"Bearbeiten",exact:true}).click();
    await designer.locator("p[role=status]:visible").filter({hasText:"Zugehöriger Entwurf geöffnet."}).waitFor();
    assert.equal(await designer.getByLabel("Gespeicherter Entwurf",{exact:true}).inputValue(),"draft-id");
    const update=designer.getByRole("button",{name:"Bereitgestellte Lichtstimmung aktualisieren",exact:true});
    assert.equal(await update.isDisabled(),true);
    await designer.getByRole("button",{name:"Lichtstimmung prüfen",exact:true}).click();
    await update.click();
    await designer.locator("p[role=status]:visible").filter({hasText:"Lichtstimmung aktualisiert. Bestehende Wiedergabe-ID erhalten. Kein Licht geändert."}).waitFor();
    const updated=await page.evaluate(()=>window.fixedCalls);
    assert.deepEqual(updated.map(p=>p.op),["scene_draft_review","scene_draft_publish","scene_draft_review","scene_draft_publish"]);
    assert.equal(updated[3].replace_scene_id,"fixed-id");
    await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
    await main.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
    assert.equal(await main.locator(".home-summary .scene-card").count(),1);
    await main.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Lichtstimmungen starten",exact:true}).click();
      await main.locator(".home-summary .scene-card").getByRole("button",{name:"Details ansehen",exact:true}).click();
    await main.locator("#play").getByRole("button",{name:"Lichtstimmung einschalten",exact:true}).click();
    await main.getByRole("button",{name:"Beenden: Abendlicht",exact:true}).waitFor();
    const start=await page.evaluate(()=>window.fixedCalls.at(-1));
    assert.equal(start.op,"scene_start");assert.deepEqual(start.devices,["a","b","c"]);
    await page.close();
  });

  await test("primary cached catalog freshness, connection loss and recovery never dispatch commands",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-ha-panel");
      document.querySelector("lightcadence-panel")?.remove();
      const p=document.createElement("lightcadence-ha-panel");
      const f=window.fresh={calls:[],offline:false,stall:false,release:null,lamps:[{id:"a",name:"Lampe A",entity_id:"light.a",available:true,area_id:null,observation:{source:"ha_cache",status:"cached_rgb",power:true,color_mode:"rgb",rgb:[255,0,0],brightness:100}}],sessions:[{id:"session",zone_id:"zone",phase:"running",revision:1,devices:["a"],effect:{kind:"static"},scene_origin:{scene_id:"saved-scene",scene_revision:1,scene_name:"Abendshow"}}]};
      const callWS=async msg=>{
        f.calls.push(structuredClone(msg));
        if(msg.payload)throw new Error("Unexpected command");
        if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:structuredClone(f.lamps)};
        if(f.offline)throw new Error("State unavailable");
        if(f.stall)await new Promise(resolve=>f.release=resolve);
        return {schema_version:1,instance_id:"fresh-instance",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a"],sessions:structuredClone(f.sessions),targets:{},library:{revision:1,zones:[],scenes:[],persistent:true,fault:false}};
      };
      f.change=()=>p.hass={callWS,states:{"light.a":{state:f.lamps[0].available?"on":"unavailable"}}};
      f.change();document.body.append(p);
    });
    const main=page.locator("lightcadence-ha-panel");
    await main.getByText("Verbunden",{exact:true}).waitFor();
    await main.getByRole("button",{name:/Alle Leuchten/}).click();
    const card=main.locator(".light-card:visible");
    await card.getByText("Lampe A",{exact:true}).waitFor();
    await page.evaluate(()=>{window.fresh.lamps[0].name="Aktualisierte Lampe";window.fresh.lamps[0].available=false;window.fresh.change();});
    await card.getByText("Aktualisierte Lampe",{exact:true}).waitFor({timeout:8000});
    await card.getByText("HA meldet nicht verfügbar",{exact:true}).waitFor();
    await page.evaluate(()=>window.fresh.offline=true);
    await main.getByText("Nicht verbunden",{exact:true}).waitFor();
    await main.getByText("Aktueller Wiedergabestatus unbekannt",{exact:true}).waitFor();
    await main.getByText(/Zuletzt gemeldet: 1 aktive Wiedergaben/).waitFor();
    await card.getByText("Zuletzt bekannt: HA meldet nicht verfügbar",{exact:true}).waitFor();
    assert.equal(await main.getByRole("button",{name:"Beenden: Abendshow",exact:true}).isDisabled(),true);
    await main.getByText("Alternativer Stoppweg für gespeicherte Lichtstimmungen",{exact:true}).click();
    await main.getByText("lightcadence.stop_scene",{exact:true}).waitFor();
    await page.evaluate(()=>{window.fresh.offline=false;window.fresh.sessions=[];});
    await main.getByText("Verbunden",{exact:true}).waitFor();
    await main.getByText("0 aktive Wiedergaben",{exact:true}).waitFor();
    await page.evaluate(()=>window.fresh.stall=true);
    await page.waitForFunction(()=>typeof window.fresh.release==="function");
    await main.getByText("Nicht verbunden",{exact:true}).waitFor({timeout:8000});
    const count=await page.evaluate(()=>window.fresh.calls.filter(x=>x.type==="lightcadence/state").length);
    await page.waitForTimeout(1100);
    assert.equal(await page.evaluate(()=>window.fresh.calls.filter(x=>x.type==="lightcadence/state").length),count);
    await page.evaluate(()=>{window.fresh.stall=false;window.fresh.release();});
    await main.getByText("Verbunden",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>window.fresh.calls.filter(x=>x.payload).length),0);
    await page.close();
  });



  await test("primary calibration keeps an uncertain start and allows only an explicit identical retry or discard",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});
    try{
      await page.goto(origin);
      await page.evaluate(async()=>{
        await customElements.whenDefined("lightcadence-ha-panel");
        document.querySelector("lightcadence-panel")?.remove();
        const p=document.createElement("lightcadence-ha-panel");
        const lamps=[{id:"a",name:"Referenz",entity_id:"light.a",available:true,transport:{kind:"yeelight_tcp",ct_min_kelvin:2700,ct_max_kelvin:6500}},
          {id:"b",name:"Tresen",entity_id:"light.b",available:true,transport:{kind:"tuya_v35"}}].map(l=>({...l,area_id:"living",area_name:"Wohnzimmer",setup:{configured:true,configured_transport:l.transport.kind,shared_ha_device:false,capabilities:{source:"ha_state",color_modes:["rgb"]}}}));
        const s={schema_version:1,instance_id:"calibration-one",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,
          enrolled_devices:["a","b"],sessions:[],targets:{},transport_status:{},tuya_static_readback:{},calibration_bindings:{a:{model:"synthetic",firmware:"1",transport:"yeelight_tcp"},b:{model:"synthetic",firmware:"1",transport:"tuya_v35"}},
          library:{revision:1,zones:[],scenes:[],calibrations:[],calibration_drafts:[],persistent:true,fault:false}};
        const f=window.calibrationPending={calls:[],state:s,mode:"lost"};
        const linear=v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;};
        p.hass={callWS:async msg=>{
          if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:lamps};
          if(msg.payload){const v=msg.payload;f.calls.push(structuredClone(v));
            if(v.op==="calibration_start"){
              if(f.mode==="conflict")throw {code:"device_conflict"};
              if(!s.sessions.length){const a={id:"compare",zone_id:"Calibration comparison",phase:"running",revision:1,generation:1,devices:v.devices,effect:{kind:"static"},comparison:{reference:v.reference,targets:Object.fromEntries(Object.entries(v.targets).map(([id,t])=>[id,t.kelvin?{red:1,green:1,blue:1,kelvin:t.kelvin,brightness:t.brightness}:{red:linear(t.rgb[0]),green:linear(t.rgb[1]),blue:linear(t.rgb[2]),brightness:t.brightness}]))}};
                s.sessions=[a];s.transport_status=Object.fromEntries(a.devices.map(id=>[id,{session_id:a.id,generation:1,outcome:"submitted_unverified"}]));}
              if(f.mode==="lost")throw {code:"engine_error"};
            }else if(v.op==="calibration_adjust"){
              const a=s.sessions.find(row=>row.id===v.session_id);
              if(!a||a.revision!==v.revision)throw {code:"stale_revision"};
              a.revision++;a.generation++;
              a.comparison.targets=Object.fromEntries(Object.entries(v.targets).map(([id,t])=>[id,t.kelvin?{red:1,green:1,blue:1,kelvin:t.kelvin,brightness:t.brightness}:{red:linear(t.rgb[0]),green:linear(t.rgb[1]),blue:linear(t.rgb[2]),brightness:t.brightness}]));
              s.transport_status=Object.fromEntries(a.devices.map(id=>[id,{session_id:a.id,generation:a.generation,outcome:"submitted_unverified"}]));
              // Do not advance the separate Tuya readback on command acceptance.
            }else if(v.op==="stop"){s.sessions=[];s.transport_status={};}
            else throw Error("unexpected command "+v.op);
          }return structuredClone(s);
        }};
        document.body.append(p);
      });
      const main=page.locator("lightcadence-ha-panel"),nav=main.getByRole("navigation",{name:"Funktionsbereiche"});
      await main.getByText("Verbunden",{exact:true}).waitFor();
      await openExpert(main);
      await nav.getByRole("button",{name:"Geräte verwalten",exact:true}).click();
      await main.getByRole("button",{name:"Farbe und Helligkeit abgleichen: Tresen",exact:true}).click();
      const cal=main.locator("lightcadence-calibration");
      await cal.getByRole("button",{name:"Als Vergleichsleuchte übernehmen",exact:true}).click();
      assert.equal(await cal.getByLabel("Vergleichsleuchte",{exact:true}).inputValue(),"b");
      await cal.getByLabel("Weißlichtvergleich (Kelvin)",{exact:true}).check();
      await cal.getByLabel("Referenzleuchte",{exact:true}).selectOption("a");
      await cal.getByRole("button",{name:"Weißlicht: Warmweiß (1)",exact:true}).click();
      await cal.getByRole("button",{name:"Referenz: Warmweiß",exact:true}).click();
      await cal.getByText("Vergleich · Tresen",{exact:true}).waitFor();
      await cal.getByText("RGB-Weißlichtabgleich",{exact:true}).waitFor();
      await cal.getByRole("button",{name:"+ 5 %",exact:true}).click();
      assert.equal(await cal.getByLabel("Angepasste Helligkeit (%)",{exact:true}).inputValue(),"55");
      await cal.getByLabel("Angepasste Farbe",{exact:true}).fill("#ffc090");
      assert.deepEqual(await page.evaluate(()=>window.calibrationPending.calls),[]);
      await cal.getByRole("button",{name:"Vergleich starten",exact:true}).click();
      const pending=main.locator("#calibration-pending");
      await pending.getByRole("heading",{name:"Lichtabgleich noch nicht bestätigt"}).waitFor();
      assert.equal(await cal.getByRole("button",{name:"Weißlichtpunkt festhalten"}).isDisabled(),true);
      await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
      await nav.getByRole("button",{name:"Licht steuern",exact:false}).click();
      assert.equal(await main.getByLabel("Leuchtenfarbe",{exact:true}).isDisabled(),true);
      assert.equal(await main.getByRole("button",{name:"Farbe anwenden",exact:true}).count(),0);
      await main.getByRole("button",{name:"Offenen Lichtabgleich prüfen",exact:true}).click();
      await page.evaluate(()=>window.calibrationPending.mode="conflict");
      await pending.getByRole("button",{name:"Gleiche Vergleichsanfrage prüfen"}).click();
      await main.locator(".toolbar").getByText(/bereits belegt/).waitFor();
      await page.evaluate(()=>window.calibrationPending.mode="confirmed");
      await pending.getByRole("button",{name:"Gleiche Vergleichsanfrage prüfen"}).click();
      await pending.waitFor({state:"detached"});
      await cal.getByText("Tresen: Native Rücklesung ausstehend. Keine optische Bestätigung.",{exact:true}).waitFor();
      assert.equal(await cal.getByRole("button",{name:"Weißlichtpunkt festhalten"}).isDisabled(),true);
      await page.evaluate(()=>window.calibrationPending.state.tuya_static_readback={b:{session_id:"compare",generation:1,outcome:"confirmed"}});
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await cal.getByText("Ausgabe gesendet – beide Leuchten visuell prüfen, erst dann Messpunkt festhalten.",{exact:true}).waitFor();
      assert.equal(await cal.getByRole("button",{name:"Weißlichtpunkt festhalten"}).isDisabled(),false);
      const calls=await page.evaluate(()=>window.calibrationPending.calls);
      assert.equal(calls.length,3);assert.deepEqual(calls[0],calls[1]);assert.deepEqual(calls[1],calls[2]);
      assert.deepEqual(calls[0].targets,{a:{kelvin:2700,brightness:.5},b:{rgb:[255,192,144],brightness:.55}});
      // The active pair is adjusted without another Start/Apply action.
      const direct=cal.getByLabel("Vergleichshelligkeit direkt einstellen",{exact:true});
      await direct.evaluate(el=>{el.value="60";el.dispatchEvent(new Event("input",{bubbles:true}));});
      assert.equal(await page.evaluate(()=>window.calibrationPending.calls.length),3);
      await direct.evaluate(el=>el.dispatchEvent(new Event("change",{bubbles:true})));
      await page.waitForFunction(()=>window.calibrationPending.calls.length===4);
      await cal.getByText("Tresen: Native Rücklesung ausstehend. Keine optische Bestätigung.",{exact:true}).waitFor();
      assert.equal(await cal.getByRole("button",{name:"Weißlichtpunkt festhalten"}).isDisabled(),true);
      assert.deepEqual(await page.evaluate(()=>window.calibrationPending.calls[3]),{op:"calibration_adjust",instance_id:"calibration-one",session_id:"compare",revision:1,targets:{a:{kelvin:2700,brightness:.5},b:{rgb:[255,192,144],brightness:.6}}});
      await page.evaluate(()=>window.calibrationPending.state.tuya_static_readback={b:{session_id:"compare",generation:2,outcome:"confirmed"}});
      await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
      await cal.getByText("Ausgabe gesendet – beide Leuchten visuell prüfen, erst dann Messpunkt festhalten.",{exact:true}).waitFor();
      await direct.evaluate(el=>el.dispatchEvent(new Event("change",{bubbles:true})));
      assert.equal(await page.evaluate(()=>window.calibrationPending.calls.length),4);
      await cal.getByRole("button",{name:"Referenz: Tageslicht",exact:true}).click();
      await page.waitForFunction(()=>window.calibrationPending.calls.length===5);
      assert.deepEqual(await page.evaluate(()=>window.calibrationPending.calls[4].targets),{a:{kelvin:5000,brightness:.5},b:{rgb:[255,192,144],brightness:.6}});
      await cal.getByText("Tresen: Native Rücklesung ausstehend. Keine optische Bestätigung.",{exact:true}).waitFor();
      await cal.getByRole("button",{name:"Vergleich beenden und Licht wiederherstellen"}).click();
      await cal.getByRole("button",{name:"Vergleich starten",exact:true}).waitFor();
      await page.evaluate(()=>window.calibrationPending.mode="lost");
      await cal.getByRole("button",{name:"Vergleich starten",exact:true}).click();
      await pending.waitFor();
      await page.evaluate(()=>{const s=window.calibrationPending.state;s.instance_id="calibration-two";s.sessions=[];s.transport_status={};});
      await pending.getByText("Die Anfrage gehört zu einer früheren Engine. Sie wird nicht erneut gesendet.",{exact:true}).waitFor();
      assert.equal(await pending.getByRole("button",{name:"Gleiche Vergleichsanfrage prüfen"}).count(),0);
      await pending.getByText("Vergleichsanfrage verwerfen",{exact:true}).click();
      assert.equal(await pending.getByRole("button",{name:"Vergleichsanfrage bewusst verwerfen"}).isDisabled(),true);
      await pending.getByLabel("Ich habe die Vergleichsleuchten geprüft.",{exact:true}).check();
      await pending.getByRole("button",{name:"Vergleichsanfrage bewusst verwerfen"}).click();
      await pending.waitFor({state:"detached"});
      const last=await page.evaluate(()=>window.calibrationPending.calls);
      assert.deepEqual(last.map(x=>x.op),["calibration_start","calibration_start","calibration_start","calibration_adjust","calibration_adjust","stop","calibration_start"]);
      assert.notEqual(last[0].request_id,last[6].request_id);
    }finally{await page.close();}
  });

  await test("primary compact mobile overview exposes rooms, scene shortcut and stop without light commands",async()=>{
    for(const spec of [{width:390,height:844,zoom:1},{width:320,height:640,zoom:1},{width:640,height:1280,zoom:2}]){
      const page=await browser.newPage({viewport:{width:spec.width,height:spec.height}});
      try{
        await page.goto(origin);
        await page.evaluate(async zoom=>{
          await customElements.whenDefined("lightcadence-ha-panel");
          document.querySelector("lightcadence-panel")?.remove();
          document.body.style.zoom=String(zoom);
          document.body.style.margin="0";
          const p=document.createElement("lightcadence-ha-panel");
          const lamps=Array.from({length:12},(_,i)=>({id:"l"+i,name:"Leuchte "+(i+1),entity_id:"light.l"+i,available:true,
            area_id:"r"+i,area_name:i===0?"Wohnzimmer":"Raum "+(i+1)}));
          const effect={kind:"static",period_seconds:4,brightness:.5,color:[1,.5,0],width:.25};
          const state={schema_version:1,instance_id:"mobile",output_mode:"physical_candidate",physical_output_enabled:true,
            hardware_qualified:false,enrolled_devices:lamps.map(l=>l.id),sessions:[],targets:{},
            library:{revision:1,zones:[{id:"z",name:"Wohnzimmer",revision:1,devices:["l0"]}],
              scenes:Array.from({length:16},(_,i)=>({id:"s"+i,name:"Lichtstimmung "+(i+1),zone_id:"z",revision:1,effect,stop_policy:"restore"})),
              floorplans:[],calibrations:[],persistent:true,fault:false}};
          const f=window.mobileLayout={calls:[],state};
          p.hass={callWS:async msg=>{
            f.calls.push(structuredClone(msg));
            if(msg.type==="lightcadence/catalog")return {schema_version:1,entries:["primary"],physical_output_enabled:true,lights:lamps};
            if(msg.payload){if(msg.payload.op!=="stop")throw new Error("Unexpected light command");state.sessions=[];}
            return structuredClone(state);
          }};
          document.body.append(p);
        },spec.zoom);
        const main=page.locator("lightcadence-ha-panel");
        await main.getByText("Verbunden",{exact:true}).waitFor();
        await main.locator(".room-card").first().waitFor();
        const layout=await page.evaluate(zoom=>{
          const host=document.querySelector("lightcadence-ha-panel"),root=host.shadowRoot,m=root.querySelector("main");
          const top=host.getBoundingClientRect().top;
          const rect=q=>root.querySelector(q).getBoundingClientRect();
          return {width:m.clientWidth,scrollWidth:m.scrollWidth,firstRoom:(rect(".room-card").top-top)/zoom,
            roomBottom:(rect(".room-card").bottom-top)/zoom,sceneShortcut:(rect(".home-heading button").top-top)/zoom,
            firstSceneCount:root.querySelectorAll(".scene-card").length,firstLampCount:root.querySelectorAll(".light-card").length,
            touch:[...root.querySelectorAll(".primary-workspace .quick-tile,.primary-workspace .expert-nav>summary,.primary-workspace .safety-notice>summary,.home-heading button")].filter(e=>e.getBoundingClientRect().height>0).every(e=>e.getBoundingClientRect().height/zoom>=43.9)};
        },spec.zoom);
        assert.ok(layout.scrollWidth<=layout.width+1,JSON.stringify(layout));
        assert.ok(layout.firstRoom<=560&&layout.roomBottom<=spec.height/spec.zoom,JSON.stringify(layout));
        assert.ok(layout.sceneShortcut<=500,JSON.stringify(layout));
        assert.equal(layout.firstSceneCount,0);assert.equal(layout.firstLampCount,0);
        assert.ok(layout.touch,JSON.stringify(layout));
        console.log("PRIMARY_MOBILE_LAYOUT",JSON.stringify({...spec,...layout}));
        const details=main.locator(".safety-notice");
        assert.equal(await details.getAttribute("open"),null);
        await details.locator("summary").click();
        await details.getByText(/Home Assistant und Google Home können das Licht unabhängig verändern/).waitFor();
        await details.locator("summary").click();
        await main.getByRole("button",{name:"Zu Lichtstimmungen",exact:true}).click();
        await page.waitForFunction(()=>{const e=document.querySelector("lightcadence-ha-panel").shadowRoot.querySelector("#home-scenes");return e.getBoundingClientRect().top>=0&&e.getBoundingClientRect().top<innerHeight/2&&e===e.getRootNode().activeElement;});
        await main.getByRole("searchbox",{name:"Lichtstimmungen suchen"}).fill("Lichtstimmung 1");
        assert.ok(await main.locator(".scene-card").count()>0);
        await main.getByRole("searchbox",{name:"Lichtstimmungen suchen"}).fill("");
        assert.equal(await main.locator(".scene-card").count(),16);
        await main.locator(".scene-card").first().getByRole("button",{name:"Details ansehen",exact:true}).click();
        await main.locator("#play").getByRole("heading",{name:"Lichtstimmung 1",exact:true}).waitFor();
        assert.equal(await page.evaluate(()=>window.mobileLayout.calls.filter(x=>x.payload).length),0);
        await page.evaluate(()=>{window.mobileLayout.state.sessions=[{id:"running",zone_id:"z",phase:"running",revision:1,generation:1,devices:["l0"],effect:{kind:"static"},scene_origin:{scene_id:"s0",scene_revision:1,scene_name:"Lichtstimmung 1"}}]});
        const bar=main.locator(".session-bar");
        await bar.getByRole("button",{name:"Beenden: Lichtstimmung 1",exact:true}).waitFor();
        await main.getByRole("navigation",{name:"Funktionsbereiche"}).getByRole("button",{name:"Räume",exact:true}).click();
        await bar.getByRole("button",{name:"Beenden: Lichtstimmung 1",exact:true}).click();
        await bar.getByText("0 aktive Wiedergaben",{exact:true}).waitFor();
        assert.deepEqual(await page.evaluate(()=>window.mobileLayout.calls.filter(x=>x.payload).map(x=>x.payload.op)),["stop"]);
      }finally{await page.close();}
    }
  });


  await test("primary device catalog classifies visible lamps and filters without output",async()=>{
    for(const viewport of [{width:1280,height:850},{width:390,height:844}]){
      const page=await browser.newPage({viewport});
      try{
        await page.goto(origin);
        await page.evaluate(async()=>{
          await customElements.whenDefined("lightcadence-ha-panel");
          document.querySelector("lightcadence-panel")?.remove();
          const panel=document.createElement("lightcadence-ha-panel");
          window.deviceCalls=[];
          const row=(id,name,area,configured,route,modes,available=true)=>({id,name,entity_id:"light."+id,area_id:area,area_name:area,available,
            setup:{configured,configured_transport:configured?"tuya_v35":null,suggested_route:configured?null:route,shared_ha_device:false,capabilities:{source:"ha_state",color_modes:modes}}});
          const lamps=[row("a","Fixture A","Room One",true,null,["rgb"]),row("b","Fixture B","Room One",false,"tuya_native",["hs"]),row("c","Fixture C","Room Two",false,"ha_output",["onoff"],false),row("d","Dimmer D","Room Three",false,"ha_output",["brightness"]),row("e","Dimmer E","Room Three",false,"ha_output",["brightness"])];
          lamps[3].setup.ha_candidate_digest="d".repeat(64);lamps[4].setup.ha_candidate_digest="e".repeat(64);
          const state={schema_version:1,instance_id:"devices",output_mode:"physical_candidate",physical_output_enabled:true,hardware_qualified:false,enrolled_devices:["a"],sessions:[],targets:{},library:{revision:0,zones:[],scenes:[],persistent:true,fault:false}};
          window.deviceState=state;
          lamps[0].transport={kind:"tuya_v35",interval_seconds:1};
          // HA may not report a colour mode while the known enrolled RGB
          // contract remains available. Do not invent a fresh HA observation.
          lamps[0].setup.capabilities={source:"unknown",color_modes:[]};
          lamps[0].setup.configured_controls={source:"enrolled_profile",controls:["brightness","rgb"],static_only:false};
          panel.hass={callWS:async msg=>{
            window.deviceCalls.push(structuredClone(msg));
            if(msg.payload?.op==="start"){const v=msg.payload;state.sessions=[{id:"live-one",zone_id:v.zone_id,phase:"running",revision:1,generation:1,devices:v.devices,effect:v.effect}];}
            if(msg.payload?.op==="live_static"){const v=msg.payload;const row=state.sessions[0];row.revision++;row.generation++;row.effect={...row.effect,color:v.color,brightness:v.brightness};}
            if(msg.payload?.op==="stop")state.sessions=[];
            if(msg.type==="lightcadence/prepare_ha_batch")return structuredClone({instance_id:"devices",activated:false,device_io:false,hardware_qualified:false,document:{schema_version:1,owner_hardware_test:true,devices:[...(state.ha_extension_profiles??[]),...msg.devices.map(x=>({ha_registry_id:x.id,binding_sha256:x.binding_sha256,transport:"ha_reported_dimmer",interval:1}))]}});
            // Real HA WebSocket messages cross a JSON serialization boundary.
            return structuredClone(msg.type==="lightcadence/catalog"?{schema_version:1,entries:["primary"],physical_output_enabled:true,lights:[lamps[0]],spatial_lights:lamps}:state);
          }};
          document.body.append(panel);
        });
        const main=page.locator("lightcadence-ha-panel");
        await main.getByText("Verbunden",{exact:true}).waitFor();
        await openExpert(main);
        await main.getByRole("button",{name:"Geräte verwalten",exact:true}).click();
        const devices=main.locator(".device-page");
        await devices.getByRole("heading",{name:"Geräte verwalten",exact:true}).waitFor();
        assert.equal(await main.locator(".home-summary").count(),0);
        await devices.getByText("5 sichtbare HA-Leuchten · 1 eingerichtet · 4 noch nicht eingerichtet",{exact:true}).waitFor();
        await devices.getByText("In LightCadence: Helligkeit · Farben",{exact:true}).waitFor();
        await devices.getByText("Aus vorhandenem Geräteprofil, keine neue Geräteabfrage.",{exact:true}).waitFor();
        await devices.getByText("Tuya: lokales Profil prüfen",{exact:true}).waitFor();
        await devices.getByText("HA-Ausgabeweg noch nicht eingerichtet",{exact:true}).first().waitFor();
        await devices.getByLabel("Aufnahme auswählen: Dimmer D").check();
        await devices.getByLabel("Aufnahme auswählen: Dimmer E").check();
        await devices.getByRole("button",{name:"Auswahl gemeinsam vorbereiten"}).click();
        await devices.getByText("Aufnahme vorbereitet – noch keine Leuchte aktiviert.").waitFor();
        await devices.getByRole("button",{name:"Inaktiven Aufnahmekandidaten speichern"}).waitFor();
        assert.equal(await page.evaluate(()=>window.deviceCalls.filter(msg=>msg.type==="lightcadence/prepare_ha_batch")[0].devices.length),2);
        await devices.getByRole("button",{name:"Auswahl leeren"}).click();
        await page.evaluate(()=>{window.deviceState.ha_extension_profiles=[{ha_registry_id:"old",transport:"ha_reported_dimmer",binding_sha256:"a".repeat(64),interval:2}];});
        await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
        await devices.getByLabel("Aufnahme auswählen: Dimmer D").check();
        await devices.getByRole("button",{name:"Auswahl gemeinsam vorbereiten"}).click();
        await devices.getByText("1 neue · 1 erhaltene Profile. Lokale Aktivierung ist ein separater Schritt.",{exact:true}).waitFor();
        await devices.getByRole("button",{name:"Inaktiven Aufnahmekandidaten speichern"}).waitFor();
        await page.evaluate(()=>{window.deviceState.ha_extension_profiles[0].interval=3;});
        await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
        await devices.getByRole("button",{name:"Inaktiven Aufnahmekandidaten speichern"}).waitFor({state:"detached"});
        await devices.getByText("Die Geräteprofile haben sich geändert. Auswahl erneut vorbereiten.",{exact:true}).waitFor();
        await devices.getByRole("button",{name:"Auswahl leeren"}).click();
        await devices.getByLabel("Gerätestatus filtern").selectOption("missing");
        assert.equal(await devices.getByRole("heading",{name:"Fixture A",exact:true}).count(),0);
        await devices.getByRole("heading",{name:"Fixture B",exact:true}).waitFor();
        await devices.getByLabel("Leuchten suchen").fill("Room Two");
        await devices.getByRole("heading",{name:"Fixture C",exact:true}).waitFor();
        assert.equal(await devices.getByRole("heading",{name:"Fixture B",exact:true}).count(),0);
        await devices.getByLabel("Leuchten suchen").fill("unmatched");
        await devices.getByText("Keine Leuchten passen zur Auswahl.",{exact:true}).waitFor();
        await devices.getByLabel("Leuchten suchen").fill("");
        await devices.getByLabel("Gerätestatus filtern").selectOption("configured");
        await devices.getByText("Tuya LAN 3.5",{exact:true}).waitFor();
        await main.getByRole("button",{name:"Zur Übersicht",exact:true}).click();
        const nav=main.getByRole("navigation",{name:"Funktionsbereiche"});
        assert.equal(await nav.getByRole("button",{name:"Geräte verwalten",exact:false}).isVisible(),false);
        await nav.locator("details.expert-nav > summary").click();
        await openExpert(main);
        await nav.getByRole("button",{name:"Geräte verwalten",exact:false}).click();
        await devices.getByText("Tuya LAN 3.5",{exact:true}).waitFor();
        await devices.getByRole("button",{name:"Einzeltest vorbereiten: Fixture A"}).click();
        await main.locator("#setup").waitFor();
        await main.getByRole("button",{name:"Lichtshow starten",exact:true}).waitFor();
        assert.equal(await page.evaluate(()=>window.deviceCalls.filter(msg=>msg.payload).length),0);
        await main.getByRole("button",{name:"Lichtshow starten",exact:true}).click();
        const live=main.getByRole("region",{name:"Live-Lichtregie"});
        await live.getByRole("button",{name:"Blau",exact:true}).click();
        await live.getByRole("button",{name:"Blau",exact:true,pressed:true}).waitFor();
        await live.getByLabel("Live-Helligkeit").evaluate(el=>{el.value="0.6";el.dispatchEvent(new Event("input",{bubbles:true}));});
        await live.getByText("60%",{exact:true}).waitFor();
        await live.getByLabel("Live-Helligkeit").dispatchEvent("change");
        await page.waitForFunction(()=>window.deviceCalls.filter(x=>x.payload?.op==="live_static").length===2);
        await main.locator(".toolbar").getByText("Live-Ziel übernommen.",{exact:false}).waitFor();
        await main.getByRole("button",{name:"Wiedergabe beenden",exact:true}).click();
        assert.deepEqual(await page.evaluate(()=>window.deviceCalls.filter(msg=>msg.payload).map(x=>x.payload.op)),["start","live_static","live_static","stop"]);
        assert.deepEqual(await page.evaluate(()=>window.deviceCalls.filter(x=>x.payload?.op==="live_static").map(x=>[x.payload.session_id,x.payload.revision,x.payload.color,x.payload.brightness])),[["live-one",1,[0,0,1],.3],["live-one",2,[0,0,1],.6]]);
      }finally{await page.close();}
    }
  });

  await test("native workspaces have immutable separate catalogs and no fallback",async()=>{
    const page=await browser.newPage({viewport:{width:1200,height:850}});
    await page.goto(origin);
    await page.evaluate(async()=>{
      await customElements.whenDefined("lightcadence-ha-panel");
      document.querySelector("lightcadence-panel")?.remove();
      window.scopeCalls=[];window.primaryOffline=false;
      const hass={callWS:async msg=>{
        window.scopeCalls.push(structuredClone(msg));
        const sim=msg.workspace==="simulation"||msg.entry_id==="sim";
        const id=sim?"sim":"primary";
        if(!sim&&window.primaryOffline)throw new Error("Primary unavailable");
        const lamp={id:sim?"sim-a":"real-a",name:sim?"Virtual A":"Physical A",entity_id:"light.a",available:true,area_id:null};
        if(msg.type==="lightcadence/catalog"){
          if(!msg.workspace)throw new Error("Unscoped catalog");
          return {schema_version:1,entries:[id],lights:[lamp],physical_output_enabled:!sim,...(sim?{simulation_only:true,native_simulation:true,private_reference:true}:{})};
        }
        return {schema_version:1,instance_id:id+"-instance",output_mode:sim?"simulation":"physical_candidate",physical_output_enabled:!sim,hardware_qualified:false,enrolled_devices:[lamp.id],sessions:[],targets:{},library:{revision:0,zones:[],scenes:[],persistent:true,fault:false},...(sim?{simulation_only:true}:{})};
      }};
      for(const tag of ["lightcadence-ha-panel","lightcadence-simulation-panel"]){const p=document.createElement(tag);p.hass=hass;document.body.append(p);}
    });
    const main=page.locator("lightcadence-ha-panel"),sim=page.locator("lightcadence-simulation-panel");
    await main.getByText("Verbunden",{exact:true}).waitFor();await sim.getByText("Connected",{exact:true}).waitFor();
    assert.equal(await main.getByText("Virtual A",{exact:false}).count(),0);
    assert.equal(await sim.getByText("Physical A",{exact:false}).count(),0);
    await page.evaluate(()=>window.primaryOffline=true);
    await main.getByRole("button",{name:"Aktualisieren",exact:true}).click();
    await main.getByText("Nicht verbunden",{exact:true}).waitFor();
    await sim.getByText("Connected",{exact:true}).waitFor();
    const calls=await page.evaluate(()=>window.scopeCalls.filter(x=>x.type==="lightcadence/catalog"));
    assert.ok(calls.some(x=>x.workspace==="primary")&&calls.some(x=>x.workspace==="simulation"));
    assert.ok(calls.every(x=>["primary","simulation"].includes(x.workspace)));
    await page.close();
  });
} finally {await browser.close();await new Promise(resolve=>server.close(resolve));}
