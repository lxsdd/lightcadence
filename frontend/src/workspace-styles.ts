import {css} from "lit";

// Shared layout foundation for live, floorplan, scene and timeline views.
// The containing HA panel, not the browser viewport, determines available size.
export const workspaceStyles=css`
  :host {
    display:grid; grid-template-rows: minmax(min-content,1fr);
    inline-size:100%; min-inline-size:0; min-block-size:100%;
    container:lightcadence / inline-size;
    color:var(--primary-text-color,#eef1f5);
    background:var(--primary-background-color,#141923);
    font-family:inherit;
  }
  *, *::before, *::after {box-sizing:border-box}
  [hidden]{display:none!important}
  main {
    display:flex; flex-direction:column; inline-size:100%; min-inline-size:0;
    padding:clamp(10px,2cqi,32px); gap:clamp(10px,1.3cqi,20px);
    overflow-wrap:anywhere;
  }
  h1{font-size:clamp(24px,2.6cqi,36px);margin:0}
  h2{font-size:20px;margin:0 0 12px}
  h3{font-size:16px;margin:16px 0 8px}
  p{margin:8px 0}
  header,.toolbar{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
  header>div,.toolbar>p{min-inline-size:0;flex:1 1 12rem}
  .badge,.notice{border:1px solid var(--divider-color,#687080);border-radius:8px;padding:10px}
  .notice{margin:0}
  .badge[data-connected="yes"]{border-color:var(--success-color,#42966b)}
  .badge[data-connected="no"]{border-color:var(--warning-color,#d89c43)}
  .quickstart{background:linear-gradient(125deg,color-mix(in srgb,var(--primary-color,#237db8) 12%,var(--card-background-color,#202735)),var(--card-background-color,#202735));}
  .quick-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,13rem),1fr));gap:10px}
  .quick-tile{text-align:start;min-block-size:76px;padding:14px;display:grid;align-content:center;gap:4px;border-radius:12px}
  .quick-tile strong{font-size:1.04rem}
  .quick-tile:not(:disabled):hover{border-color:var(--primary-color,#237db8)}
  .session-bar{position:static;background:var(--card-background-color,#202735);border:1px solid var(--divider-color,#596273);border-radius:12px;display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:10px;min-inline-size:0}
  .session-bar button{overflow-wrap:anywhere}
  .primary-workspace .quickstart{padding:10px}
  .primary-workspace .quick-tile{min-block-size:44px;padding:8px 10px}
  .primary-workspace .quick-tile small{display:none}
  .manual-resolution{border-inline-start:4px solid var(--warning-color,#d89c43);padding:10px;margin-block:8px}
  .manual-resolution-actions{display:flex;flex-wrap:wrap;gap:8px}
  .manual-resolution p{margin-block:4px 8px}
  .music-live{border:2px solid var(--primary-color,#237db8);border-radius:12px;padding:12px}
  .music-live h3,.music-live h4{margin-block:0 6px}
  .music-live,.music-quickstart,lightcadence-dj-meter{margin-block:8px}
  article[aria-label="DJ-Line-In (UCA202)"]{margin-block:8px;display:grid;gap:6px;min-inline-size:0}
  article[aria-label="DJ-Line-In (UCA202)"] h3{margin:0}
  article[aria-label="DJ-Line-In (UCA202)"] .group-actions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  article[aria-label="DJ-Line-In (UCA202)"] .group-actions button{margin:0;min-inline-size:0;min-block-size:44px}
  article[aria-label="DJ-Line-In (UCA202)"]>p[role="status"]{margin:0;line-height:1.3;min-block-size:2lh}
  @container lightcadence (max-width:380px){article[aria-label="DJ-Line-In (UCA202)"] .group-actions{grid-template-columns:minmax(0,1fr)}article[aria-label="DJ-Line-In (UCA202)"]>p[role="status"]{min-block-size:3lh}}
  .music-live article{display:grid;gap:6px}
  .music-level{display:grid;grid-template-columns:auto minmax(0,1fr) 4ch;align-items:center;gap:10px}
  .music-level input{inline-size:100%;min-inline-size:0}
  .music-live button.primary{margin-top:4px}
  .dj-live-heading{display:grid;grid-template-columns:minmax(0,1fr) minmax(10rem,auto);align-items:center;gap:8px;position:sticky;top:0;z-index:2;background:var(--card-background-color,var(--primary-background-color));padding-block:6px;border-bottom:1px solid var(--divider-color,#888)}
  .dj-live-heading h4{margin:0;overflow-wrap:anywhere}
  .dj-live-heading button{margin:0!important;min-block-size:44px;min-inline-size:10rem;text-align:center}
  .dj-live-source{display:grid;gap:3px;margin:0;font-variant-numeric:tabular-nums;line-height:1.3;min-inline-size:0}
  .dj-live-source span{min-block-size:1lh;overflow-wrap:anywhere}
  .dj-live-controls{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 24px;min-inline-size:0}
  .dj-live-controls .dj-tuning{display:contents}
  .dj-auto-controls{display:grid;gap:6px;min-inline-size:0}
  .dj-auto-controls>label{margin:0;min-inline-size:0}
  .dj-auto-controls .dj-auto-status{margin:0;padding:10px;min-inline-size:0;display:grid;gap:4px;line-height:1.3;font-variant-numeric:tabular-nums}
  .dj-auto-controls .dj-auto-status p{margin:0}
  .dj-auto-transition,.dj-auto-source,.dj-auto-current,.dj-auto-next{display:block;min-block-size:1lh;overflow-wrap:anywhere}
  .dj-live-controls .dj-auto-controls{grid-column:1/-1;order:-1}
  .dj-live-controls .dj-auto-controls .dj-variation{order:0}

  .dj-live-controls>label,.dj-live-controls .dj-tuning>label{margin:0;min-inline-size:0}
  .dj-live-controls .music-level{grid-template-columns:minmax(0,1fr) 5ch;gap:2px 8px;align-content:start}
  .dj-live-controls .music-level output{font-variant-numeric:tabular-nums;text-align:end;white-space:nowrap}
  .dj-live-controls>label:not(.music-level),.dj-live-controls .dj-tuning>label:not(.music-level){display:grid;align-content:start;gap:4px}
  .dj-live-controls select{inline-size:100%;min-inline-size:0;max-inline-size:100%}
  .dj-live-controls .music-level input{grid-row:2;grid-column:1/-1;margin:0}
  .dj-live-controls .dj-brightness{order:0}.dj-live-controls .dj-response_gain{order:1}
  .dj-live-controls .dj-base_light{order:2}.dj-live-controls .dj-beat_emphasis{order:3}
  .dj-live-controls .dj-palette{order:4}.dj-live-controls .dj-variation{order:5}
  .dj-live-controls .dj-motion{order:6}.dj-live-controls .dj-period{order:7}
  .dj-live-controls .dj-advanced-hint,.dj-live-controls .dj-custom-colors{grid-column:1/-1;order:8;margin:0}
  .dj-participants{gap:4px;padding:8px;margin-block:4px}.dj-participants .dj-room{padding:4px}
  @container lightcadence (max-width:680px){.dj-live-controls{grid-template-columns:minmax(0,1fr);gap:8px}.dj-live-heading{grid-template-columns:minmax(0,1fr)}.dj-live-heading button{inline-size:100%;min-inline-size:0}.dj-live-source span{min-block-size:1lh}.dj-auto-next,.dj-auto-source{min-block-size:2lh}.dj-live-controls .dj-advanced-hint,.dj-live-controls .dj-custom-colors{grid-column:auto}}
  @container lightcadence (max-width:380px){.dj-auto-current,.dj-auto-transition,.dj-live-source span{min-block-size:2lh}.dj-auto-next{min-block-size:3lh}}
  .dj-participants .dj-room{border-top:1px solid var(--divider-color,#888);padding-block:6px}
  .dj-participants .dj-member-status{margin:0;line-height:1.3;min-block-size:2lh;overflow-wrap:anywhere}
  .dj-participants .dj-room .group-actions{display:grid;grid-template-columns:minmax(0,1fr) repeat(2,minmax(8rem,auto));align-items:center;gap:6px;min-inline-size:0}
  .dj-participants .dj-room .group-actions button{margin:0;min-block-size:44px;min-inline-size:0}
  @container lightcadence (max-width:680px){.dj-participants .dj-room .group-actions{grid-template-columns:repeat(2,minmax(0,1fr))}.dj-participants .dj-room .group-actions strong{grid-column:1/-1}.dj-participants .dj-member-status{min-block-size:3lh}}
  .dj-participants .dj-room .music-direct-lamps button{min-block-size:44px;overflow-wrap:anywhere}
  .music-direct-lamps{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr));gap:4px 12px;margin-block:8px}
  .music-direct-lamps label{min-block-size:40px;display:flex;align-items:center;gap:8px;overflow-wrap:anywhere}
  .music-direct-lamps input{flex:0 0 auto;inline-size:1.2em;block-size:1.2em}

  @container lightcadence (max-width:480px){.music-level{grid-template-columns:minmax(0,1fr) 4ch}.music-level input{grid-row:2;grid-column:1/-1}}
  [tabindex="-1"]{scroll-margin-block-start:5rem}
  #devices,#teststudio{border:1px solid var(--divider-color,#596273);border-radius:12px;padding:12px;background:var(--card-background-color,#202735)}
  #devices>summary,#teststudio>summary{min-block-size:44px;align-content:center;font-weight:600;cursor:pointer}
  @container lightcadence (max-width:760px){.session-bar{position:static}.quick-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
  @container lightcadence (max-width:360px){.quick-grid{grid-template-columns:minmax(0,1fr)}}
  .quick-tile[aria-current="page"]{border:2px solid var(--primary-color,#237db8);background:color-mix(in srgb,var(--primary-color,#237db8) 13%,var(--card-background-color,#202735));}
  .primary-workspace .quickstart{background:var(--card-background-color,#202735)}
  .primary-workspace .quick-tile{min-block-size:56px}
  .primary-workspace .device-page{display:grid;gap:12px}
  .primary-workspace .device-page h2{font-size:clamp(22px,3cqi,30px)}
  .live-colour{display:grid;gap:10px;margin-block:12px}
  .live-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
  .live-heading h3{margin:0}.live-label{font-size:.875rem;color:var(--secondary-text-color,#bec5cf)}
  .live-colour-preview{min-block-size:64px;border-radius:12px;border:1px solid var(--divider-color,#596273)}
  .colour-palette{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,5rem),1fr));gap:8px}
  .colour-choice{display:grid;gap:6px;justify-items:center;align-content:center;padding:8px}
  .colour-choice span{inline-size:100%;block-size:28px;border-radius:7px;border:1px solid var(--divider-color,#596273)}
  .colour-choice[aria-pressed="true"]{outline:2px solid var(--primary-color,#237db8);outline-offset:1px}
  .live-colour input[type=color]{min-block-size:56px}
  .expert-nav{margin-block-start:12px;border-top:1px solid var(--divider-color,#596273);padding-block-start:8px}
  .expert-nav>summary{font-weight:600;cursor:pointer;min-block-size:44px;align-content:center}
  .focused-nav .quick-grid{grid-template-columns:repeat(4,minmax(0,1fr))}
  @container lightcadence (max-width:760px){.focused-nav .quick-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
  @container lightcadence (max-width:360px){.focused-nav .quick-grid{grid-template-columns:minmax(0,1fr)}}
  .room-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,13rem),1fr));gap:12px}
  .room-grid article{margin:0}
  .room-card,.light-card,.scene-card{display:flex;flex-direction:column;align-items:flex-start;gap:8px;min-inline-size:0;text-align:start;padding:14px;border-radius:12px}
  .room-card{min-block-size:84px;background:var(--card-background-color,#202735)}
  .room-card[aria-pressed="true"]{border:2px solid var(--primary-color,#237db8)}
  .room-filters{grid-template-columns:repeat(auto-fit,minmax(min(100%,9rem),1fr));gap:6px}
  .room-filters .room-card{min-block-size:56px;padding:8px 12px;gap:2px;justify-content:center}
  .room-filters .room-card[aria-pressed="true"]{background:color-mix(in srgb,var(--primary-color,#237db8) 13%,var(--card-background-color,#202735))}
  .home-search{display:flex;align-items:end;gap:8px;flex-wrap:wrap;margin-block:8px}
  .home-search label{flex:1 1 200px;min-inline-size:0}
  .home-search input{inline-size:100%;min-block-size:44px}
  .home-search button{min-block-size:44px}
  .lamp-title{display:flex;align-items:center;gap:8px;min-inline-size:0}
  .lamp-title strong{overflow-wrap:anywhere}
  .lamp-dot{inline-size:14px;block-size:14px;flex:0 0 14px;border:1px solid var(--divider-color,#888);border-radius:50%;background:var(--lamp-colour,var(--disabled-text-color,#777))}
  .light-card[data-power="on"] .lamp-dot{background:var(--lamp-colour,#ffe2a5)}
  .light-card[data-power="off"] .lamp-dot{background:transparent}
  .light-card[data-selected="true"]{outline:2px solid var(--primary-color,#237db8);outline-offset:-2px}
  .home-dimmer{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:2px;inline-size:100%;font-size:.875rem}
  .home-dimmer input{grid-column:1/-1;inline-size:100%;min-block-size:44px}
  .white-choice{display:grid;gap:8px;margin-block:8px}
  .white-swatches{display:grid;grid-template-columns:repeat(auto-fit,minmax(85px,1fr));gap:6px}
  .white-swatches button{display:grid;justify-items:center;gap:6px;min-block-size:60px;font-size:.8rem;padding:6px 3px}
  .white-swatches button span{display:block;inline-size:38px;block-size:30px;border-radius:8px;border:1px solid var(--divider-color,#999)}
  .white-swatches button[aria-pressed="true"]{outline:2px solid var(--primary-color);outline-offset:-2px;font-weight:700}
  .white-range{display:grid;grid-template-columns:auto 1fr auto;align-items:center;gap:6px;font-size:.8rem}
  .white-range output{text-align:center;font-weight:600}
  .white-range input{grid-column:1/-1;inline-size:100%;min-block-size:44px;accent-color:var(--primary-color)}
  .white-range input::-webkit-slider-runnable-track{background:linear-gradient(90deg,#ffb35a,#ffd19a,#fff0d9,#f6f7ff,#d5e5ff);border-radius:8px;min-height:12px;border:1px solid var(--divider-color,#999)}
  .white-range input::-moz-range-track{background:linear-gradient(90deg,#ffb35a,#ffd19a,#fff0d9,#f6f7ff,#d5e5ff);border-radius:8px;height:12px;border:1px solid var(--divider-color,#999)}
  .white-expert{margin-block:8px}
  .home-dimmer output{font-variant-numeric:tabular-nums}
  .lights-heading span{color:var(--secondary-text-color,#aab2bf);font-size:.875rem}
  .light-card,.scene-card{background:var(--card-background-color,#202735)}
  .scene-card .scene-card-state{font-size:.875rem;line-height:1.35;margin:0;min-block-size:2.4em;overflow-wrap:anywhere;color:var(--secondary-text-color,#aab2bf)}
  .scene-card[data-scene-state="active"]{border:2px solid var(--primary-color,#237db8)}
  .scene-card[data-scene-state="active"] .scene-card-state{color:var(--primary-text-color);font-weight:600}
  .scene-card button{min-block-size:44px;inline-size:100%;margin-block-start:2px}
  .home-scene-actions{display:flex;flex-wrap:wrap;gap:8px;margin-block-start:12px}
  #native-ha-scenes{margin-block:12px;padding:12px;border:1px solid var(--divider-color,#888);border-radius:12px}
  #native-ha-scenes>summary{cursor:pointer;font-weight:600;min-block-size:32px}
  .home-unconfigured-heading{grid-column:1/-1;margin:8px 0 0!important;font-size:1rem}
  .light-card[data-enrolled="false"]{background:transparent;gap:4px;padding-block:9px;border-style:dashed}
  .home-mode-choices{inline-size:100%;margin:0;box-sizing:border-box}
  .home-mode-choices{display:grid;gap:6px}
  .home-white-controls{display:grid;gap:4px;inline-size:100%}
  .home-mode-swatches button[aria-pressed="true"]{outline:2px solid var(--primary-color);outline-offset:-2px}
  .home-summary .room-grid:has(>.light-card){grid-template-columns:repeat(auto-fit,minmax(min(100%,19rem),1fr))}
  .home-mode-swatches{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px;margin-block:6px}
  .home-mode-swatches button{display:flex;align-items:center;gap:5px;min-inline-size:0;min-block-size:44px;padding:4px;overflow-wrap:anywhere;font-size:.8rem;margin:0}
  .home-mode-swatches button span{inline-size:14px;block-size:14px;flex:none;border-radius:50%;border:1px solid var(--divider-color,#888)}
  .light-card button,.scene-card button{margin-block-start:auto;inline-size:100%}
  .home-group{display:grid;gap:8px;margin-block:12px;padding:12px;border:1px solid var(--divider-color,#888);border-radius:12px}
  .home-group h3{margin:0}
  .home-group p{margin:0}
  .home-group .mode-switch button{min-block-size:44px}
  .home-group small{overflow-wrap:anywhere}
  .group-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  .group-actions label{flex:1 1 130px;min-inline-size:0}
  .group-actions button,.group-mark{min-block-size:44px}
  .group-mark{display:flex;align-items:center;gap:6px}
  .home-light-actions{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px;inline-size:100%;margin-block-start:auto}
  .home-light-actions button{min-block-size:44px;margin:0}
  .home-light-actions button:last-child{min-inline-size:44px}
  @container lightcadence (max-width:360px){.home-light-actions{grid-template-columns:1fr}}
  .scene-sample{display:block;inline-size:100%;block-size:30px;border-radius:6px;border:1px solid var(--divider-color,#596273)}
  .home-summary h3{margin-block-start:24px}
  .home-summary .room-grid+h3{margin-block-start:24px}
  @container lightcadence (max-width:480px){.room-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.home-summary .room-grid:has(>.light-card){grid-template-columns:minmax(0,1fr)}.room-card,.light-card,.scene-card{padding:10px}}
  @container lightcadence (max-width:300px){.room-grid{grid-template-columns:minmax(0,1fr)}}
  .quick-play{max-inline-size:48rem;inline-size:100%;align-self:center;display:flex;flex-direction:column;gap:12px}
  .quick-play h2,.quick-play h3,.quick-play p{margin:0}
  .quick-play h2{font-size:clamp(24px,4cqi,32px)}
  .play-preview{block-size:clamp(60px,12cqi,128px);border-radius:14px;border:1px solid var(--divider-color,#596273)}
  .play-caption{font-size:.875rem;color:var(--secondary-text-color,#bec5cf)}
  .play-lamps{display:flex;gap:8px;flex-wrap:wrap}
  .play-lamps span{border:1px solid var(--divider-color,#596273);border-radius:8px;padding:8px;max-inline-size:100%}
  .quick-play button{min-block-size:48px}
  .quick-play .play-action{min-block-size:58px;font-size:1.08rem;font-weight:600}
  .quick-play details{padding:10px;border:1px solid var(--divider-color,#596273);border-radius:8px}
  .quick-play summary{min-block-size:44px;align-content:center;cursor:pointer}
  .overview-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,10rem),1fr));gap:12px}
  .overview-grid article{margin:0}
  .overview-grid strong{font-size:clamp(24px,3cqi,38px)}
  .system-details{display:grid;gap:12px}
  .manual-wheel-layout{display:grid;grid-template-columns:minmax(0,220px) minmax(0,1fr);align-items:center;gap:16px;margin-block:12px}
  .manual-wheel{touch-action:none;position:relative;inline-size:100%;aspect-ratio:1;border-radius:50%;cursor:crosshair;background:radial-gradient(circle,#fff 0%,transparent 70%),conic-gradient(red,#ff0,#0f0,#0ff,#00f,#f0f,red)}
  .manual-wheel::after{content:"";position:absolute;left:var(--wheel-x);top:var(--wheel-y);transform:translate(-50%,-50%);inline-size:16px;block-size:16px;border:3px solid white;box-shadow:0 0 0 2px #333;border-radius:50%;pointer-events:none}
  .manual-wheel[data-disabled="true"]{cursor:default;opacity:.65}
  .home-colour-actions{display:flex;align-items:end;gap:6px;inline-size:100%;flex-wrap:wrap}
  .home-colour-actions label{flex:1 1 50px;min-inline-size:0;font-size:.875rem}
  .home-colour-actions input[type=color]{inline-size:100%;min-block-size:44px}
  .home-colour-actions button{flex:1 1 auto;min-block-size:44px;inline-size:auto;margin:0}
  .light-card .manual-wheel-layout{inline-size:100%;grid-template-columns:minmax(0,1fr);margin-block:4px;gap:8px}
  .light-card .manual-wheel{max-inline-size:170px;justify-self:center}
  .light-card .manual-wheel-controls{font-size:.875rem}
  .manual-wheel-controls{display:grid;gap:8px;min-inline-size:0}
  .manual-wheel-controls input{inline-size:100%}
  .manual-color-chip{min-block-size:24px;border:1px solid var(--divider-color,#888);border-radius:8px}
  @container lightcadence (max-width:480px){.manual-wheel-layout{grid-template-columns:minmax(0,1fr)}.manual-wheel{max-inline-size:200px;justify-self:center}}
  .manual-swatches{display:flex;flex-wrap:wrap;gap:8px;margin-block:8px}
  .manual-swatches button{min-inline-size:44px;min-block-size:44px;border:2px solid var(--primary-text-color);border-radius:50%}
  .manual-swatches button[aria-pressed="true"]{outline:2px solid var(--primary-color);outline-offset:3px}
  .mode-switch{display:flex;gap:8px;flex-wrap:wrap}
  .mode-switch button[aria-pressed="true"]{border:2px solid var(--primary-color,#237db8);font-weight:bold}
  .focused-workspace.workspace{grid-template-columns:minmax(0,1fr);align-items:start;flex:0 0 auto}
  .focused-workspace .right-stack>section:first-child{flex:0 0 auto}
  .focused-workspace .manual input[type=color]{min-block-size:64px}
  .workspace {
    flex:1 0 auto; display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);
    align-items:stretch; gap:clamp(10px,1.3cqi,20px); min-inline-size:0;
  }
  .right-stack{display:flex;flex-direction:column;min-inline-size:0;gap:clamp(10px,1.3cqi,20px)}
  .right-stack>section:first-child{flex:1 0 auto}
  section,article {
    background:var(--card-background-color,#202735);
    border:1px solid var(--divider-color,#596273);border-radius:12px;
    padding:clamp(12px,1.5cqi,24px);min-inline-size:0;
  }
  article+article{margin-top:12px}
  article[data-phase="running"]{border-inline-start:3px solid var(--primary-color,#237db8)}
  article[data-phase="stopping"]{border-inline-start:3px solid var(--warning-color,#d89c43)}
  label{display:block;margin:10px 0}
  input:not([type=checkbox]),select{
    display:block;inline-size:100%;min-inline-size:0;min-block-size:44px;
    color:inherit;background:var(--secondary-background-color,#303948);
    border:1px solid var(--divider-color,#657080);border-radius:6px;padding:8px;
    font:inherit;
  }
  input[type=checkbox]{width:20px;height:20px;flex:none}
  .lamp,.target{display:flex;align-items:center;gap:12px;min-block-size:44px;padding:6px 0}
  .lamp span,.target span:nth-child(2){flex:1;min-inline-size:0}
  small{display:block;color:var(--secondary-text-color,#bec5cf)}
  button{
    min-block-size:44px;min-inline-size:44px;max-inline-size:100%;padding:8px 14px;
    border:1px solid var(--divider-color,#657080);background:var(--secondary-background-color,#303948);
    color:inherit;border-radius:8px;cursor:pointer;font:inherit;white-space:normal;
  }
  /* Darken the HA accent as a pair with white foreground. Even a white
     accent yields #666 (5.74:1); don't combine arbitrary independent theme
     foreground/background variables for the primary action. */
  button.primary{margin-top:12px;background:#17486b;background:color-mix(in srgb,var(--primary-color,#237db8) 40%,#000);color:#fff}
  summary{min-block-size:44px;align-content:center;cursor:pointer}
  .freshness{flex:1 1 100%;margin:0;min-inline-size:0;overflow-wrap:anywhere}
  /* The primary workspace puts operational state before navigation. Keep
     safety details available without an always-expanded explanatory wall. */
  .primary-workspace .quickstart-heading,.primary-workspace .home-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
  .primary-workspace .quickstart-heading h2,.primary-workspace .home-heading h2{margin:0}
  .primary-workspace .quickstart-heading{margin-block-end:8px}
  .primary-workspace .safety-notice{padding-block:0;padding-inline:12px}
  .primary-workspace .safety-notice>summary{font-weight:600}
  .primary-workspace .safety-notice>p{margin-block:0 10px}
  .primary-workspace .home-heading h3{margin:0}
  .primary-workspace .home-heading{margin-block:8px}
  .primary-workspace .home-heading button{flex:0 0 auto}
  .primary-workspace .scene-refusal{border-inline-start:3px solid var(--warning-color,#d89c43);display:grid;gap:8px}
  .primary-workspace .scene-refusal ul{margin:0;padding-inline-start:1.4em}
  @container lightcadence (max-width:760px){
    main.primary-workspace{padding:8px;gap:8px}
    .primary-workspace header{gap:6px;flex-wrap:nowrap}
    .primary-workspace header>div{flex:1 1 0}
    .primary-workspace header h1{font-size:clamp(20px,5.6cqi,26px)}
    .primary-workspace header p{display:none}
    .primary-workspace .badge{padding:6px 8px;flex:0 0 auto;font-size:.875rem}
    .primary-workspace .safety-notice{padding-inline:8px;font-size:.875rem}
    .primary-workspace .session-bar{padding:6px 8px;gap:6px}
    .primary-workspace .toolbar{gap:8px;flex-wrap:nowrap}
    .primary-workspace .toolbar>p{margin:0;font-size:.875rem;flex:1 1 0}
    .primary-workspace .toolbar>button{padding-inline:8px;flex:0 0 auto}
    .primary-workspace .quickstart{padding:8px}
    .primary-workspace .quickstart-heading{margin-block-end:4px}
    .primary-workspace .quickstart-heading h2{font-size:1rem}
    .primary-workspace .quickstart[data-overview="true"] .quickstart-heading{display:none}
    .primary-workspace .focused-nav .quick-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:4px}
    .primary-workspace .quick-tile{min-block-size:44px;padding:6px 8px;gap:0;border-radius:8px}
    .primary-workspace .quick-tile strong{font-size:.92rem}
    .primary-workspace .quick-tile:not(:disabled) small{display:none}
    .primary-workspace .quick-tile:disabled small{font-size:.75rem}
    .primary-workspace .expert-nav{padding-block-start:0;margin-block-start:4px}
    .primary-workspace .home-summary{padding:10px}
    .primary-workspace .home-summary h2{font-size:1.125rem}
    .primary-workspace .home-summary p{margin:6px 0}
    .primary-workspace .home-summary h3{margin-block-start:12px}
    .primary-workspace .home-heading h3{margin:0}
    .primary-workspace .home-heading button{padding-inline:10px}
    .primary-workspace .home-summary .room-grid+h3{margin-block-start:12px}
    .primary-workspace .room-grid{gap:6px}
    .primary-workspace .room-card{min-block-size:56px;padding:8px;gap:3px}
  }
  @container lightcadence (max-width:280px){
    .primary-workspace header,.primary-workspace .toolbar{flex-wrap:wrap}
    .primary-workspace .focused-nav .quick-grid{grid-template-columns:minmax(0,1fr)}
  }
  button:disabled{opacity:.5;cursor:not-allowed}
  button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid var(--primary-color,#48a9e8);outline-offset:2px}
  .timeline-controls{display:flex;flex-wrap:wrap;align-items:end;gap:8px;margin-block:8px}
  .timeline-controls form{display:flex;flex-wrap:wrap;align-items:end;gap:8px;flex:1 1 15rem;min-width:0}
  .timeline-controls form label{flex:1 1 8rem;min-width:0;margin:0}
  .live-mixer{margin-block:12px;border:1px solid var(--divider-color,#596273);border-radius:8px;padding:10px}
  .live-mixer summary{cursor:pointer;min-block-size:44px;align-content:center;font-weight:600}
  .mixer-channel{margin-block:8px;padding-block:8px;border-block-start:1px solid var(--divider-color,#596273)}
  .mixer-channel button[aria-pressed="true"]{border-color:var(--primary-color,#237db8);font-weight:bold}
  .target button{flex:0 0 auto}
  .swatch{width:32px;height:32px;flex:none;border:1px solid var(--divider-color,#657080);border-radius:50%}
  /* Do not lock or clip content vertically: the HA page is the scroll owner.
     Small/short surfaces grow naturally to keep every control reachable. */
  @container lightcadence (max-width:760px){
    .workspace{grid-template-columns:minmax(0,1fr)}
    .right-stack>section:first-child{flex:0 0 auto}
    section,article{padding:12px}
  }
  @container lightcadence (max-width:360px){
    .target{flex-wrap:wrap;gap:8px}
    .target button{margin-inline-start:auto}
  }
  /* Everyday navigation and explicit room/scene choice. Expert sections stay reachable. */
  .daily-nav.quick-grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,8.5rem),1fr));gap:8px}
  .music-quickstart{display:grid;gap:8px;padding:12px;border:1px solid var(--divider-color,#888);border-radius:12px;margin-block:10px}
  .music-quickstart label,.music-quickstart select{min-inline-size:0;max-inline-size:100%}
  .music-quickstart select{inline-size:100%;min-block-size:44px}
  .music-quickstart button{min-block-size:44px;flex:1 1 10rem}
  .music-subset{border:1px solid var(--divider-color,#596273);border-radius:8px;padding:8px;display:grid;gap:4px}
  .music-subset p{margin:0;overflow-wrap:anywhere}
  .music-subset label{display:flex;align-items:center;gap:8px;min-block-size:44px;overflow-wrap:anywhere}
  .music-subset input{flex:0 0 auto}
  .music-file{border:1px solid var(--divider-color,#888);border-radius:12px;padding:8px;margin-block:12px}
  .music-file>summary{cursor:pointer;min-block-size:44px;align-content:center;font-weight:650}
  .lamp-advanced,.group-disclosure{inline-size:100%;min-inline-size:0}
  .lamp-advanced>summary,.group-disclosure>summary{cursor:pointer;min-block-size:44px;align-content:center;font-weight:600;overflow-wrap:anywhere}
`;
