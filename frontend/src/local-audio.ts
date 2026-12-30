import {LitElement, html, css} from "lit";

type Sender=(payload:Record<string,unknown>)=>Promise<Record<string,unknown>>;
type Playing={context:AudioContext;node:AudioBufferSourceNode;buffer:AudioBuffer;id:string;instance:string;send:Sender;sequence:number;start:number;timer:number;lastConfirmed:number;incident?:{deadline:number;attempts:number};recoveries:number;inflight?:Promise<unknown>};
const MAX_FILE=64*1024*1024,MAX_PCM=256*1024*1024;
const LEASE_GUARD_MS=4500,RECOVERY_MS=3000,MAX_FRESH_ATTEMPTS=2;
const recoverable=new Set(["audio_frame_timeout","audio_transport_unconfirmed","audio_ack_unconfirmed","audio_frame_rate_limited"]);
function errorCode(error:unknown){return error&&typeof error==="object"&&"code" in error&&typeof error.code==="string"?error.code:"";}
const playingText="Musik läuft auf diesem Gerät. Wähle die Quelle „Lokale Musikdatei“ für deine Lichtshow.";

// Conservative UI restriction, not network-path attestation. No DNS probes.
function localAddress(host:string){
  const h=host.toLowerCase().replace(/^\[|\]$/g,"").replace(/\.$/,"");
  if(h==="localhost"||h==="::1"||h.endsWith(".local")||h.endsWith(".home.arpa"))return true;
  if(h.includes(":"))return /^(?:fc|fd)[0-9a-f]{2}:|^fe[89ab][0-9a-f]:/.test(h);
  if(/^\d+\.\d+\.\d+\.\d+$/.test(h)){
    const a=h.split(".").map(Number);
    return a.every(n=>n>=0&&n<=255)&&(a[0]===127||a[0]===10||(a[0]===192&&a[1]===168)||(a[0]===172&&a[1]>=16&&a[1]<=31)||(a[0]===169&&a[1]===254));
  }
  return /^[a-z][a-z0-9-]*$/.test(h);
}
function bounded(send:Sender,payload:Record<string,unknown>){
  let timer:number;
  const wait=new Promise<never>((_,reject)=>{timer=window.setTimeout(()=>reject(Error("audio response timeout")),3000);});
  return Promise.race([Promise.resolve().then(()=>send(payload)),wait]).finally(()=>window.clearTimeout(timer));
}
class LocalAudioPlayer extends LitElement {
  static properties={instance:{attribute:false},entry:{attribute:false},sender:{attribute:false},available:{type:Boolean},statusUnavailable:{type:Boolean,attribute:false},message:{state:true},opening:{state:true},playing:{state:true},file:{state:true}};
  declare instance:string;declare entry:string;declare sender?:Sender;declare available:boolean;declare statusUnavailable:boolean;
  declare message:string;declare opening:boolean;declare playing:boolean;declare file?:File;
  private active?:Playing;private generation=0;
  private get localConnection(){return localAddress(window.location.hostname);}
  static styles=css`
    :host{display:block;border:1px solid var(--divider-color,#888);border-radius:12px;padding:10px;margin:8px 0;min-inline-size:0;max-inline-size:100%;overflow-wrap:anywhere}
    *,*::before,*::after{box-sizing:border-box}
    h3{margin:0 0 8px}p{margin:8px 0}label{display:grid;gap:6px;min-width:0}input{display:block;inline-size:100%;min-inline-size:0;max-inline-size:100%;font:inherit}
    button{min-height:44px;font:inherit;color:var(--primary-text-color);background:var(--secondary-background-color);border:1px solid var(--divider-color,#888);border-radius:10px;padding:8px 12px;min-inline-size:0;max-inline-size:100%;white-space:normal;overflow-wrap:anywhere}
    button:disabled{opacity:.55}.actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
  `;
  constructor(){super();this.instance="";this.entry="";this.available=false;this.statusUnavailable=false;this.opening=false;this.playing=false;this.message="Keine Musikdatei wird abgespielt.";}
  disconnectedCallback(){this.cancel();super.disconnectedCallback();}
  protected updated(changed:Map<PropertyKey,unknown>){
    if((changed.has("instance")||changed.has("entry"))&&(this.active||this.opening))this.cancel();
    // Status reads and current PCM acknowledgements are independent.
    // Keep an explicitly opened stream only while its exact entry/instance
    // and fresh ACK lease remain valid. A disconnected/revoked workspace
    // still cancels; no new Start is possible without fresh global status.
    if((changed.has("available")||changed.has("statusUnavailable"))&&!this.available&&
       (this.opening||this.active&&!this.statusUnavailable))this.cancel();
  }
  private cancel(){this.generation++;if(this.active)void this.finish(this.active,"Musikzuführung beendet. Lichtshows bleiben separat steuerbar.");}
  private async finish(a:Playing,text:string){
    if(this.active!==a)return;
    this.active=undefined;this.playing=false;this.opening=true;
    clearInterval(a.timer);a.node.onended=null;
    try{a.node.stop();}catch{}
    try{await a.context.close();}catch{}
    try{await a.inflight;}catch{}
    try{const result=await bounded(a.send,{op:"close",instance_id:a.instance,source_id:a.id});if(result.closed!==true)throw Error("close unconfirmed");}
    catch{text+=" Quellfreigabe nicht bestätigt; die Engine lässt die Quelle auslaufen.";}
    this.opening=false;this.message=text;
    this.dispatchEvent(new CustomEvent("audio-source-changed",{bubbles:true,composed:true}));
  }
  private pump(a:Playing){
    if(this.active!==a||a.inflight)return;
    if(a.context.state!=="running"){void this.finish(a,"Musikwiedergabe unterbrochen.");return;}
    const now=performance.now();
    // Audio clocks or JS timers can stall while the browser still reports
    // "running". A source whose last confirmed send is too old may have
    // expired; refuse further frames rather than silently recreate it.
    if(now-a.lastConfirmed>=LEASE_GUARD_MS||(a.incident&&now>=a.incident.deadline)){
      void this.finish(a,"Musiksignal zu lange unterbrochen. Wiedergabe beendet.");return;
    }
    const elapsed=a.context.currentTime-a.start;if(elapsed<0)return;
    const seq=Math.floor(elapsed*48000/2048),offset=seq*2048;
    if(seq<=a.sequence||offset>=a.buffer.length)return;
    const pcm=new Uint8Array(4096),view=new DataView(pcm.buffer);
    const channels=Array.from({length:a.buffer.numberOfChannels},(_,i)=>a.buffer.getChannelData(i));
    for(let i=0;i<2048&&offset+i<a.buffer.length;i++){
      const sample=channels.reduce((sum,c)=>sum+c[offset+i],0)/channels.length;
      view.setInt16(i*2,Math.round(Math.max(-1,Math.min(1,sample))*32767),true);
    }
    if(a.incident){
      if(a.incident.attempts>=MAX_FRESH_ATTEMPTS){void this.finish(a,"Musiksignal wiederholt unterbrochen. Wiedergabe beendet.");return;}
      a.incident.attempts++;
    }
    a.sequence=seq;
    const sentAt=performance.now();
    a.inflight=bounded(a.send,{op:"frame",instance_id:a.instance,source_id:a.id,sequence:seq,pcm:btoa(String.fromCharCode(...pcm))})
      .then(result=>{
        if(result.accepted!==true)throw Error("frame refused");
        if(this.active!==a)return;
        a.lastConfirmed=sentAt;
        if(a.incident){
          a.incident=undefined;a.recoveries++;
          this.message=playingText+" Signal wiederhergestellt ("+a.recoveries+").";
        }
      })
      .catch(error=>{
        if(this.active!==a)return;
        const code=errorCode(error),now=performance.now();
        // Browser timeout/disconnect has no classification or server lease
        // proof. Only an explicit HA response can admit recovery. Advance
        // from the live audio clock, never replay the uncertain PCM block.
        const incident=a.incident??{deadline:Math.min(now+RECOVERY_MS,a.lastConfirmed+LEASE_GUARD_MS),attempts:0};
        if(recoverable.has(code)&&now<incident.deadline&&incident.attempts<MAX_FRESH_ATTEMPTS){
          a.incident=incident;
          this.message="Musiksignal unterbrochen. Verbindung wird mit aktuellen Audioblöcken geprüft …";
          return;
        }
        const lost=code==="audio_source_missing"||code==="stale_instance"||code==="audio_authorization_rejected";
        void this.finish(a,lost?"Musikquelle nicht mehr verfügbar. Wiedergabe beendet; bitte neu starten.":"Musiksignal unterbrochen. Wiedergabe beendet.");
      })
      .finally(()=>{a.inflight=undefined;});
  }
  private async play(){
    const file=this.file,send=this.sender,instance=this.instance;
    if(this.opening||this.active||!this.available||!this.localConnection||!file||!send||!instance)return;
    if(file.size>MAX_FILE||!file.size){this.message="Bitte eine Musikdatei bis 64 MiB auswählen.";return;}
    const generation=++this.generation;
    this.opening=true;this.message="Musikdatei wird vorbereitet …";
    let context:AudioContext|undefined,id:string|undefined;
    try{
      context=new AudioContext({sampleRate:48000});await context.resume();
      const buffer=await context.decodeAudioData(await file.arrayBuffer());
      if(generation!==this.generation||!this.isConnected||!this.available||context.sampleRate!==48000||buffer.sampleRate!==48000||!buffer.length||buffer.length*buffer.numberOfChannels*4>MAX_PCM)throw Error("format");
      const openedAt=performance.now();
      const result=await bounded(send,{op:"open",instance_id:instance});
      if(typeof result.source_id!=="string"||!result.source_id)throw Error("source");
      id=result.source_id;
      if(generation!==this.generation||!this.isConnected||!this.available)throw Error("cancelled");
      const node=context.createBufferSource();node.buffer=buffer;node.connect(context.destination);
      const a:Playing={context,node,buffer,id,instance,send,sequence:-1,start:context.currentTime+.05,timer:0,lastConfirmed:openedAt,recoveries:0};
      this.active=a;this.playing=true;node.onended=()=>void this.finish(a,"Musikdatei beendet. Lichtshow bei Bedarf separat beenden.");
      node.start(a.start);a.timer=window.setInterval(()=>this.pump(a),20);
      this.message=playingText;
      this.dispatchEvent(new CustomEvent("audio-source-changed",{bubbles:true,composed:true}));
    }catch{
      if(this.active)await this.finish(this.active,"Musik konnte nicht gestartet werden.");
      else{
        if(context)try{await context.close();}catch{}
        if(id)try{await bounded(send,{op:"close",instance_id:instance,source_id:id});}catch{}
        this.message="Musik konnte nicht gestartet werden. Dateiformat, Größe oder Verbindung prüfen.";
      }
    }finally{this.opening=false;}
  }
  render(){return html`<section aria-label="Lokale Musikdatei"><h3>Musikdatei abspielen</h3>
    <p>Wähle eine lokale Audiodatei. Sie wird auf diesem Gerät abgespielt; nur aktuelle mono-Audioframes gehen über deine HA-Verbindung an die LightCadence-Engine. Nutze dafür ausschließlich dein vertrauenswürdiges lokales Netz, keinen Fernzugriff. Kein Mikrofon und keine Aufzeichnung durch LightCadence.</p>
    ${!this.localConnection?html`<p role="status">Für Musikdateien Home Assistant über seine lokale Adresse öffnen.</p>`:null}
    <label>Musikdatei <input aria-label="Musikdatei" type="file" accept="audio/*,.wav" ?disabled=${this.opening||this.playing} @change=${(e:Event)=>{this.file=(e.target as HTMLInputElement).files?.[0];}}></label>
    <div class="actions"><button ?disabled=${!this.localConnection||!this.available||!this.file||this.opening||this.playing} @click=${()=>void this.play()}>Musik abspielen</button><button ?disabled=${!this.playing} @click=${()=>{if(this.active)void this.finish(this.active,"Musik beendet. Lichtshow bei Bedarf separat beenden.");}}>Musik beenden</button></div>
    <p role="status">${this.message}</p><small>Browser geöffnet lassen. Keine bestätigte Synchronisation mit Cast-Lautsprechern oder Leuchten.</small>
    </section>`;}
}
if (!customElements.get("lightcadence-local-audio")) customElements.define("lightcadence-local-audio",LocalAudioPlayer);
