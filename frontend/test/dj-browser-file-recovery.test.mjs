import {test} from "node:test";
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright";
const child=spawn("python",["-B",fileURLToPath(new URL("../../deployment/capture/browser_file_fixture.py",import.meta.url))],{stdio:["ignore","pipe","inherit"]});
const rl=createInterface({input:child.stdout});
const [port]=await once(rl,"line");
const origin="http://127.0.0.1:"+port;
const browser=await chromium.launch();
const get=()=>fetch(origin+"/state").then(r=>r.json());
const fault=async f=>{await fetch(origin+"/fault",{method:"POST",body:JSON.stringify({fault:f})});};
const wav=Buffer.alloc(44+48000*2*18);
wav.write("RIFF",0);wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(48000,24);wav.writeUInt32LE(96000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(wav.length-44,40);
// Zero PCM proves silence is live, not fictitious beats or a lost source.
async function player(page){
  await page.goto(origin);
  const state=await get();
  await page.evaluate(async instance=>{
    await customElements.whenDefined("lightcadence-local-audio");
    const el=document.createElement("lightcadence-local-audio");
    el.available=true;el.instance=instance;el.entry="review";
    el.sender=async payload=>{
      const response=await fetch("/frame",{method:"POST",body:JSON.stringify(payload)});
      const reply=await response.json();
      if(reply.error)throw reply.error;
      return reply.result;
    };
    document.body.append(el);
  },state.instance);
  const el=page.locator("lightcadence-local-audio");
  await el.getByLabel("Musikdatei",{exact:true}).setInputFiles({name:"synthetic-silence.wav",mimeType:"audio/wav",buffer:wav});
  await el.getByRole("button",{name:"Musik abspielen",exact:true}).click();
  for(let i=0;i<50&&(await get()).sources[0]?.status!=="live";i++)await new Promise(r=>setTimeout(r,100));
  const live=await get();assert.equal(live.sources[0]?.status,"live",JSON.stringify({records:live.records,msg:await el.getByRole("status").textContent()}));
  return el;
}
async function stop(el){await el.getByRole("button",{name:"Musik beenden",exact:true}).click();await el.getByText("Musik beendet. Lichtshow bei Bedarf separat beenden.",{exact:true}).waitFor();}
try {
 await test("real local browser PCM accepted but one ACK times out",async()=>{
    const page=await browser.newPage();const el=await player(page);const initial=await get();assert.ok(initial.sources[0],JSON.stringify({state:initial,msg:await el.getByRole("status").textContent()}));const sid=initial.sources[0].id;
    await fault("timeout");
    if(process.env.BASELINE_REPRO==="1"){
      await el.getByText("Musiksignal unterbrochen. Wiedergabe beendet.",{exact:true}).waitFor();
      const state=await get();assert.equal(state.seen,1);assert.equal(state.sources.length,0);
      console.log("BASELINE_R33 accepted block / 2s timeout => playback and original source stopped");
    }else{
      await el.getByRole("status").filter({hasText:"Signal wiederhergestellt (1)"}).waitFor();
      const state=await get();assert.equal(state.seen,1);assert.equal(state.sources[0].id,sid);assert.equal(state.sources[0].rms,0);
      assert.equal(state.records.filter(r=>r.op==="open").length,1);
      const seq=state.records.filter(r=>r.op==="frame").map(r=>r.seq);
      assert.ok(seq.every((v,i)=>!i||v>seq[i-1]));assert.ok(seq.some((v,i)=>i&&v-seq[i-1]>20));
      await stop(el);
    }
    await page.close();
 });
 if(!process.env.BASELINE_REPRO) {
   await test("rate limit recovers; repeated bounded failures stop, no reopen",async()=>{
    const page=await browser.newPage({viewport:{width:390,height:844}});const el=await player(page);
    const initial=await get();assert.ok(initial.sources[0],JSON.stringify({state:initial,msg:await el.getByRole("status").textContent()}));const sid=initial.sources[0].id;
    await fault("rate");await el.getByRole("status").filter({hasText:"Signal wiederhergestellt (1)"}).waitFor();
    assert.equal((await get()).sources[0].id,sid);
    const before=(await get()).records.length;
    await fault("repeat");await el.getByText("Musiksignal unterbrochen. Wiedergabe beendet.",{exact:true}).waitFor();
    const after=await get();assert.equal(after.sources.length,0);assert.ok(after.records.slice(before).filter(r=>r.op==="frame").length<=4);
    await fault("none");await page.close();
   });
   for(const failure of ["lost","stale"]){
    await test("fatal "+failure+" never recreates source",async()=>{
      const page=await browser.newPage();const el=await player(page);const before=(await get()).records.length;
      await fault(failure);await el.getByRole("status").filter({hasText:"Musikquelle nicht mehr verfügbar"}).waitFor();
      const after=await get();assert.equal(after.records.slice(before).filter(r=>r.op==="open").length,0);await page.close();
    });
   }
   await test("explicit stop while uncertain frame outstanding blocks recovery",async()=>{
      const page=await browser.newPage();const el=await player(page);
      const initial=await get();await fault("stop");
      for(let i=0;i<40&&(await get()).seen<=initial.seen;i++)await new Promise(r=>setTimeout(r,50));
      assert.ok((await get()).seen>initial.seen);
      await stop(el);
      const after=await get();assert.equal(after.sources.length,0);
      const last=after.records.at(-1);assert.equal(last.op,"close");await new Promise(r=>setTimeout(r,150));assert.equal((await get()).records.length,after.records.length);await page.close();
   });
   await test("foreign ownership cannot use typed recovery or send PCM to engine",async()=>{
      const page=await browser.newPage();const el=await player(page);const state=await get();
      const seq=9000000;const reply=await fetch(origin+"/frame?foreign=1",{method:"POST",body:JSON.stringify({op:"frame",instance_id:state.instance,source_id:state.sources[0].id,sequence:seq,pcm:Buffer.alloc(4096).toString("base64")})}).then(r=>r.json());
      assert.equal(reply.error.code,"audio_unavailable");
      assert.ok(!(await get()).records.some(r=>r.seq===seq));await stop(el);await page.close();
   });
   await test("expired backend lease cannot authorize any fresh PCM",async()=>{
      const page=await browser.newPage();const el=await player(page);const state=await get();
      await fault("expired");
      await el.getByRole("status").filter({hasText:"Musiksignal unterbrochen. Wiedergabe beendet."}).waitFor();
      const after=await get();
      assert.equal(after.records.slice(state.records.length).filter(r=>r.op==="open").length,0);
      assert.ok(after.records.slice(state.records.length).filter(r=>r.op==="frame").length<=1);
      // Engine's source expires through its independent 5-second idle lease:
      // local ownership has already been lost, so no uncertain close/reopen.
      await fault("none");
      for(let i=0;i<60&&(await get()).sources.length;i++)await new Promise(r=>setTimeout(r,100));
      assert.equal((await get()).sources.length,0);
      await page.close();
   });
   await test("source lease expired during browser main-thread stall: no new frame or reopen",async()=>{
      for(const withInflight of [false,true]){
        const page=await browser.newPage();const el=await player(page);
        try{
          const before=await get(),sid=before.sources[0].id;
          assert.equal(await el.getByRole("button",{name:"Musik beenden",exact:true}).isEnabled(),true);
          // Select the actual idle/in-flight state immediately before the
          // stall, in the same browser task. Record sends at invocation,
          // not after their HTTP ACK; a request already in flight is allowed
          // to arrive late, never a new PCM send or reopen after the stall.
          const started=await page.evaluate(async withInflight=>{
            const player=document.querySelector("lightcadence-local-audio"),active=player.active,original=active.send;
            const trace=[];player.__stallTrace=trace;
            active.send=async payload=>{trace.push({op:payload.op,seq:payload.sequence,source:payload.source_id,at:performance.now()});return original(payload);};
            const deadline=performance.now()+2000;
            while(Boolean(active.inflight)!==withInflight&&performance.now()<deadline)await new Promise(r=>setTimeout(r,1));
            if(Boolean(active.inflight)!==withInflight)throw Error("requested in-flight state not observed");
            const start=performance.now();
            while(performance.now()-start<5100){}
            return start;
          },withInflight);
          // A pending send timeout and the expired-lease timer can settle
          // in either order. Both must end playback without re-admission.
          await el.getByRole("status").filter({hasText:/Musiksignal (?:zu lange )?unterbrochen\. Wiedergabe beendet/}).waitFor();
          const trace=await page.evaluate(()=>document.querySelector("lightcadence-local-audio").__stallTrace);
          assert.deepEqual(trace.filter(r=>r.at>=started).map(r=>r.op),["close"]);
          assert.equal(trace.find(r=>r.op==="close").source,sid);
          assert.equal(await el.getByRole("button",{name:"Musik beenden",exact:true}).isEnabled(),false);
          const after=await get();assert.equal(after.sources.length,0);
          const delta=after.records.slice(before.records.length);
          assert.equal(delta.filter(r=>r.op==="open").length,0);
          const frames=after.records.filter(r=>r.op==="frame"&&r.id===sid).map(r=>r.seq);
          assert.ok(frames.every((v,i)=>!i||v>frames[i-1]));
          const preStall=trace.filter(r=>r.op==="frame"&&r.at<started).map(r=>r.seq);
          // At most a single already outstanding untraced send at the
          // instrumentation boundary; all other frames must be pre-stall.
          assert.ok(delta.filter(r=>r.op==="frame"&&!preStall.includes(r.seq)).length<=1);
          await page.waitForTimeout(150);
          assert.deepEqual(await page.evaluate(()=>document.querySelector("lightcadence-local-audio").__stallTrace),trace);
        }finally{await page.close();}
      }
   });
 }
}finally{await browser.close();child.kill();rl.close();}
