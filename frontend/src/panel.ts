import {LitElement, html, nothing} from "lit";
import {live} from "lit/directives/live.js";
import {workspaceStyles} from "./workspace-styles";
import "./floorplan";
import "./timeline";
import "./calibration";
import "./scene-drafts";
import "./local-audio";
import "./dj-meter";
import {whiteTone,whiteTones} from "./white-light";
import type {DraftValue,DraftRow,DraftReview,DraftSeed,DraftSource,SceneDraftCommand,LightCadenceSceneDrafts} from "./scene-drafts";
import type {CalibrationCommand, CalibrationRow, CalibrationDraft, Projection, Coverage, CalibrationSelection} from "./calibration";
import {validCalibrationGoal} from "./calibration";
import {validTiming} from "./timeline";
import {parseLocalCandidates,bindLocalCandidate,candidateClockReview,reviewExplicitClock} from "./local-candidates";
import type {CandidateFile} from "./local-candidates";
import type {Track,Timing} from "./timeline";
import type {Plan,SpatialPath,SceneReview} from "./floorplan";

type HA = { callWS<T>(message: Record<string, unknown>): Promise<T>; states?: Readonly<Record<string,unknown>> };
type HAProfileSelection={id:string;binding_sha256:string};
type HAProfileRow={ha_registry_id:string;transport:string;binding_sha256:string;interval:number};
type HAProfileReview={instance_id:string;document:{schema_version:1;owner_hardware_test:true;devices:HAProfileRow[]};activated:false;device_io:false;hardware_qualified:false};
type DeviceSetup={ha_candidate_digest?:string|null;configured:boolean;configured_transport:string|null;suggested_route:string|null;shared_ha_device:boolean;ha_channel_connected?:boolean;ha_channel_retired?:boolean;capabilities:{source:string;color_modes:string[]};configured_controls?:{source:"enrolled_profile";controls:string[];static_only:boolean;ct_min_kelvin?:number;ct_max_kelvin?:number;white_kelvin?:number}|null;ha_reported_review?:{status:string;reason:string|null}};
type Light = {setup?:DeviceSetup;id: string; entity_id: string; name: string; area_id: string | null; area_name?:string|null; platform?:string; available: boolean; transport?: {kind:string;interval_seconds:number;white_kelvin?:number;ct_min_kelvin?:number;ct_max_kelvin?:number}|null; observation?: {source: "ha_cache"; status: string; power: boolean | null; color_mode: string | null; rgb: number[] | null; brightness: number | null; kelvin?:number|null;hs?:number[]|null}};
type Enrollment = {id:string;entity_id:string|null;name:string|null;status:string;shared_ha_device:boolean;observation?:Light["observation"]|null};
type Catalog = {native_simulation?:boolean;simulation_only?:boolean;private_reference?:boolean;schema_version: 1; entries: string[]; lights: Light[]; physical_output_enabled: boolean; enrollment?:Enrollment[]; spatial_lights?:Light[]};
type MixState={master:number;groups:{gain:number;muted:boolean;solo:boolean}[]};
type DJAutoStatus={rendered:boolean;source_live:boolean;phase_index:number;phase_count:number;palette:DJPalette;focus:string;motion:string;previous_palette:DJPalette|null;previous_motion:string;transition_progress:number;seconds_to_next:number;next_palette:DJPalette;next_focus:string;next_motion:string;interval_seconds:number};
type Session = {auto_dj?:DJAutoStatus;dj_members_editable?:boolean;dj_blocked_devices?:string[];stop_progress?:{in_progress:boolean;device_status:Record<string,string>;pending_devices:string[];confirmed_devices:string[]};generation?:number;comparison?:{reference:string|null;variant?:"A"|"B";targets:Record<string,RGB>};scene_origin?:{scene_id:string;scene_revision:number;scene_name:string};mix?:MixState;timeline?:{beat?:number;duration_beats?:number;markers?:{name:string;time:number;seconds:number}[];duration:number;playhead:number;ended:boolean;loop:boolean;paused?:boolean;auto_end?:boolean;ending?:boolean;clock_locked?:boolean};id: string; zone_id: string; phase: string; revision: number; devices: string[]; effect: {kind: string; spectrum_palette?:DJPalette|null; response_gain?:number;base_light?:number;beat_emphasis?:number;variation_seconds?:number;motion_style?:DJTuning["motion_style"];motion_period?:number;custom_colors?:number[][]|null; color?:number[];brightness?:number;neutral_devices?:string[];kelvin?:number|null;audio_source?:string;tracks?:{name:string}[];layers?:{effect:{kind:string}}[]}};
type LiveTarget = {color:number[];brightness:number;kelvin?:number};
type RGB = {red: number; green: number; blue: number; brightness: number; kelvin?:number;power_off?:boolean};
type Recovery = {device_id:string; record_id:string; original:{power:boolean;target:RGB;kelvin?:number}; policy:string; binding_matches:boolean};
type AudioSource = {id:string;name:string;status:"waiting"|"live"|"lost";rms?:number|null;bands:number[]|null;response_bands?:number[]|null;bpm:number|null;beat_count:number;kind?:string;clock_mapping?:string;read_to_engine_seconds?:number|null;transport_jitter_seconds?:number|null};
const DJ_PALETTES={classic:"Klassisches Spektrum",neon_rave:"Neon Rave · Violett / Cyan / Pink",golden_groove:"Golden Groove · Rot / Amber / Violett",midnight_galaxy:"Midnight Galaxy · Blau / Türkis / Gold",custom:"Eigene Bass-/Mitten-/Höhenfarben"} as const;
type DJPalette=keyof typeof DJ_PALETTES;
type DJLiveKey=keyof DJTuning|"palette"|"color"|"brightness";
type DJLiveEdit={entry:string;instance:string;session:string;source?:string;kind:string;initialRevision:number;revision:number;values:Map<DJLiveKey,unknown>;queued:Set<DJLiveKey>;flight:boolean;stopRequested:boolean};
type DJTuning={response_gain:number;base_light:number;beat_emphasis:number;variation_seconds:number;motion_style?:"spectrum"|"scanner"|"beat_glow";motion_period?:number;custom_colors?:number[][]};
const DJ_CUSTOM_DEFAULT=[[.48,0,1],[0,.86,1],[1,0,.30]];
function knownDJColors(value:unknown):value is number[][]{return Array.isArray(value)&&value.length===3&&value.every(c=>Array.isArray(c)&&c.length===3&&c.every(v=>typeof v==="number"&&Number.isFinite(v)&&v>=0&&v<=1)&&c.some(v=>v>0));}
const DJ_TUNING_DEFAULT:DJTuning={response_gain:2.5,base_light:.08,beat_emphasis:.35,variation_seconds:0,motion_style:"spectrum",motion_period:4,custom_colors:DJ_CUSTOM_DEFAULT};
const DJ_TUNING_RANGES={response_gain:[1,4],base_light:[0,.25],beat_emphasis:[0,.65],variation_seconds:[0,600]} as const;
function knownDJTuning(value:DJTuning):boolean {return (value.motion_style===undefined||["spectrum","scanner","beat_glow"].includes(value.motion_style))&&(value.motion_period===undefined||(typeof value.motion_period==="number"&&Number.isFinite(value.motion_period)&&value.motion_period>=1.5&&value.motion_period<=12))&&(value.custom_colors===undefined||knownDJColors(value.custom_colors))&&Number.isInteger(value.variation_seconds)&&(value.variation_seconds===0||value.variation_seconds>=15)&&Object.entries(DJ_TUNING_RANGES).every(([key,[lo,hi]])=>{const v=value[key as keyof DJTuning];return typeof v==="number"&&Number.isFinite(v)&&v>=lo&&v<=hi;});}
function knownDJPalette(value:unknown):value is DJPalette {return typeof value==="string"&&Object.prototype.hasOwnProperty.call(DJ_PALETTES,value);}
type LeafEffect={kind:string;period_seconds:number;brightness:number;color:number[];width:number;kelvin?:number};
type Layer={effect:LeafEffect;opacity:number;blend:"over"|"add"|"max";devices?:string[]};
type PresetEffect=LeafEffect & Timing & {mixed_targets?:Record<string,RGB|null>;layers?:Layer[];tracks?:Track[];loop?:boolean;auto_end?:boolean};
type Zone={id:string;name:string;revision:number;devices:string[]};
type NativeScene={id:string;entity_id:string;name:string;native:boolean};
type SceneProjectionRow={status:"projected"|"off_preserved"|"blocked";ha?:Record<string,unknown>;reason?:string;comparison_blocked?:string|null;off_comparison_supported?:boolean;profile?:{id:string;revision:number;name:string;scope:string}|null};
type SceneProjection={instance_id:string;revision:number;fingerprint:string;complete:boolean;targets:Record<string,SceneProjectionRow>;problems:{entity_id:string;reason:string}[]};
type SavedReviewRow={nominal:RGB;corrected?:RGB;position:number;status:string;reason?:string;profile?:{name:string;scope:string;revision:number}|null;transport?:{kind:string;interval_seconds:number}|null;owner:string|null;recovery_required:boolean};
type CompatibilityRow={status:"clear_declared_limits"|"potential_overlap"|"incompatible";reasons:string[];ranges:{mode:string;native_kelvin:number;positive_pct_min:number|null;positive_pct_max:number|null;excluded_pct:number[];start:number|null;end:number|null}[]};
type Compatibility={scope:string;clear:boolean;covers_live_mixer:boolean;covers_all_elapsed:boolean;hardware_qualified:false;devices:Record<string,CompatibilityRow>};
type EffectTemplateReview={instance_id:string;revision:number;valid:boolean;reason?:string;duration_seconds?:number|null;compatibility?:Compatibility|null;audio_selection_required?:boolean;sample?:{elapsed:number;positions:"ordered_devices";targets:Record<string,{nominal:RGB;corrected?:RGB;status:string;reason?:string}>;hardware_qualified:false};hardware_qualified:false};
type EffectTemplateCommand={op:"effect_template_review";instance_id:string;revision:number;devices:string[];effect:PresetEffect;sample_elapsed?:number};
type SavedReview={content_fingerprint?:string;compatibility?:Compatibility;instance_id:string;library_revision:number;scene_id:string;scene_revision:number;scene_name:string;floorplan_id:string|null;path_id:string|null;elapsed:number;audio_fallback:boolean;sample_clear:boolean;targets:Record<string,SavedReviewRow>};
type SceneReviewCommand={op:"scene_review";instance_id:string;library_revision:number;scene_id:string;devices:string[];elapsed:number;floorplan_id?:string;path_id?:string;audio_source?:string};
type NativeInspection={projection_targets?:{device_id:string;entity_id:string;original:Record<string,unknown>;raw:Record<string,unknown>}[];projection_problems?:{entity_id:string;reason:string}[];scene_id:string;entity_id:string;name:string;fingerprint:string;importable:boolean;targets:{device_id:string;entity_id:string;rgb:number[];brightness:number}[];problems:{entity_id:string;reason:string}[]};
type Scene={draft_source?:DraftSource;spatial_path?:{floorplan_id:string;path_id:string;geometry_fingerprint:string};ha_source?:{registry_id:string;fingerprint:string};id:string;name:string;revision:number;zone_id:string;effect:PresetEffect;stop_policy:StopPolicy};
type Library={scene_drafts?:DraftRow[];calibrations?:CalibrationRow[];calibration_drafts?:CalibrationDraft[];floorplans?:Plan[];spatial_paths?:SpatialPath[];revision:number;zones:Zone[];scenes:Scene[];persistent:boolean;fault:boolean};
type LibraryCommand={op:"library_save"|"library_delete";instance_id:string;revision:number;kind:"zones"|"scenes"|"floorplans";id:string|null;value:Record<string,unknown>|null;identity_review?:{id:string;entity_id:string}[]};
type FleetPlan={mode:"diagnostic_plan_only";automatic_restart_enabled:false;reviewed_at:number;window_open:boolean;expired_observations?:number;counts:Record<string,number>;preventive_review_order:string[];overflow_attention:string[];devices:Record<string,{classification:string;reported_power:string;provider_reported_immune:boolean;seconds_until_rollover_if_continuous:number|null;blockers:string[]}>};
type QuotaMonitor={status:string;automatic_restart_enabled:false;review_age_seconds?:number;fleet_plan?:FleetPlan};
type QuotaReview={fleet_plan?:FleetPlan;instance_id:string;provider_status:string;provider_version_reviewed:string;quota_maintenance_review:{automatic_restart_enabled:false;devices:Record<string,{provider_status:string;uptime_status:string;reported_uptime_seconds:number|null;sample_age_seconds:number|null;native_quota_rejections:number;native_quota_hold_seconds:number;maintenance_blockers:string[];reboot_authorized:false}>}};
type CommunicationBudget={window_seconds:number;native_device_limit:number;native_connection_limit:number;local_limit:number;external_reserve:number;external_traffic_observed:false;control_headroom:number;continuous_limit:number;attempts:number;reserved:number;remaining:number;rejected:number};
type TransportMetrics={terminal_fenced?:boolean;recovery_pending?:boolean;recovery_checking?:boolean;recovery_attempts_remaining?:number;recovery_wait_seconds?:number|null;recovery_attempts?:number;recovery_successes?:number;recovery_failures?:number;last_error_category?:string|null;last_error_stage?:string|null;last_stop_error_category?:string|null;capacity_deferred?:number;local_capacity_wait_seconds?:number;submitted:number;deduplicated:number;safety_blocked:number;errors:number;prepare_errors:number;stop_unconfirmed:number;cleanup_errors:number;queued:number;discarded:number;in_flight:number;sample_count:number;sample_capacity:number;latency_p50_ms:number|null;latency_p95_ms:number|null;latency_p99_ms:number|null;queue_age_p95_ms:number|null;jitter_p95_ms:number|null};
type MaintenanceHold={device_id:string;record_id:string;phase:"reserved_no_dispatch"|"dispatch_uncertain";binding_matches:boolean};
type TrialResult={id:string;requested_fps:number;duration_seconds:number;active_seconds:number|null;stop_reason:string|null;measurement_complete:boolean;restore_confirmed_by_engine:boolean;transport_clean:boolean;cadence_assessable:boolean;participants:number;shared_sequence_count:number;observed_sequence_count:number;max_shared_send_offset_ms:number|null;devices:Record<string,{captured:number;p95_gap_ms:number|null;max_gap_ms:number|null;window_timing?:{start_gap_ms:number|null;end_gap_ms:number|null;max_gap_ms:number}|null;wire_values_complete:boolean;frames:unknown[];renewals:unknown[];counters:Record<string,number>}>;visual?:{rating:string;note:string;restore:boolean}};
type TestHistory={persistent:boolean;invalid_count:number;results:{id:string;requested_fps:number;participants:number;active_seconds:number|null;measurement_complete:boolean;visual?:{rating:string;note:string;restore:boolean}}[]};
type TrialTemplate={id:string;fps:number;brightness:number;duration_seconds:number;curve:string};
type AdmissionRow={device_id:string;phase:string;reason:string;power?:boolean;mode?:string};
type TrialPreparation={template:string;request:Start;library_revision:number;device_io:false};
type ManualObservation={device_id:string;state:{power:boolean;target:RGB;kelvin?:number|null;native_hsv?:string|null}};
type ManualReceipt={request_id:string;op:Manual["op"];outcome:"pending"|"confirmed"|"unconfirmed";observation?:ManualObservation};
type Snapshot = {audio_meter?:boolean;manual_recheck?:{request_id:string;device_id:string;matches:boolean;observation:ManualObservation};manual_receipts?:Record<string,ManualReceipt>;ha_extension_profiles?:HAProfileRow[];tuya_static_readback?:Record<string,{session_id:string;generation:number;readback_generation?:number;sequence:number;outcome:"confirmed"|"unconfirmed";expected_hsv:string;reported_hsv:string|null;reported_power:boolean|null}>;published_scene_id?:string;trial_result?:TrialResult;test_history?:TestHistory;trial_templates?:TrialTemplate[];trial_preparation?:TrialPreparation;admission_review?:{devices:AdmissionRow[];state_read_only:true;hardware_qualified:false};trial_frame_rates?:Record<string,number>;trial_evidence?:Record<string,{positions:Record<string,number>;stop_reason:string|null;active_seconds:number|null}>;maintenance_holds?:MaintenanceHold[];maintenance_supported_devices?:string[];quota_monitor?:QuotaMonitor;simulation_only?:boolean;effect_template_review?:EffectTemplateReview;prepared_scene_draft?:DraftValue;scene_draft_review?:DraftReview;communication_budgets?:Record<string,CommunicationBudget>;saved_scene_review?:SavedReview;calibration_coverage?:Coverage;transport_metrics?:Record<string,TransportMetrics>;transport_status?:Record<string,{session_id:string;generation:number;outcome:string;sequence?:number|null}>;calibration_projection?:Projection;calibration_bindings?:Record<string,{model:string;firmware:string;transport:string}>;library?:Library;audio_sources?:AudioSource[];recovery_required?:Recovery[]; recovery_journal_fault?:boolean; schema_version: 1; instance_id: string; output_mode: "preview" | "physical_candidate" | "simulation"; physical_output_enabled: boolean; hardware_qualified?: boolean; enrolled_devices?: string[]; manual_result?: "confirmed" | "unconfirmed"; manual_observation?:ManualObservation; sessions: Session[]; targets: Record<string, {target: RGB}>};
type StopPolicy = "restore" | "hold" | "off";
type Start = {trial_fps?:number;stop_policy?: StopPolicy; instance_id?: string; op: "start"; request_id: string; zone_id: string; devices: string[]; positions?:Record<string,number>; effect: Timing & {kind: string; spectrum_palette?:Exclude<DJPalette,"classic">;dj_visual?:DJTuning; period_seconds: number; brightness: number; color?:number[];width?:number;kelvin?:number;neutral_devices?:string[];audio_source?:string;layers?:Layer[];tracks?:Track[];loop?:boolean;auto_end?:boolean}};
type CalibrationStartRequest=Extract<CalibrationCommand,{op:"calibration_start"}>&{trial_fps?:never};
type SceneStart={audio_source?:string;expected_content_fingerprint?:string;op:"scene_start";instance_id:string;request_id:string;scene_id:string;library_revision:number;devices:string[];trial_fps?:never};
type Manual = {instance_id: string; op: "manual_set"; request_id: string; device_id: string; state: {power: true; brightness_pct: number} & ({rgb:number[]}|{kelvin:number})} | {instance_id: string; op: "manual_off" | "manual_on"; request_id: string; device_id: string} | {instance_id:string;op:"manual_brightness";request_id:string;device_id:string;brightness_pct:number};
type ManualTarget=Extract<Manual,{op:"manual_set"|"manual_brightness"}>;
type TimelineControl={op:"timeline_control";instance_id:string;session_id:string;revision:number;action:"pause"|"resume"|"seek";position?:number};
type MixControl={op:"mix_control";instance_id:string;session_id:string;revision:number;action:"master"|"gain"|"mute"|"solo";value:number|boolean;index?:number};
type Command = {op:"dj_members";instance_id:string;request_id:string;session_id:string;revision:number;audio_source:string;devices:string[];action:"add"|"remove";expected_bindings?:Record<string,string>} | {op:"trial_review"|"trial_saved_read";instance_id:string;session_id:string} | {op:"trial_history";instance_id:string} | {op:"trial_save";instance_id:string;session_id:string;rating:string;note:string;visual_restore:boolean} | {op:"trial_prepare";instance_id:string;template:string;request_id:string;devices:string[]} | {op:"admission_review";instance_id:string;devices:string[]} | {op:"maintenance_hold";instance_id:string;device_id:string} | {op:"maintenance_cancel_unused";instance_id:string;device_id:string;record_id:string;no_restart_attempted:true} | SceneDraftCommand | SceneReviewCommand | EffectTemplateCommand | {op:"calibration_scene_switch";instance_id:string;session_id:string;revision:number;variant:"A"|"B"} | CalibrationCommand | {op:"live_static";instance_id:string;session_id:string;revision:number;color:number[];brightness:number;kelvin?:number} | {op:"dj_intensity";instance_id:string;session_id:string;revision:number;brightness:number} | {op:"dj_beat_color";instance_id:string;session_id:string;revision:number;color:number[]} | {op:"dj_spectrum_control";instance_id:string;session_id:string;revision:number;palette:Exclude<DJPalette,"classic">|null;tuning:DJTuning} | MixControl | TimelineControl | LibraryCommand | Start | SceneStart | Manual | {op:"recover";instance_id:string;device_id:string;record_id:string;decision:"keep"|"restore"} | {instance_id?: string; op: "stop" | "detach"; session_id: string; revision: number; device_id?: string};
function requestId() {return Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join("");}

const descriptions: Record<string, string> = {rainbow:"Rainbow", scanner:"Knight Rider / Scanner", pulse:"Pulse",audio_spectrum:"Audio spectrum",audio_beat:"Beat accents",static:"Static colour",white:"Static white (Kelvin)",layered:"Layered scene",timeline:"Timeline Studio"};
function observationLabel(light: {observation?:Light["observation"]|null}): string {
  const o=light.observation;
  if(!o || o.source!=="ha_cache") return "No cached state";
  const power=o.power===null?"Unknown":o.power?"On":"Off";
  const label=({cached_rgb:"RGB cached",cached_kelvin:"Kelvin cached",incomplete_kelvin:"Incomplete Kelvin",cached_hs:"Hue/saturation cached",incomplete_hs:"Incomplete hue/saturation",effect_active:"Effect active",incomplete_rgb:"Incomplete RGB",unsupported_or_unknown_mode:"Mode unsupported or unknown",unavailable:"Unavailable"} as Record<string,string>)[o.status]??"State unknown";
  const detail=o.status==="cached_kelvin"&&o.kelvin!=null?` · ${o.kelvin} K`:o.status==="cached_hs"&&o.hs?` · ${o.hs[0]}° / ${o.hs[1]}%`:"";
  return power+" · "+label+detail+" (HA cache, not device feedback)";
}
const admissionReasons:Record<string,string>={
  local_budget_exhausted:"Lokales Kommunikationsbudget erschöpft",native_quota_rejected:"Gerät meldet Quota-Überschreitung",native_quota_held:"Gerät vorübergehend wegen Quota gesperrt",
  invalid_state:"Ungültiger Ausgangszustand",tuya_state_unavailable:"Tuya-Zustand nicht lesbar",tuya_transport_unavailable:"Tuya-Verbindung nicht verfügbar",tuya_snapshot_changed:"Tuya-Ausgangszustand hat sich bei der Übernahme geändert – andere Steuerung prüfen",
  identity_or_capability_mismatch:"Geräteidentität oder Fähigkeiten stimmen nicht überein",unsupported_or_external_mode:"Nicht unterstützter oder externer Modus",
  invalid_native_mode_flags:"Ungültige Modusangaben",external_flow_and_music_active:"Geräteeigener Effekt und Musikmodus aktiv",external_flow_active:"Geräteeigener Effekt läuft",external_music_active:"Externer Musikmodus aktiv",
  native_hsv_unsupported:"HSV-Ausgangszustand nicht wiederherstellbar",native_hsv_invalid:"HSV-Ausgangszustand ungültig",unknown_native_color_mode:"Unbekannter Farbmodus",native_color_mode_not_enrolled:"Farbmodus nicht für dieses Profil zugelassen",
  incomplete_state:"Unvollständiger Ausgangszustand",lan_request_rejected_or_uncorrelated:"LAN-Anfrage abgelehnt oder Antwort nicht zuordenbar",lan_transaction_unavailable:"LAN-Verbindung oder Antwort nicht verfügbar",
  chroma_response_unavailable:"Chroma-Antwort nicht verfügbar",chroma_peer_rejected:"Chroma-Anfrage abgelehnt",chroma_invalid_response:"Ungültige Chroma-Antwort",acquisition_expired:"Chroma-Aufnahmefrist abgelaufen",io_unavailable:"Ein-/Ausgabe nicht verfügbar"
};
const admissionPhases:Record<string,string>={capacity:"Kommunikationsbudget",state_read:"Ausgangszustand",transport_acquire:"Transportaufnahme"};
function admissionRows(error:unknown, count:number):{participant:number;phase:string;reason:string}[]|undefined {
  if(typeof error!=="object"||error===null||!("code" in error)||error.code!=="admission_refused"||!("message" in error)||typeof error.message!=="string")return;
  try{
    const rows=JSON.parse(error.message).admission_failures;
    if(!Array.isArray(rows)||!rows.length||rows.length>count)return;
    const seen=new Set<number>();
    for(const row of rows){
      if(!row||!Number.isInteger(row.participant)||row.participant<0||row.participant>=count||seen.has(row.participant)
          ||typeof row.phase!=="string"||!Object.prototype.hasOwnProperty.call(admissionPhases,row.phase)
          ||typeof row.reason!=="string"||!Object.prototype.hasOwnProperty.call(admissionReasons,row.reason))return;
      seen.add(row.participant);
    }
    return rows;
  }catch{return;}
}
function explain(error: unknown, german=false): string {
  const code = typeof error === "object" && error !== null && "code" in error ? String(error.code) : "";
  if(german)return ({device_conflict:"Eine gewählte Leuchte ist bereits belegt oder muss wiederhergestellt werden. Prüfe die laufenden Wiedergaben.",stale_instance:"Die Lichtsteuerung wurde neu gestartet. Aktualisiere die Übersicht und prüfe das tatsächliche Licht.",stale_revision:"Die Auswahl wurde zwischenzeitlich geändert. Aktualisiere die Übersicht vor einer neuen Aktion.",invalid_selection:"Die Gerätezuordnung hat sich geändert. Aktualisiere die Auswahl.",unauthorized:"Zugriff nicht erlaubt.",not_found:"Keine lokale LightCadence-Engine gefunden."} as Record<string,string>)[code]??"Anfrage nicht bestätigt. Prüfe die Verbindung, laufende Wiedergaben und das tatsächliche Licht vor einer neuen Aktion.";
  return ({device_conflict:"A selected lamp already belongs to another preview or show, or requires recovery. Choose other lamps or resolve the affected session.",
    stale_instance:"The engine restarted. Refresh and explicitly start a new session." ,
    stale_revision:"The session changed on another client. Refresh before trying again.",
    invalid_selection:"The lamp registry changed. Refresh the selection.",
    unauthorized:"Access denied.", not_found:"No loaded LightCadence engine."} as Record<string,string>)[code]
    ?? "Engine unavailable or request failed. Refresh to reconcile the server state.";
}
function color(t: RGB | undefined): string {
  if (!t) return "transparent";
  // Display conversion only; no independent effect computation.
  const channels = [t.red,t.green,t.blue].map(v => Math.round(255*Math.pow(Math.max(0,Math.min(1,v*t.brightness)),1/2.2)));
  return "rgb("+channels.join(",")+")";
}
class LightCadencePanel extends LitElement {
  static properties = {
    haBatch:{state:true},haBatchReview:{state:true},haBatchMessage:{state:true},deviceFilter:{state:true},deviceSearch:{state:true},selectionIssue:{state:true},view:{state:true},simulationOpened:{state:true},manualMode:{state:true},homeArea:{state:true},homeMode:{state:true},homeSceneSearch:{state:true},musicZoneChoice:{state:true},musicQuickRequest:{state:true},musicQuickDiscard:{state:true},musicIntensity:{state:true},djPalette:{state:true},djTuning:{state:true},djBeatColor:{state:true},musicDirectChoice:{state:true},captureStatus:{state:true},capturePending:{state:true},quickScene:{state:true},quickRequest:{state:true},quickDiscard:{state:true},quickRefusal:{state:true},calibrationDiscard:{state:true},
    studioDevices:{state:true},studioTemplate:{state:true},studioPrepared:{state:true},studioReview:{state:true},studioNote:{state:true},studioRating:{state:true},studioResult:{state:true},studioHistory:{state:true},studioRestore:{state:true},
    hass:{attribute:false}, catalog:{state:true}, snapshot:{state:true}, chosen:{state:true},quotaReview:{state:true},quotaMessage:{state:true},maintenanceCancelId:{state:true},
    zone:{state:true}, effect:{state:true},effectKelvin:{state:true},layers:{state:true}, tracks:{state:true},timing:{state:true},timelineLoop:{state:true},timelineAutoEnd:{state:true}, audioSource:{state:true}, selectedZone:{state:true},spatialPath:{state:true},floorplanOpen:{state:true},selectedScene:{state:true},sceneName:{state:true}, period:{state:true}, brightness:{state:true},
    localCandidates:{state:true},localCandidateId:{state:true},localCandidateMessage:{state:true},effectTemplateReview:{state:true},templateSample:{state:true},draftSpatialReview:{state:true},savedReview:{state:true},reviewSource:{state:true},reviewElapsed:{state:true},floorSelection:{state:true}, calibrationOpen:{state:true}, calibrationProjection:{state:true}, nativeProjection:{state:true}, busy:{state:true}, status:{state:true}, online:{state:true}, stopPolicy:{state:true},
    nativeScenes:{state:true},nativeSelected:{state:true},nativeInspection:{state:true},nativeName:{state:true},manualDevice:{state:true}, manualColor:{state:true}, manualBrightness:{state:true}, manualKelvin:{state:true}, pendingManual:{state:true},manualDiscard:{state:true},
  };
  declare view:string;
  declare selectionIssue:string;
  private selectionBindings=new Map<string,string>();
  declare homeArea:string|null;
  declare homeMode:"rooms"|"scenes";
  declare homeSceneSearch:string;
  declare musicZoneChoice?:{source:string;zone:string;instance:string;revision:number;binding:string;colourOnly?:boolean};
  declare musicQuickRequest?:string;
  declare musicQuickDiscard?:boolean;
  declare musicIntensity:number;
  declare djPalette:DJPalette;
  declare djTuning:DJTuning;
  declare djBeatColor:number[];
  declare musicDirectChoice?:{source:string;instance:string;entry:string;rows:{id:string;binding:string}[]};
  private uncertainMusicRequest?:string;
  private djLiveEdit?:DJLiveEdit;
  private djLiveMessage="";
  private djMemberNotice?:{session:string;text:string};
  private homeSearch="";
  private showHomeMode(mode:"rooms"|"scenes"){
    if(this.homeMode!==mode&&this.view==="home"){this.cancelManualStream();this.cancelLiveStream();}
    this.homeMode=mode;this.jump("home");this.focusSection(mode==="rooms"?"home-rooms":"home-scenes");
  }
  private selectHomeArea(area:string|null){
    if(area!==this.homeArea){this.cancelManualStream();this.cancelLiveStream();}
    this.homeArea=area;this.homeSearch="";this.requestUpdate();
  }
  private homeWheel?:{id:string;entity:string;instance:string};
  declare quickScene?:{id:string;instance:string;revision:number;expectedContent?:string;audioSource?:string};
  private timedDraft?:{key:string;start:string;late:string;occurrence:string};
  declare quickRequest?:string;
  declare quickDiscard?:boolean;
  declare quickRefusal?:{heading:string;rows:{name:string;phase:string;reason:string}[]};
  private uncertainSceneRequest?:string;
  declare simulationOpened:boolean;
  declare manualMode:"rgb"|"ct";
  private visible(id:string){return this.view==="all"||this.view===id;}
  private get focused(){return this.view!=="all";}
  private ui(de:string,en:string){return this.focused?de:en;}
  declare studioDevices:string[];
  declare studioTemplate:string;
  declare studioPrepared?:TrialPreparation;
  declare studioReview?:AdmissionRow[];
  declare studioNote:string;
  declare studioRating:string;
  declare studioResult?:TrialResult;
  declare studioHistory?:TestHistory;
  declare studioRestore:boolean;
  declare maintenanceCancelId?:string;
  private jump(id:string){
    if(id!==this.view){this.cancelManualStream();this.cancelLiveStream();}
    if(this.focused)this.view=id==="recovery"?"system":id;
    if(id==="manual")this.reconcileManualObservation();
    if(id==="floorplan")this.floorplanOpen=true;
    if(id==="calibration-title")this.calibrationOpen=true;
    this.focusSection(id==="calibration-title"&&this.pendingStart?.op==="calibration_start"?"calibration-pending":id);
  }
  private focusSection(id:string){
    void this.updateComplete.then(()=>{
      const target=this.renderRoot.querySelector<HTMLElement>("#"+id);
      if(!target)return;
      if(target instanceof HTMLDetailsElement)target.open=true;
      target.scrollIntoView({block:"start",behavior:"auto"});
      target.focus({preventScroll:true});
    });
  }
  private studioChange(devices:string[]){
    this.studioDevices=devices;this.studioPrepared=undefined;this.studioReview=undefined;
  }
  private studioBlock():string{
    if(!this.online||!this.snapshot)return "Zuerst die lokale Engine verbinden.";
    if(!this.snapshot.physical_output_enabled||this.catalog?.simulation_only)return "Nur in der lokalen Hardware-Anwendung verfügbar.";
    if(this.busy||this.pendingStart||this.hasOutstandingManual)return "Laufende oder unklare Anfrage zuerst abschließen.";
    if(this.snapshot.recovery_journal_fault||this.snapshot.recovery_required?.some(r=>!r.binding_matches)||this.snapshot.maintenance_holds?.some(r=>!r.binding_matches))return "Offene Wiederherstellung oder Gerätezuordnung prüfen.";
    if(!this.studioDevices.length)return "Mindestens eine Leuchte auswählen.";
    if(this.studioDevices.some(id=>!this.controlLights.some(l=>l.id===id&&l.available)))return "Auswahl enthält eine nicht verfügbare Leuchte.";
    if(this.studioDevices.some(id=>this.snapshot!.sessions.some(s=>s.phase!=="stopped"&&s.devices.includes(id))||this.snapshot!.recovery_required?.some(r=>r.device_id===id)||this.snapshot!.maintenance_holds?.some(r=>r.device_id===id)))return "Ausgewählte Leuchten zuerst freigeben oder wiederherstellen.";
    return "";
  }
  private get studioRateBlock(){
    return this.studioBlock()||(!this.snapshot?.trial_templates?.some(t=>t.id===this.studioTemplate)?"Testvorlage wählen.":this.studioDevices.some(id=>this.snapshot?.calibration_bindings?.[id]?.model!=="color4"||this.snapshot?.calibration_bindings?.[id]?.transport!=="chroma_v2")?"Diese Vergleichsvorlage benötigt Color4 mit Chroma. Andere Leuchten können separat geprüft werden.":"");
  }
  private get currentTrial(){
    const p=this.studioPrepared,s=this.snapshot;
    return p&&s&&p.request.instance_id===s.instance_id&&p.library_revision===s.library?.revision&&p.template===this.studioTemplate&&JSON.stringify(p.request.devices)===JSON.stringify(this.studioDevices)?p:undefined;
  }
  private startStudio(){
    if(this.pendingStart?.trial_fps){void this.send(this.pendingStart);return;}
    const p=this.currentTrial;
    if(!p||this.studioRateBlock)return;
    this.pendingStart=structuredClone(p.request);
    void this.send(this.pendingStart);
  }
  private exportStudio(){
    const result=this.studioResult;
    if(!result)return;
    const {devices,id, ...base}=result as TrialResult & {profile_provenance?:unknown};
    // Keep private profile identities and registry IDs out of the export.
    const {profile_provenance:_private,...safe}=base;
    const rows=Object.values(devices).map((v,i)=>({participant:i+1,...v}));
    const blob=new Blob([JSON.stringify({schema_version:1,...safe,devices:rows},null,2)],{type:"application/json"});
    const url=URL.createObjectURL(blob),link=document.createElement("a");
    link.href=url;link.download="LightCadence-Testergebnis.json";link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  private renderStudio(){
    const s=this.snapshot,blocked=this.studioBlock(),rateBlocked=this.studioRateBlock,p=this.currentTrial;
    const cases=s?.trial_templates??[];
    const labels:Record<string,string>={"sync-10":"Synchroner Verlauf · 10 FPS","sync-15":"Synchroner Verlauf · 15 FPS","sync-20":"Synchroner Verlauf · 20 FPS","sync-25":"Synchroner Verlauf · 25 FPS","blue-10":"Blau · 10 %","blue-25":"Blau · 25 %","blue-50":"Blau · 50 %","blue-code-ramp":"Blau · gleichmäßige RGB-Schritte","blue-shifted":"Blau · verschobener Übergang","hold-blue":"Kontrolle · konstantes Blau · 25 %","hold-red":"Kontrolle · konstantes Rot · 25 %"};
    const reasons:Record<string,string>={snapshot_readable:"Ausgangszustand lesbar",native_hsv_unsupported:"HSV-Ausgangszustand für dieses Geräteprofil noch nicht wiederherstellbar",native_hsv_invalid:"HSV-Ausgangszustand unvollständig oder ungültig",lan_transaction_unavailable:"Nicht erreichbar oder LAN-Antwort ungültig",external_flow_active:"Geräteeigener Effekt läuft",external_music_active:"Externer Musikmodus aktiv",local_budget_exhausted:"Lokales Kommunikationsbudget erschöpft",native_quota_held:"Gerät vorübergehend wegen Quota gesperrt"};
    return html`<details id="teststudio" tabindex="-1"><summary>Teststudio · gezielte Vergleiche</summary>
      <p>Wähle die Leuchten ausdrücklich aus. Eine Vorbereitung startet kein Licht. Die R9/R11-Vorlagen werden nur auf Wunsch erneut ausgeführt. Konstantes Blau und Rot sind Vergleichskontrollen ohne Farbwechsel, mit gleicher Senderate und Helligkeit.</p>
      ${this.controlLights.map(l=>html`<label class="lamp"><input type="checkbox" .checked=${this.studioDevices.includes(l.id)} ?disabled=${this.busy||!!this.pendingStart||!l.available} @change=${(e:Event)=>this.studioChange((e.target as HTMLInputElement).checked?[...this.studioDevices,l.id]:this.studioDevices.filter(id=>id!==l.id))}><span>${l.name}<small>${l.available?"HA meldet verfügbar":"Nicht verfügbar — Stromversorgung/HA prüfen"}</small></span></label>`)}
      ${s?.library?.zones.length?html`<label>Gespeicherte Gruppe <select aria-label="Testgruppe" @change=${(e:Event)=>{const zone=s.library?.zones.find(z=>z.id===(e.target as HTMLSelectElement).value);if(zone)this.studioChange([...zone.devices]);}}><option value="">Gruppe wählen</option>${s.library.zones.map(z=>html`<option value=${z.id}>${z.name}</option>`)}</select></label>`:nothing}
      <button ?disabled=${!!blocked} @click=${()=>s&&this.send({op:"admission_review",instance_id:s.instance_id,devices:[...this.studioDevices]})}>Ausgangszustände prüfen (nur lesen)</button>
      ${this.studioReview?.map(row=>html`<p>${this.name(row.device_id)} · ${reasons[row.reason]??admissionReasons[row.reason]??"Zustandsprüfung nicht erfolgreich — Details prüfen"}${row.power!==undefined?(row.power?" · Ein":" · Aus"):""}${row.mode?" · "+({hsv:"Farbton/Sättigung",rgb:"RGB-Farbe",ct:"Weißlicht"} as Record<string,string>)[row.mode]:""}</p>`)}
      <label>Vergleichsvorlage <select aria-label="Vergleichsvorlage" .value=${this.studioTemplate} ?disabled=${this.busy||!!this.pendingStart} @change=${(e:Event)=>{this.studioTemplate=(e.target as HTMLSelectElement).value;this.studioPrepared=undefined;}}><option value="">Vorlage wählen</option>${cases.map(c=>html`<option value=${c.id}>${labels[c.id]??c.id} · ${c.duration_seconds} s</option>`)}</select></label>
      <button ?disabled=${!!rateBlocked} @click=${()=>s&&this.send({op:"trial_prepare",instance_id:s.instance_id,template:this.studioTemplate,request_id:requestId(),devices:[...this.studioDevices]})}>Vergleich vorbereiten</button>
      ${rateBlocked?html`<p role="status">${rateBlocked}</p>`:nothing}
      ${p?html`<p>Vorbereitet: ${p.request.devices.length} Leuchten · ${p.request.trial_fps} FPS · automatische Wiederherstellung nach Ablauf.</p>`:nothing}
      <button class="primary" ?disabled=${this.pendingStart?.trial_fps?(!this.online||this.busy):(!p||!!rateBlocked)} @click=${()=>this.startStudio()}>${this.pendingStart?.trial_fps?"Gleiche Testanfrage prüfen":"Test ausdrücklich starten"}</button>
      ${!p&&!this.pendingStart?html`<p>Erst Vorlage und Teilnehmer prüfen, dann vorbereiten.</p>`:nothing}
      <p>Andere Farben, Farbtemperaturen und Zeitabläufe lassen sich im vorhandenen Effekt- und Timeline-Editor konfigurieren.</p><button @click=${()=>this.jump("setup")}>Effekteditor öffnen</button>
      <h3>Testverlauf dieser Engine-Sitzung</h3>${s?.sessions.filter(row=>s.trial_frame_rates?.[row.id]!==undefined).map(row=>{const ev=s.trial_evidence?.[row.id];return html`<article><p>${s.trial_frame_rates![row.id]} FPS · ${row.phase==="stopped"?"Beendet":row.phase==="stopping"?"Wiederherstellung läuft":"Läuft"} · ${ev?.active_seconds!=null?ev.active_seconds.toFixed(2)+" s":"—"} · ${ev?.stop_reason==="auto_end"?"Automatisches Ende":ev?.stop_reason==="manual"?"Manueller Stopp":""}</p></article>`;})}
      ${s?.sessions.filter(row=>row.phase==="stopped"&&s.trial_frame_rates?.[row.id]!==undefined).map(row=>html`<button ?disabled=${!this.online||this.busy} @click=${()=>this.send({op:"trial_review",instance_id:s.instance_id,session_id:row.id})}>Messung ansehen · ${s.trial_frame_rates![row.id]} FPS</button>`)}
      <p>Bis zu acht abgeschlossene Messungen bleiben vorübergehend im Arbeitsspeicher. Speichere benötigte Ergebnisse dauerhaft. Sendezeitpunkte und RGB-Codes sind keine optischen Messungen.</p>
      <button ?disabled=${!this.online||this.busy} @click=${()=>s&&this.send({op:"trial_history",instance_id:s.instance_id})}>Gespeicherte Messungen laden</button>
      ${this.studioHistory?html`<p>${this.studioHistory.results.length} lokal gespeichert · ${this.studioHistory.invalid_count} nicht lesbar</p>${this.studioHistory.results.map(row=>html`<button ?disabled=${this.busy||!this.online} @click=${()=>s&&this.send({op:"trial_saved_read",instance_id:s.instance_id,session_id:row.id})}>${row.requested_fps} FPS · ${row.participants} Leuchten · ${row.active_seconds?.toFixed(2)??"—"} s</button>`) }`:nothing}
      ${this.studioResult?html`<article><h3>Messprotokoll · ${this.studioResult.requested_fps} FPS</h3>
        <p>${this.studioResult.measurement_complete?"Laufzeit vollständig":"Messung unvollständig"} · ${this.studioResult.restore_confirmed_by_engine?"Wiederherstellung bestätigt":"Wiederherstellung nicht bestätigt"} · ${this.studioResult.cadence_assessable?"Zeitverteilung auswertbar":"Nicht genügend vollständige Zeitdaten"}</p>
        ${Object.entries(this.studioResult.devices).map(([id,row])=>html`<p>${this.name(id)} · ${row.captured} Frames · größte Zwischenframe-Lücke ${row.max_gap_ms?.toFixed(1)??"—"} ms · ${row.window_timing?`Gesamtlaufzeit-Lücke ${row.window_timing.max_gap_ms.toFixed(1)} ms (Start ${row.window_timing.start_gap_ms?.toFixed(1)??"—"} / Ende ${row.window_timing.end_gap_ms?.toFixed(1)??"—"} ms)`:"Gesamtlaufzeit-Lücke nicht erfasst"} · ${row.wire_values_complete?"RGB-Codes erfasst":"RGB-Codes fehlen"}</p>`)}
        <p>Gemeinsame Sequenzen ${this.studioResult.shared_sequence_count} von ${this.studioResult.observed_sequence_count} · größter lokaler Sendeabstand ${this.studioResult.max_shared_send_offset_ms?.toFixed(1)??"—"} ms</p>
        <label>Visueller Eindruck <select aria-label="Visueller Eindruck" .value=${this.studioRating} @change=${(e:Event)=>this.studioRating=(e.target as HTMLSelectElement).value}>${Object.entries({not_rated:"Nicht bewertet",good:"Einwandfrei",steps:"Abstufungen",stutter:"Ruckeln",flicker:"Flackern",dropout:"Farbaussetzer",colour_difference:"Farbabweichung"}).map(([key,v])=>html`<option value=${key}>${v}</option>`)}</select></label>
        <label>Notiz (optional; keine privaten Geräteangaben)<input maxlength="1024" .value=${this.studioNote} @input=${(e:Event)=>this.studioNote=(e.target as HTMLInputElement).value}></label>
        <label><input type="checkbox" .checked=${this.studioRestore} @change=${(e:Event)=>this.studioRestore=(e.target as HTMLInputElement).checked}> Ausgangszustände visuell bestätigt</label>
        <button ?disabled=${!s?.library?.persistent||this.busy||!this.online||!!this.studioResult.visual||s.sessions.some(row=>row.phase!=="stopped")} @click=${()=>s&&this.studioResult&&this.send({op:"trial_save",instance_id:s.instance_id,session_id:this.studioResult.id,rating:this.studioRating,note:this.studioNote,visual_restore:this.studioRestore})}>Messung dauerhaft speichern</button>
        <p>${this.studioResult.visual?"Bewertung bereits gespeichert":!s?.library?.persistent?"Dauerhafter Bibliothekspfad fehlt":"Zum Speichern laufende Wiedergaben beenden; kein Lampenbefehl."}</p>
        <button @click=${()=>this.exportStudio()}>Anonymisiertes Messprotokoll herunterladen</button>
      </article>`:nothing}
    </details>`;
  }
  declare quotaReview?:QuotaReview;
  declare quotaMessage:string;
  private quotaPending=false;
  declare localCandidates?:CandidateFile;
  declare localCandidateId:string;
  declare localCandidateMessage:string;
  private localFileGeneration=0;
  declare effectTemplateReview?:EffectTemplateReview;
  private effectTemplateKey="";
  declare savedReview?:SavedReview;
  declare reviewSource:"native"|"saved"|"draft";
  declare draftSpatialReview?:SceneReview;
  declare reviewElapsed:number;
  declare templateSample:string;
  declare floorSelection?:CalibrationSelection;
  declare calibrationOpen:boolean;
  declare calibrationProjection?:Projection;
  declare nativeProjection?:SceneProjection;
  declare nativeScenes:NativeScene[];
  declare nativeSelected:string;
  declare nativeInspection?:NativeInspection;
  declare nativeName:string;
  private nativeFence?:{revision:number;instance:string};
  declare hass?: HA;
  declare catalog?: Catalog;
  declare haBatch:HAProfileSelection[];
  declare haBatchReview?:HAProfileReview;
  declare haBatchMessage:string;
  declare deviceFilter:string;
  declare deviceSearch:string;
  declare snapshot?: Snapshot;
  declare chosen: string[];
  declare zone: string;
  declare effect: string;
  declare effectKelvin: number;
  declare layers:Layer[];
  declare tracks:Track[];
  declare timing:Timing;
  declare timelineLoop:boolean;
  declare timelineAutoEnd:boolean;
  private timelineUndo:{tracks:Track[];timing:Timing;loop:boolean;autoEnd:boolean}[]=[];
  private timelineRedo:typeof this.timelineUndo=[];
  private timelineSnapshot(){return structuredClone({tracks:this.tracks,timing:this.timing,loop:this.timelineLoop,autoEnd:this.timelineAutoEnd});}
  private timelineDocumentRevision=0;
  private resetTimelineHistory(){this.timelineUndo=[];this.timelineRedo=[];this.timelineDocumentRevision++;}
  private editTimeline(fn:()=>void){const before=this.timelineSnapshot();fn();if(JSON.stringify(before)!==JSON.stringify(this.timelineSnapshot())){this.timelineUndo.push(before);if(this.timelineUndo.length>40)this.timelineUndo.shift();this.timelineRedo=[];this.requestUpdate();}}
  private timelineHistory(redo:boolean){if(this.busy||this.pendingStart||this.snapshot?.recovery_journal_fault)return;const from=redo?this.timelineRedo:this.timelineUndo,to=redo?this.timelineUndo:this.timelineRedo;const entry=from.pop();if(!entry)return;to.push(this.timelineSnapshot());this.tracks=entry.tracks;this.timing=entry.timing;this.timelineLoop=entry.loop;this.timelineAutoEnd=entry.autoEnd;this.requestUpdate();}
  declare audioSource:string;
  declare selectedZone:string;
  declare spatialPath:string;
  declare floorplanOpen:boolean;
  declare selectedScene:string;
  declare sceneName:string;
  private effectColor=[1,0,0];
  private effectWidth=.25;
  private loadedLibraryRevision=-1;
  declare period: number;
  declare brightness: number;
  declare busy: boolean;
  declare status: string;
  declare online: boolean;
  private timer?: number;
  private epoch = 0;
  private pendingStart?: Start|SceneStart|CalibrationStartRequest;
  declare calibrationDiscard?:boolean;
  declare stopPolicy: StopPolicy;
  declare manualDevice: string;
  declare manualColor: string;
  declare manualBrightness: number;
  declare manualKelvin: number;
  declare pendingManual?: Manual;
  declare manualDiscard?:boolean;
  private entry?: string;
  private refreshing = false;
  private lastCatalogRefresh=0;
  private lastStateRefresh?:number;
  private lastStateAt="";
  private lastCatalogAt="";
  private catalogSignal=0;
  private catalogAcknowledged=0;
  private get primaryWorkspace(){return this.workspaceScope==="primary";}
  private receiptTime(){return new Date().toLocaleTimeString("de-DE");}
  declare captureStatus?:{phase:string;broker_state?:string;cleanup:string;source_id?:string;capture_stopped?:boolean;engine_source_closed?:boolean;error?:string|null;last_error?:string|null;recoveries?:number;frames_unconfirmed?:number;frames_confirmed?:number;skipped?:number};
  declare capturePending?:boolean;
  private capturePolling=false;
  private captureLastPoll=0;
  private captureEpoch=0;
  private audioIdentityRejected=false;
  private get knownPrimaryAudioEntry(){
    if(!this.primaryWorkspace||!this.hass||this.audioIdentityRejected||!this.catalog||
       this.catalog.simulation_only||this.catalog.entries.length!==1)return undefined;
    return this.entry??this.catalog.entries[0];
  }
  private get knownCaptureEntry(){return this.catalog?.physical_output_enabled===true?this.knownPrimaryAudioEntry:undefined;}
  private async captureRequest(op:"status"|"start"|"stop"){
    // A read-only global state failure must not block an independently
    // available capture controller's status or explicit Stop. Starts still
    // require fresh global state and the exact admitted entry.
    const controlEntry=this.knownCaptureEntry;
    if(!this.hass||!controlEntry||this.view!=="audio"||op==="start"&&(!this.online||this.entry!==controlEntry))return;
    if(op==="status"&&(this.capturePolling||this.capturePending))return;
    if(op!=="status"&&this.capturePending)return;
    const entry=controlEntry,epoch=this.epoch,request=++this.captureEpoch;
    if(op==="status")this.capturePolling=true;else this.capturePending=true;
    try{
      const payload=op==="start"?{op,profile:"dj_usb",consent:true}:{op};
      const status=await this.hass.callWS<NonNullable<typeof this.captureStatus>>({type:"lightcadence/dj_capture",entry_id:entry,payload});
      if(this.epoch===epoch&&this.knownCaptureEntry===entry&&request===this.captureEpoch)this.captureStatus=typeof status?.phase==="string"&&typeof status.cleanup==="string"?status:undefined;
    }catch{if(this.epoch===epoch&&request===this.captureEpoch)this.captureStatus=undefined;}
    finally{
      if(op==="status")this.capturePolling=false;
      else {this.capturePending=false;this.captureLastPoll=0;void this.refresh();}
      this.requestUpdate();
    }
  }
  private renderCapture(){
    const s=this.captureStatus,active=s?.phase==="starting"||s?.phase==="running"||s?.phase==="degraded"||s?.phase==="stopping";
    const source=s?.source_id?this.snapshot?.audio_sources?.find(a=>a.id===s.source_id):undefined;
    const reasons:Record<string,string>={audio_frame_timeout:"Zeitüberschreitung bei der Audioübertragung",audio_transport_unconfirmed:"Audioverbindung vorübergehend gestört",audio_ack_unconfirmed:"Audioblock nicht bestätigt",audio_frame_rate_limited:"Audioblöcke kamen zu schnell an",engine_instance_changed:"Engine neu gestartet",engine_authorization_rejected:"Engine-Zugriff verweigert",engine_source_lost:"Audioquelle nicht mehr vorhanden",engine_source_lease_expired:"Audioquellen-Verbindung abgelaufen",engine_source_ownership_lost:"Audioquelle nicht mehr eindeutig zugeordnet",engine_sequence_rejected:"Audioreihenfolge ungültig",engine_frame_rejected:"Audioblock abgelehnt",engine_recovery_exhausted:"Automatische Wiederverbindung nicht möglich",capture_idle:"Keine PCM-Blöcke empfangen",capture_eof:"Eingang beendet"};
    const reason=(code?:string|null)=>code?reasons[code]??"Audioübertragung unterbrochen":"Audioübertragung unterbrochen";
    const text=s?.phase==="degraded"?"Signal unterbrochen · automatische Wiederverbindung läuft":s?.phase==="failed"?"DJ-Eingang unterbrochen · "+reason(s.error):s?.phase==="starting"?"Verbindet …":s?.phase==="stopping"?"Wird gestoppt …":s?.phase==="running"?(source?.status==="live"?this.djSignal(source):"PCM bestätigt · Pegelstatus fehlt"):s?.cleanup==="unconfirmed"?"Stopp nicht vollständig bestätigt":s?.broker_state==="idle"?"Bereit":s?.broker_state==="busy"?"Eingang bereits belegt":"DJ-Eingang nicht verfügbar";
    return html`<article aria-label="DJ-Line-In (UCA202)"><h3>DJ-Line-In (UCA202)</h3><p role="status">${text}</p>
      <div class="group-actions"><button class="primary" ?disabled=${!this.online||!!this.capturePending||active||s?.broker_state!=="idle"} @click=${()=>this.captureRequest("start")}>DJ-Eingang starten</button>
      <button ?disabled=${!this.knownCaptureEntry||(!active&&s?.cleanup!=="unconfirmed")} @click=${()=>this.captureRequest("stop")}>DJ-Eingang stoppen</button></div>
      ${s?.phase==="failed"?html`<p>Wenn die bisherige Audioquelle verloren ist, die laufende Show stoppen und mit der neu verbundenen Quelle erneut starten.</p>`:nothing}
      ${s?.cleanup==="unconfirmed"?html`<p role="status">Bereinigung nicht vollständig bestätigt. Eingang und Verbindungsstatus prüfen.</p>`:nothing}
      ${s?.last_error||s?.frames_unconfirmed?html`<details><summary>Verbindungsdetails</summary><p>Bestätigte Audioblöcke: ${s.frames_confirmed??0} · Nicht bestätigte Übertragungen: ${s.frames_unconfirmed??0} · Ausgelassene oder unbestätigte Blöcke: ${s.skipped??0} · Erfolgreiche Wiederverbindungen: ${s.recoveries??0}</p><p>Letzte Störung: ${reason(s.last_error)}</p></details>`:nothing}
      <small>Der Eingang ist unabhängig vom Musiklicht. Die Show separat stoppen, um Leuchten wiederherzustellen.</small></article>`;
  }
  private storeMusicSelection(entry:string,rows:{id:string;binding:string}[]){
    try{localStorage.setItem("lightcadence.dj.selection.v1."+entry,JSON.stringify(rows));}catch{/* local preference only */}
  }
  private recoverMusicSelection(state:Snapshot){
    const entry=this.entry,source=state.audio_sources?.find(a=>a.kind==="ha_line_input"&&a.status==="live");
    if(!entry||!source||!this.primaryWorkspace)return;
    const old=this.musicDirectChoice;
    if(old?.entry===entry&&old.source===source.id&&old.instance===state.instance_id)return;
    try{
       const rows:unknown=JSON.parse(localStorage.getItem("lightcadence.dj.selection.v1."+entry)??"null");
       if(Array.isArray(rows)&&rows.length<=512&&rows.every(r=>r&&typeof r.id==="string"&&typeof r.binding==="string")&&new Set(rows.map(r=>r.id)).size===rows.length){
          this.musicDirectChoice={entry,source:source.id,instance:state.instance_id,rows};
       }
    }catch{/* no implicit start or rebinding */}
  }
  private poll(){
    const now=performance.now();
    // A hung read cannot make cached state appear live indefinitely. Keep the
    // single in-flight read; do not start parallel reads or replay commands.
    if(this.primaryWorkspace&&this.online&&this.lastStateRefresh!==undefined&&now-this.lastStateRefresh>=5000){
      this.online=false;this.status="Keine frische Statusantwort. Der aktuelle Lichtzustand ist unbekannt.";
    }
    const age=now-this.lastCatalogRefresh;
    const due=this.catalog!==undefined&&((this.floorplanOpen&&age>=2000)||
      (this.primaryWorkspace&&(age>=5000||(age>=2000&&this.catalogSignal!==this.catalogAcknowledged))));
    void this.refresh(due);
    if(this.primaryWorkspace&&this.view==="audio"&&now-this.captureLastPoll>=2000){this.captureLastPoll=now;void this.captureRequest("status");}
  }
  private get relatedLights(){return new Set((this.snapshot?.library?.floorplans??[]).flatMap(p=>p.features.flatMap(f=>f.related_device_ids??[])));}
  private get controlLights(){const related=this.relatedLights;return (this.catalog?.lights??[]).filter(l=>!related.has(l.id));}
  private get currentSavedReview(){const r=this.savedReview,s=this.snapshot;if(!this.online||!r||!s?.library||s.library.fault||r.instance_id!==s.instance_id||r.library_revision!==s.library.revision||r.scene_id!==this.selectedScene||r.elapsed!==this.reviewElapsed||(r.path_id?(r.floorplan_id+"/"+r.path_id):"")!==this.spatialPath)return undefined;return r;}
  private sampleAttributes(t?:RGB):Record<string,unknown>|undefined{if(!t)return undefined;if(t.power_off===true)return {state:"off"};if(t.brightness===0||Math.max(t.red,t.green,t.blue)===0)return {state:"dark"};return {state:"on",brightness:Math.round(t.brightness*255),...(t.kelvin!==undefined?{color_temp_kelvin:t.kelvin}:{rgb_color:[t.red,t.green,t.blue].map(v=>Math.round(255*(v<=.0031308?12.92*v:1.055*v**(1/2.4)-.055)))})};}
  private get spatialReview():SceneReview|undefined{if(this.reviewSource==="draft"){const r=this.draftSpatialReview,s=this.snapshot;return this.online&&r&&s&&r.instance===s.instance_id&&r.revision===s.library?.revision&&!s.library?.fault&&Object.entries(r.bindings??{}).every(([id,entity])=>(this.catalog?.spatial_lights??this.catalog?.lights??[]).some(l=>l.id===id&&l.entity_id===entity))?r:undefined;}if(this.reviewSource==="saved"){const r=this.currentSavedReview;if(!r)return undefined;return {name:r.scene_name+" · "+r.elapsed+" s",revision:r.library_revision,instance:r.instance_id,complete:r.sample_clear,sample:true,rows:Object.fromEntries(Object.entries(r.targets).map(([id,row])=>[id,{original:this.sampleAttributes(row.nominal)!,corrected:row.status==="blocked"?undefined:this.sampleAttributes(row.corrected),status:row.status,reason:row.reason}]))};}const item=this.nativeInspection,p=this.nativeProjection,s=this.snapshot,f=this.nativeFence;if(!this.online||!item||!p||!s?.library||s.library.fault||!f||p.fingerprint!==item.fingerprint||p.instance_id!==s.instance_id||p.revision!==s.library.revision||f.instance!==s.instance_id||f.revision!==s.library.revision)return undefined;return {name:item.name,revision:p.revision,instance:p.instance_id,complete:p.complete,rows:Object.fromEntries((item.projection_targets??[]).map(t=>{const r=p.targets[t.device_id];return [t.device_id,{original:t.original,corrected:r?.ha,status:r?.status??"blocked",reason:r?.reason,comparisonBlocked:r?.comparison_blocked,offSupported:r?.off_comparison_supported}];}))};}
  private stageFloorCalibration(e:CustomEvent<CalibrationSelection>){const v=e.detail,s=this.snapshot;if(!this.online||this.busy||this.pendingStart||this.hasOutstandingManual||!s||!this.candidateMode||s.library?.fault||v.instance!==s.instance_id||v.revision!==s.library?.revision||!s.calibration_bindings?.[v.device]||!this.controlLights.some(l=>l.id===v.device&&l.available&&(!v.sceneGoal||l.entity_id===v.sceneGoal.entity_id))||(v.sceneGoal&&!validCalibrationGoal(v.sceneGoal.nominal)))return;this.floorSelection=structuredClone(v);this.calibrationOpen=true;if(this.focused)this.jump("calibration-title");}
  private stageDraftSeed(e:CustomEvent<DraftSeed>){
    const v=e.detail,s=this.snapshot,lib=s?.library;
    if(!this.online||this.busy||this.pendingStart||this.hasOutstandingManual||!lib||lib.fault||v.instance!==s?.instance_id||v.revision!==lib.revision||!v.targets.length)return;
    const ids=v.targets.map(t=>t.id);
    if(new Set(ids).size!==ids.length||!v.targets.every(t=>this.controlLights.some(l=>l.id===t.id&&l.entity_id===t.entity_id)))return;
    if(!v.targets.every(({nominal:n})=>[n.red,n.green,n.blue,n.brightness].every(x=>Number.isFinite(x)&&x>=0&&x<=1)&&n.brightness>0&&(n.kelvin===undefined||this.validKelvin(n.kelvin))))return;
    const leaves=v.targets.map(({id,nominal:n})=>({id,effect:{kind:n.kelvin===undefined?"static":"white",period_seconds:4,brightness:n.brightness,color:n.kelvin===undefined?[n.red,n.green,n.blue]:[1,1,1],width:.25,...(n.kelvin===undefined?{}:{kelvin:n.kelvin})}}));
    const matches=lib.zones.filter(z=>z.devices.length===ids.length&&z.devices.every((id,i)=>id===ids[i]));
    this.setSelection(ids);this.selectedZone=matches.length===1?matches[0].id:"";this.zone=matches.length===1?matches[0].name:v.name+" ON goals";
    this.selectedScene="";this.sceneName=v.name+" "+v.mode;this.loadedLibraryRevision=lib.revision;this.spatialPath="";this.effect=v.mode;
    this.period=4;this.brightness=1;this.effectColor=[1,1,1];this.effectWidth=.25;this.audioSource="";this.timing={};this.timelineLoop=true;this.timelineAutoEnd=false;
    this.resetTimelineHistory();
    this.layers=v.mode==="layered"?leaves.map(x=>({effect:x.effect,opacity:1,blend:"over",devices:[x.id]})):[];
    this.tracks=v.mode==="timeline"?leaves.map(x=>({name:this.name(x.id),devices:[x.id],clips:[{start:0,duration:4,fade_in:0,fade_out:0,layer:{effect:x.effect,opacity:1,blend:"over"},keyframes:[]}]})):[];
    this.status=matches.length===1?this.ui("Eingeschaltete Leuchten im Effekteditor vorbereitet. Noch nichts gestartet oder gespeichert.","Nominal ON goals prepared — no show started or saved."):this.ui("Eingeschaltete Leuchten vorbereitet. Speichere zuerst eine passende Gruppe.","Nominal ON goals prepared — save a new zone before saving the effect.");
    if(this.focused)this.jump("setup");
  }
  private selectFloor(e:CustomEvent<{devices:string[];zone_id:string|null;name:string}>){
    if(this.busy||!this.online||this.pendingStart||this.hasOutstandingManual)return;
    const d=e.detail;
    if(!d.devices.length||!d.devices.every(id=>this.controlLights.some(l=>l.id===id))){this.status="Selection includes lights unavailable for independent control";return;}
    this.setSelection(d.devices);this.zone=d.name;this.spatialPath="";this.selectedScene="";
    const zone=this.snapshot?.library?.zones.find(z=>z.id===d.zone_id);
    this.selectedZone=zone?.id??"";this.loadedLibraryRevision=this.snapshot?.library?.revision??-1;
  }
  constructor() {
    super(); this.haBatch=[];this.haBatchMessage="";this.deviceFilter="all";this.deviceSearch="";this.selectionIssue="";this.homeArea=null;this.homeMode="rooms";this.musicIntensity=50;this.djPalette="classic";this.djTuning={...DJ_TUNING_DEFAULT};this.djBeatColor=[.45,.02,.9];this.homeSceneSearch="";this.view="all";this.simulationOpened=false;this.manualMode="rgb";this.studioDevices=[];this.studioTemplate="";this.studioNote="";this.studioRating="not_rated";this.studioRestore=false;this.localCandidateId="";this.localCandidateMessage="";this.quotaMessage="";this.reviewSource="native";this.reviewElapsed=0;this.templateSample="";this.calibrationOpen=false; this.nativeScenes=[];this.nativeSelected="";this.nativeName="";this.chosen=[]; this.zone=""; this.effect="rainbow"; this.effectKelvin=3000; this.layers=[];this.tracks=[];this.timing={};this.timelineLoop=true;this.timelineAutoEnd=false; this.audioSource=""; this.selectedZone="";this.spatialPath="";this.floorplanOpen=false;this.selectedScene="";this.sceneName=""; this.period=4;
    this.brightness=1; this.stopPolicy="restore"; this.manualDevice=""; this.manualColor="#ffffff"; this.manualBrightness=50; this.manualKelvin=4000; this.busy=false; this.status="Connecting to local engine…"; this.online=false;
  }
  connectedCallback() {
    super.connectedCallback(); this.epoch++;
    this.timer=window.setInterval(()=>this.poll(),500);
    void this.refresh(true);
  }
  disconnectedCallback() {
    this.flights.clear();this.recentManual.clear();this.manualObservation="";
    this.cancelManualStream();this.cancelLiveStream();this.epoch++; window.clearInterval(this.timer); this.refreshing=false; this.busy=false;
    super.disconnectedCallback();
  }
  updated(changed: Map<PropertyKey,unknown>) {
    if(!changed.has("hass")||!this.hass)return;
    const previous=changed.get("hass") as HA|undefined;
    if(!previous){void this.refresh(true);return;}
    // Only relevant HA light-state changes accelerate the existing catalog
    // refresh. Registry additions/renames are covered by the bounded fallback.
    if(this.primaryWorkspace&&previous.states!==this.hass.states&&
      (this.catalog?.spatial_lights??this.catalog?.lights??[]).some(l=>previous.states?.[l.entity_id]!==this.hass?.states?.[l.entity_id]))this.catalogSignal++;

  }
  protected get workspaceScope():"primary"|"simulation"|undefined{return undefined;}
  private get candidateMode(){return this.catalog?.physical_output_enabled===true||this.catalog?.native_simulation===true;}
  private get commandRoute(){return this.catalog?.native_simulation===true?"lightcadence/simulation":this.catalog?.physical_output_enabled?"lightcadence/physical":"lightcadence/preview";}
  private accept(s: Snapshot) {
    const physical=this.catalog?.physical_output_enabled===true;
    if((s.simulation_only===true)!==(this.catalog?.simulation_only===true)||s.schema_version!==1 || s.output_mode!==(this.catalog?.native_simulation?"simulation":physical?"physical_candidate":"preview") || s.physical_output_enabled!==physical || (this.candidateMode && (s.hardware_qualified!==false || !Array.isArray(s.enrolled_devices)))) throw new Error("incompatible engine API");
    if(this.snapshot && this.snapshot.instance_id!==s.instance_id) {if(this.chosen.length)this.selectionIssue=this.ui("Lichtsteuerung neu gestartet. Teilnehmer erneut bestätigen.","Engine restarted. Confirm selected lamps again.");const music=this.musicQuickPending(),scene=this.pendingStart?.op==="scene_start"&&this.pendingStart.request_id===this.quickRequest?this.pendingStart:undefined;if(music){this.uncertainMusicRequest=music.request_id;this.musicQuickDiscard=false;}else if(scene){this.uncertainSceneRequest=scene.request_id;}else if(this.pendingStart?.op!=="calibration_start"&&(!this.groupRequest||this.pendingStart?.request_id!==this.groupRequest))this.pendingStart=undefined;this.calibrationDiscard=false;this.quickDiscard=false;if(!scene){this.quickRequest=undefined;this.quickScene=undefined;this.quickRefusal=undefined;this.uncertainSceneRequest=undefined;}this.manualDiscard=false;this.nativeInspection=undefined;this.nativeFence=undefined;this.quotaReview=undefined;this.quotaMessage="";this.maintenanceCancelId=undefined;this.studioPrepared=undefined;this.studioReview=undefined;this.studioResult=undefined;this.studioHistory=undefined;}
    this.snapshot=s;
    this.reconcileDJEdit(s);
    this.recoverMusicSelection(s);
    this.rememberDirectMusicMembership(s);
    this.lastStateRefresh=performance.now();this.lastStateAt=this.receiptTime();
    const allowed=new Set(this.controlLights.map(l=>l.id));
    this.checkSelection();
    if(this.manualDevice&&!allowed.has(this.manualDevice))this.manualDevice="";
    this.invalidateManualCache();
    if(s.library){if(!s.library.zones.some(z=>z.id===this.selectedZone))this.selectedZone="";if(!s.library.scenes.some(x=>x.id===this.selectedScene))this.selectedScene="";}
  }
  private async reviewQuota(){
    if(!this.hass||!this.entry||!this.online||this.busy||this.quotaPending||!this.snapshot?.physical_output_enabled||this.catalog?.simulation_only)return;
    const epoch=this.epoch, instance=this.snapshot.instance_id;
    this.quotaPending=true;this.quotaReview=undefined;this.quotaMessage="Reading cached maintenance evidence…";
    try{
      const report=await this.hass.callWS<QuotaReview>({type:"lightcadence/quota_maintenance",entry_id:this.entry});
      if(epoch!==this.epoch||instance!==this.snapshot?.instance_id)return;
      if(report.instance_id!==instance||report.quota_maintenance_review?.automatic_restart_enabled!==false||
          !Object.values(report.quota_maintenance_review.devices).every(row=>row.reboot_authorized===false))throw new Error("Unverified maintenance report");
      this.quotaReview=report;this.quotaMessage="Historical manual review · no restart authorized";
    }catch{if(epoch===this.epoch&&instance===this.snapshot?.instance_id)this.quotaMessage="Maintenance evidence unavailable — no action taken";}
    finally{this.quotaPending=false;}
  }
  private renderFleetPlan(plan:FleetPlan){
    if(plan.automatic_restart_enabled!==false||plan.mode!=="diagnostic_plan_only")return html`<p>Unverified planning report</p>`;
    return html`<p>Diagnostic review order only · ${plan.window_open?"Local 03–05 window was open at review":"Outside local 03–05 window at review"} · ${plan.counts.preventive_due??0} reported due · ${plan.counts.overflow_attention??0} overflow attention · ${plan.counts.unknown??0} unknown${plan.expired_observations?` · ${plan.expired_observations} observation(s) expired`:""}</p>${plan.preventive_review_order.length?html`<p>Priority review: ${plan.preventive_review_order.map(id=>this.name(id)).join(" → ")}</p>`:nothing}${plan.overflow_attention.length?html`<p>Separate overflow assessment: ${plan.overflow_attention.map(id=>this.name(id)).join(", ")}</p>`:nothing}<p>Neither the native HA writer nor the external Guard manual restart path is excluded. No automatic reboot authorized.</p>`;
  }
  private async refresh(full=false) {
    if(!this.hass || !this.isConnected || this.busy || this.refreshing) return;
    const epoch=this.epoch;
    this.refreshing=true;
    try {
      if(full || !this.entry || !this.catalog) {
        const scope=this.workspaceScope,signal=this.catalogSignal;
        const cat=await this.hass.callWS<Catalog>({type:"lightcadence/catalog",...(scope?{workspace:scope}:{})});
        if(epoch!==this.epoch) return;
        if(cat.schema_version!==1 || typeof cat.physical_output_enabled!=="boolean" || cat.entries.length!==1 || (scope==="simulation"&&(cat.native_simulation!==true||cat.simulation_only!==true||cat.physical_output_enabled)) || (scope==="primary"&&(cat.native_simulation===true||cat.simulation_only===true))) {this.audioIdentityRejected=true;throw new Error("engine workspace unavailable");}
        this.audioIdentityRejected=false;
        this.catalog=cat; this.entry=cat.entries[0];this.lastCatalogRefresh=performance.now();
        this.lastCatalogAt=this.receiptTime();this.catalogAcknowledged=signal;
        this.checkSelection();
      }
      const state=await this.hass.callWS<Snapshot>({type:"lightcadence/state",entry_id:this.entry});
      if(epoch!==this.epoch) return;
      const restarted=this.snapshot&&this.snapshot.instance_id!==state.instance_id;
      try{this.accept(state);}catch(error){this.audioIdentityRejected=true;throw error;}
      this.audioIdentityRejected=false;
      if(restarted&&this.focused)this.status="Die Lichtsteuerung wurde neu gestartet. Prüfe laufende Wiedergaben und Wiederherstellungen.";
      else if(!this.online) this.status=this.focused?(state.physical_output_enabled?"Mit der lokalen Lichtsteuerung verbunden.":"Mit der lokalen Vorschau verbunden."):state.simulation_only?(this.catalog?.native_simulation?"Connected · isolated HA simulation":"Connected · synthetic workbench"):state.physical_output_enabled?"Connected · hardware candidate (unqualified)":"Connected · preview only";
      this.online=true;
      this.reconcileManualReceipts();
      this.reconcileManualObservation();
    } catch(error) {
      if(epoch===this.epoch) {this.online=false; this.entry=undefined; this.status=explain(error,this.focused);this.requestUpdate();}
    } finally {if(epoch===this.epoch) this.refreshing=false;}
  }
  private controlTimeline(s:Session,action:"pause"|"resume"|"seek",position?:number) {
    if(!this.snapshot||!s.timeline||s.timeline.clock_locked||s.phase!=="running")return;
    if(action==="seek"&&(position===undefined||!Number.isFinite(position)||position<0||position>s.timeline.duration))return;
    void this.send({op:"timeline_control",instance_id:this.snapshot.instance_id,session_id:s.id,revision:s.revision,action,...(action==="seek"?{position}:{})});
  }
  private controlMix(s:Session,action:MixControl["action"],value:number|boolean,index?:number) {
    if(!this.snapshot||!s.mix||s.phase!=="running")return;
    if(typeof value==="number"&&(!Number.isFinite(value)||value<0||value>1))return;
    void this.send({op:"mix_control",instance_id:this.snapshot.instance_id,session_id:s.id,revision:s.revision,action,value,...(index===undefined?{}:{index})});
  }
  private commonWhiteRange(devices:string[]){
    if(!devices.length)return undefined;
    let min=1700,max=6500;
    for(const id of devices){
      const tr=this.controlLights.find(l=>l.id===id)?.transport;
      if(!tr||tr.kind==="ha_reported_dimmer"||tr.white_kelvin!==undefined||tr.ct_min_kelvin===undefined||tr.ct_max_kelvin===undefined||!Number.isInteger(tr.ct_min_kelvin)||!Number.isInteger(tr.ct_max_kelvin))return undefined;
      min=Math.max(min,tr.ct_min_kelvin);max=Math.min(max,tr.ct_max_kelvin);
    }
    return min<max?{min,max}:undefined;
  }
  private liveStaticAvailable(s:Session){
    const range=s.effect.kind==="white"?this.commonWhiteRange(s.devices):undefined;
    const whiteReady=!!range&&typeof s.effect.kelvin==="number"&&Number.isInteger(s.effect.kelvin)&&s.effect.kelvin>=range.min&&s.effect.kelvin<=range.max;
    return this.primaryWorkspace&&s.phase==="running"&&(s.effect.kind==="static"||whiteReady)&&!s.comparison&&
      this.snapshot?.trial_frame_rates?.[s.id]===undefined&&s.devices.length>0&&
      s.effect.color?.length===3&&s.effect.brightness!==undefined&&
      s.devices.every(id=>!this.snapshot?.transport_status?.[id]||
        this.snapshot.transport_status[id].outcome!=="transport_error");
  }
  private liveStream?:{entry:string;instance:string;session:string;bindings:string;revision:number;epoch:number;active:LiveTarget;next?:LiveTarget};
  private liveBindings(s:Session){
    return JSON.stringify([s.effect.neutral_devices??null,s.devices.map(id=>{const lamp=this.controlLights.find(l=>l.id===id);return [id,lamp?.entity_id??null,...(s.effect.kind==="white"||s.effect.neutral_devices?[lamp?.transport??null]:[])];})]);
  }
  private liveColourAllowed(s:Session){
    if(s.effect.kind!=="static")return false;
    const neutral=s.effect.neutral_devices;
    const supportsColour=(id:string)=>{const tr=this.controlLights.find(l=>l.id===id)?.transport;return !!tr&&tr.kind!=="ha_reported_dimmer"&&tr.white_kelvin===undefined;};
    if(!neutral)return s.devices.every(supportsColour);
    return s.devices.some(supportsColour)&&s.devices.every(id=>{const tr=this.controlLights.find(l=>l.id===id)?.transport;
      return !!tr&&(neutral.includes(id)?!supportsColour(id):supportsColour(id));
    });
  }
  private liveScope(s:Session){
    return this.isConnected&&this.view==="running"&&this.online&&!this.pendingStart&&!s.devices.some(id=>this.manualPendingFor(id))&&this.liveStaticAvailable(s)&&
      !this.snapshot?.recovery_journal_fault&&
      !this.snapshot?.recovery_required?.some(r=>!r.binding_matches||s.devices.includes(r.device_id))&&
      !this.snapshot?.maintenance_holds?.some(r=>!r.binding_matches||s.devices.includes(r.device_id))&&
      s.devices.every(id=>this.snapshot?.enrolled_devices?.includes(id)&&this.controlLights.some(l=>l.id===id&&l.available));
  }
  private liveStreamCurrent(stream:NonNullable<typeof this.liveStream>){
    const s=this.snapshot?.sessions.find(row=>row.id===stream.session);
    return this.liveStream===stream&&!!s&&this.entry===stream.entry&&this.snapshot?.instance_id===stream.instance&&
      this.epoch===stream.epoch&&s.revision===stream.revision&&this.liveBindings(s)===stream.bindings&&this.liveScope(s)?s:undefined;
  }
  private liveStreamFor(s:Session){
    const stream=this.liveStream;
    return stream&&s.id===stream.session&&this.liveStreamCurrent(stream)?stream:undefined;
  }
  private cancelLiveStream(){if(this.liveStream){this.liveStream=undefined;this.requestUpdate();}}
  private liveTargetEqual(a:LiveTarget,b:LiveTarget){
    return a.kelvin===b.kelvin&&a.brightness===b.brightness&&a.color.length===3&&a.color.every((v,i)=>Math.abs(v-b.color[i])<1e-12);
  }
  private sessionLiveTarget(s:Session):LiveTarget{return {color:s.effect.color!,brightness:s.effect.brightness!,kelvin:s.effect.kelvin??undefined};}
  private liveTarget(s:Session):LiveTarget{
    const stream=this.liveStreamFor(s);
    return stream?(stream.next??stream.active):this.sessionLiveTarget(s);
  }
  private async drainLiveStream(stream:NonNullable<typeof this.liveStream>){
    try{
      while(!this.busy&&this.liveStreamCurrent(stream)){
        const sent=stream.active,revision=stream.revision,started=performance.now();
        // Send only one revision-bound command. A failed/uncertain result
        // cannot license the queued target, even if a later GET looks similar.
        stream.epoch=this.epoch+1;
        const response=await this.send({op:"live_static",instance_id:stream.instance,session_id:stream.session,revision,color:sent.color,brightness:sent.brightness,...(sent.kelvin===undefined?{}:{kelvin:sent.kelvin})});
        const confirmed=response?.sessions.find(row=>row.id===stream.session);
        if(this.liveStream!==stream||this.epoch!==stream.epoch||response?.instance_id!==stream.instance||!confirmed||
           confirmed.revision!==revision+1||!confirmed.effect.color||confirmed.effect.brightness===undefined||
           !this.liveTargetEqual(sent,this.sessionLiveTarget(confirmed)))return;
        stream.revision=confirmed.revision;
        if(!this.liveStreamCurrent(stream))return;
        // Hold one latest-value slot during the cadence window as well as
        // during the in-flight request. No parallel writer and no retry.
        this.requestUpdate();
        const remaining=200-(performance.now()-started);
        if(remaining>0)await new Promise<void>(resolve=>window.setTimeout(resolve,remaining));
        if(this.busy||!this.liveStreamCurrent(stream)||!stream.next)return;
        const next=stream.next;stream.next=undefined;
        if(this.liveTargetEqual(sent,next))return;
        stream.active=next;
      }
    }finally{if(this.liveStream===stream)this.cancelLiveStream();}
  }
  private changeLiveStatic(s:Session,change:{hex?:string;brightness?:number;kelvin?:number}){
    const current=this.snapshot?.sessions.find(row=>row.id===s.id);
    if(!current||!this.liveScope(current)||!this.snapshot||!this.entry)return;
    const stream=this.liveStreamFor(current);
    if(!stream&&(this.busy||current.revision!==s.revision))return;
    if(change.hex!==undefined&&(!/^#[0-9a-f]{6}$/i.test(change.hex)||change.hex==="#000000"||!this.liveColourAllowed(current)))return;
    const target=this.liveTarget(current),brightness=change.brightness??target.brightness;
    if(!Number.isFinite(brightness)||brightness<.01||brightness>1)return;
    const range=current.effect.kind==="white"?this.commonWhiteRange(current.devices):undefined;
    if(change.kelvin!==undefined&&(!range||!Number.isInteger(change.kelvin)||change.kelvin<range.min||change.kelvin>range.max))return;
    const next:LiveTarget={color:change.hex===undefined?[...target.color]:this.fromHex(change.hex),brightness,kelvin:change.kelvin??target.kelvin};
    // Brightness-only edits preserve the exact native linear RGB target;
    // no 8-bit round trip of an existing projected/fixed-white colour.
    if(stream){
      stream.next=this.liveTargetEqual(stream.active,next)?undefined:next;
      this.requestUpdate();return;
    }
    if(this.liveTargetEqual(next,this.sessionLiveTarget(current)))return;
    this.cancelLiveStream();
    const fresh={entry:this.entry,instance:this.snapshot.instance_id,session:current.id,bindings:this.liveBindings(current),revision:current.revision,epoch:this.epoch,active:next};
    this.liveStream=fresh;void this.drainLiveStream(fresh);
  }
  // An output with a property binding has no Lit child-part marker to destroy.
  // Never replace textContent of a template-controlled dynamic child.
  private previewRange(e:Event,format:(value:number)=>string){
    const input=e.target as HTMLInputElement,out=input.parentElement?.querySelector("output");
    if(out&&Number.isFinite(input.valueAsNumber))out.value=format(input.valueAsNumber);
  }
  private renderLiveStatic(s:Session){
    if(!this.liveStaticAvailable(s))return nothing;
    const target=this.liveTarget(s),hex=this.layerHex(target.color),brightness=target.brightness;
    const disabled=!this.liveScope(s)||this.busy&&!this.liveStreamFor(s);
    const colourAllowed=this.liveColourAllowed(s),white=s.effect.kind==="white"?this.commonWhiteRange(s.devices):undefined;
    return html`<section class="live-colour" aria-label="Live-Lichtregie">
      <div class="live-heading"><h3>${white?"Weißlicht und Helligkeit live ändern":colourAllowed?"Farbe und Helligkeit live ändern":"Helligkeit live ändern"}</h3><span class="live-label">Laufende Wiedergabe</span></div>
      <p>Änderungen wirken direkt auf diese Wiedergabe. Die gespeicherte Lichtstimmung und der ursprüngliche Lichtzustand bleiben erhalten.</p>
      ${s.effect.neutral_devices?.length?html`<small>Weißlicht und Helligkeit: ${s.effect.neutral_devices.map(id=>this.name(id)).join(" · ")}. Farbwahl wirkt auf die übrigen Leuchten.</small>`:nothing}
      ${white&&target.kelvin!==undefined?this.renderWhiteChoice(target.kelvin,white.min,white.max,disabled,k=>this.changeLiveStatic(s,{kelvin:k}),"Live: ","Live-Weißlichtregler",true):html`<div class="live-colour-preview" style=${"background:"+hex}></div>`}
      ${colourAllowed?html`<div class="colour-palette">${[["Rot","#ff0000"],["Orange","#ff8000"],["Warmweiß (RGB)","#ffd1a0"],["Weiß (RGB)","#ffffff"],["Grün","#00ff00"],["Türkis","#00ffff"],["Blau","#0000ff"],["Violett","#a000ff"]].map(([name,value])=>html`<button class="colour-choice" aria-label=${name} aria-pressed=${String(hex===value)} ?disabled=${disabled} @click=${()=>this.changeLiveStatic(s,{hex:value})}><span style=${"background:"+value}></span>${name}</button>`)}</div>
      <label>Eigene Farbe <input aria-label="Live-Farbe" type="color" .value=${hex} ?disabled=${disabled} @input=${(e:Event)=>this.changeLiveStatic(s,{hex:(e.target as HTMLInputElement).value})} @change=${(e:Event)=>this.changeLiveStatic(s,{hex:(e.target as HTMLInputElement).value})}></label>${this.renderColourWheel(hex,disabled,value=>this.changeLiveStatic(s,{hex:value}),"Live: ",true)}`:nothing}
      <label>Helligkeit <input aria-label="Live-Helligkeit" type="range" min="0.01" max="1" step=".01" .value=${String(brightness)} ?disabled=${disabled} @input=${(e:Event)=>{this.previewRange(e,v=>Math.round(v*100)+"%");this.changeLiveStatic(s,{brightness:(e.target as HTMLInputElement).valueAsNumber});}} @change=${(e:Event)=>this.changeLiveStatic(s,{brightness:(e.target as HTMLInputElement).valueAsNumber})}><output .value=${Math.round(brightness*100)+"%"}></output></label>
      <small>Zielwerte · Änderungen während der Bewegung, keine optische Bestätigung. Beim Beenden wird das gewählte Rückfallverhalten ausgeführt.</small>
    </section>`;
  }
  private renderMixer(s:Session) {
    const mix=s.mix;
    if(!mix||s.phase!=="running")return nothing;
    const disabled=!this.online||this.busy;
    return html`<details class="live-mixer"><summary>Live mixer</summary>
      <p>Session only · changes do not save a preset or change device ownership. Mute overrides solo.</p>
      <label>Master gain <input aria-label="Master gain" type="range" min="0" max="1" step=".01" .value=${String(mix.master)} ?disabled=${disabled} @change=${(e:Event)=>this.controlMix(s,"master",(e.target as HTMLInputElement).valueAsNumber)}><output>${Math.round(mix.master*100)}%</output></label>
      ${mix.groups.map((g,i)=>html`<div class="mixer-channel"><strong>${s.effect.tracks?.[i]?.name??("Layer "+(i+1)+" · "+(descriptions[s.effect.layers?.[i]?.effect.kind??""]??"Effect"))}</strong>
        <label>Gain ${i+1} <input aria-label=${"Mix gain "+(i+1)} type="range" min="0" max="1" step=".01" .value=${String(g.gain)} ?disabled=${disabled} @change=${(e:Event)=>this.controlMix(s,"gain",(e.target as HTMLInputElement).valueAsNumber,i)}><output>${Math.round(g.gain*100)}%</output></label>
        <button aria-pressed=${String(g.muted)} ?disabled=${disabled} @click=${()=>this.controlMix(s,"mute",!g.muted,i)}>${g.muted?"Unmute":"Mute"} ${i+1}</button>
        <button aria-pressed=${String(g.solo)} ?disabled=${disabled} @click=${()=>this.controlMix(s,"solo",!g.solo,i)}>${g.solo?"Clear solo":"Solo"} ${i+1}</button>
      </div>`)}
    </details>`;
  }
  private commandStatus(payload:Command,state:Snapshot):string{
    switch(payload.op){
      case "stop":{
        const session=state.sessions.find(s=>s.id===payload.session_id);
        if(session?.phase==="stopping")return "Beenden noch nicht abgeschlossen. Prüfe die Leuchten und versuche das Beenden erneut.";
        if(session?.phase==="stopped")return "Wiedergabe beendet. Das gewählte Verhalten beim Beenden ist abgeschlossen (keine optische Bestätigung).";
        return "Antwort zum Beenden erhalten. Prüfe die Wiedergabeübersicht und das tatsächliche Licht.";
      }
      case "recover":return state.manual_result==="confirmed"?"Wiederherstellung nach Zustandsprüfung abgeschlossen (keine optische Bestätigung).":"Wiederherstellung nicht bestätigt. Prüfe das tatsächliche Licht vor einer neuen Entscheidung.";
      case "manual_set":case "manual_off":case "manual_on":case "manual_brightness":return state.manual_result==="confirmed"?"Gerätezustand durch Rücklesen bestätigt (keine optische Bestätigung).":"Gerätezustand nicht bestätigt. Prüfe die Leuchte vor einer neuen Änderung.";
      case "start":case "scene_start":return state.physical_output_enabled?"Wiedergabe angenommen. Die tatsächliche Lichtwirkung ist nicht bestätigt.":"Vorschau gestartet.";
      case "live_static":return "Live-Ziel übernommen. Tatsächliche Lichtwirkung und Rücklesung prüfen.";
      case "calibration_start":case "calibration_adjust":return "Vergleich angefordert. Warte auf die Ausgabe und prüfe beide Leuchten mit den Augen.";
      case "admission_review":return "Ausgangszustandsprüfung abgeschlossen. Keine Lichtänderung angefordert.";
      case "trial_prepare":return "Test vorbereitet. Noch keine Lichtänderung angefordert.";
      case "scene_draft_publish":return "Lichtstimmung bereitgestellt. Keine Lichtbefehle gesendet.";
      case "library_save":case "library_delete":return "Bibliothek aktualisiert. Keine Lichtbefehle gesendet.";
      case "calibration_project":case "scene_review":case "effect_template_review":return "Berechnung abgeschlossen. Keine Lichtbefehle gesendet.";
      case "maintenance_hold":return "Wartung reserviert. Kein Neustart ausgelöst.";
      case "maintenance_cancel_unused":return "Ungenutzte Reservierung aufgehoben. Kein Neustart nachgewiesen.";
      case "dj_intensity":case "dj_beat_color":case "dj_spectrum_control":return "Live-Einstellung von der Engine übernommen (keine optische Bestätigung).";
      case "dj_members":return "Teilnehmerliste aktualisiert. Die laufende Musikshow wurde nicht neu gestartet (keine optische Bestätigung).";
      case "detach":return "Freigabe der Leuchte angefordert. Prüfe die Wiedergabeübersicht.";
      default:return state.physical_output_enabled?"Anfrage beantwortet. Keine optische Bestätigung.":"Vorschauanfrage bestätigt.";
    }
  }
  // HA normally times out earlier (10 s for manual commands, 5 s otherwise).
  // End only the local wait. This never cancels or repeats a physical command.
  private async waitForCommand(reply:Promise<Snapshot>){
    let timer:number|undefined;
    try{
      return await Promise.race([reply,new Promise<never>((_,reject)=>{
        timer=window.setTimeout(()=>reject(new Error("command reply missing")),12000);
      })]);
    }finally{window.clearTimeout(timer);}
  }
  private explicitHandover=new WeakSet<Manual>();
  private async send(payload: Command) {
    if(!this.hass || !this.entry || !this.online || this.busy) return;
    const music=payload.op==="start"&&payload.request_id===this.musicQuickRequest;
    const scene=payload.op==="scene_start";
    if(scene&&(payload!==this.sceneQuickPending()||payload.instance_id!==this.snapshot?.instance_id)){
      this.status="Die Lichtstimmungsanfrage ist nicht mehr aktuell. Prüfe Wiedergaben und Leuchten.";return;
    }
    if(scene)this.quickDiscard=false;
    if(music&&payload.instance_id!==this.snapshot?.instance_id){
      this.status="Die Musikstartanfrage gehört zu einer früheren Lichtsteuerung. Prüfe Wiedergaben und Leuchten.";return;
    }
    if(payload.op==="start"&&payload.request_id===this.groupRequest&&payload.instance_id!==this.snapshot?.instance_id){this.status="Die Gruppenanfrage gehört zu einer früheren Lichtsteuerung. Prüfe Leuchten und Wiedergaben.";return;}
    if((payload.op==="manual_set"||payload.op==="manual_off"||payload.op==="manual_on"||payload.op==="manual_brightness")&&payload.instance_id!==this.snapshot?.instance_id){this.status=this.ui("Die alte Anfrage gehört zu einer früheren Engine. Prüfe die Leuchte und verwerfe die Anfrage bewusst.","Old instance request: inspect the lamp and explicitly discard.");return;}
    if(this.primaryWorkspace&&this.pendingStart?.op==="calibration_start"&&payload!==this.pendingStart&&payload.op!=="stop"&&payload.op!=="recover"){
      this.status="Offenen Lichtabgleich zuerst prüfen.";return;
    }
    if(payload.op==="start"||payload.op==="scene_start"||payload.op==="calibration_start"){
      const problem=this.startProblem(payload.devices,payload===this.pendingStart);
      if(problem){this.status=problem;return;}
    }
    if(this.primaryWorkspace&&payload.op==="calibration_start"){
      if(payload.instance_id!==this.snapshot?.instance_id){
        this.status="Die Vergleichsanfrage gehört zu einer früheren Engine. Prüfe die Leuchten und verwirf die Anfrage bewusst.";return;
      }
      if(!this.pendingStart){this.pendingStart=structuredClone(payload);this.calibrationDiscard=false;}
    }
    const manual=payload.op==="manual_set" || payload.op==="manual_off" || payload.op==="manual_on" || payload.op==="manual_brightness";
    if(manual && !this.candidateMode) return;
    if(manual&&this.pendingManual===payload&&!this.pendingManualEntity)this.pendingManualEntity=this.controlLights.find(l=>l.id===payload.device_id)?.entity_id;
    if(manual&&this.primaryWorkspace&&this.catalog?.physical_output_enabled){
      if(!this.explicitHandover.has(payload))return this.sendDirect(payload);
    }
    const epoch=++this.epoch; this.refreshing=false; this.busy=true; this.status=this.ui("Anfrage wird bearbeitet …","Applying engine command…");
    if(payload.op==="calibration_project")this.calibrationProjection=undefined;
    if(payload.op==="effect_template_review"){this.effectTemplateReview=undefined;this.effectTemplateKey="";}
    if(payload.op==="scene_review"){this.savedReview=undefined;this.reviewSource="saved";}
    try {
      const command=this.candidateMode?{...payload,instance_id:payload.instance_id??this.snapshot?.instance_id}:payload;
      const state=await this.waitForCommand(this.hass.callWS<Snapshot>({type:this.commandRoute,entry_id:this.entry,payload:command}));
      if(epoch!==this.epoch) return;
      if(manual&&state.instance_id!==payload.instance_id)throw new Error("manual response instance changed");
      if(this.primaryWorkspace&&payload.op==="calibration_start"&&state.instance_id!==payload.instance_id)throw new Error("comparison response instance changed");
      if(payload.op==="start"&&payload.request_id===this.groupRequest&&state.instance_id!==payload.instance_id)throw new Error("group response instance changed");
      if((payload.op==="dj_intensity"||payload.op==="dj_beat_color"||payload.op==="dj_spectrum_control")&&state.instance_id!==payload.instance_id)throw new Error("DJ settings response instance changed");
      if(payload.op==="dj_members"&&state.instance_id!==payload.instance_id)throw new Error("DJ membership response instance changed");
      if(music&&state.instance_id!==payload.instance_id)throw new Error("music response instance changed");
      if(scene&&state.instance_id!==payload.instance_id)throw new Error("scene response instance changed");
      const previous=this.snapshot?.library;
      this.accept(state);
      if(payload.op==="dj_members"){
        const row=state.sessions.find(r=>r.id===payload.session_id&&r.effect.audio_source===payload.audio_source);
        const verified=row&&row.phase==="running"&&row.revision>=payload.revision&&payload.devices.every(id=>row.devices.includes(id)===(payload.action==="add"));
        this.djMemberNotice={session:payload.session_id,text:verified?`${payload.devices.length} ${payload.devices.length===1?"Leuchte":"Leuchten"} ${payload.action==="add"?"hinzugefügt":"entfernt"}. Die Show läuft weiter.`:"Teilnehmeränderung nicht vollständig bestätigt. Aktuellen Status prüfen."};
      }
      if(payload.op==="trial_prepare")this.studioPrepared=state.trial_preparation;
      if(payload.op==="admission_review")this.studioReview=state.admission_review?.devices;
      if(payload.op==="trial_history")this.studioHistory=state.test_history;
      if(payload.op==="trial_review"||payload.op==="trial_saved_read"||payload.op==="trial_save"){
        this.studioResult=state.trial_result;
        if(payload.op!=="trial_save"){this.studioRating=state.trial_result?.visual?.rating??"not_rated";this.studioNote=state.trial_result?.visual?.note??"";this.studioRestore=state.trial_result?.visual?.restore??false;}
        if(payload.op==="trial_save")this.studioHistory=undefined;
      }
      if(payload.op==="calibration_project")this.calibrationProjection=state.calibration_projection;
      if(payload.op==="scene_review")this.savedReview=state.saved_scene_review;
      if(payload.op==="effect_template_review"){this.effectTemplateKey=JSON.stringify(payload);this.effectTemplateReview=state.effect_template_review;}
      if(payload.op==="scene_draft_prepare"||payload.op==="scene_draft_create"||payload.op==="scene_draft_review"||payload.op==="scene_draft_publish"||((payload.op==="library_save"||payload.op==="library_delete")&&payload.kind==="scene_drafts"))(this.renderRoot.querySelector("lightcadence-scene-drafts") as LightCadenceSceneDrafts|null)?.confirmed(payload,state);
      if((payload.op==="library_save"||payload.op==="library_delete")&&(payload.kind==="calibrations"||payload.kind==="calibration_drafts")){(this.renderRoot.querySelector("lightcadence-calibration") as (HTMLElement & {confirmed:(command:CalibrationCommand,s:Snapshot)=>void})|null)?.confirmed(payload,state);}
      if((payload.op==="library_save"||payload.op==="library_delete")&&payload.kind==="floorplans"){(this.renderRoot.querySelector("lightcadence-floorplan") as (HTMLElement & {confirmed:()=>void})|null)?.confirmed();}
      if(payload.op==="library_save"||payload.op==="library_delete"){
        this.spatialPath="";this.selectedZone="";this.selectedScene="";this.loadedLibraryRevision=-1;
        if(payload.op==="library_save"&&state.library&&previous&&(payload.kind==="zones"||payload.kind==="scenes")){
          const rows=state.library[payload.kind],before=previous[payload.kind];
          const added=rows.filter(r=>!before.some(b=>b.id===r.id));
          const id=payload.id??(added.length===1?added[0].id:undefined);
          if(payload.kind==="zones"&&id)this.loadZone(id);
          if(payload.kind==="scenes"&&id){const saved=state.library.scenes.find(r=>r.id===id);if(saved){this.selectedZone=saved.zone_id;this.selectedScene=saved.id;this.spatialPath=this.spatialKey(saved.spatial_path);this.loadedLibraryRevision=state.library.revision;}}
        }
      }
      if(payload.op==="maintenance_hold"||payload.op==="maintenance_cancel_unused"){this.maintenanceCancelId=undefined;this.quotaReview=undefined;this.quotaMessage="";}
      if(payload.op==="start"||payload.op==="scene_start") this.pendingStart=undefined;
      if(payload.op==="calibration_start"&&this.pendingStart?.op==="calibration_start"&&this.pendingStart.request_id===payload.request_id){this.pendingStart=undefined;this.calibrationDiscard=false;}
      if(manual&&state.manual_result==="confirmed"&&state.instance_id===payload.instance_id){
        if(!this.validManualReadback(payload,state.manual_observation))throw new Error("invalid brightness readback");
        this.confirmManual(payload,state.manual_observation);
      }
      if(payload.op==="scene_start"){this.quickRequest=undefined;this.quickScene=undefined;this.quickRefusal=undefined;this.uncertainSceneRequest=undefined;this.quickDiscard=false;if(this.view==="play")this.jump("running");}
      if(payload.op==="start"){if(music){this.clearMusicQuickState();this.jump("audio");}else if(payload.request_id===this.groupRequest){this.groupRequest=undefined;this.groupSelection=[];this.groupMode="rgb";this.groupDiscard=false;if(this.primaryWorkspace)this.jump("running");}else if(payload.trial_fps)this.studioPrepared=undefined;else{this.setSelection([]); this.zone="";if(this.primaryWorkspace)this.jump("running");}}
      this.status=this.focused?this.commandStatus(payload,state):payload.op==="maintenance_hold"?"Local maintenance reserved — no restart sent":payload.op==="maintenance_cancel_unused"?"Unused reservation cancelled — not a reboot verification":payload.op==="effect_template_review"?"Effect template reviewed — no show started or saved":payload.op==="scene_review"?"Saved scene sample reviewed — no lamp commands":payload.op==="library_save"||payload.op==="library_delete"?"Library updated — no lamp commands sent":payload.op==="recover"?(state.manual_result==="confirmed"?"Recovery resolved after state readback":"Recovery unconfirmed — inspect the lamp before making a new decision"):manual?(state.manual_result==="confirmed"?"Manual state readback confirmed (not optical confirmation)":"Manual outcome unconfirmed — inspect device before another command"):state.physical_output_enabled?"Engine command accepted · not optical confirmation":"Preview command confirmed";
      return state;
    } catch(error) {
      if(epoch===this.epoch) {
        const startRequest=payload.op==="start"||payload.op==="scene_start"||(this.primaryWorkspace&&payload.op==="calibration_start")?payload:undefined;
        const rejected=startRequest?admissionRows(error,startRequest.devices.length):undefined;
        const code=typeof error==="object" && error!==null && "code" in error ? String(error.code) : "";
        const rows=startRequest&&rejected?rejected.map(row=>({
          name:this.catalog?.lights.find(l=>l.id===startRequest.devices[row.participant])?.name??("Leuchte "+(row.participant+1)),
          phase:admissionPhases[row.phase],reason:admissionReasons[row.reason]})):undefined;
        // An error on a retry cannot disprove an earlier unconfirmed
        // physical start. Keep its exact request until same-instance success
        // or explicit user reconciliation; never silently clear on restart.
        if(music&&startRequest&&this.retainMusicQuickFailure(startRequest.request_id,code,!!rows)){
          this.status="Musikstart weiterhin nicht bestätigt. Prüfe aktive Wiedergaben und die betroffenen Leuchten. Eine neue Show wird nicht automatisch gestartet."+
            (rows?" "+rows.map(row=>row.name+": "+row.phase+" — "+row.reason).join(" · "):"");
        }else if(scene&&startRequest&&this.uncertainSceneRequest===startRequest.request_id){
          this.quickDiscard=false;
          this.status="Lichtstimmung weiterhin nicht bestätigt. Prüfe aktive Wiedergaben und die betroffenen Leuchten. "+explain(error,this.focused)+
            (rows?" "+rows.map(row=>row.name+": "+row.phase+" — "+row.reason).join(" · "):"");
        }else if(startRequest&&rows){
          if(music)this.clearMusicQuickState();
          this.status=(startRequest.op==="calibration_start"?"Lichtabgleich abgelehnt — kein neuer Vergleich gestartet. ":"Start abgelehnt — keine neue Show gestartet. ")+rows.map(row=>row.name+": "+row.phase+" — "+row.reason).join(" · ");
          this.pendingStart=undefined;
          this.studioPrepared=undefined;
          if(startRequest.op==="calibration_start")this.calibrationDiscard=false;
          if(startRequest.op==="scene_start"){
            this.quickRefusal={heading:"Lichtstimmung konnte nicht gestartet werden.",rows};
            this.uncertainSceneRequest=undefined;
          }
          if(startRequest.request_id===this.quickRequest)this.quickRequest=undefined;
        }else{
          this.status=payload.op==="scene_draft_ab_start"?explain(error,this.focused)+this.ui(" Prüfe laufende Wiedergaben vor einer neuen Auswahl. Keine automatische Wiederholung."," — inspect running shows before reviewing or starting again. No automatic retry."):explain(error,this.focused);
          // A generic response after an unconfirmed saved-scene command
          // does not settle the earlier attempt. Keep the exact request.
          if(payload.op==="scene_start"){
            if(this.uncertainSceneRequest!==payload.request_id&&["stale_revision","stale_instance","device_conflict"].includes(code)){
              this.pendingStart=undefined;this.quickRequest=undefined;
              this.quickRefusal={heading:this.status,rows:[]};
            }else{
              this.uncertainSceneRequest=payload.request_id;
            }
          }else if(payload.op==="start"&&["device_conflict","stale_revision","stale_instance","invalid_selection","invalid_request","not_found"].includes(code)){
            this.pendingStart=undefined;
            if(music)this.clearMusicQuickState();
          }
        }
        if(payload.op==="dj_members"){
          const detail=payload.action==="add"?admissionRows(error,payload.devices.length):undefined;
          const reasons=detail?.map(row=>this.name(payload.devices[row.participant])+": "+admissionPhases[row.phase]+" — "+admissionReasons[row.reason]);
          this.djMemberNotice={session:payload.session_id,text:reasons?"Aufnahme abgelehnt. "+reasons.join(" · "):"Teilnehmeränderung nicht bestätigt. "+explain(error,true)+" Aktuelle Auswahl prüfen; kein automatischer Wiederholungsversuch."};
        }
        // Keep the original manual request until confirmed or consciously discarded.
      }
    } finally {if(epoch===this.epoch) {this.busy=false; this.requestUpdate(); void this.refresh();}}
  }
  private editorPathProblem(){
    if(!this.spatialPath)return "";
    const saved=this.snapshot?.library?.scenes.find(s=>s.id===this.selectedScene);
    if(saved&&this.spatialKey(saved.spatial_path)===this.spatialPath&&this.savedPathProblem(saved))return "Gespeicherter Lichtweg geändert. Prüfe den Weg und speichere die Lichtstimmung erneut.";
    if(this.loadedLibraryRevision!==this.snapshot?.library?.revision)return "Grundriss oder Bibliothek geändert. Gruppe und Lichtweg erneut auswählen.";
    const path=this.snapshot?.library?.spatial_paths?.find(p=>p.floorplan_id+"/"+p.path_id===this.spatialPath);
    if(!path?.positions||Object.keys(path.positions).length!==this.chosen.length||!this.chosen.every(d=>Object.prototype.hasOwnProperty.call(path.positions,d)))return "Lichtweg passt nicht zu den ausgewählten Leuchten. Gruppe oder Weg prüfen.";
    return "";
  }
  private start() {
    if(this.pendingStart) {if(this.musicQuickPending()){this.jump("audio");return;}if(this.pendingStart.request_id===this.groupRequest){this.jump("home");return;}if(this.pendingStart.op==="scene_start"){this.jump("play");return;}if(this.pendingStart.op==="calibration_start"){this.jump("calibration-title");return;}void this.send(this.pendingStart); return;}
    if(this.selectionIssue||this.startProblem(this.chosen)){this.status=this.selectionIssue||this.startProblem(this.chosen);return;}
    if(!this.validWhite())return;
    if(this.primaryWorkspace&&this.editorPathProblem()){this.status=this.editorPathProblem();return;}
    if(!this.zone.trim() || !this.chosen.length || !Number.isFinite(this.period) || this.period<=0 || !Number.isFinite(this.brightness) || this.brightness<0 || this.brightness>1) return;
    if(this.effect==="layered"&&!this.validLayers()||this.effect==="timeline"&&!this.validTimeline())return;
    const payload:Start={op:"start",request_id:requestId(),zone_id:this.zone.trim(),devices:[...this.chosen],effect:this.editorEffect()};
    if(this.needsAudio()) {
      if(!this.audioReady()) return;
      payload.effect.audio_source=this.audioSource;
    }
    if(this.spatialPath){
      const saved=this.snapshot?.library?.scenes.find(s=>s.id===this.selectedScene);
      if(saved&&this.spatialKey(saved.spatial_path)===this.spatialPath&&this.savedPathProblem(saved)){this.status=this.ui("Gespeicherter Lichtweg geändert. Prüfe den Weg und speichere die Lichtstimmung erneut.","Saved spatial geometry changed; review and save again.");return;}
      if(this.loadedLibraryRevision!==this.snapshot?.library?.revision){this.status="Spatial library changed — reload the zone and path before starting";return;}
      const path=this.snapshot?.library?.spatial_paths?.find(p=>p.floorplan_id+"/"+p.path_id===this.spatialPath);
      if(!path?.positions||Object.keys(path.positions).length!==this.chosen.length||!this.chosen.every(d=>Object.prototype.hasOwnProperty.call(path.positions,d))){this.status="Spatial path does not match the selected lamps";return;}
      payload.positions={...path.positions};
    }
    if(this.candidateMode) {payload.instance_id=this.snapshot?.instance_id;payload.stop_policy=this.stopPolicy;}
    this.pendingStart=payload;
    void this.send(payload);
  }
  private async nativeRequest(action:"list"|"inspect"|"import"|"project"|"compare"|"compareFull") {
    if(this.catalog?.simulation_only||!this.hass||!this.entry||!this.online||this.busy||this.pendingStart||this.hasOutstandingManual)return;
    const lib=this.snapshot?.library, state=this.snapshot;
    if(!lib||!state)return;
    if(action==="inspect"&&!this.nativeScenes.some(row=>row.id===this.nativeSelected&&row.native))return;
    const inspection=this.nativeInspection, fence=this.nativeFence;
    if((action==="compare"||action==="compareFull")&&(!inspection||!fence||!this.nativeProjection?.complete||this.nativeProjection.revision!==lib.revision||this.nativeProjection.instance_id!==state.instance_id||this.nativeProjection.fingerprint!==inspection.fingerprint||!inspection.projection_targets?.some(t=>t.original.state===(action==="compareFull"?"off":"on"))||inspection.projection_targets.some(t=>this.nativeProjection?.targets[t.device_id]?.comparison_blocked||(action==="compareFull"&&t.original.state==="off"&&!this.nativeProjection?.targets[t.device_id]?.off_comparison_supported))||fence.revision!==lib.revision||fence.instance!==state.instance_id||!state.physical_output_enabled||lib.fault))return;
    if(action==="project"&&(!inspection?.projection_targets?.length||!fence||fence.revision!==lib.revision||fence.instance!==state.instance_id||!state.physical_output_enabled||lib.fault))return;
    if(action==="import"&&(!inspection?.importable||!fence||fence.revision!==lib.revision||fence.instance!==state.instance_id||!this.nativeName.trim()||lib.fault))return;
    const epoch=++this.epoch;this.refreshing=false;this.busy=true;
    try{
      this.nativeProjection=undefined;
      if(action==="list"){
        this.nativeInspection=undefined;this.nativeFence=undefined;this.nativeSelected="";
        const rows=await this.hass.callWS<NativeScene[]>({type:"lightcadence/ha_scenes",entry_id:this.entry});
        if(epoch!==this.epoch)return;
        this.nativeScenes=rows;this.status="HA scene list loaded — no activation";
      }else if(action==="inspect"){
        this.nativeInspection=undefined;this.nativeFence=undefined;
        const item=await this.hass.callWS<NativeInspection>({type:"lightcadence/ha_scene_inspect",entry_id:this.entry,scene_id:this.nativeSelected});
        if(epoch!==this.epoch)return;
        this.nativeInspection=item;this.nativeName=item.name;this.nativeFence={revision:lib.revision,instance:state.instance_id};
        this.status=item.importable?"Review saved scene targets before import":"Scene cannot be imported without changing its meaning";
      }else if((action==="compare"||action==="compareFull")&&inspection&&fence){
        const request=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join("");
        const updated=await this.hass.callWS<Snapshot>({type:"lightcadence/ha_scene_compare",entry_id:this.entry,scene_id:inspection.scene_id,fingerprint:inspection.fingerprint,instance_id:fence.instance,revision:fence.revision,request_id:request,on_only:action==="compare"});
        if(epoch!==this.epoch)return;
        this.accept(updated);this.status=action==="compare"?"Scene A/B started — on targets only, transport not optical confirmation":"Scene A/B started — including OFF, transport not optical confirmation";
      }else if(action==="project"&&inspection&&fence){
        const projected=await this.hass.callWS<SceneProjection>({type:"lightcadence/ha_scene_project",entry_id:this.entry,scene_id:inspection.scene_id,fingerprint:inspection.fingerprint,instance_id:fence.instance,revision:fence.revision});
        if(epoch!==this.epoch)return;
        this.nativeProjection=projected;this.reviewSource="native";
        this.status="Calibrated target proposal — no scene or lamp changed";
      }else if(inspection&&fence){
        // No retry after uncertain result. Reinspect and review the library.
        this.nativeInspection=undefined;this.nativeFence=undefined;
        const updated=await this.hass.callWS<Snapshot>({type:"lightcadence/ha_scene_import",entry_id:this.entry,scene_id:inspection.scene_id,fingerprint:inspection.fingerprint,name:this.nativeName,revision:fence.revision,instance_id:fence.instance});
        if(epoch!==this.epoch)return;
        this.accept(updated);
        this.status="New local zone and scene imported — no HA scene or lamp changed";
      }
    }catch(error){if(epoch===this.epoch)this.status=explain(error,this.focused);}
    finally{if(epoch===this.epoch){this.busy=false;void this.refresh();}}
  }
  private openNativeScenes(){
    if(!this.primaryWorkspace||this.catalog?.simulation_only||!this.online||this.busy||this.pendingStart||this.hasOutstandingManual||!this.snapshot?.library)return;
    this.jump("library");this.focusSection("native-ha-scenes");void this.nativeRequest("list");
  }
  private renderNativeImport(locked:boolean) {
    const item=this.nativeInspection,lib=this.snapshot?.library;
    const stale=!!item&&(this.nativeFence?.revision!==lib?.revision||this.nativeFence?.instance!==this.snapshot?.instance_id);
    const proposal=this.nativeProjection, current=!!item&&!!proposal&&!stale&&proposal.fingerprint===item.fingerprint&&proposal.revision===lib?.revision&&proposal.instance_id===this.snapshot?.instance_id;
    const rows=item?.projection_targets??[];
    return html`<details id="native-ha-scenes" tabindex="-1" ?open=${this.primaryWorkspace}><summary>${this.ui("Vorhandene Home-Assistant-Szenen","Import native HA scene")}</summary>
      <p>${this.ui("Gespeicherte Lichtwerte prüfen und als eigenständige LightCadence-Lichtstimmung übernehmen. Die Originalszene und die Leuchten bleiben unverändert. RGB, eindeutiges Weißlicht und ausgeschaltete Leuchten werden als gespeicherte Lichtziele übernommen. Andere Modi bleiben prüfbar, sofern unterstützt.","Read the saved targets, not current light states. Complete explicit RGB, Kelvin and OFF targets can be copied; no activation or changes to HA scenes.")}</p>
      <button ?disabled=${locked} @click=${()=>this.nativeRequest("list")}>${this.ui("HA-Szenen laden","Load HA scenes")}</button>
      <label>${this.ui("Home-Assistant-Szene","Native HA scene")} <select aria-label=${this.ui("Home-Assistant-Szene","Native HA scene")} .value=${this.nativeSelected} ?disabled=${locked} @change=${(e:Event)=>{this.nativeSelected=(e.target as HTMLSelectElement).value;this.nativeInspection=undefined;this.nativeFence=undefined;this.nativeProjection=undefined;}}><option value="" .selected=${this.nativeSelected===""}>${this.ui("Szene auswählen","Select a scene")}</option>${this.nativeScenes.map(s=>html`<option value=${s.id} .selected=${s.id===this.nativeSelected} ?disabled=${!s.native}>${s.name} · ${s.entity_id}${s.native?"":this.ui(" (externe Definition nicht verfügbar)"," (external definition unavailable)") }</option>`)}</select></label>
      <button ?disabled=${locked||!this.nativeScenes.some(row=>row.id===this.nativeSelected&&row.native)} @click=${()=>this.nativeRequest("inspect")}>${this.ui("Gespeicherte Lichtwerte prüfen","Inspect saved targets")}</button>
      ${item?html`<article><h3>${item.name}</h3><p>${item.importable?this.ui("Alle Ziele unterstützt","All targets supported"):this.ui("Import derzeit nicht möglich – nicht unterstützte Lichtziele","Import blocked — unsupported targets")}</p>
        ${item.targets.map(t=>html`<div class="target"><span class="swatch" style=${"background:rgb("+t.rgb.join(",")+")"}></span><span>${this.name(t.device_id)} · ${Math.round(t.brightness/255*100)}%</span></div>`)}
        ${rows.filter(t=>t.original.state==="off"||typeof t.original.color_temp_kelvin==="number").map(t=>html`<div class="target"><span class="swatch" style=${t.original.state==="off"?"background:transparent":"background:#fff0d6"}></span><span>${this.name(t.device_id)} · ${t.original.state==="off"?this.ui("Aus","Off"):this.ui("Weißlicht","White")+" · "+this.whiteTone(Number(t.original.color_temp_kelvin))+" · "+Math.round(Number(t.original.brightness)/255*100)+"%"}</span></div>`)}
        ${item.problems.map(p=>html`<p>${p.entity_id}: ${p.reason}</p>`)}
        ${stale?html`<p role="alert">Library changed — inspect again before import.</p>`:nothing}
        ${this.snapshot?.physical_output_enabled?html`<p>Read-only comparison of RGB, explicit HS, explicit Kelvin and power-off targets. HS is converted to full-value sRGB8 with separate brightness before calibration; this does not prove native-mode equivalence. Treat inspected values as uncalibrated goals only if appropriate. Do not calibrate an already corrected scene again.</p><button ?disabled=${locked||stale||!rows.length} @click=${()=>this.nativeRequest("project")}>Preview calibrated HA targets</button>
        ${current&&proposal?html`<h3>Original / calibrated target review</h3>${rows.map(t=>{const row=proposal.targets[t.device_id];return html`<article><h4>${this.name(t.device_id)}</h4><p>Original: ${JSON.stringify(t.original)}</p><p>Proposed: ${row?.ha?JSON.stringify(row.ha):"Blocked — "+(row?.reason??"Missing result")}</p><p>${row?.profile?`${row.profile.scope} profile: ${row.profile.name} (revision ${row.profile.revision})`:row?.status==="off_preserved"?"Power-off preserved":"No active correction profile"}</p></article>`;})}${proposal.problems.map(p=>html`<p>${p.entity_id}: ${p.reason}</p>`)}${rows.filter(t=>proposal.targets[t.device_id]?.comparison_blocked).map(t=>html`<p>${this.name(t.device_id)}: A/B blocked — ${proposal.targets[t.device_id].comparison_blocked}</p>`)}<p>Physical comparison affects only saved ON targets. ${rows.filter(t=>t.original.state==="off").length} saved OFF targets are left completely untouched (not forced off). Stop restores enrolled participants. This is not full scene activation.</p><button ?disabled=${locked||!proposal.complete||!rows.some(t=>t.original.state==="on")||rows.some(t=>!proposal.targets[t.device_id]?.ha||!!proposal.targets[t.device_id]?.comparison_blocked)} @click=${()=>this.nativeRequest("compare")}>Start A/B comparison — ON targets only</button>${rows.some(t=>t.original.state==="off")?html`<p>Including OFF explicitly switches those enrolled lamps off without a color command. Both variants keep them off; Stop attempts exact original-state restoration. An uncertain power change is not retried automatically.</p><button ?disabled=${locked||!proposal.complete||rows.some(t=>!proposal.targets[t.device_id]?.ha||!!proposal.targets[t.device_id]?.comparison_blocked||(t.original.state==="off"&&!proposal.targets[t.device_id]?.off_comparison_supported))} @click=${()=>this.nativeRequest("compareFull")}>Start A/B comparison — including OFF targets</button>`:nothing}${proposal.complete&&rows.every(t=>proposal.targets[t.device_id]?.ha)?html`<label>Proposed HA scene entities (JSON, also YAML-compatible)<textarea readonly aria-label="Calibrated HA scene targets" rows="8" style="width:100%;box-sizing:border-box" .value=${JSON.stringify(Object.fromEntries(rows.map(t=>[t.entity_id,proposal.targets[t.device_id].ha])),null,2)}></textarea></label>`:html`<p role="alert">Complete scene proposal blocked — resolve all unsupported targets. No partial scene export.</p>`}<p>Proposal only — verify HA integration color mode and hardware before use. Off targets preserve power only.</p>`:nothing}`:nothing}
        <label>${this.ui("Name der neuen Lichtstimmung","Imported scene name")} <input aria-label=${this.ui("Name der neuen Lichtstimmung","Imported scene name")} .value=${this.nativeName} ?disabled=${locked} @input=${(e:Event)=>this.nativeName=(e.target as HTMLInputElement).value}></label>
        <button ?disabled=${locked||stale||!item.importable||!this.nativeName.trim()} @click=${()=>this.nativeRequest("import")}>${this.ui("Als Lichtstimmung übernehmen","Import new local scene")}</button>
      </article>`:nothing}
    </details>`;
  }
  private loadZone(id:string) {
    const z=this.snapshot?.library?.zones.find(x=>x.id===id);
    if(!z) return;
    if(!z.devices.every(d=>this.controlLights.some(l=>l.id===d))) {this.status="Zone contains missing or related registry devices";return;}
    this.loadedLibraryRevision=this.snapshot?.library?.revision??-1;this.spatialPath="";this.selectedZone=z.id;this.zone=z.name;this.setSelection(z.devices);this.selectedScene="";
  }
  private reviewSavedScene(){const s=this.snapshot,lib=s?.library,scene=lib?.scenes.find(x=>x.id===this.selectedScene),zone=lib?.zones.find(z=>z.id===scene?.zone_id);if(!s||!this.candidateMode||!lib||lib.fault||!scene||!zone||this.loadedLibraryRevision!==lib.revision||!Number.isFinite(this.reviewElapsed)||this.reviewElapsed<0||this.pendingStart||this.hasOutstandingManual)return;
    const audio=(["audio_spectrum","audio_beat"].includes(scene.effect.kind))||scene.effect.layers?.some(l=>(["audio_spectrum","audio_beat"].includes(l.effect.kind)))||scene.effect.tracks?.some(t=>t.clips.some(c=>(["audio_spectrum","audio_beat"].includes(c.layer.effect.kind))));
    if(audio&&!this.audioSource){this.status=this.ui("Wähle für die Vorschau zuerst eine Musikquelle im Show-Editor.","Choose an audio source in the show editor before previewing.");return;}
    const path=this.spatialPath?lib.spatial_paths?.find(p=>p.floorplan_id+"/"+p.path_id===this.spatialPath&&p.zone_id===zone.id&&p.positions):undefined;if(this.spatialPath&&!path)return;
    void this.send({op:"scene_review",instance_id:s.instance_id,library_revision:lib.revision,scene_id:scene.id,devices:[...zone.devices],elapsed:this.reviewElapsed,...(audio?{audio_source:this.audioSource}:{}),...(path?{floorplan_id:path.floorplan_id,path_id:path.path_id}:{})});}
  private selectReviewedScene(){const r=this.currentSavedReview,scene=this.snapshot?.library?.scenes.find(s=>s.id===r?.scene_id);if(!this.focused||!r||!scene||!r.content_fingerprint||!r.sample_clear||r.compatibility?.clear===false||r.audio_fallback||this.spatialKey(scene.spatial_path)!==this.spatialPath||this.savedPathProblem(scene))return;this.stageQuickScene(scene.id);if(this.quickScene?.id===scene.id)this.quickScene={...this.quickScene,expectedContent:r.content_fingerprint};}
  private timedPlanEditor(r:SavedReview,locked:boolean){
    const scene=this.snapshot?.library?.scenes.find(s=>s.id===r.scene_id),lib=this.snapshot?.library;
    if(!this.primaryWorkspace||!scene||scene.effect.kind!=="timeline"||scene.effect.loop!==false||scene.effect.auto_end!==true||scene.effect.tempo_map||scene.stop_policy!=="restore"||this.effectNeedsAudio(scene.effect))return nothing;
    const valid=!!lib?.persistent&&r.sample_clear&&r.compatibility?.clear===true&&!r.audio_fallback&&!!r.content_fingerprint&&/^[0-9a-f]{64}$/.test(r.content_fingerprint)&&scene.revision===r.scene_revision&&this.spatialKey(scene.spatial_path)===this.spatialPath&&!this.savedPathProblem(scene);
    if(!valid)return html`<p>Für einen zeitgebundenen Start müssen die gespeicherte Show, der gesamte Effekt und ihr Lichtweg erfolgreich geprüft sein. Die Bibliothek muss dauerhaft gespeichert sein.</p>`;
    const fingerprint=r.content_fingerprint!,key=JSON.stringify([r.instance_id,r.library_revision,r.scene_id,fingerprint]);
    const v=this.timedDraft?.key===key?this.timedDraft:{key,start:"",late:"",occurrence:""};
    const edit=(field:"start"|"late"|"occurrence",value:string)=>{if(!locked&&this.currentSavedReview===r){this.timedDraft={...v,[field]:value};this.requestUpdate();}};
    const duration=Math.max(0,...(scene.effect.tracks??[]).flatMap(t=>t.clips.map(c=>c.start+c.duration)));
    const clock=reviewExplicitClock(v.start,duration,scene.effect.markers);
    const late=Number(v.late);
    const ready=!locked&&clock.valid&&v.late.trim()!==""&&Number.isFinite(late)&&late>=0&&late<duration&&v.occurrence.trim()!=="";
    // JSON string literals are valid YAML quoted scalars; never interpolate unescaped owner input.
    const action=ready&&clock.valid?[
      "action: lightcadence.start_scene",
      "data:",
      "  scene_id: "+JSON.stringify(scene.id),
      "  expected_content_fingerprint: "+JSON.stringify(fingerprint),
      "  start_at: "+JSON.stringify(clock.start),
      "  latest_start_seconds: "+String(late),
      "  occurrence_id: "+JSON.stringify(v.occurrence.trim())
    ].join("\n"):"";
    return html`<section aria-label="Zeitgebundene Show vorbereiten"><h4>Zeitgebundene Show vorbereiten</h4>
      <p>Plane die gespeicherte Show für einen festen Zeitpunkt. Die Zeitmarken beziehen sich auf ihren gespeicherten Ablauf, nicht auf den ungespeicherten Entwurf.</p>
      <label>Startzeit mit Zeitzone <input aria-label="Zeitstart mit Zeitzone" placeholder="JJJJ-MM-TTThh:mm:ss+01:00" .value=${v.start} ?disabled=${locked} @input=${(e:Event)=>edit("start",(e.target as HTMLInputElement).value)}></label>
      <label>Erlaubte Verspätung (Sekunden) <input aria-label="Erlaubte Verspätung" type="number" min="0" step="any" .value=${v.late} ?disabled=${locked} @input=${(e:Event)=>edit("late",(e.target as HTMLInputElement).value)}></label>
      <label>Eindeutiger Anlass <input aria-label="Eindeutiger Anlass" placeholder="Kennung für diesen einmaligen Start" .value=${v.occurrence} ?disabled=${locked} @input=${(e:Event)=>edit("occurrence",(e.target as HTMLInputElement).value)}></label>
      ${clock.valid?html`<p>Berechneter Start: <strong>${clock.start}</strong> · Ende: <strong>${clock.end}</strong></p><ul>${clock.cues.map(c=>html`<li>${c.name}: ${c.at}</li>`)}</ul>`:v.start?html`<p role="status">Startzeit oder gespeicherte Zeitmarken ungültig. Datum, UTC-Offset und Zeitmarken prüfen.</p>`:nothing}
      ${ready?html`<label>HA-Aktion für Zeitstart<textarea aria-label="HA-Aktion für Zeitstart" readonly rows="7" .value=${action}></textarea></label><p>Diese Aktion im vorhandenen HA-Zeittrigger zum berechneten Datum und Zeitpunkt verwenden. HA-Zeitzone, Hostuhr und Leuchten vorher prüfen. Die Kennung für alternative Shows desselben Anlasses beibehalten; ein versuchter Start wird nicht automatisch wiederholt.</p>`:html`<p>Gültige Startzeit, erlaubte Verspätung kleiner als die Showdauer und eindeutigen Anlass angeben.</p>`}
      <small>Nur Vorbereitung. Keine Automation angelegt, kein Zeitstart aktiviert, keine tatsächliche optische Synchronisation bestätigt.</small>
    </section>`;
  }
  private renderSavedReview(locked:boolean){const r=this.currentSavedReview;return html`<p>Inspect a saved scene at one explicit time, using its saved zone and selected path. Uses saved definition, not unsaved editor changes. Audio uses the renderer fallback, not live audio. The sample is not a safety proof. A separate conservative whole-effect check covers declared native CT exclusions and native white compatibility.</p><label>Review sample (seconds)<input aria-label="Review sample seconds" type="number" min="0" step=".1" .value=${String(this.reviewElapsed)} @input=${(e:Event)=>this.reviewElapsed=(e.target as HTMLInputElement).valueAsNumber}></label><button ?disabled=${locked||this.loadedLibraryRevision!==this.snapshot?.library?.revision||!Number.isFinite(this.reviewElapsed)||this.reviewElapsed<0} @click=${()=>this.reviewSavedScene()}>Review saved scene sample</button>${r?html`${r.content_fingerprint?html`<details><summary>${this.ui("Geprüfter Inhaltsstand für HA-Zeitstart","Reviewed content fingerprint for HA timed start")}</summary><p>${this.ui("Diesen Wert als expected_content_fingerprint beim HA-Start angeben. Änderungen an relevanten Showdaten verhindern den Start; keine optische oder Installationsbestätigung.","Pass this value as expected_content_fingerprint. Not optical or installation proof.")}</p><code style="overflow-wrap:anywhere">${r.content_fingerprint}</code></details>${this.focused?html`<button ?disabled=${locked||!r.sample_clear||r.compatibility?.clear===false||r.audio_fallback||this.spatialKey(this.snapshot?.library?.scenes.find(s=>s.id===r.scene_id)?.spatial_path)!==this.spatialPath} @click=${()=>this.selectReviewedScene()}>Geprüfte Lichtstimmung auswählen</button>`:nothing}`:nothing}<p role="status">${r.scene_name} · ${r.elapsed} s · ${r.sample_clear?"Sample not excluded":"Blocked sample"}${r.audio_fallback?" · Audio fallback":""}. ${r.path_id?"Saved spatial path":"Ordered lamps"}. Current-owner and recovery indicators are advisory at review time.</p>${r.compatibility?html`<h3>Whole-effect compatibility</h3><p role="status">${r.compatibility.clear?"Clear of declared CT exclusions for the whole effect":"Whole-effect admission blocked"}. Includes all elapsed times and allowed mixer gains. Not hardware qualification; unknown physical limits remain unknown.</p>${Object.entries(r.compatibility.devices).map(([id,row])=>html`<article><h4>${this.name(id)}</h4><p>${row.status==="clear_declared_limits"?"No declared conflict":row.reasons.join("; ")}</p>${row.ranges.map(range=>html`<p>${range.native_kelvin} K · ${range.positive_pct_min===null?"No positive CT command":range.positive_pct_min+"–"+range.positive_pct_max+"% conservative native range"}${range.start!==null?` · authored span ${range.start}–${range.end}`:""}${range.excluded_pct.length?" · intersects excluded levels: "+range.excluded_pct.join(", ")+"%":""}</p>`)}</article>`)}`:nothing}${Object.entries(r.targets).map(([id,row])=>html`<article><h4>${this.name(id)}</h4><p>Position ${Math.round(row.position*100)}% · ${row.transport?.kind??"Not enrolled"} · ${row.profile?.name??"No active correction profile"}</p><p>Original ${JSON.stringify(this.sampleAttributes(row.nominal))} · Corrected ${JSON.stringify(this.sampleAttributes(row.corrected)??null)}</p><p>${row.reason??"Sample not excluded"}${row.owner?" · Leased at review":""}${row.recovery_required?" · Recovery required":""}</p></article>`)}<p>Open the saved floor and choose Original/Calibrated scene targets to compare the sample spatially.</p>${this.timedPlanEditor(r,locked)}`:nothing}`;}
  private editFixedScene(scene:Scene){
    const s=this.snapshot,lib=s?.library;
    if(!s||!lib||lib.fault||!this.online||this.busy||this.pendingStart||this.hasOutstandingManual)return;
    const source=scene.draft_source;
    if(!source||!lib.scene_drafts?.some(d=>d.id===source.draft_id&&d.scenes.some(row=>row.key===source.scene_key))){
      this.status=this.ui("Kein eindeutig verknüpfter Entwurf vorhanden. Die gespeicherte Lichtstimmung bleibt unverändert.","No linked draft; saved scene remains unchanged.");return;
    }
    const instance=s.instance_id,revision=lib.revision;
    this.jump("library");
    void this.updateComplete.then(()=>{
      const editor=this.renderRoot.querySelector("lightcadence-scene-drafts") as LightCadenceSceneDrafts|null;
      if(!editor?.openSource(source,instance,revision))this.status=this.ui("Entwurf konnte nicht geöffnet werden. Prüfe ungespeicherte Änderungen oder aktualisiere die Übersicht.","Draft not opened; inspect unsaved edits or refresh.");
    });
  }
  private loadScene(id:string) {
    const s=this.snapshot?.library?.scenes.find(x=>x.id===id);
    const z=this.snapshot?.library?.zones.find(x=>x.id===s?.zone_id);
    if(s?.effect.kind==="mixed_static"){this.selectedScene="";this.editFixedScene(s);return;}
    if(!s||!z||!z.devices.every(d=>this.controlLights.some(l=>l.id===d))) {this.status="Scene contains missing or related registry devices";return;}
    this.resetTimelineHistory();this.loadZone(z.id);this.selectedScene=s.id;this.sceneName=s.name;this.effect=s.effect.kind;this.layers=structuredClone(s.effect.layers??[]);this.tracks=structuredClone(s.effect.tracks??[]);this.timing={...(s.effect.tempo_map?{tempo_map:structuredClone(s.effect.tempo_map)}:{}),...(s.effect.markers?{markers:structuredClone(s.effect.markers)}:{})};this.timelineLoop=s.effect.loop??true;this.timelineAutoEnd=s.effect.auto_end??false;
    this.effectColor=[...s.effect.color];this.effectKelvin=s.effect.kelvin??3000;this.effectWidth=s.effect.width;this.period=s.effect.period_seconds;this.brightness=s.effect.brightness;this.stopPolicy=s.stop_policy;this.spatialPath=this.spatialKey(s.spatial_path);this.audioSource="";
  }
  // One template serialization for preview, saving and actual start.
  private editorEffect():PresetEffect{
    return {kind:this.effect,period_seconds:this.period,brightness:this.brightness,color:this.effect==="white"?[1,1,1]:[...this.effectColor],width:this.effectWidth,...(this.effect==="white"?{kelvin:this.effectKelvin}:{}),...(this.effect==="layered"?{layers:structuredClone(this.layers)}:this.effect==="timeline"?{tracks:structuredClone(this.tracks),loop:this.timelineLoop,...structuredClone(this.timing),...(!this.timelineLoop&&this.timelineAutoEnd?{auto_end:true}:{})}:{})};
  }
  private spatialKey(ref:Scene["spatial_path"]){return ref?ref.floorplan_id+"/"+ref.path_id:"";}
  private savedPathProblem(scene:Scene){const ref=scene.spatial_path;if(!ref)return false;const path=this.snapshot?.library?.spatial_paths?.find(p=>p.floorplan_id===ref.floorplan_id&&p.path_id===ref.path_id&&p.zone_id===scene.zone_id);return !path?.positions||path.geometry_fingerprint!==ref.geometry_fingerprint;}
  private get editorPath(){return this.snapshot?.library?.spatial_paths?.find(p=>p.floorplan_id+"/"+p.path_id===this.spatialPath&&p.zone_id===this.selectedZone&&p.positions);}
  private get matchingZone(){const z=this.snapshot?.library?.zones.find(z=>z.id===this.selectedZone);return !!z&&z.devices.length===this.chosen.length&&z.devices.every((id,i)=>id===this.chosen[i]);}
  private get effectTemplateRequest():EffectTemplateCommand|undefined{
    const s=this.snapshot,lib=s?.library;
    if(!this.online||!s||!lib||lib.fault||!this.chosen.length||!this.chosen.every(id=>this.controlLights.some(l=>l.id===id)))return undefined;
    const effect=this.editorEffect(),sample=this.templateSample.trim();
    if(sample&&(effect.kind!=="timeline"||this.spatialPath||!Number.isFinite(Number(sample))||Number(sample)<0))return undefined;
    return {op:"effect_template_review",instance_id:s.instance_id,revision:lib.revision,devices:[...this.chosen],effect,...(sample?{sample_elapsed:Number(sample)}:{})};
  }
  private get currentEffectTemplateReview(){
    const request=this.effectTemplateRequest,r=this.effectTemplateReview;
    return request&&r&&r.instance_id===request.instance_id&&r.revision===request.revision&&JSON.stringify(request)===this.effectTemplateKey?r:undefined;
  }
  private reviewEffectTemplate(){const request=this.effectTemplateRequest;if(request&&!this.busy&&!this.pendingStart&&!this.hasOutstandingManual)void this.send(request);}
  private async readLocalCandidates(e:Event){
    const file=(e.target as HTMLInputElement).files?.[0],generation=++this.localFileGeneration;
    this.localCandidates=undefined;this.localCandidateId="";this.localCandidateMessage="";
    if(!file)return;
    try{
      const data=parseLocalCandidates(await file.text());
      if(generation!==this.localFileGeneration)return;
      this.localCandidates=data;
      this.localCandidateMessage=data.shows.length+" inactive candidates loaded locally. Select one explicit participant list.";
    }catch(error){if(generation===this.localFileGeneration)this.localCandidateMessage=error instanceof Error?error.message:"Invalid candidate file";}
  }
  private get boundLocalCandidate(){return this.localCandidates?bindLocalCandidate(this.localCandidates,this.localCandidateId,this.controlLights):undefined;}
  private async prepareLocalTimeline(){
    const candidate=this.boundLocalCandidate,s=this.snapshot,lib=s?.library;
    if(!candidate?.ready||!s||!lib||lib.fault||!this.hass||!this.entry||!this.online||this.busy||this.pendingStart||this.hasOutstandingManual)return;
    const generation=this.localFileGeneration,id=this.localCandidateId,epoch=++this.epoch;
    const payload:EffectTemplateCommand={op:"effect_template_review",instance_id:s.instance_id,revision:lib.revision,devices:candidate.devices,effect:candidate.effect};
    this.busy=true;this.refreshing=false;this.localCandidateMessage="Validating exact candidate with the engine…";
    try{
      const state=await this.hass.callWS<Snapshot>({type:this.commandRoute,entry_id:this.entry,payload});
      if(epoch!==this.epoch)return;
      const review=state.effect_template_review;
      const current=this.boundLocalCandidate;
      if(generation!==this.localFileGeneration||id!==this.localCandidateId||!current?.ready||
         JSON.stringify(current.devices)!==JSON.stringify(candidate.devices)||
         state.instance_id!==s.instance_id||state.library?.revision!==lib.revision||
         review?.instance_id!==s.instance_id||review.revision!==lib.revision||!review.valid||
         review.audio_selection_required||review.duration_seconds!==candidate.show.duration_s){
        this.localCandidateMessage="Candidate rejected or changed; editor unchanged. "+(review?.reason??"Check binding and duration.");
        return;
      }
      this.accept(state);
      const e=candidate.effect,ids=candidate.devices;
      const zones=lib.zones.filter(z=>z.devices.length===ids.length&&z.devices.every((v,i)=>v===ids[i]));
      this.setSelection(ids);this.selectedZone=zones.length===1?zones[0].id:"";this.zone=zones.length===1?zones[0].name:candidate.show.name;
      this.selectedScene="";this.sceneName=candidate.show.name;this.loadedLibraryRevision=lib.revision;this.spatialPath="";this.effect="timeline";
      this.period=e.period_seconds;this.brightness=e.brightness;this.effectColor=[...e.color];this.effectWidth=e.width;this.audioSource="";
      this.layers=[];this.tracks=structuredClone(e.tracks);this.timing={...(e.tempo_map?{tempo_map:structuredClone(e.tempo_map)}:{}),...(e.markers?{markers:structuredClone(e.markers)}:{})};
      this.timelineLoop=e.loop;this.timelineAutoEnd=e.auto_end??false;this.stopPolicy="restore";this.templateSample="";this.resetTimelineHistory();
      this.effectTemplateReview=review;this.effectTemplateKey=JSON.stringify(this.effectTemplateRequest);
      this.localCandidateMessage=review.compatibility?.clear===false?"Inactive timeline staged; declared compatibility blocks physical output.":"Inactive timeline staged — no start or save. Review the exact zone and save explicitly.";
    }catch(error){if(epoch===this.epoch)this.localCandidateMessage="Candidate preparation failed — editor unchanged. "+explain(error,this.focused);}
    finally{if(epoch===this.epoch){this.busy=false;void this.refresh();}}
  }
  private renderLocalCandidates(locked:boolean){
    const c=this.boundLocalCandidate,clock=c?candidateClockReview(c.show):undefined;
    return html`<details><summary>Import local inactive timeline candidates</summary>
      <p>Open a local review JSON. Choose one explicit participant list; exact registry matches are proposed, never filtered or automatically saved. Replace the editor only after engine validation.</p>
      <label>Local timeline review JSON<input aria-label="Local timeline review JSON" type="file" accept=".json,application/json" ?disabled=${locked} @change=${(e:Event)=>void this.readLocalCandidates(e)}></label>
      ${this.localCandidates?html`<label>Timeline candidate<select aria-label="Timeline candidate" .value=${this.localCandidateId} ?disabled=${locked} @change=${(e:Event)=>this.localCandidateId=(e.target as HTMLSelectElement).value}><option value="" .selected=${this.localCandidateId===""}>Select candidate explicitly</option>${this.localCandidates.shows.map(s=>html`<option value=${s.id} .selected=${s.id===this.localCandidateId}>${s.name} · ${s.devices.length} lights</option>`)}</select></label>`:nothing}
      ${c?html`<p>${c.show.devices.length} lights · ${c.show.duration_s}s · ${c.show.effect.tracks.reduce((n,t)=>n+t.clips.length,0)} clips · ${c.show.loop?"Loop":"One-shot"} · Restore</p>
        ${clock?html`<section aria-label="Source clock review"><h4>Source clock review — not scheduled</h4>
          ${clock.valid?html`<p>Suggested start: ${clock.start}</p><p>Nominal end: ${clock.end}</p>
          ${clock.cues.map(cue=>html`<p>${cue.elapsed}s · ${cue.name} · ${cue.at}</p>`)}
          <p>Fixed source UTC offset only; verify local timezone and clock separately. No late-start tolerance, occurrence ID, automation or hardware admission selected.</p>`:html`<p role="alert">Clock suggestion blocked: ${clock.reason}</p>`}
          <p>Original file markers only; editor changes require a new timing review. No start, save or clock binding.</p></section>`:nothing}
        ${c.rows.map(r=>html`<p>${r.source.entity_id} → ${r.match?r.match.name+" · "+r.match.entity_id:"Unresolved or ambiguous — blocked"}</p>`)}
        <button ?disabled=${locked||!c.ready} @click=${()=>void this.prepareLocalTimeline()}>Confirm exact matches and replace timeline editor</button>`:nothing}
      ${this.localCandidateMessage?html`<p role="status">${this.localCandidateMessage}</p>`:nothing}
    </details>`;
  }
  private sampleDescription(t:RGB){
    return Math.round(t.brightness*100)+"% · "+(t.kelvin!==undefined?t.kelvin+" K":"linear RGB "+[t.red,t.green,t.blue].map(v=>v.toFixed(3)).join(", "));
  }
  private renderEffectTemplateReview(locked:boolean){
    const r=this.currentEffectTemplateReview;
    return html`<section id="prepared-effect-review" tabindex="-1" aria-label=${this.ui("Vorbereitete Show prüfen","Prepared effect validation")}>
      <h3>${this.ui("Vorbereitete Show prüfen","Validate prepared effect")}</h3><p>${this.ui("Prüft den aktuellen Entwurf, die Leuchten und bekannte Grenzen über alle Zeitabschnitte. Keine Lichtbefehle und keine Speicherung. Lichtwege, Live-Audio und unbekannte Gerätegrenzen benötigen eine eigene Prüfung.","Checks the current unsaved effect definition, selected targets and declared compatibility for all authored time spans. No session or library change. Path placement, live audio and unknown physical limits require separate checks.")}</p>
      ${this.effect==="timeline"?html`<label>${this.ui("Prüfzeitpunkt (Sekunden, optional)","Optional timeline sample (seconds)")} <input aria-label=${this.ui("Prüfzeitpunkt (Sekunden)","Timeline sample seconds")} type="number" min="0" step="any" .value=${this.templateSample} ?disabled=${locked} @input=${(e:Event)=>this.templateSample=(e.target as HTMLInputElement).value}></label><p>Leave empty for compatibility review only. Samples use ordered lamps, not a spatial path, and require a non-audio timeline. No live lamp feedback.</p>`:nothing}
      <button ?disabled=${locked||!this.effectTemplateRequest} @click=${()=>this.reviewEffectTemplate()}>${this.ui("Gesamte vorbereitete Show prüfen","Validate whole prepared effect")}</button>
      ${r?html`<p role="status">${!r.valid?"Invalid effect: "+r.reason:r.compatibility?.clear===false?"Prepared effect blocked by declared compatibility":r.compatibility?.clear?"Prepared effect clear of declared CT exclusions for all elapsed times":"Prepared effect structurally valid — no native compatibility profile"}.</p>
      ${r.duration_seconds!=null?html`<p>Complete timeline duration: ${r.duration_seconds.toFixed(3)} s.</p>`:nothing}
      ${r.audio_selection_required?html`<p>Live audio source must be selected separately.</p>`:nothing}
      ${r.sample?html`<section aria-label=${this.ui("Berechnete Lichtziele","Prepared timeline sample")}><h4>${this.ui("Berechnete Lichtziele","Timeline sample")} · ${r.sample.elapsed} s</h4>
        ${Object.entries(r.sample.targets).map(([id,row])=>html`<article><h5>${this.name(id)}</h5>
          <p>Nominal: ${this.sampleDescription(row.nominal)}</p>
          ${row.corrected?html`<p>Calibrated: ${this.sampleDescription(row.corrected)}</p>`:nothing}
          <p>${row.reason??row.status}</p></article>`)}
        <p>Renderer targets only. Not a show, optical measurement or hardware admission.</p></section>`:nothing}
      ${r.compatibility?Object.entries(r.compatibility.devices).map(([id,row])=>html`<article><h4>${this.name(id)}</h4><p>${row.reasons.join("; ")||"No declared conflict"}</p>${row.ranges.map(span=>html`<p>${span.native_kelvin} K ${span.start!=null?" · authored span "+span.start+"–"+span.end:""}${span.excluded_pct.length?" · excluded levels "+span.excluded_pct.join(", ")+"%":""}</p>`)}</article>`):nothing}
      <p>Not hardware qualification or proof of optical behavior.</p>`:this.effectTemplateReview?html`<p>Prepared effect or library changed — validate again.</p>`:nothing}
    </section>`;
  }
  private libraryWrite(kind:"zones"|"scenes",remove=false,create=false) {
    const state=this.snapshot, lib=state?.library;
    if(!state||!lib||lib.fault||this.pendingStart||this.hasOutstandingManual) return;
    const id=create?null:(kind==="zones"?this.selectedZone:this.selectedScene)||null;
    if(remove&&!id)return;
    if(!remove&&(this.selectionIssue||this.selectionUnavailable.length)){this.status=this.selectionIssue||this.ui("Teilnehmer nicht verfügbar.","Selected lamps unavailable.");return;}
    if(kind==="scenes"&&!remove&&!this.matchingZone){this.status="Selected lamps differ from the saved zone — reload or save the intended zone first.";return;}
    if(kind==="scenes"&&!remove&&this.loadedLibraryRevision!==lib.revision){this.status="Library changed — reload the selected zone before saving";return;}
    if(id&&this.loadedLibraryRevision!==lib.revision){this.status="Library changed — reload the selected item before editing";return;}
    const path=this.editorPath;
    if(kind==="scenes"&&!remove&&this.spatialPath&&!path){this.status=this.ui("Lichtweg fehlt oder ist unvollständig. Wähle den Weg bewusst neu.","Missing or incomplete spatial path.");return;}
    const old=lib.scenes.find(s=>s.id===id);
    const value=remove?null:kind==="zones"?{name:this.zone,devices:[...this.chosen]}:
      {name:this.sceneName,zone_id:this.selectedZone,effect:this.editorEffect(),stop_policy:this.stopPolicy,
      ...(path?{spatial_path:{floorplan_id:path.floorplan_id,path_id:path.path_id}}:old?.spatial_path?{spatial_path:null}:{})};
    void this.send({op:remove?"library_delete":"library_save",instance_id:state.instance_id,revision:id?this.loadedLibraryRevision:lib.revision,kind,id,value});
  }
  private audioReady(){return this.snapshot?.audio_sources?.some(s=>s.id===this.audioSource&&s.status==="live")===true;}
  private audioStatus(s:AudioSource){return s.status==="live"?"Signal aktiv":s.status==="lost"?"Signal unterbrochen":"Wartet auf Musik";}
  private chooseMusicSource(id:string){
    if(!this.primaryWorkspace||this.view!=="audio"||!this.online||this.busy||this.pendingStart||this.snapshot?.recovery_journal_fault||
        !this.snapshot?.audio_sources?.some(s=>s.id===id&&s.status==="live"))return;
    // Explicit navigation only; no capture, playback, device acquisition or output.
    this.effect="audio_spectrum";this.audioSource=id;this.jump("setup");
  }
  // A direct music start is a new, unsaved session with the existing engine
  // admission/restore contract. Never inherit a hidden effect-editor setting.
  private musicZoneTargets(zoneId:string){
    const z=this.snapshot?.library?.zones.find(row=>row.id===zoneId);
    if(!z?.devices.length||new Set(z.devices).size!==z.devices.length)return undefined;
    const colour:string[]=[],neutral:string[]=[];
    for(const id of z.devices){
      const lamp=this.controlLights.find(l=>l.id===id),tr=lamp?.transport;
      // Only a positively identified configured transport may be classified.
      // An unknown lamp is not an implicit exclusion.
      if(!lamp||!tr||!["chroma_v2","yeelight_tcp","tuya_v35","ha_reported_dimmer"].includes(tr.kind))return undefined;
      if(tr.kind==="ha_reported_dimmer"||tr.white_kelvin!==undefined)neutral.push(id);
      else colour.push(id);
    }
    return {colour,neutral};
  }
  private musicZoneProblem(source:string,zoneId:string,colourOnly=false){
    const s=this.snapshot,lib=s?.library,z=lib?.zones.find(row=>row.id===zoneId);
    if(!this.primaryWorkspace||!this.online||!s?.physical_output_enabled||this.catalog?.simulation_only||this.busy||this.pendingStart||s.recovery_journal_fault)return "Lichtsteuerung momentan nicht bereit.";
    if(!s.audio_sources?.some(a=>a.id===source&&a.status==="live"))return "Musiksignal nicht aktiv.";
    if(!lib||lib.fault||!z?.devices.length)return "Lichtgruppe nicht verfügbar.";
    const targets=this.musicZoneTargets(zoneId);
    if(!targets)return "Mindestens eine Leuchte ist nicht eindeutig eingerichtet.";
    if(!targets.colour.length)return "Diese Lichtgruppe enthält keine Farbleuchten für eine Musikshow.";
    if(targets.neutral.length&&!colourOnly)return "Bestätige, dass nur die Farbleuchten an der Musikshow teilnehmen.";
    for(const id of targets.colour){
      const lamp=this.controlLights.find(l=>l.id===id);
      if(!lamp||!this.groupLampAllowed(lamp))return "Mindestens eine Farbleuchte ist nicht frei oder nicht eingerichtet.";
    }
    return "";
  }
  private musicZoneBinding(zoneId:string){
    const z=this.snapshot?.library?.zones.find(row=>row.id===zoneId);
    // The classification itself belongs to the reviewed group. Same IDs
    // with changed transport/profile are not the same reviewed subset.
    return JSON.stringify(z?.devices.map(id=>{const l=this.controlLights.find(row=>row.id===id);return [id,l?.entity_id??null,l?.transport?.kind??null,l?.transport?.white_kelvin??null,l?.setup?.configured_transport??null,l?.setup?.ha_candidate_digest??null];})??[]);
  }
  private startMusicZone(source:string,zoneId:string,instance:string,revision:number,binding:string,kind:"audio_spectrum"|"audio_beat"="audio_spectrum",colourOnly=false){
    const s=this.snapshot,lib=s?.library,z=lib?.zones.find(row=>row.id===zoneId);
    if(this.view!=="audio"||!s||!lib||!z||s.instance_id!==instance||lib.revision!==revision||this.musicZoneBinding(zoneId)!==binding){
      this.status="Lichtgruppe oder Zuordnung geändert. Bitte erneut auswählen.";return;
    }
    const problem=this.musicZoneProblem(source,zoneId,colourOnly),targets=this.musicZoneTargets(zoneId);
    if(problem||!targets){this.status=problem||"Lichtgruppe nicht verfügbar.";return;}
    // Mixed hue/white groups are never implicitly reduced: the user must
    // explicitly accept the exact excluded white lights on this selection.
    const selected=this.musicZoneChoice;
    if(!selected||selected.source!==source||selected.zone!==zoneId||selected.instance!==instance||
        selected.revision!==revision||selected.binding!==binding){
      this.status=targets.neutral.length?"Farbleuchten-Auswahl erneut bestätigen.":"Musikquelle oder Lichtgruppe hat sich geändert. Bitte erneut bestätigen.";this.requestUpdate();return;
    }
    if(targets.neutral.length&&(!colourOnly||!selected.colourOnly)){this.status="Farbleuchten-Auswahl erneut bestätigen.";return;}
    if(!Number.isInteger(this.musicIntensity)||this.musicIntensity<1||this.musicIntensity>100)return;
    const payload:Start={op:"start",request_id:requestId(),instance_id:instance,zone_id:"Musik · "+z.name+(targets.neutral.length?" · nur Farbleuchten":""),devices:[...targets.colour],
      effect:{kind,period_seconds:4,brightness:this.musicIntensity/100,color:kind==="audio_beat"?[.45,.02,.9]:[1,1,1],width:.25,audio_source:source},stop_policy:"restore"};
    this.pendingStart=payload;
    // Keep the user in the simple music workflow while the actual Start is
    // pending. The existing send() success path opens running playback.
    this.musicQuickRequest=payload.request_id;this.uncertainMusicRequest=undefined;this.musicQuickDiscard=false;void this.send(payload);
  }
  private musicQuickPending(){
    const p=this.pendingStart;
    return p?.op==="start"&&this.musicQuickRequest&&p.request_id===this.musicQuickRequest?p:undefined;
  }
  private clearMusicQuickState(){
    this.musicQuickRequest=undefined;this.uncertainMusicRequest=undefined;this.musicQuickDiscard=false;
  }
  private retainMusicQuickFailure(id:string,code:string,admissionRefused:boolean){
    if(this.uncertainMusicRequest===id||(!admissionRefused&&!["device_conflict","stale_revision","stale_instance","invalid_selection","invalid_request","not_found"].includes(code))){
      this.uncertainMusicRequest=id;this.musicQuickDiscard=false;return true;
    }
    return false;
  }
  private discardMusicQuickStart(p:Start,instance:string|undefined){
    if(this.musicQuickPending()!==p||!this.musicQuickDiscard||!this.online||this.busy||
       !instance||instance!==this.snapshot?.instance_id)return;
    this.pendingStart=undefined;this.clearMusicQuickState();this.musicZoneChoice=undefined;this.musicDirectChoice=undefined;
    this.status="Offene Musikstartanfrage bewusst verworfen. Keine neue Lichtänderung angefordert.";void this.refresh(true);
  }
  private retryMusicQuickStart(p:Start){
    if(this.view!=="audio"||this.musicQuickPending()!==p||!this.online||this.busy||!p.instance_id||p.instance_id!==this.snapshot?.instance_id)return;
    this.musicQuickDiscard=false;void this.send(p);
  }
  private renderMusicQuickPending(){
    const p=this.musicQuickPending();
    if(!p)return nothing;
    const instance=this.snapshot?.instance_id,valid=p.instance_id===instance;
    return html`<article class="music-pending" role="status"><h3>Musikstart noch nicht abgeschlossen</h3>
      <p>${this.busy?"Start wird geprüft. Bitte warten.":valid?"Der Ausgang ist noch unklar. Dieselbe Anfrage prüfen, nicht eine neue Lichtshow starten.":"Die Anfrage gehört zu einer früheren Lichtsteuerung. Prüfe Wiedergaben und tatsächliches Licht."}</p>
      <p>Betroffene Leuchten: ${p.devices.map(id=>this.name(id)).join(", ")}.</p>
      <p>Beim bestätigten Beenden wird das vorherige Licht wiederhergestellt. Das Verwerfen der Anfrage stoppt keine Wiedergabe.</p>
      <button class="primary" ?disabled=${!valid||this.busy||!this.online} @click=${()=>this.retryMusicQuickStart(p)}>Gleiche Musikstartanfrage prüfen</button>
      <button @click=${()=>this.jump("running")}>Aktive Wiedergaben prüfen</button>
      <details><summary>Offene Musikstartanfrage verwerfen</summary><p>Erst nach Prüfung der Wiedergaben und des tatsächlichen Lichts. Verwerfen macht einen möglicherweise ausgeführten Start nicht rückgängig.</p>
        <label><input type="checkbox" .checked=${!!this.musicQuickDiscard} @change=${(e:Event)=>{if(this.musicQuickPending()===p&&this.snapshot?.instance_id===instance)this.musicQuickDiscard=(e.target as HTMLInputElement).checked;}}> Ich habe die betroffenen Leuchten und Wiedergaben geprüft.</label>
        <button ?disabled=${!this.musicQuickDiscard||!this.online||this.busy||!instance} @click=${()=>this.discardMusicQuickStart(p,instance)}>Musikstartanfrage bewusst verwerfen</button></details></article>`;
  }
  private directMusicBinding(l:Light){
    return JSON.stringify([l.id,l.entity_id,l.area_id,l.transport?.kind,l.transport?.white_kelvin,l.setup?.configured_transport,l.setup?.ha_candidate_digest]);
  }
  private directMusicCandidate(l:Light){return !!l.transport&&["chroma_v2","yeelight_tcp","tuya_v35"].includes(l.transport.kind)&&l.transport.white_kelvin===undefined;}
  private directMusicLamps(displayStable=false){
    return this.controlLights.filter(l=>this.directMusicCandidate(l)&&this.groupLampAllowed(l,displayStable));
  }
  private directMusicReady(source:string,instance:string,entry:string){
    const s=this.snapshot;
    return this.primaryWorkspace&&this.view==="audio"&&this.online&&!this.busy&&!this.pendingStart&&!this.catalog?.simulation_only&&
      !!s?.physical_output_enabled&&!s.recovery_journal_fault&&!s.library?.fault&&s.instance_id===instance&&this.entry===entry&&
      !!s.audio_sources?.some(a=>a.id===source&&a.status==="live");
  }
  private directMusicProblem(source:string,instance:string,entry:string){
    if(!this.directMusicReady(source,instance,entry))return "Musiksteuerung momentan nicht bereit.";
    const q=this.musicDirectChoice;
    if(!q||q.source!==source||q.instance!==instance||q.entry!==entry||!q.rows.length)return "Farbleuchten auswählen.";
    const lamps=this.directMusicLamps();
    if(q.rows.some(row=>!lamps.some(l=>l.id===row.id&&this.directMusicBinding(l)===row.binding)))
      return "Eine Zuordnung oder Verfügbarkeit hat sich geändert. Auswahl erneuern.";
    if(new Set(q.rows.map(r=>r.id)).size!==q.rows.length)return "Auswahl erneuern.";
    return "";
  }
  private setDirectMusic(source:string,instance:string,entry:string,rendered:string,
      expected:typeof this.musicDirectChoice,ids:string[],mode:"add"|"remove"|"clear"){
    if(!this.directMusicReady(source,instance,entry)||this.musicDirectChoice!==expected)return;
    const lamps=this.directMusicLamps();
    if(JSON.stringify(lamps.map(l=>this.directMusicBinding(l)))!==rendered){this.status="Leuchtenauswahl geändert. Bitte erneut wählen.";this.requestUpdate();return;}
    if(mode!=="clear"&&ids.some(id=>!lamps.some(l=>l.id===id)))return;
    const old=expected?.source===source&&expected.instance===instance&&expected.entry===entry?expected.rows:[];
    let rows=mode==="clear"?[]:mode==="remove"?old.filter(row=>!ids.includes(row.id)):[...old.filter(row=>!ids.includes(row.id)),
      ...ids.map(id=>({id,binding:this.directMusicBinding(lamps.find(l=>l.id===id)!)}))];
    // Selection only; never publish, persist or auto-start a show.
    this.musicDirectChoice={source,instance,entry,rows};
    this.storeMusicSelection(entry,rows);
  }
  private startDirectMusic(source:string,instance:string,entry:string,expected:typeof this.musicDirectChoice,kind:"audio_beat"|"audio_spectrum"){
    if(expected!==this.musicDirectChoice)return;
    const problem=this.directMusicProblem(source,instance,entry);
    if(problem||!expected){this.status=problem;return;}
    if(!Number.isInteger(this.musicIntensity)||this.musicIntensity<1||this.musicIntensity>100)return;
    if(!knownDJPalette(this.djPalette)||!knownDJTuning(this.djTuning)||this.djPalette==="custom"&&!knownDJColors(this.djTuning.custom_colors))return;
    if(kind==="audio_beat"&&!this.validDJBeatColor(this.djBeatColor))return;
    const palette=kind==="audio_spectrum"&&this.djPalette!=="classic"?{spectrum_palette:this.djPalette}:{};
    const tuning=kind==="audio_spectrum"?{dj_visual:{...this.djTuning}}:{};
    const payload:Start={op:"start",request_id:requestId(),instance_id:instance,zone_id:"Musik · Direktauswahl",
      devices:expected.rows.map(row=>row.id),effect:{kind,...palette,...tuning,period_seconds:4,brightness:this.musicIntensity/100,color:kind==="audio_beat"?[...this.djBeatColor]:[1,1,1],width:.25,audio_source:source},stop_policy:"restore"};
    this.pendingStart=payload;this.musicQuickRequest=payload.request_id;this.uncertainMusicRequest=undefined;this.musicQuickDiscard=false;void this.send(payload);
  }
  private rememberDirectMusicMembership(state:Snapshot){
    const entry=this.entry;
    if(!entry||!this.primaryWorkspace)return;
    const active=state.sessions.filter(s=>s.phase==="running"&&s.dj_members_editable===true);
    // Never overwrite a distinct source's draft, or silently rebind a lamp
    // whose registry/transport identity changed after the user's selection.
    if(active.length!==1||!active[0].effect.audio_source)return;
    const source=active[0].effect.audio_source,old=this.musicDirectChoice;
    if(old&&old.source!==source&&old.instance===state.instance_id&&old.entry===entry)return;
    const previous=old?.source===source&&old.instance===state.instance_id&&old.entry===entry?old.rows:[];
    const lamps=this.controlLights;
    const rows=active[0].devices.map(id=>previous.find(row=>row.id===id)??
      (lamps.find(l=>l.id===id)?{id,binding:this.directMusicBinding(lamps.find(l=>l.id===id)!)}:undefined));
    if(rows.some(row=>!row))return;
    const next={source,instance:state.instance_id,entry,rows:rows as {id:string;binding:string}[]};
    if(JSON.stringify(old)!==JSON.stringify(next)){this.musicDirectChoice=next;this.storeMusicSelection(entry,next.rows);}
  }
  private djMemberAction(instance:string,entry:string,s:Session,sourceId:string,action:"add"|"remove",ids:string[],bindings:string[]){
    const now=this.snapshot,current=now?.sessions.find(x=>x.id===s.id);
    if(!this.primaryWorkspace||this.view!=="audio"||!this.online||this.busy||this.pendingStart||
       this.entry!==entry||now?.instance_id!==instance||!current||current.phase!=="running"||
       current.dj_members_editable!==true||current.revision!==s.revision||current.effect.audio_source!==sourceId||
       !ids.length||new Set(ids).size!==ids.length)return;
    const payload={op:"dj_members" as const,instance_id:instance,request_id:requestId(),session_id:current.id,
      revision:current.revision,audio_source:sourceId,devices:ids,action};
    if(action==="remove"){
      if(ids.length>=current.devices.length||ids.some(id=>!current.devices.includes(id)))return;
      // Restore before releasing ownership; explicitly cannot remove the
      // last member. Normal Stop retains the original restore behaviour.
      this.djMemberNotice={session:s.id,text:"Leuchten werden wiederhergestellt …"};void this.send(payload);return;
    }
    if(!this.directMusicReady(sourceId,instance,entry))return;
    const lamps=this.directMusicLamps();
    const selected=ids.map(id=>lamps.find(l=>l.id===id));
    if(selected.some((l,i)=>!l||this.directMusicBinding(l)!==bindings[i]))return;
    this.djMemberNotice={session:s.id,text:"Leuchten werden geprüft und hinzugefügt …"};void this.send({...payload,expected_bindings:Object.fromEntries(selected.map(l=>[l!.id,l!.entity_id]))});
  }
  private renderDjMembers(instance:string,s:Session,source:AudioSource|undefined){
    const entry=this.entry,sourceId=s.effect.audio_source;
    if(!entry||!sourceId||s.dj_members_editable!==true)return nothing;
    const owned=s.devices,free=this.directMusicLamps(true);
    const ready=this.online&&!this.busy&&!this.pendingStart&&!this.djLiveEdit?.flight&&s.phase==="running";
    const addReady=ready&&source?.status==="live"&&this.directMusicReady(sourceId,instance,entry);
    const groups=new Map<string,{name:string;owned:string[];free:Light[];blocked:Light[]}>();
    const group=(l:Light|undefined)=>{const a=l?.area_id??"",v=groups.get(a)??{name:l?.area_name??"Ohne Raum",owned:[],free:[],blocked:[]};groups.set(a,v);return v;};
    const lights=this.controlLights,seen=new Set<string>(),freeIds=new Set(free.map(l=>l.id));
    // Populate from stable enrolled color-capable catalog, not the current
    // button eligibility. Busy/unavailable lamps must not erase a room row.
    for(const l of lights)if(owned.includes(l.id)||this.directMusicCandidate(l)&&this.snapshot?.enrolled_devices?.includes(l.id)){
      const g=group(l);seen.add(l.id);if(owned.includes(l.id))g.owned.push(l.id);else if(freeIds.has(l.id))g.free.push(l);else g.blocked.push(l);
    }
    for(const id of owned)if(!seen.has(id))group(lights.find(l=>l.id===id)).owned.push(id);
    const ordered=[...groups.entries()].sort((a,b)=>a[1].name.localeCompare(b[1].name,"de")||a[0].localeCompare(b[0]));
    const add=(rows:Light[])=>this.djMemberAction(instance,entry,s,sourceId,"add",rows.map(l=>l.id),rows.map(l=>this.directMusicBinding(l)));
    const remove=(ids:string[])=>this.djMemberAction(instance,entry,s,sourceId,"remove",ids,[]);
    return html`<section class="music-quickstart dj-participants" aria-label=${"Teilnehmer: "+s.zone_id}>
      <h4>Leuchten und Räume · ${owned.length} Teilnehmer</h4>
      <p class="dj-member-status" role="status" aria-live="polite">${this.djMemberNotice?.session===s.id?this.djMemberNotice.text:"Räume oder einzelne Leuchten während der Show auswählen."}</p>
      <div class="group-actions"><button ?disabled=${!addReady||!free.length} @click=${()=>add(free)}>Alle freien Farbleuchten hinzufügen</button></div>
      ${ordered.map(([,g])=>html`<section class="dj-room"><div class="group-actions"><strong>${g.name} · ${g.owned.length}/${g.owned.length+g.free.length+g.blocked.length}</strong>
        <button ?disabled=${!addReady||!g.free.length} @click=${()=>add(g.free)}>Raum hinzufügen (${g.free.length})</button>
        <button ?disabled=${!ready||!g.owned.length||g.owned.length>=owned.length} @click=${()=>remove(g.owned)}>Raum entfernen</button></div>
        <details><summary>Einzelne Leuchten${g.blocked.length?" · "+g.blocked.length+" belegt/nicht verfügbar":""}</summary><div class="music-direct-lamps">${g.owned.map(id=>html`<button aria-label=${"DJ lösen: "+this.name(id)} ?disabled=${!ready||owned.length<=1} @click=${()=>remove([id])}>✓ ${this.name(id)}</button>`)}
        ${g.free.map(l=>html`<button aria-label=${"DJ hinzufügen: "+l.name} ?disabled=${!addReady} @click=${()=>add([l])}>＋ ${l.name}</button>`)}${g.blocked.map(l=>html`<button disabled title=${this.homeManualBlock(l,true)||"Leuchte nicht verfügbar"}>${l.name} · nicht frei</button>`)}</div></details></section>`)}
      <small>Entfernen stellt den vorherigen Zustand wieder her. Letzte Leuchte: Musiklicht stoppen.</small>
      </section>`;
  }
  private renderDirectMusicStarts(source:AudioSource){
    const s=this.snapshot,entry=this.entry;
    if(!s||!entry)return nothing;
    const instance=s.instance_id,id=source.id,expected=this.musicDirectChoice;
    const running=s.sessions.find(row=>row.phase!=="stopped"&&row.zone_id==="Musik · Direktauswahl"&&row.effect.audio_source===id);
    if(running)return html`<p>Diese DJ-Quelle läuft bereits. ${running.dj_members_editable===true?"Teilnehmer oben unter „Jetzt läuft“ ändern oder Show stoppen.":"Teilnehmer gerade nicht änderbar. Wiedergabe oben prüfen oder stoppen."}</p>`;
    const lamps=this.directMusicLamps(),rendered=JSON.stringify(lamps.map(l=>this.directMusicBinding(l)));
    const ready=this.directMusicReady(id,instance,entry),problem=this.directMusicProblem(id,instance,entry);
    const selected=expected?.source===id&&expected.instance===instance&&expected.entry===entry?expected.rows:[];
    const areas=new Map<string,{name:string;ids:string[]}>();
    for(const l of lamps){const a=l.area_id??"",row=areas.get(a)??{name:l.area_name??"Ohne Raum",ids:[]};row.ids.push(l.id);areas.set(a,row);}
    const toggle=(ids:string[],mode:"add"|"remove"|"clear")=>this.setDirectMusic(id,instance,entry,rendered,expected,ids,mode);
    return html`<section class="music-quickstart" aria-label="DJ-Leuchten direkt auswählen">
      <h4>DJ-Licht direkt starten</h4>
      <p>Wähle die Farbleuchten für deine nächste Show. Weißlicht und andere Geräte bleiben unverändert.</p>
      ${areas.size?html`<div class="group-actions">${[...areas.values()].map(a=>html`<button ?disabled=${!ready}
        @click=${()=>toggle(a.ids,a.ids.every(i=>selected.some(row=>row.id===i))?"remove":"add")}>${a.name} · ${a.ids.length}</button>`)}</div>`:nothing}
      <div class="group-actions"><button ?disabled=${!ready||!lamps.length} @click=${()=>toggle(lamps.map(l=>l.id),"add")}>Alle freien Farbleuchten wählen (${lamps.length})</button>
      <button ?disabled=${!ready||!selected.length} @click=${()=>toggle([],"clear")}>Auswahl leeren</button></div>
      <div class="music-direct-lamps">${lamps.map(l=>html`<label><input type="checkbox" aria-label=${"DJ: "+l.name} .checked=${selected.some(r=>r.id===l.id&&r.binding===this.directMusicBinding(l))}
        ?disabled=${!ready} @change=${(e:Event)=>toggle([l.id],(e.target as HTMLInputElement).checked?"add":"remove")}> ${l.name}</label>`)}</div>
      <p>${selected.length} ausgewählt · ${selected.map(r=>this.name(r.id)).join(", ")}</p>
      <label class="music-level">Maximale Helligkeit <input aria-label="Musikshow Helligkeit" type="range" min="1" max="100" step="1" .value=${String(this.musicIntensity)} ?disabled=${!ready} @input=${(e:Event)=>{const v=(e.target as HTMLInputElement).valueAsNumber;if(ready&&this.directMusicReady(id,instance,entry)&&Number.isInteger(v)&&v>=1&&v<=100)this.musicIntensity=v;}}><output>${this.musicIntensity}%</output></label>
      <label>Farbe der Beat-Akzente <input aria-label="Beat-Akzentfarbe" type="color" .value=${this.layerHex(this.djBeatColor)} ?disabled=${!ready}
        @change=${(e:Event)=>{const hex=(e.target as HTMLInputElement).value;if(this.directMusicReady(id,instance,entry)&&/^#[0-9a-f]{6}$/i.test(hex)){const c=this.fromHex(hex);if(this.validDJBeatColor(c))this.djBeatColor=c;}}}></label>
      ${this.renderAutoDJControl(this.djTuning,!ready,value=>{if(this.directMusicReady(id,instance,entry)){const values={...this.djTuning,variation_seconds:value};if(knownDJTuning(values))this.djTuning=values;}})}
      <label>${this.djTuning.variation_seconds?"Farbstil für manuelle Farbshow":"Farbstil der Farbshow"} <select aria-label="DJ-Farbstil" .value=${this.djPalette} ?disabled=${!ready||!!this.djTuning.variation_seconds}
        @change=${(e:Event)=>{const value=(e.target as HTMLSelectElement).value;if(this.directMusicReady(id,instance,entry)&&!this.djTuning.variation_seconds&&knownDJPalette(value))this.djPalette=value;}}>${Object.entries(DJ_PALETTES).map(([key,title])=>html`<option value=${key} .selected=${key===this.djPalette}>${title}</option>`)}</select></label>
      <details><summary>Farbshow fein einstellen</summary>${this.renderDJTuning(this.djTuning,!ready,(key,value)=>{if(this.directMusicReady(id,instance,entry)){const values={...this.djTuning,[key]:value} as DJTuning;if(knownDJTuning(values))this.djTuning=values;}},this.djPalette)}</details>
      <small>Farbstil und Reaktion gelten für die Farbshow. Beat-Akzente bleiben unverändert.</small>
      <div class="group-actions"><button class="primary" ?disabled=${!!problem} @click=${()=>this.startDirectMusic(id,instance,entry,expected,"audio_beat")}>Beat-Akzente starten</button>
      <button ?disabled=${!!problem} @click=${()=>this.startDirectMusic(id,instance,entry,expected,"audio_spectrum")}>Farbshow starten</button></div>
      ${problem?html`<small role="status">${problem}</small>`:nothing}<small>Beim Beenden wird das vorherige Licht wiederhergestellt.</small>
      </section>`;
  }
  private renderMusicZoneStarts(source:AudioSource){
    const state=this.snapshot,lib=state?.library;
    if(source.kind==="ha_line_input"||!state||!lib||!lib.zones.length||lib.fault)return this.renderDirectMusicStarts(source);
    const sourceId=source.id,instance=state.instance_id,revision=lib.revision;
    const q=this.musicZoneChoice;
    const selected=q&&q.source===sourceId&&q.instance===instance&&q.revision===revision&&this.musicZoneBinding(q.zone)===q.binding?q:undefined;
    const targets=selected?this.musicZoneTargets(selected.zone):undefined;
    const problem=selected?this.musicZoneProblem(source.id,selected.zone,!!selected.colourOnly):"Lichtgruppe auswählen.";
    return html`<div class="music-quickstart"><h4>Musik direkt starten</h4><label>Lichtgruppe wählen <select aria-label=${"Lichtgruppe für "+source.name} ?disabled=${this.busy||!!this.pendingStart||!this.online} .value=${selected?.zone??""} @change=${(e:Event)=>{const zone=(e.target as HTMLSelectElement).value;
        const current=this.snapshot,currentLib=current?.library;
        if(this.view!=="audio"||!this.online||this.busy||this.pendingStart||!current||!currentLib||current.instance_id!==instance||currentLib.revision!==revision||
            !current.audio_sources?.some(a=>a.id===sourceId&&a.status==="live")||zone&&!currentLib.zones.some(z=>z.id===zone))return;
        this.musicZoneChoice=zone?{source:sourceId,zone,instance,revision,binding:this.musicZoneBinding(zone)}:undefined;}}><option value="">Gruppe auswählen …</option>${lib.zones.map(z=>html`<option value=${z.id}>${z.name}</option>`)}</select></label>
      ${selected&&targets&&targets.colour.length&&targets.neutral.length?html`<div class="music-subset" role="group" aria-label="Teilnahme der Farbleuchten">
        <p>Farbleuchten für die Show (${targets.colour.length}): ${targets.colour.map(id=>this.name(id)).join(", ")}.</p>
        <p>Weißlicht / Dimmer bleiben unverändert (${targets.neutral.length}): ${targets.neutral.map(id=>this.name(id)).join(", ")}.</p>
        <label><input type="checkbox" .checked=${!!selected.colourOnly} ?disabled=${!this.online||this.busy||!!this.pendingStart} @change=${(e:Event)=>{
          if(this.musicZoneChoice!==selected||this.view!=="audio"||!this.online||this.busy||this.pendingStart||
             !this.snapshot?.audio_sources?.some(a=>a.id===selected.source&&a.status==="live")||
             this.snapshot?.instance_id!==selected.instance||this.snapshot?.library?.revision!==selected.revision||
             this.musicZoneBinding(selected.zone)!==selected.binding)return;
          this.musicZoneChoice={...selected,colourOnly:(e.target as HTMLInputElement).checked};
        }}>Nur diese Farbleuchten starten</label></div>`:nothing}
      <label class="music-level">Maximale Helligkeit <input aria-label="Musikshow Helligkeit" type="range" min="1" max="100" step="1" .value=${String(this.musicIntensity)} ?disabled=${!this.online||this.busy||!!this.pendingStart} @input=${(e:Event)=>{const v=(e.target as HTMLInputElement).valueAsNumber;if(Number.isInteger(v)&&v>=1&&v<=100)this.musicIntensity=v;}}><output>${this.musicIntensity}%</output></label>
      <div class="group-actions"><button class="primary" ?disabled=${!!problem||!selected} @click=${()=>{if(selected)this.startMusicZone(selected.source,selected.zone,selected.instance,selected.revision,selected.binding,"audio_spectrum",!!selected.colourOnly);}}>Farbshow starten</button><button ?disabled=${!!problem||!selected} @click=${()=>{if(selected)this.startMusicZone(selected.source,selected.zone,selected.instance,selected.revision,selected.binding,"audio_beat",!!selected.colourOnly);}}>Beat-Akzente starten</button></div>
      ${problem?html`<small role="status">${problem}</small>`:nothing}<small>Beim Beenden wird das vorherige Licht wiederhergestellt.</small></div>`;
  }
  private djSignal(s:AudioSource|undefined){
    if(!s||s.status!=="live")return "Signal fehlt";
    if(typeof s.rms!=="number"||!Number.isFinite(s.rms)||s.rms<0)return "Audio verbunden";
    return s.rms<.001?"Audio verbunden · Stille":"Signal aktiv";
  }
  private djLevel(s:AudioSource){
    if(s.status!=="live"||typeof s.rms!=="number"||!Number.isFinite(s.rms)||s.rms<0)return "—";
    return s.rms<.00001?"unter −100 dBFS":Math.round(20*Math.log10(s.rms))+" dBFS RMS";
  }
  private renderAutoDJControl(tuning:DJTuning,locked:boolean,change:(value:number)=>void,session?:Session){
    const choices=[0,15,30,60,90,120,180,300,600];
    return html`<div class="dj-auto-controls"><label class="dj-variation">Auto-DJ · Farben, Frequenzen und Bewegung
      <select aria-label="Auto-DJ-Modus und Wechselintervall" .value=${live(String(tuning.variation_seconds))} ?disabled=${locked}
        @change=${(e:Event)=>{const v=Number((e.target as HTMLSelectElement).value);if(!locked&&knownDJTuning({...tuning,variation_seconds:v}))change(v);}}>
        ${[...choices,...(!choices.includes(tuning.variation_seconds)?[tuning.variation_seconds]:[])].map(v=>html`<option value=${v} .selected=${v===tuning.variation_seconds}>${v===0?"Aus · Manuell":"Ein · Wechsel alle "+v+" s"}</option>`)}
      </select></label><small>${tuning.variation_seconds?"Auto-DJ wechselt automatisch drei Farbstile, Bass/Mitten/Höhen und drei Bewegungen. Deine manuellen Einstellungen bleiben gespeichert.":"Manuell: Farbstil und Bewegung selbst wählen."}</small>
      ${session?this.renderAutoDJStatus(session):nothing}</div>`;
  }
  private renderAutoDJStatus(s:Session){
    if(s.phase!=="running"||!s.effect.variation_seconds)return nothing;
    const auto=s.auto_dj,motions={spectrum:"Spektrum",scanner:"Lauflicht",beat_glow:"Beat-Glow"} as const,
      focuses={bass:"Bass",mid:"Mitten",high:"Höhen",balanced:"Gleichmäßig"} as const;
    const knownMotion=(v:unknown):v is keyof typeof motions=>typeof v==="string"&&Object.prototype.hasOwnProperty.call(motions,v);
    const knownFocus=(v:unknown):v is keyof typeof focuses=>typeof v==="string"&&Object.prototype.hasOwnProperty.call(focuses,v);
    const valid=this.online&&auto&&auto.interval_seconds===s.effect.variation_seconds&&Number.isInteger(auto.phase_index)&&Number.isInteger(auto.phase_count)&&auto.phase_index>=1&&auto.phase_index<=auto.phase_count&&
       knownDJPalette(auto.palette)&&knownMotion(auto.motion)&&knownFocus(auto.focus)&&knownDJPalette(auto.next_palette)&&knownMotion(auto.next_motion)&&knownFocus(auto.next_focus)&&
       typeof auto.seconds_to_next==="number"&&Number.isFinite(auto.seconds_to_next)&&auto.seconds_to_next>=0&&auto.seconds_to_next<=auto.interval_seconds&&
       typeof auto.transition_progress==="number"&&Number.isFinite(auto.transition_progress)&&auto.transition_progress>=0&&auto.transition_progress<=1&&
       typeof auto.rendered==="boolean"&&typeof auto.source_live==="boolean";
    const ready=!!valid&&auto!.rendered;
    const focusLabel=(v:string)=>knownFocus(v)?focuses[v]:"—";
    const motionLabel=(v:string)=>knownMotion(v)?motions[v]:"—";
    const shortPalette=(p:DJPalette)=>DJ_PALETTES[p].split(" · ")[0];
    const previous=auto&&knownDJPalette(auto.previous_palette)?shortPalette(auto.previous_palette):"Klassisches Spektrum";
    return html`<section class="dj-auto-status" aria-label="Auto-DJ Engine-Phase"><strong>${ready?"Auto-DJ · Phase "+auto!.phase_index+"/"+auto!.phase_count:"Auto-DJ · Status"}</strong>
      <p class="dj-auto-current">${ready?shortPalette(auto!.palette)+" · "+focusLabel(auto!.focus)+" · "+motionLabel(auto!.motion):valid?"Berechnung der ersten Phase läuft.":"Bestätigten Engine-Status abwarten."}</p>
      <small class="dj-auto-transition">${ready?(auto!.transition_progress<1?"Übergang von "+previous+(knownMotion(auto!.previous_motion)?" · "+motions[auto!.previous_motion]:""):"Übergang abgeschlossen"):"Noch kein bestätigter Übergang"}</small>
      <p class="dj-auto-next">${ready?"Nächster Wechsel in "+Math.ceil(auto!.seconds_to_next)+" s · "+shortPalette(auto!.next_palette)+" · "+focusLabel(auto!.next_focus)+" · "+motionLabel(auto!.next_motion):"Nächster Wechsel: —"}</p>
      <small class="dj-auto-source">${ready?(auto!.source_live?"Engine-Lichtziel; keine optische Messung.":"Musiksignal fehlt · Ersatzlicht; Zeitplan läuft weiter."):"Engine-Status wird erwartet."}</small>
    </section>`;
  }
  private renderDJTuning(tuning:DJTuning,locked:boolean,change:(key:keyof DJTuning,value:unknown,commit?:boolean)=>void,palette:DJPalette,stage=false,readColors?:()=>number[][]){
    const specs=[{key:"response_gain",label:"Reaktionsstärke",min:1,max:4,step:.1,format:(v:number)=>v.toFixed(1)+"×"},
      {key:"base_light",label:"Grundlicht",min:0,max:.25,step:.01,format:(v:number)=>Math.round(v*100)+"%"},
      {key:"beat_emphasis",label:"Beat-Akzent",min:0,max:.65,step:.05,format:(v:number)=>Math.round(v*100)+"%"}] as const;
    return html`<div class="dj-tuning" aria-label="Farbshow einstellen">${specs.map(r=>html`<label class=${"music-level dj-"+r.key}>${r.label} <input aria-label=${r.label} type="range" min=${r.min} max=${r.max} step=${r.step} .value=${stage?live(String(tuning[r.key])):String(tuning[r.key])} ?disabled=${locked} @input=${(e:Event)=>{this.previewRange(e,r.format);if(stage)change(r.key,(e.target as HTMLInputElement).valueAsNumber,false);}} @change=${(e:Event)=>change(r.key,(e.target as HTMLInputElement).valueAsNumber,true)}><output .value=${r.format(tuning[r.key])}></output></label>`)}<small class="dj-advanced-hint">Beat-Akzent hebt erkannte Impulse zusätzlich an.</small><label class="dj-motion">${tuning.variation_seconds?"Manuelle Lichtbewegung (gespeichert)":"Lichtbewegung"} <select aria-label="DJ-Lichtbewegung" .value=${live(tuning.motion_style??"spectrum")} ?disabled=${locked||!!tuning.variation_seconds} @change=${(e:Event)=>{if(!locked&&!tuning.variation_seconds)change("motion_style",(e.target as HTMLSelectElement).value);}}><option value="spectrum">Spektrum</option><option value="scanner">Knight Rider / Lauflicht</option><option value="beat_glow">Beat-Glow</option></select></label><label class="music-level dj-period">Tempo des Lauflichts <input aria-label="Lauflichtdauer" type="range" min="1.5" max="12" step=".5" .value=${stage?live(String(tuning.motion_period??4)):String(tuning.motion_period??4)} ?disabled=${locked} @input=${(e:Event)=>{this.previewRange(e,v=>v.toFixed(1)+" s");if(stage)change("motion_period",(e.target as HTMLInputElement).valueAsNumber,false);}} @change=${(e:Event)=>change("motion_period",(e.target as HTMLInputElement).valueAsNumber,true)}><output .value=${(tuning.motion_period??4)+" s"}></output></label>${palette==="custom"&&!tuning.variation_seconds?html`<div class="group-actions dj-custom-colors">${["Bass","Mitten","Höhen"].map((name,i)=>html`<label>${name} <input aria-label=${name+"farbe"} type="color" .value=${live(this.layerHex((tuning.custom_colors??DJ_CUSTOM_DEFAULT)[i]))} ?disabled=${locked} @change=${(e:Event)=>{const hex=(e.target as HTMLInputElement).value;if(!/^#[0-9a-f]{6}$/i.test(hex))return;const colors=(readColors?.()??tuning.custom_colors??DJ_CUSTOM_DEFAULT).map(c=>[...c]);colors[i]=this.fromHex(hex);if(knownDJColors(colors))change("custom_colors",colors);}}></label>`)}</div>`:nothing}</div>`;
  }
  private validDJBeatColor(color:unknown):color is number[]{return Array.isArray(color)&&color.length===3&&color.every(v=>typeof v==="number"&&Number.isFinite(v)&&v>=0&&v<=1)&&color.some(v=>v>0);}
  private djTuningFrom(s:Session):DJTuning {
    const e=s.effect;
    return {response_gain:e.response_gain??1,base_light:e.base_light??0,beat_emphasis:e.beat_emphasis??0,variation_seconds:e.variation_seconds??0,
      ...(e.motion_style!==undefined?{motion_style:e.motion_style}:{}),...(e.motion_period!==undefined?{motion_period:e.motion_period}:{}),...(e.custom_colors?{custom_colors:e.custom_colors}:{})};
  }
  private djConfirmed(s:Session,key:DJLiveKey):unknown {
    switch(key){case "brightness":return (s.effect.brightness??1)*(s.mix?.master??1);case "color":return s.effect.color;case "palette":return s.effect.spectrum_palette??"classic";default:return this.djTuningFrom(s)[key];}
  }
  private djScope(d:DJLiveEdit,state=this.snapshot){
    const current=state?.sessions.find(row=>row.id===d.session);
    if(this.view!=="audio"||this.entry!==d.entry||state?.instance_id!==d.instance||!current||current.phase!=="running"||current.effect.kind!==d.kind||current.effect.audio_source!==d.source)return;
    return current;
  }
  private clearDJDraft(message="") {this.djLiveEdit=undefined;this.djLiveMessage=message;this.requestUpdate();}
  private reconcileDJEdit(state:Snapshot){
    const d=this.djLiveEdit;if(!d)return;
    const s=this.djScope(d,state);
    if(!s||(!d.flight&&s.revision!==d.revision)||(d.flight&&s.revision!==d.revision&&s.revision!==d.revision+1))
      this.clearDJDraft("Andere oder beendete Wiedergabe: lokale Änderungen verworfen.");
  }
  private djDisplayed(s:Session,key:DJLiveKey):unknown {
    const d=this.djLiveEdit;
    return d&&d.session===s.id&&this.djScope(d)&&d.values.has(key)?d.values.get(key):this.djConfirmed(s,key);
  }
  private djDisplayedTuning(s:Session):DJTuning {
    const t=this.djTuningFrom(s),d=this.djLiveEdit;
    if(d&&d.session===s.id&&this.djScope(d))for(const [k,v] of d.values){if(k!=="palette"&&k!=="color"&&k!=="brightness")Object.assign(t,{[k]:v});}
    return t;
  }
  private djEditValueValid(s:Session,key:DJLiveKey,value:unknown){
    if(key==="brightness")return typeof value==="number"&&Number.isFinite(value)&&value>=0&&value<=1;
    if(key==="color")return s.effect.kind==="audio_beat"&&this.validDJBeatColor(value);
    if(s.effect.kind!=="audio_spectrum")return false;
    if(key==="palette")return !this.djDisplayedTuning(s).variation_seconds&&knownDJPalette(value);
    if(["motion_style","custom_colors"].includes(key)&&this.djDisplayedTuning(s).variation_seconds)return false;
    return (Object.prototype.hasOwnProperty.call(DJ_TUNING_RANGES,key)||["motion_style","motion_period","custom_colors"].includes(key))&&knownDJTuning({...this.djDisplayedTuning(s),[key]:value});
  }
  private stageDJEdit(instance:string,rendered:Session,key:DJLiveKey,value:unknown,commit=true){
    const current=this.snapshot?.sessions.find(row=>row.id===rendered.id),entry=this.entry;
    let d=this.djLiveEdit;
    const same=!!d&&d.instance===instance&&d.entry===entry&&d.session===rendered.id&&d.kind===rendered.effect.kind&&d.source===rendered.effect.audio_source;
    if(this.view!=="audio"||!entry||!this.online||this.snapshot?.instance_id!==instance||!current||current.phase!=="running"||!current.mix||current.effect.kind!==rendered.effect.kind||current.effect.audio_source!==rendered.effect.audio_source||
       (current.dj_blocked_devices?.length??0)>=current.devices.length||(this.busy&&!(same&&d?.flight))||(d?.flight&&!same)||
       (current.revision!==rendered.revision&&!(same&&d&&rendered.revision>=d.initialRevision&&rendered.revision<=d.revision&&(current.revision===d.revision||d.flight&&current.revision===d.revision+1)))){
      const message="Einstellung nicht übernommen. Bitte aktuellen Wiedergabestatus prüfen.";
      if(same&&d&&!d.flight)this.clearDJDraft(message);else{this.djLiveMessage=message;this.requestUpdate();}return;
    }
    if(!this.djEditValueValid(current,key,value)){
      const message="Ungültige oder nicht unterstützte Einstellung.";
      if(same&&d&&!d.flight)this.clearDJDraft(message);else{this.djLiveMessage=message;this.requestUpdate();}return;
    }
    if(!same||!d||(!d.flight&&d.revision!==current.revision)){
      d={entry,instance,session:current.id,source:current.effect.audio_source,kind:current.effect.kind,initialRevision:current.revision,revision:current.revision,values:new Map(),queued:new Set(),flight:false,stopRequested:false};
      this.djLiveEdit=d;
    }
    if(d.stopRequested)return;
    d.values.set(key,structuredClone(value));if(commit)d.queued.add(key);
    this.djLiveMessage=commit?"Wird übernommen …":"Änderung beim Loslassen übernehmen.";this.requestUpdate();
    if(commit&&!d.flight)void this.flushDJEdits(d);
  }
  private sameDJValue(a:unknown,b:unknown){return JSON.stringify(a)===JSON.stringify(b);}
  private async flushDJEdits(d:DJLiveEdit){
    if(this.djLiveEdit!==d||d.flight)return;
    d.flight=true;this.requestUpdate();
    try{
      while(this.djLiveEdit===d&&(d.queued.size||d.stopRequested)){
        const s=this.djScope(d);
        if(!s||s.revision!==d.revision||!this.online||this.busy){this.clearDJDraft("Wiedergabe geändert. Einstellungen nicht erneut gesendet.");return;}
        if(d.stopRequested){this.clearDJDraft();await this.send({op:"stop",instance_id:d.instance,session_id:d.session,revision:s.revision});return;}
        const common={instance_id:d.instance,session_id:d.session,revision:s.revision};
        let payload:Command,checks:(ack:Session)=>boolean,sent=new Map<DJLiveKey,unknown>();
        if(d.queued.has("brightness")){
          const brightness=d.values.get("brightness") as number;sent.set("brightness",brightness);payload={op:"dj_intensity",...common,brightness};
          checks=ack=>ack.effect.brightness===brightness&&ack.mix?.master===1;
        }else if(d.queued.has("color")){
          const color=d.values.get("color") as number[];sent.set("color",color);payload={op:"dj_beat_color",...common,color};checks=ack=>this.sameDJValue(ack.effect.color,color);
        }else{
          const tuning=this.djTuningFrom(s);let palette=s.effect.spectrum_palette??"classic";
          for(const k of d.queued){const v=d.values.get(k);sent.set(k,v);if(k==="palette")palette=v as DJPalette;else Object.assign(tuning,{[k]:v});}
          if(palette==="custom"&&!knownDJColors(tuning.custom_colors))tuning.custom_colors=DJ_CUSTOM_DEFAULT.map(c=>[...c]);
          if(!knownDJTuning(tuning)||!knownDJPalette(palette)){this.clearDJDraft("Ungültige Farbshow-Einstellung; nicht gesendet.");return;}
          payload={op:"dj_spectrum_control",...common,palette:palette==="classic"?null:palette,tuning};
          checks=ack=>(ack.effect.spectrum_palette??"classic")===palette&&Object.entries(tuning).every(([k,v])=>this.sameDJValue(ack.effect[k as keyof Session["effect"]],v));
        }
        for(const k of sent.keys())d.queued.delete(k);
        const reply=await this.send(payload);
        if(this.djLiveEdit!==d)return;
        const ack=reply?this.djScope(d,reply):undefined;
        if(!ack||ack.revision<d.revision||ack.revision>d.revision+1||!checks(ack)){
          const stop=d.stopRequested;
          this.clearDJDraft("Live-Einstellung nicht bestätigt. Letzte bestätigte Werte angezeigt."+(stop?" Aktuellen Status für deinen Stopp prüfen …":""));
          if(stop)await this.djStopAfterUnknownEdit(d);
          return;
        }
        d.revision=ack.revision;
        for(const [k,v] of sent)if(!d.queued.has(k)&&this.sameDJValue(d.values.get(k),v))d.values.delete(k);
        this.djLiveMessage="Engine bestätigt · tatsächliches Licht nicht rückgemessen.";this.requestUpdate();
      }
    }finally{
      if(this.djLiveEdit===d){d.flight=false;if(!d.values.size&&!d.queued.size)this.djLiveEdit=undefined;this.requestUpdate();}
    }
  }
  private async djStopAfterUnknownEdit(d:DJLiveEdit){
    // The user explicitly requested Stop while an edit was in flight. Never
    // repeat that edit; fresh read-only state is required to send a distinct
    // Stop safely with the current exact revision. Concurrent UI actions win.
    const epoch=this.epoch,hass=this.hass;
    if(!hass||this.busy||!this.online||this.entry!==d.entry||this.view!=="audio")return;
    try{
      const state=await this.waitForCommand(hass.callWS<Snapshot>({type:"lightcadence/state",entry_id:d.entry}));
      const row=state.sessions.find(s=>s.id===d.session),latest=this.snapshot?.sessions.find(s=>s.id===d.session);
      if(epoch!==this.epoch||this.busy||!this.online||this.view!=="audio"||this.entry!==d.entry||state.instance_id!==d.instance||!row||row.effect.audio_source!==d.source||row.effect.kind!==d.kind||row.revision<d.revision||latest&&row.revision<latest.revision)return;
      this.accept(state);
      if(row.phase!=="running"){this.djLiveMessage="Wiedergabe bereits beendet oder in Wiederherstellung.";this.requestUpdate();return;}
      this.djLiveMessage="Stopp nach aktueller Statusprüfung angefordert.";this.requestUpdate();
      await this.send({op:"stop",instance_id:d.instance,session_id:d.session,revision:row.revision});
    }catch{if(epoch===this.epoch){this.djLiveMessage="Status nicht bestätigt. Stopp bitte erneut bewusst wählen.";this.requestUpdate();}}
  }
  private djBeatColorAction(instance:string,session:Session,hex:string,commit=true){
    if(!/^#[0-9a-f]{6}$/i.test(hex))return;
    this.stageDJEdit(instance,session,"color",this.fromHex(hex),commit);
  }
  private djVisualAction(instance:string,session:Session,key:keyof DJTuning|"palette",value:unknown,commit=true){
    this.stageDJEdit(instance,session,key,value,commit);
  }
  private musicSessionAction(instance:string,s:Session,action:"stop"|"master",value?:number){
    const state=this.snapshot,current=state?.sessions.find(row=>row.id===s.id),d=this.djLiveEdit;
    if(this.view!=="audio"||!this.online||state?.instance_id!==instance||!current||current.phase==="stopped"||
       !["audio_spectrum","audio_beat"].includes(current.effect.kind))return;
    if(action==="master"){this.stageDJEdit(instance,s,"brightness",value);return;}
    if(d?.flight&&d.session===s.id&&d.instance===instance){d.stopRequested=true;d.queued.clear();d.values.clear();this.djLiveMessage="Stopp folgt der laufenden Anfrage; keine weiteren Einstellungen werden gesendet.";this.requestUpdate();return;}
    if(this.busy||current.revision!==s.revision)return;
    this.clearDJDraft();void this.send({op:"stop",instance_id:instance,session_id:current.id,revision:current.revision});
  }
  private transportReason(category?:string|null):string {
    const labels:Record<string,string>={timeout:"Zeitüberschreitung",connection_lost:"Verbindung verloren",native_quota_rejected:"Gerätelimit erreicht",local_budget_exhausted:"Lokales Sendelimit erreicht",rejected_or_uncorrelated:"Geräteantwort nicht bestätigt",write_not_acknowledged:"Sendebestätigung fehlt",invalid_response:"Ungültige Geräteantwort",identity_or_capability_mismatch:"Geräteidentität oder Funktionen geändert",external_state_changed:"Lichtzustand außerhalb der Show geändert",tuya_write_uncertain:"Tuya-Befehl nicht bestätigt",tuya_write_retcode:"Tuya-Befehl abgelehnt",tuya_write_ack:"Tuya-Bestätigung fehlt",tuya_write_io:"Tuya-Verbindung gestört",tuya_transport_unavailable:"Tuya-Verbindung nicht verfügbar",tuya_state_unavailable:"Tuya-Lichtzustand nicht prüfbar",tuya_readback_unconfirmed:"Tuya-Lichtzustand unbestätigt",unsupported_or_external_mode:"Anderer Gerätemodus aktiv",readback_unconfirmed:"Lichtzustand unbestätigt"};
    return typeof category==="string"&&Object.prototype.hasOwnProperty.call(labels,category)?labels[category]:"Übertragung nicht bestätigt";
  }
  private transportRecoveryText(m?:TransportMetrics):string {
    if(m?.recovery_pending===true||m?.recovery_checking===true){
      const wait=m.recovery_wait_seconds,reason=this.transportReason(m.last_error_category);
      return reason+" · "+(m.recovery_checking!==true&&typeof wait==="number"&&Number.isFinite(wait)&&wait>0?"Automatische Verbindungsprüfung in "+Math.ceil(wait)+" s":"Verbindung wird automatisch geprüft");
    }
    return "Ausgabe gesperrt · "+this.transportReason(m?.last_error_category);
  }
  private renderMusicLive(sources:AudioSource[]){
    const instance=this.snapshot?.instance_id;
    const sessions=this.snapshot?.sessions.filter(s=>s.phase!=="stopped"&&["audio_spectrum","audio_beat"].includes(s.effect.kind))??[];
    if(!instance||!sessions.length)return nothing;
    return html`<section class="music-live" aria-label="Laufende Musikshows"><h3>Jetzt läuft</h3>${sessions.map(s=>{
      const source=sources.find(a=>a.id===s.effect.audio_source),edit=this.djLiveEdit,sameFlight=edit?.flight&&edit.session===s.id;
      if(s.phase==="stopping"){
        const progress=s.stop_progress,done=progress?.confirmed_devices.length??0,total=s.devices.length;
        return html`<article><h4>Show beendet · Wiederherstellung ${progress?done+"/"+total:"wird geprüft"}</h4>
          ${progress?.pending_devices.length?html`<p role="status">Offen: ${progress.pending_devices.map(id=>this.name(id)).join(", ")}</p>`:nothing}
          <button class="primary" ?disabled=${!this.online||this.busy||!!progress?.in_progress} @click=${()=>this.musicSessionAction(instance,s,"stop")}>${progress?.in_progress?"Wiederherstellung läuft …":"Wiederherstellung prüfen"}</button></article>`;
      }
      const blocked=s.dj_blocked_devices??[],ready=this.online&&(!this.busy||sameFlight)&&s.phase==="running"&&!!s.mix&&blocked.length<s.devices.length&&!edit?.stopRequested;
      const tuning=this.djDisplayedTuning(s),palette=this.djDisplayed(s,"palette"),color=this.djDisplayed(s,"color"),brightness=this.djDisplayed(s,"brightness") as number;
      const canTune=s.effect.kind==="audio_spectrum"&&knownDJTuning(tuning)&&knownDJPalette(palette);
      return html`<article class="dj-live-card"><div class="dj-live-heading"><h4>${s.zone_id}</h4><button class="primary" ?disabled=${!this.online||(this.busy&&!sameFlight)||!!edit?.stopRequested} @click=${()=>this.musicSessionAction(instance,s,"stop")}>${edit?.stopRequested?"Stopp angefordert":"Musiklicht stoppen"}</button></div>
        <p class="dj-live-source" role="status"><strong>${source?.name??"Musikquelle"}</strong><span>${source?.status==="live"?this.djSignal(source)+" · "+(source.bpm??"Tempo offen")+(source.bpm?" BPM":""):"Signal fehlt · Ersatzlicht"}</span></p>
        ${blocked.length?html`<div role="status" aria-label="Lampenstatus"><p>${blocked.length}/${s.devices.length} Ausgaben vorübergehend oder dauerhaft gesperrt. ${blocked.length<s.devices.length?"Die übrigen Ausgaben laufen unabhängig weiter.":blocked.some(id=>this.snapshot?.transport_metrics?.[id]?.recovery_pending||this.snapshot?.transport_metrics?.[id]?.recovery_checking)?"Automatische Verbindungsprüfung läuft; du kannst die Show jederzeit stoppen.":"Keine gesicherte Ausgabe verfügbar. Musiklicht stoppen."}</p><ul>${blocked.map(id=>html`<li><strong>${this.name(id)}</strong>: ${this.transportRecoveryText(this.snapshot?.transport_metrics?.[id])}</li>`)}</ul></div>`:nothing}
        ${this.djLiveMessage?html`<p role="status">${this.djLiveMessage}</p>`:nothing}
        <div class="dj-live-controls">${s.mix?html`<label class="music-level dj-brightness">Helligkeit (absolute Obergrenze) <input aria-label=${"Live-Intensität: "+s.zone_id} type="range" min="0" max="100" step="1" .value=${live(String(Math.round(brightness*100)))} ?disabled=${!ready} @input=${(e:Event)=>this.stageDJEdit(instance,s,"brightness",(e.target as HTMLInputElement).valueAsNumber/100,false)} @change=${(e:Event)=>this.musicSessionAction(instance,s,"master",(e.target as HTMLInputElement).valueAsNumber/100)}><output>${Math.round(brightness*100)}%</output></label>`:nothing}
        ${s.effect.kind==="audio_beat"&&this.validDJBeatColor(color)?html`<label class="dj-palette">Aktive Beat-Akzentfarbe <input aria-label="Aktive Beat-Akzentfarbe" type="color" .value=${live(this.layerHex(color))} ?disabled=${!ready} @input=${(e:Event)=>this.djBeatColorAction(instance,s,(e.target as HTMLInputElement).value,false)} @change=${(e:Event)=>this.djBeatColorAction(instance,s,(e.target as HTMLInputElement).value)}></label>`:nothing}
        ${canTune?html`${this.renderAutoDJControl(tuning,!ready,value=>this.djVisualAction(instance,s,"variation_seconds",value),s)}
          <label class="dj-palette">${tuning.variation_seconds?"Manueller Farbstil (gespeichert)":"Aktiver Farbstil"} <select aria-label=${tuning.variation_seconds?"Gespeicherter manueller DJ-Farbstil":"Aktiver DJ-Farbstil"} .value=${live(palette as DJPalette)} ?disabled=${!ready||!!tuning.variation_seconds}
          @change=${(e:Event)=>{const v=(e.target as HTMLSelectElement).value;if(!tuning.variation_seconds&&knownDJPalette(v))this.djVisualAction(instance,s,"palette",v);}}>${Object.entries(DJ_PALETTES).map(([key,title])=>html`<option value=${key} .selected=${key===palette}>${title}</option>`)}</select></label>${this.renderDJTuning(tuning,!ready,(key,value,commit)=>this.djVisualAction(instance,s,key,value,commit),palette as DJPalette,true,()=>this.djDisplayedTuning(s).custom_colors??DJ_CUSTOM_DEFAULT)}`:nothing}</div><small>100% ist die Obergrenze der Show, nicht dauerhaft volle Helligkeit.</small>
        ${s.dj_members_editable!==true?html`<p>${s.devices.length} Teilnehmer</p>`:nothing}
        ${this.renderDjMembers(instance,s,source)}
      </article>`;})}</section>`;
  }
  private readonly readDJMeter=(entry:string)=>this.hass!.callWS<{schema_version:1;instance_id:string;audio_sources:AudioSource[]}>({type:"lightcadence/audio_meter",entry_id:entry});
  private renderPrimaryAudio(sources:AudioSource[]){
    const locked=!this.online||this.busy||!!this.pendingStart||!!this.snapshot?.recovery_journal_fault;
    const running=this.snapshot?.sessions.filter(row=>row.phase!=="stopped"&&["audio_spectrum","audio_beat"].includes(row.effect.kind))??[];
    const idleSources=sources.filter(source=>!running.some(row=>row.effect.audio_source===source.id));
    return html`<section ?hidden=${!this.visible("audio")} aria-labelledby="audio"><h2 id="audio" tabindex="-1">Musikreaktives Licht</h2>
      ${this.snapshot?.audio_meter===true?html`<lightcadence-dj-meter .instance=${this.snapshot.instance_id} .entry=${this.entry??""} .reader=${this.readDJMeter} .sources=${sources} .active=${this.view==="audio"&&this.online}></lightcadence-dj-meter>`:nothing}
      ${this.renderMusicLive(sources)}${this.renderCapture()}${this.renderMusicQuickPending()}<button ?disabled=${this.busy} @click=${()=>this.refresh(true)}>Audioquellen aktualisieren</button>

      ${!this.online?html`<p role="status">Verbindung zur Engine fehlt. Die angezeigten Quellen sind zuletzt bekannte Werte.</p>`:nothing}
      ${idleSources.length?idleSources.map(s=>html`<article>${s.kind==="ha_line_input"&&this.captureStatus?.source_id===s.id?nothing:html`<h3>${s.name}</h3>`}<p role="status">${this.audioStatus(s)} · ${s.kind==="browser_file"?"Digitale Musikdatei":s.kind==="ha_line_input"?"DJ-Line-In":s.kind==="pulse_monitor"?"Digitales Audiosignal":s.kind==="pulse_microphone"?"Mikrofon":"Lokales Audiosignal"}</p>
        ${this.snapshot?.audio_meter===true?nothing:s.status==="live"?html`<p><strong>${this.djSignal(s)}</strong> · Pegel: ${this.djLevel(s)} · Tempo: ${s.bpm??"Wird ermittelt"} ${s.bpm?"BPM":""} · Beats: ${s.beat_count}</p>${(s.response_bands??s.bands)?.map((v,i)=>html`<label title=${s.response_bands?"Lichtreaktion · Rohpegel "+(s.bands?.[i]?Math.round(20*Math.log10(s.bands[i]))+" dBFS":"−∞ dBFS"):"Gemessener Band-RMS"}>${["Bass","Mitten","Höhen"][i]} <meter min="0" max="1" .value=${v}>${Math.round(v*100)}%</meter></label>`)}`:html`<p>Prüfe, ob die ausgewählte Audioquelle Musik überträgt. Bei Signalverlust laufen bestehende Shows mit dem vorgesehenen Ersatzlicht weiter.</p>`}
        ${s.status==="live"?this.renderMusicZoneStarts(s):nothing}
        <details><summary>Eigene Musikshow gestalten</summary><button ?disabled=${locked||s.status!=="live"} @click=${()=>this.chooseMusicSource(s.id)}>Erweiterte Show gestalten: ${s.name}</button></details>
        <details><summary>Technische Signaldetails</summary><p>${s.clock_mapping==="local_read_monotonic"?"Lokaler Lesezeitpunkt":"Ankunftszeit an der Engine"} · ${s.beat_count} erkannte Impulse${s.read_to_engine_seconds!=null?` · Eingangslatenz ${Math.round(s.read_to_engine_seconds*1000)} ms`:""}${s.transport_jitter_seconds!=null?` · Transport-Jitter ${Math.round(s.transport_jitter_seconds*1000)} ms`:""}</p></details></article>`):!sources.length?html`<p role="status">Noch keine Musikquelle verbunden.</p><p>DJ-Eingang oben starten oder den vorhandenen R24-Line-In-Adapter verwenden. Keine automatische Aufnahme.</p>`:nothing}
      <details class="music-file" ?open=${sources.some(a=>a.kind==="browser_file")||(!running.length&&!sources.some(a=>a.status==="live"))}><summary>Musikdatei vom Browser abspielen</summary>      <lightcadence-local-audio .instance=${this.snapshot?.instance_id??""} .entry=${this.knownPrimaryAudioEntry??""} .available=${this.online&&!!this.entry&&!!this.knownPrimaryAudioEntry} .statusUnavailable=${!this.online&&!!this.knownPrimaryAudioEntry} .sender=${this.hass&&this.entry?((hass,entry)=>(payload:Record<string,unknown>)=>hass.callWS<Record<string,unknown>>({type:"lightcadence/browser_audio",entry_id:entry,payload}))(this.hass,this.entry):undefined} @audio-source-changed=${()=>this.refresh()}></lightcadence-local-audio>
      </details><details><summary>Weitere Audioquellen</summary><p>Multiroom: noch keine verifizierte reale PCM-Quelle verbunden. Keine simulierte Analyse.</p></details>
    </section>`;
  }
  private needsAudio(){return (["audio_spectrum","audio_beat"].includes(this.effect))||(this.effect==="layered"&&this.layers.some(l=>(["audio_spectrum","audio_beat"].includes(l.effect.kind))))||(this.effect==="timeline"&&this.tracks.some(t=>t.clips.some(c=>(["audio_spectrum","audio_beat"].includes(c.layer.effect.kind)))));}
  private validKelvin(k:number|undefined){return k!==undefined&&Number.isInteger(k)&&k>=1700&&k<=6500;}
  private validWhite(){return this.effect!=="white"||this.validKelvin(this.effectKelvin);}
  private validTimeline(){const duration=this.tracks.reduce((d,t)=>t.clips.reduce((n,c)=>Math.max(n,c.start+c.duration),d),0);return validTiming(this.timing,duration)&&this.validTargetMasks(this.chosen)&&this.tracks.some(t=>t.clips.length>0)&&this.tracks.every(t=>t.name.trim()&&t.clips.every(c=>(c.layer.effect.kind!=="white"||this.validKelvin(c.layer.effect.kelvin))&&[c.start,c.duration,c.fade_in,c.fade_out,c.layer.opacity,c.layer.effect.period_seconds,c.layer.effect.brightness,c.layer.effect.width].every(Number.isFinite)&&c.start>=0&&c.duration>0&&Number.isFinite(c.start+c.duration)&&c.start+c.duration>c.start&&c.fade_in>=0&&c.fade_out>=0&&c.fade_in+c.fade_out<=c.duration&&c.layer.opacity>=0&&c.layer.opacity<=1&&c.layer.effect.period_seconds>0&&c.layer.effect.brightness>=0&&c.layer.effect.brightness<=1&&c.layer.effect.width>0&&c.layer.effect.width<=1&&c.keyframes.every((k,i)=>Number.isFinite(k.time)&&Number.isFinite(k.value)&&k.time>=0&&k.time<=c.duration&&k.value>=0&&k.value<=1&&(i===0||k.time>c.keyframes[i-1].time))));}
  private validLayers(){return this.validTargetMasks(this.chosen)&&this.layers.length>0&&this.layers.every(l=>(l.effect.kind!=="white"||this.validKelvin(l.effect.kelvin))&&Number.isFinite(l.opacity)&&l.opacity>=0&&l.opacity<=1&&Number.isFinite(l.effect.period_seconds)&&l.effect.period_seconds>0&&Number.isFinite(l.effect.brightness)&&l.effect.brightness>=0&&l.effect.brightness<=1&&Number.isFinite(l.effect.width)&&l.effect.width>0&&l.effect.width<=1);}
  private validTargetMasks(devices:string[]){
    const groups=this.effect==="layered"?this.layers:this.effect==="timeline"?this.tracks:[];
    if(!groups.length)return true;
    const covered=new Set<string>();
    for(const g of groups){const mask=g.devices;
      if(mask!==undefined&&(!mask.length||new Set(mask).size!==mask.length||mask.some(d=>!devices.includes(d))))return false;
      if(!("clips" in g)||g.clips.length)for(const id of mask??devices)covered.add(id);
    }
    return devices.every(d=>covered.has(d));
  }
  private addLayer(){this.layers=[...this.layers,{effect:{kind:"static",period_seconds:4,brightness:.5,color:[1,1,1],width:.25},opacity:1,blend:"over"}];}
  private setLayer(index:number,patch:Partial<Layer>){this.layers=this.layers.map((l,i)=>i===index?{...l,...patch}:l);}
  private setLeaf(index:number,patch:Partial<LeafEffect>){const effect={...this.layers[index].effect,...patch};if(effect.kind==="white"){effect.color=[1,1,1];effect.kelvin??=3000;}else delete effect.kelvin;this.setLayer(index,{effect});}
  private moveLayer(index:number,delta:number){const next=[...this.layers];const dest=index+delta;if(dest<0||dest>=next.length)return;[next[index],next[dest]]=[next[dest],next[index]];this.layers=next;}
  private layerHex(rgb:number[]){return "#"+rgb.map(v=>Math.round(255*(v<=.0031308?12.92*v:1.055*Math.pow(v,1/2.4)-.055)).toString(16).padStart(2,"0")).join("");}
  private fromHex(hex:string){return [1,3,5].map(i=>{const v=parseInt(hex.slice(i,i+2),16)/255;return v<=.04045?v/12.92:Math.pow((v+.055)/1.055,2.4);});}
  // Selection-local identity and known target basis. Never carry targets across a rebound
  // or replacement engine, and never turn a slider gesture into an implicit show takeover.
  private manualBinding?:{device:string;entity:string;instance:string};
  // Keep uncertain requests per device while the current editor owns only one
  // request slot. No request is discarded, replayed or reassigned on selection.
  // Keep the command's original binding even when the editor moves to another lamp.
  private directContexts=new WeakMap<Manual,{entry:string;entity:string;observation:string;changed:boolean}>();
  private flights=new Map<string,Manual>();
  private manualStarts=new Map<string,number>();
  private recentManual=new Map<string,{request:Manual;power:boolean;target?:{mode:"rgb"|"ct";color:string;kelvin:number;brightness:number}}>();
  private directBinding(p:Manual){
    const c=this.directContexts.get(p);
    return !!c&&this.entry===c.entry&&this.snapshot?.instance_id===p.instance_id&&
      !!this.snapshot.enrolled_devices?.includes(p.device_id)&&
      this.controlLights.some(l=>l.id===p.device_id&&l.available&&l.entity_id===c.entity);
  }
  private currentObservation(p:Manual){
    const c=this.directContexts.get(p);
    const l=this.controlLights.find(l=>l.id===p.device_id);
    if(!c)return false;
    if(!this.directBinding(p)){c.changed=true;return false;}
    if(JSON.stringify(l?.observation??null)!==c.observation||
       this.snapshot?.sessions.some(s=>s.phase!=="stopped"&&s.devices.includes(p.device_id)))c.changed=true;
    return !c.changed;
  }
  private invalidateManualCache(){
    for(const [id,r] of this.recentManual){
      const latest=this.snapshot?.manual_receipts?.[id];
      if(!this.currentObservation(r.request)||(latest&&latest.request_id!==r.request.request_id)){
        this.recentManual.delete(id);
        if(this.manualDevice===id){this.manualObservation="";this.manualKnownTarget=undefined;this.manualObservedPower=undefined;}
      }
    }
    const pending=this.pendingManual;
    if(pending)this.currentObservation(pending);
    for(const r of this.parkedManual.values())this.currentObservation(r.request);
    for(const id of this.manualStarts.keys())if(!this.controlLights.some(l=>l.id===id))this.manualStarts.delete(id);
  }
  private settleDirect(p:Manual,o?:ManualObservation){
    const id=p.device_id,selected=this.pendingManual===p;
    if(!this.directBinding(p)||(!selected&&this.parkedManual.get(id)?.request!==p)||!this.validManualReadback(p,o))return false;
    if(selected){this.pendingManual=undefined;this.pendingManualEntity=undefined;this.manualDiscard=false;}
    else this.parkedManual.delete(id);
    // A receipt proves a past operation. Never relabel a newer HA sample as that target.
    if(!this.currentObservation(p)){
      this.recentManual.delete(id);
      if(this.manualDevice===id){this.cancelManualStream();this.manualObservation="";this.manualKnownTarget=undefined;this.manualObservedPower=undefined;}
      return true;
    }
    let target=this.recentManual.get(id)?.target;
    if(p.op==="manual_set"){
      const t=p.state;
      target={mode:"kelvin" in t?"ct":"rgb",kelvin:"kelvin" in t?t.kelvin:4000,
        color:"rgb" in t?"#"+t.rgb.map(v=>v.toString(16).padStart(2,"0")).join(""):"#ffffff",brightness:t.brightness_pct};
    }else if(p.op==="manual_brightness"&&o){
      const t=o.state.target;
      target={mode:o.state.kelvin!=null?"ct":"rgb",kelvin:o.state.kelvin??4000,
        color:this.layerHex([t.red,t.green,t.blue]),brightness:p.brightness_pct};
    }
    const power=p.op!=="manual_off";
    this.recentManual.set(id,{request:p,power,target});
    if(selected&&this.manualDevice===id&&this.manualSelectionMatches){
      this.manualObservedPower=power;this.manualObservation=this.manualObservationKey;
      if(target){
        this.manualBasis=target.mode;this.manualKnownTarget=target;
        if(!this.manualStream?.next){
          this.manualMode=target.mode;this.manualColor=target.color;this.manualKelvin=target.kelvin;this.manualBrightness=target.brightness;
        }
      }
    }
    return true;
  }
  private async sendDirect(p:Manual,recheck=false){
    const id=p.device_id,l=this.controlLights.find(row=>row.id===id);
    if(!this.hass||!this.entry||!l||this.flights.has(id)||this.pendingManual!==p||!this.manualScopeReady||!this.manualSelectionMatches||this.manualDevice!==id)return;
    if(!this.directContexts.has(p))this.directContexts.set(p,{entry:this.entry,entity:l.entity_id,observation:this.manualObservationKey,changed:false});
    if(!this.directBinding(p)||this.snapshot?.sessions.some(s=>s.phase!=="stopped"&&s.devices.includes(id)))return;
    this.flights.set(id,p);this.status="Anfrage wird bearbeitet …";this.requestUpdate();
    const epoch=this.epoch;
    const priorReceipt=this.snapshot?.manual_receipts?.[id];
    const visible=()=>this.pendingManual===p&&this.epoch===epoch&&!this.busy;
    try{
      // Only a matching receipt is consumed. The shared snapshot belongs to refresh().
      const state=await this.waitForCommand(this.hass.callWS<Snapshot>({
        type:this.commandRoute,entry_id:this.entry,
        payload:{...p,expected_entity_id:l.entity_id,require_unleased:true,...(recheck?{recheck_only:true}:{})}
      }));
      if(this.flights.get(id)!==p||!this.isConnected||!this.online)return;
      const active=this.snapshot?.manual_receipts?.[id];
      if(active&&active.request_id!==p.request_id&&active!==priorReceipt&&
         active.request_id!==priorReceipt?.request_id){
        const context=this.directContexts.get(p);if(context)context.changed=true;
      }
      if(!this.directBinding(p)||state.instance_id!==p.instance_id||state.schema_version!==1||
         state.output_mode!=="physical_candidate"||state.physical_output_enabled!==true||state.hardware_qualified!==false||
         !state.enrolled_devices?.includes(id)||state.simulation_only===true)throw new Error("manual binding changed");
      const row=state.manual_receipts?.[id],show=visible();
      if(recheck){
        const result=state.manual_recheck;
        if(!result||result.request_id!==p.request_id||result.device_id!==id||
           typeof result.matches!=="boolean"||!this.resolveManualRecheck(p,result.observation,show))
          throw new Error("manual readback mismatch");
        if(show)this.status=result.matches?"Aktueller Lichtzustand entspricht der Einstellung.":"Aktueller Lichtzustand gelesen. Du kannst direkt weiter einstellen.";
        return state;
      }
      if(state.manual_result==="confirmed"){
        if(state.manual_receipts&&(!row||row.op!==p.op||row.request_id!==p.request_id||row.outcome!=="confirmed"||
           !this.validManualReadback(p,row.observation)))throw new Error("manual receipt mismatch");
        if(!this.settleDirect(p,state.manual_observation))throw new Error("manual readback mismatch");
      }
      if(show)this.status=this.directContexts.get(p)?.changed&&state.manual_result==="confirmed"
        ?"Frühere Änderung bestätigt. Der zwischenzeitlich geänderte Zustand hat Vorrang."
        :this.commandStatus(p,state);
      return state;
    }catch(error){
      if(visible())this.status=explain(error,this.focused);
    }finally{
      if(this.flights.get(id)===p){
        this.flights.delete(id);this.requestUpdate();
        if(this.isConnected){this.reconcileManualObservation();void this.refresh();}
      }
    }
  }

  // A fresh read settles the UI's uncertainty, even when the previous
  // requested target was not reached. It does not assert past delivery.
  private resolveManualRecheck(p:Manual,o:ManualObservation,show:boolean){
    const t=o?.state?.target;
    if(!this.directBinding(p)||o?.device_id!==p.device_id||typeof o.state.power!=="boolean"||
       !t||![t.red,t.green,t.blue,t.brightness].every(v=>Number.isFinite(v)&&v>=0&&v<=1)||
       (o.state.kelvin!=null&&(!Number.isInteger(o.state.kelvin)||o.state.kelvin<1700||o.state.kelvin>6500)))return false;
    const selected=this.pendingManual===p;
    const parked=this.parkedManual.get(p.device_id)?.request===p;
    if(!selected&&!parked)return false;
    if(selected){this.pendingManual=undefined;this.pendingManualEntity=undefined;this.manualDiscard=false;}
    else this.parkedManual.delete(p.device_id);
    this.recentManual.delete(p.device_id);
    // Never update a different selected lamp or trust a changed binding.
    if(selected&&show&&this.manualDevice===p.device_id){
      this.cancelManualStream();
      if(!this.currentObservation(p)){this.selectManual(p.device_id);return true;}
      const target={mode:(o.state.kelvin!=null?"ct":"rgb") as "ct"|"rgb",
        kelvin:o.state.kelvin??4000,color:this.layerHex([t.red,t.green,t.blue]),
        brightness:Math.max(1,Math.round(t.brightness*100))};
      this.manualObservedPower=o.state.power;this.manualObservation=this.manualObservationKey;
      this.manualBasis=target.mode;this.manualKnownTarget=target;
      this.manualMode=target.mode;this.manualColor=target.color;this.manualKelvin=target.kelvin;this.manualBrightness=target.brightness;
      this.recentManual.set(p.device_id,{request:p,power:o.state.power,target});
    }
    return true;
  }
  private retryManualReadback(p:Manual){
    if(this.pendingManual!==p||!this.manualRetryReady||!this.online||this.busy)return;
    const context=this.directContexts.get(p);
    if(!context)return; // Only the direct protocol guarantees read-only retry.
    context.observation=this.manualObservationKey;context.changed=false;
    this.cancelManualStream();void this.sendDirect(p,true);
  }
  private discardDirectManual(p:Manual){
    if(this.pendingManual!==p||!this.directContexts.has(p)||this.busy||this.flights.has(p.device_id))return;
    this.pendingManual=undefined;this.pendingManualEntity=undefined;this.manualDiscard=false;
    this.recentManual.delete(p.device_id);this.cancelManualStream();this.selectManual(this.manualDevice);
    this.status="Anfrage verworfen. Licht unverändert.";
  }
  private renderDirectManualResolution(){
    const p=this.pendingManual;
    if(!p||!this.directContexts.has(p)||this.flights.has(p.device_id))return nothing;
    return html`<article class="manual-resolution" role="status"><strong>Lichtzustand nicht bestätigt</strong>
      <p>${this.name(p.device_id)}: Lichtzustand neu lesen oder die offene Änderung verwerfen. Beides sendet keinen Lichtbefehl.</p>
      ${p.instance_id!==this.snapshot?.instance_id?html`<p>Die Anfrage gehört zu einer früheren Engine. Sie kann nur verworfen werden.</p>`:nothing}
      <div class="manual-resolution-actions"><button ?disabled=${!this.online||this.busy||!this.manualRetryReady} @click=${()=>this.retryManualReadback(p)}>Lichtzustand neu lesen</button>
      <button ?disabled=${this.busy} @click=${()=>this.discardDirectManual(p)}>Anfrage verwerfen</button></div></article>`;
  }
  private parkedManual=new Map<string,{request:Manual;entity?:string}>();
  private pendingManualEntity?:string;
  private get hasOutstandingManual(){return !!this.pendingManual||this.parkedManual.size>0;}
  private manualPendingFor(id:string){return this.pendingManual?.device_id===id||this.parkedManual.has(id);}
  private get manualRetryReady(){const p=this.pendingManual;return !!p&&!this.flights.has(p.device_id)&&(!this.directContexts.has(p)||this.directBinding(p)&&!this.snapshot?.sessions.some(s=>s.phase!=="stopped"&&s.devices.includes(p.device_id)))&&p.instance_id===this.snapshot?.instance_id&&!!this.pendingManualEntity&&this.controlLights.some(l=>l.id===p.device_id&&l.entity_id===this.pendingManualEntity&&l.available);}
  private validManualReadback(payload:Manual,o?:ManualObservation){
    if(payload.op!=="manual_brightness")return true;
    const t=o?.state?.target;
    return o?.device_id===payload.device_id&&o.state.power===true&&!!t&&[t.red,t.green,t.blue,t.brightness].every(v=>typeof v==="number"&&Number.isFinite(v)&&v>=0&&v<=1)&&Math.round(t.brightness*100)===payload.brightness_pct;
  }
  private confirmManual(payload:Manual,observation?:ManualObservation){
    if(this.pendingManual?.request_id!==payload.request_id)return;
    this.pendingManual=undefined;this.pendingManualEntity=undefined;this.manualDiscard=false;
    if(payload.device_id!==this.manualDevice||!this.manualSelectionMatches)return;
    this.manualObservedPower=payload.op!=="manual_off";this.manualObservation=this.manualObservationKey;
    if(payload.op==="manual_set"){
      const target=payload.state;
      this.manualBasis="kelvin" in target?"ct":"rgb";
      this.manualKnownTarget={mode:this.manualBasis,color:"rgb" in target?"#"+target.rgb.map(v=>v.toString(16).padStart(2,"0")).join(""):this.manualColor,kelvin:"kelvin" in target?target.kelvin:this.manualKelvin,brightness:target.brightness_pct};
    }else if(payload.op==="manual_brightness"&&observation){
      const o=observation.state,t=o.target;
      this.manualBasis=o.kelvin!=null?"ct":"rgb";
      this.manualKnownTarget={mode:this.manualBasis,color:this.layerHex([t.red,t.green,t.blue]),kelvin:o.kelvin??this.manualKelvin,brightness:payload.brightness_pct};
    }
  }
  private reconcileManualReceipts(){
    const s=this.snapshot,receipts=s?.manual_receipts;
    if(!s||!receipts||!this.online||this.busy||!this.hasOutstandingManual)return;
    const confirmed=(p:Manual,entity?:string)=>{
      const row=receipts[p.device_id];
      return !this.flights.has(p.device_id)&&p.instance_id===s.instance_id&&!!entity&&this.controlLights.some(l=>l.id===p.device_id&&l.entity_id===entity&&l.available)&&
        row?.request_id===p.request_id&&row.op===p.op&&row.outcome==="confirmed"&&this.validManualReadback(p,row.observation);
    };
    let settled=0;
    for(const [id,entry] of this.parkedManual){
      if(confirmed(entry.request,entry.entity)){if(this.directContexts.has(entry.request)){if(this.settleDirect(entry.request,receipts[id].observation))settled++;}else{this.parkedManual.delete(id);settled++;}}
    }
    const p=this.pendingManual;
    if(p&&confirmed(p,this.pendingManualEntity)){if(this.directContexts.has(p)){if(this.settleDirect(p,receipts[p.device_id].observation))settled++;}else{this.confirmManual(p,receipts[p.device_id].observation);settled++;}}
    if(settled){
      this.status=this.ui("Gerätezustand durch Rücklesen bestätigt (verspätete Antwort abgeglichen, keine optische Bestätigung).","Manual state readback confirmed by later receipt (not optical confirmation).");
      this.requestUpdate();
    }
  }
  private reviewOutstandingManual(id?:string){
    const target=id??this.pendingManual?.device_id??this.parkedManual.keys().next().value;
    if(this.busy||!target)return;
    this.selectManual(target);this.jump("manual");
  }
  private manualStream?:{view:"manual"|"home";device:string;entity:string;instance:string;observation:string;entry:string;active:ManualTarget;next?:ManualTarget};
  private get manualStreamMatches(){
    const stream=this.manualStream,b=this.manualBinding;
    return !!stream&&!!b&&this.isConnected&&this.view===stream.view&&stream.entry===this.entry&&stream.device===b.device&&stream.entity===b.entity&&stream.instance===b.instance&&stream.observation===this.manualObservationKey&&this.manualSelectionMatches;
  }
  private get manualStreamSending(){return this.manualStreamMatches&&(this.busy||this.flights.has(this.manualDevice))&&this.pendingManual===this.manualStream?.active;}
  private cancelManualStream(){this.manualStream=undefined;this.requestUpdate();}
  private sameManualTarget(a:ManualTarget,b:ManualTarget){
    return a.device_id===b.device_id&&a.instance_id===b.instance_id&&(a.op==="manual_set"&&b.op==="manual_set"?JSON.stringify(a.state)===JSON.stringify(b.state):a.op==="manual_brightness"&&b.op==="manual_brightness"&&a.brightness_pct===b.brightness_pct);
  }
  private get manualInputReady(){return this.manualDirectReady||this.manualStreamSending&&this.manualScopeReady&&!this.snapshot?.sessions.some(r=>r.phase!=="stopped"&&r.devices.includes(this.manualDevice));}
  // Leased lights may stage a target for explicit takeover, but stale or
  // rebound observations must never masquerade as usable direct controls.
  private get manualEditorReady(){return this.manualInputReady||this.manualCanSet&&this.manualObservation===this.manualObservationKey&&!!this.snapshot?.sessions.some(r=>r.phase!=="stopped"&&r.devices.includes(this.manualDevice));}
  private reconcileManualObservation(){
    if(!this.primaryWorkspace||this.view!=="manual"||!this.manualScopeReady||this.busy||this.pendingManual||this.manualObservation===this.manualObservationKey)return;
    // Do not replay a queued target across a changed observation. Adopt the
    // new cached state only for the same selected physical binding, without I/O.
    const hadQueued=!!this.manualStream?.next;
    this.selectManual(this.manualDevice);
    if(hadQueued)this.status="Lichtzustand hat sich geändert. Der vorgemerkte Reglerwert wurde nicht gesendet. Du kannst direkt weiter einstellen.";
  }
  private async drainManualStream(stream:NonNullable<typeof this.manualStream>){
    const epoch=this.epoch;
    const ready=()=>this.manualStream===stream&&this.epoch===epoch&&this.manualStreamMatches&&this.manualDirectReady;
    try{
      while(ready()){
        // Enforce the interval across short, separately acknowledged gestures too.
        const remaining=()=>200-(performance.now()-(this.manualStarts.get(stream.device)??-Infinity));
        while(remaining()>0){
          await new Promise<void>(resolve=>window.setTimeout(resolve,Math.ceil(remaining())));
          if(!ready())return;
        }
        if(stream.next){stream.active=stream.next;stream.next=undefined;}
        const sent=stream.active;
        this.manualDiscard=false;this.pendingManual=sent;
        this.manualStarts.set(stream.device,performance.now());
        const response=await this.send(sent);
        if(response?.manual_result!=="confirmed"||!ready()||!stream.next||this.sameManualTarget(sent,stream.next))return;
        stream.active=stream.next;stream.next=undefined;
      }
    }finally{if(this.manualStream===stream){this.cancelManualStream();this.reconcileManualObservation();}}
  }
  private manualBasis?:"rgb"|"ct";
  private manualKnownTarget?:{mode:"rgb"|"ct";color:string;kelvin:number;brightness:number};
  private rememberManualTarget(){
    if(!this.manualBasis)return;
    this.manualKnownTarget={mode:this.manualBasis,color:this.manualColor,kelvin:this.manualKelvin,brightness:this.manualBrightness};
  }
  private manualObservation="";
  private manualObservedPower?:boolean;
  private get manualObservationKey(){
    const l=this.controlLights.find(row=>row.id===this.manualDevice);
    return JSON.stringify(l?.observation??null);
  }
  // HSV wheel uses the same RGB target as the native picker; no extra transport.
  private hueSat(hex:string){
    const [r,g,b]=[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255);
    const max=Math.max(r,g,b),min=Math.min(r,g,b),delta=max-min;
    const hue=delta===0?0:60*(max===r?((g-b)/delta+6)%6:max===g?(b-r)/delta+2:(r-g)/delta+4);
    return {hue,sat:max===0?0:delta/max};
  }
  private wheelHex(hue:number,sat:number){
    const h=((hue%360)+360)%360/60,s=Math.max(0,Math.min(1,sat)),x=s*(1-Math.abs(h%2-1));
    const parts=[[s,x,0],[x,s,0],[0,s,x],[0,x,s],[x,0,s],[s,0,x]][Math.floor(h)];
    return "#"+parts.map(v=>Math.round((1-s+v)*255).toString(16).padStart(2,"0")).join("");
  }
  private wheelPointer(e:PointerEvent,change:(h:number,s:number)=>void){const r=(e.currentTarget as HTMLElement).getBoundingClientRect(),x=(e.clientX-r.left-r.width/2)/(r.width/2),y=(e.clientY-r.top-r.height/2)/(r.height/2);change(Math.atan2(x,-y)*180/Math.PI,Math.min(1,Math.hypot(x,y)));}
  private renderColourWheel(hex:string,disabled:boolean,apply:(hex:string)=>void,prefix="",continuous=false){
    const wheel=this.hueSat(hex);
    const change=(h:number,s:number)=>{if(!disabled&&Number.isFinite(h)&&Number.isFinite(s))apply(this.wheelHex(h,s));};
    return html`<div class="manual-wheel-layout">
      <div class="manual-wheel" aria-hidden="true" data-disabled=${String(disabled)} @pointerdown=${(e:PointerEvent)=>{if(!continuous||disabled||e.button!==0)return;const el=e.currentTarget as HTMLElement;el.setPointerCapture(e.pointerId);this.wheelPointer(e,change);}} @pointermove=${(e:PointerEvent)=>{if(continuous&&!disabled&&(e.currentTarget as HTMLElement).hasPointerCapture(e.pointerId))this.wheelPointer(e,change);}} @pointerup=${(e:PointerEvent)=>{if(continuous&&!disabled&&(e.currentTarget as HTMLElement).hasPointerCapture(e.pointerId))this.wheelPointer(e,change);}} @click=${(e:MouseEvent)=>{
        if(disabled||continuous)return;
        const rect=(e.currentTarget as HTMLElement).getBoundingClientRect();
        const x=(e.clientX-rect.left-rect.width/2)/(rect.width/2),y=(e.clientY-rect.top-rect.height/2)/(rect.height/2);
        const sat=Math.hypot(x,y);if(sat<=1)change(Math.atan2(x,-y)*180/Math.PI,sat);
      }} style=${"--wheel-x:"+(50+49*wheel.sat*Math.sin(wheel.hue*Math.PI/180))+"%;--wheel-y:"+(50-49*wheel.sat*Math.cos(wheel.hue*Math.PI/180))+"%"}></div>
      <div class="manual-wheel-controls"><label>Farbton <input aria-label=${prefix+"Farbton"} type="range" min="0" max="359" step="1" .value=${String(Math.round(wheel.hue)%360)} ?disabled=${disabled} @input=${(e:Event)=>{if(continuous)change((e.target as HTMLInputElement).valueAsNumber,wheel.sat||1);}} @change=${(e:Event)=>change((e.target as HTMLInputElement).valueAsNumber,wheel.sat||1)}></label>
      <label>Sättigung <input aria-label=${prefix+"Sättigung"} type="range" min="0" max="100" step="1" .value=${String(Math.round(wheel.sat*100))} ?disabled=${disabled} @input=${(e:Event)=>{if(continuous)change(wheel.hue,(e.target as HTMLInputElement).valueAsNumber/100);}} @change=${(e:Event)=>change(wheel.hue,(e.target as HTMLInputElement).valueAsNumber/100)}></label>
      <output class="manual-color-chip" style=${"background:"+hex} aria-label=${prefix+"Zielfarbe "+hex}></output></div>
    </div>`;
  }
  // Approximate screen swatches; the native lamp determines emitted colour.
  private whiteTone(k:number){
    return whiteTone(k);
  }
  private renderWhiteChoice(k:number,min:number,max:number,disabled:boolean,apply:(k:number)=>void,prefix="",rangeLabel="Weißlichtregler",continuous=false){
    const tones=whiteTones.filter(t=>t.k>=min&&t.k<=max);
    if(!Number.isFinite(min)||!Number.isFinite(max)||min>=max)return nothing;
    return html`<div class="white-choice" role="group" aria-label=${prefix+"Weißlichtfarben"}>
      <div class="white-swatches">${tones.map(t=>html`<button aria-label=${prefix+t.name} aria-pressed=${String(k===t.k)} ?disabled=${disabled} @click=${()=>apply(t.k)}><span aria-hidden="true" style=${"background:"+t.hex}></span>${t.name}</button>`)}</div>
      <label class="white-range"><span>Gemütlich</span><output .value=${this.whiteTone(k)}></output><span>Frisch</span><input aria-label=${rangeLabel} aria-valuetext=${this.whiteTone(k)} type="range" min=${min} max=${max} step="1" .value=${String(k)} ?disabled=${disabled} @input=${(e:Event)=>{this.previewRange(e,v=>this.whiteTone(v));const input=e.target as HTMLInputElement;input.setAttribute("aria-valuetext",this.whiteTone(input.valueAsNumber));if(continuous&&!disabled)apply(input.valueAsNumber);}} @change=${(e:Event)=>apply((e.target as HTMLInputElement).valueAsNumber)}></label><small>Farbvorschau</small>
    </div>`;
  }
  private get manualScopeReady(){
    const s=this.snapshot,l=this.controlLights.find(row=>row.id===this.manualDevice);
    return this.online&&!this.pendingStart&&this.candidateMode&&
      !!s&&!!l?.available&&this.manualSelectionMatches&&s.enrolled_devices?.includes(l.id)===true&&
      !s.recovery_journal_fault&&!s.recovery_required?.some(r=>!r.binding_matches||r.device_id===l.id)&&
      !s.maintenance_holds?.some(r=>!r.binding_matches||r.device_id===l.id);
  }
  private get manualCanSet(){return this.manualScopeReady&&!this.busy&&!this.pendingManual;}
  private get manualSelectionMatches(){
    const b=this.manualBinding,l=this.controlLights.find(row=>row.id===this.manualDevice);
    return !!b&&!!l&&b.device===l.id&&b.entity===l.entity_id&&b.instance===this.snapshot?.instance_id;
  }
  private get manualDirectReady(){
    const s=this.snapshot,l=this.controlLights.find(row=>row.id===this.manualDevice);
    return this.primaryWorkspace&&this.manualCanSet&&!!s&&!!l&&
      this.manualObservation===this.manualObservationKey&&
      !s.sessions.some(r=>r.phase!=="stopped"&&r.devices.includes(l.id));
  }
  private directManual(kind:"rgb"|"ct"|"brightness"){
    if(!this.manualInputReady||!(this.view==="manual"||this.view==="home")||kind==="rgb"&&this.manualMode!=="rgb"||kind==="ct"&&this.manualMode!=="ct")return;
    if(kind==="brightness"){
      const level=this.manualBrightness,instance=this.snapshot?.instance_id;
      if(!instance||!Number.isInteger(level)||level<1||level>100)return;
      const stream=this.manualStreamMatches?this.manualStream:undefined;
      const unsent=stream?.next??(stream&&this.pendingManual!==stream.active?stream.active:undefined);
      if(unsent?.op!=="manual_set"){
        this.queueManualTarget({op:"manual_brightness",instance_id:instance,request_id:requestId(),device_id:this.manualDevice,brightness_pct:level});
        return;
      }
    }
    const target=this.buildManual(false);
    if(!target||target.op!=="manual_set")return;
    this.queueManualTarget(target);
  }
  private queueManualTarget(target:ManualTarget){
    const stream=this.manualStream;
    if(stream&&this.manualStreamMatches){
      stream.next=this.sameManualTarget(stream.active,target)?undefined:target;
      this.requestUpdate();return;
    }
    if(!this.manualDirectReady||!this.manualBinding||!this.entry)return;
    const known=this.manualKnownTarget;
    if(this.manualObservedPower===true&&known&&this.manualObservation===this.manualObservationKey){
      if(target.op==="manual_brightness"&&known.brightness===target.brightness_pct)return;
      if(target.op==="manual_set"){const state=target.state;
        if(known.brightness===state.brightness_pct&&("kelvin" in state?known.mode==="ct"&&known.kelvin===state.kelvin:known.mode==="rgb"&&known.color.toLowerCase()==="#"+state.rgb.map(v=>v.toString(16).padStart(2,"0")).join("")))return;
      }
    }
    const b=this.manualBinding;
    const next={view:this.view as "manual"|"home",device:b.device,entity:b.entity,instance:b.instance,entry:this.entry,observation:this.manualObservationKey,active:target};
    this.manualStream=next;void this.drainManualStream(next);
  }
  private selectManual(id:string){
    if(this.busy)return;
    if(this.pendingManual?.device_id===id)return;
    // Preserve the selected editor mode for the same verified binding only.
    // Fresh native cache or receipt values still override it; no old colour
    // or brightness survives an invalidated observation or device switch.
    const previousMode=this.manualDevice===id&&this.manualSelectionMatches?this.manualMode:undefined;
    if(this.pendingManual){
      this.parkedManual.set(this.pendingManual.device_id,{request:this.pendingManual,entity:this.pendingManualEntity});
      this.pendingManual=undefined;this.pendingManualEntity=undefined;this.manualDiscard=false;
    }
    const parked=this.parkedManual.get(id);
    if(parked){this.parkedManual.delete(id);this.pendingManual=parked.request;this.pendingManualEntity=parked.entity;this.manualDiscard=false;}
    this.cancelManualStream();
    const lamp=this.controlLights.find(l=>l.id===id),tr=lamp?.transport,o=lamp?.observation;
    this.manualDevice=lamp?.id??"";
    this.manualBinding=lamp&&this.snapshot?{device:lamp.id,entity:lamp.entity_id,instance:this.snapshot.instance_id}:undefined;
    this.manualBasis=undefined;this.manualKnownTarget=undefined;this.manualObservedPower=o?.source==="ha_cache"?o.power??undefined:undefined;this.manualObservation=this.manualObservationKey;this.requestUpdate();
    this.manualMode=tr?.white_kelvin!==undefined||(previousMode==="ct"&&tr?.ct_min_kelvin!==undefined&&tr.ct_max_kelvin!==undefined)?"ct":"rgb";
    this.manualKelvin=tr?.white_kelvin??Math.max(tr?.ct_min_kelvin??1700,Math.min(4000,tr?.ct_max_kelvin??6500));
    // Never carry another lamp's edited target into the new selection.
    this.manualColor="#ffffff";this.manualBrightness=50;
    const recent=this.recentManual.get(id);
    if(recent&&this.currentObservation(recent.request)){
      this.manualObservedPower=recent.power;
      const t=recent.target;
      if(t){
        this.manualBasis=t.mode;this.manualKnownTarget=t;
        this.manualMode=t.mode;this.manualColor=t.color;this.manualKelvin=t.kelvin;this.manualBrightness=t.brightness;
        return;
      }
    }
    if(o?.source!=="ha_cache"||typeof o.power!=="boolean")return;
    const knownBrightness=o.brightness!=null&&Number.isInteger(o.brightness)&&o.brightness>=1&&o.brightness<=255;
    if(knownBrightness&&o.brightness!=null)this.manualBrightness=Math.max(1,Math.round(o.brightness*100/255));
    if(o.status==="cached_rgb"&&o.rgb?.length===3&&o.rgb.every(v=>Number.isInteger(v)&&v>=0&&v<=255)){
      this.manualColor="#"+o.rgb.map(v=>v.toString(16).padStart(2,"0")).join("");
      if(tr?.white_kelvin===undefined){this.manualMode="rgb";if(knownBrightness)this.manualBasis="rgb";}
    }
    if(o.status==="cached_kelvin"&&o.kelvin!=null&&Number.isInteger(o.kelvin)&&tr?.ct_min_kelvin!==undefined&&tr.ct_max_kelvin!==undefined
        &&o.kelvin>=tr.ct_min_kelvin&&o.kelvin<=tr.ct_max_kelvin&&tr.white_kelvin===undefined){
      this.manualMode="ct";this.manualKelvin=o.kelvin;
      if(knownBrightness)this.manualBasis="ct";
    }
    if(knownBrightness&&tr?.white_kelvin!==undefined)this.manualBasis="ct";
    this.rememberManualTarget();
  }
  private homeLamps(){
    const related=this.relatedLights;
    const controls=new Map(this.controlLights.map(l=>[l.id,l]));
    return (this.catalog?.spatial_lights??this.catalog?.lights??[]).filter(l=>!related.has(l.id)).map(l=>{
      const control=controls.get(l.id);
      // Older HA bridges omitted transport from spatial_lights. Reconcile
      // only an exact identity; never reuse an old or differently bound row.
      return control?.entity_id===l.entity_id?{...l,...control,setup:control.setup??l.setup}:l;
    });
  }
  private renderNavigation(items:{id:string;name:string;info:string;available:boolean}[]){
    const tile=(item:typeof items[number])=>html`<button class="quick-tile" title=${item.info} aria-label=${item.name} aria-current=${this.view===item.id?"page":"false"} ?disabled=${!item.available} @click=${()=>this.jump(item.id)}><strong>${item.name}</strong><small>${item.available?item.info:this.primaryWorkspace?"Nicht verfügbar":"Noch nicht verfügbar — Engine/Modus prüfen"}</small></button>`;
    if(!this.focused)return items.map(tile);
    if(this.primaryWorkspace){
      const daily=items.filter(i=>["manual","audio"].includes(i.id));
      const homeTile=(mode:"rooms"|"scenes",name:string,info:string)=>html`<button class="quick-tile" aria-label=${name} aria-current=${this.view==="home"&&this.homeMode===mode?"page":"false"} @click=${()=>this.showHomeMode(mode)}><strong>${name}</strong><small>${info}</small></button>`;
      return html`<div class="daily-nav quick-grid" aria-label="Alltag">${homeTile("rooms","Räume","Licht im Raum auswählen")}${homeTile("scenes","Lichtstimmungen starten","Gespeicherte Lichtstimmungen")}${daily.map(tile)}${tile({id:"running",name:"Aktive Wiedergaben",info:"Lichtshows ansehen und beenden",available:true})}</div>
        <details class="expert-nav" ?open=${items.some(i=>i.id===this.view&&!daily.includes(i))}><summary>Gestalten, einrichten &amp; Diagnose</summary><div class="quick-grid">${items.filter(i=>!daily.includes(i)).map(tile)}</div></details>`;
    }
    const ordinary=new Set(["manual","library","setup","devices"]);
    return html`<div class="quick-grid">${items.filter(i=>ordinary.has(i.id)).map(tile)}</div><details class="expert-nav" ?open=${items.some(i=>i.id===this.view&&!ordinary.has(i.id))}><summary>Weitere Werkzeuge</summary><div class="quick-grid">${items.filter(i=>!ordinary.has(i.id)).map(tile)}</div></details>`;
  }
  private homeSceneDetails(id:string,instance:string,revision:number){
    const s=this.snapshot,lib=s?.library;
    if(!s||!lib||lib.fault||s.instance_id!==instance||lib.revision!==revision||!this.online||this.busy||this.pendingStart||this.view!=="home"||this.homeMode!=="scenes"){
      this.status="Die Lichtstimmung hat sich geändert. Bitte erneut auswählen.";this.requestUpdate();return;
    }
    const scene=lib.scenes.find(row=>row.id===id);
    if(!scene||!lib.zones.some(z=>z.id===scene.zone_id))return;
    this.stageQuickScene(id);
  }
  private homeSceneStart(id:string,instance:string,revision:number){
    const s=this.snapshot,lib=s?.library,scene=lib?.scenes.find(row=>row.id===id);
    if(!s||!lib||!scene||s.instance_id!==instance||lib.revision!==revision||this.view!=="home"||this.homeMode!=="scenes"){
      this.status="Die Lichtstimmung hat sich geändert. Bitte erneut auswählen.";this.requestUpdate();return;
    }
    const problem=this.sceneAdmissionProblem(scene,lib.zones.find(z=>z.id===scene.zone_id),undefined,false);
    if(problem){this.status=problem;this.requestUpdate();return;}
    this.homeSceneDetails(id,instance,revision);
    if(this.quickScene?.id===id&&this.quickScene.instance===instance&&this.quickScene.revision===revision&&!this.quickProblem())this.playQuickScene();
  }
  private sceneActiveSessions(id:string){
    return (this.snapshot?.sessions??[]).filter(row=>row.phase!=="stopped"&&row.scene_origin?.scene_id===id);
  }
  private stopSceneFromCard(id:string,instance:string,sessionId:string,revision:number){
    const s=this.snapshot,active=this.sceneActiveSessions(id);
    if(this.view!=="home"||this.homeMode!=="scenes"||!s||s.instance_id!==instance||!this.online||this.busy||active.length!==1||
       active[0].id!==sessionId||active[0].revision!==revision||active[0].timeline?.ending===true)return;
    void this.send({op:"stop",instance_id:instance,session_id:sessionId,revision});
  }
  private groupSelection:{id:string;entity:string;instance:string}[]=[];
  private groupColour="#ffd1a0";
  private groupMode:"rgb"|"white"="rgb";
  private groupBrightness=50;
  private groupKelvin=3000;
  private get groupWhiteRange(){return this.commonWhiteRange(this.groupSelection.map(x=>x.id));}
  private get groupWhiteTarget(){const range=this.groupWhiteRange;return range?Math.max(range.min,Math.min(range.max,this.groupKelvin)):undefined;}
  private groupRequest?:string;
  private groupDiscard=false;
  private groupLampAllowed(l:Light,displayStable=false){
    const c=this.controlLights.find(row=>row.id===l.id),tr=c?.transport;
    return !this.homeManualBlock(l,displayStable)&&!!tr&&["chroma_v2","yeelight_tcp","tuya_v35","ha_reported_dimmer"].includes(tr.kind)&&
      (tr.kind!=="ha_reported_dimmer"||c?.setup?.ha_channel_connected===true&&c.setup.ha_channel_retired!==true);
  }
  private get groupNeutralDevices(){
    return this.groupSelection.filter(x=>{const tr=this.controlLights.find(l=>l.id===x.id&&l.entity_id===x.entity)?.transport;
      return !!tr&&(tr.kind==="ha_reported_dimmer"||tr.white_kelvin!==undefined);
    }).map(x=>x.id);
  }
  private get groupColourAllowed(){
    return this.groupSelection.some(x=>{const tr=this.controlLights.find(l=>l.id===x.id&&l.entity_id===x.entity)?.transport;
      return !!tr&&tr.kind!=="ha_reported_dimmer"&&tr.white_kelvin===undefined;
    });
  }
  // Every gesture is tied to the exact rendered room/group and capabilities.
  // Re-evaluate current admission, but never silently substitute a new target.
  private groupSelectionBinding(){
    return JSON.stringify(this.groupSelection.map(x=>{
      const l=this.controlLights.find(row=>row.id===x.id&&row.entity_id===x.entity),tr=l?.transport;
      return [x.id,x.entity,x.instance,l?.entity_id,tr?.kind,tr?.white_kelvin,tr?.ct_min_kelvin,tr?.ct_max_kelvin,l?.setup?.ha_channel_connected,l?.setup?.ha_channel_retired];
    }));
  }
  private groupActionBinding(){
    return JSON.stringify([this.entry,this.snapshot?.instance_id,this.view,this.homeMode,this.homeArea,this.homeSearch,this.groupMode,this.groupSelectionBinding()]);
  }
  private groupActionMatches(binding:string,requireOnline=true){
    const ok=this.primaryWorkspace&&this.view==="home"&&this.homeMode==="rooms"&&(!requireOnline||this.online)&&!this.busy&&!this.pendingStart&&binding===this.groupActionBinding();
    if(!ok){this.status="Die Gruppenauswahl oder Ansicht hat sich geändert. Bitte nochmals bewusst auswählen.";this.requestUpdate();}
    return ok;
  }
  private groupRoomChoices(){
    const query=this.homeSearch.trim().toLocaleLowerCase("de");
    return this.homeArea===null?[]:this.homeLamps().filter(l=>(this.homeArea===""||l.area_id===this.homeArea)&&(!query||[l.name,l.area_name??""].some(v=>v.toLocaleLowerCase("de").includes(query)))&&this.groupLampAllowed(l));
  }
  private groupRoomBinding(lamps:Light[]){return JSON.stringify(lamps.map(l=>[l.id,l.entity_id]));}
  private groupToggle(id:string,entity:string,checked:boolean,binding:string){
    if(!this.groupActionMatches(binding,checked))return;
    const instance=this.snapshot?.instance_id,l=this.homeLamps().find(row=>row.id===id&&row.entity_id===entity);
    if(!instance||!l||checked&&!this.groupLampAllowed(l))return;
    this.groupSelection=this.groupSelection.filter(x=>x.id!==id);
    if(checked)this.groupSelection=[...this.groupSelection,{id,entity,instance}];
    if(this.groupSelection.length&&(!this.groupColourAllowed||this.groupNeutralDevices.length))this.groupMode="white";
    this.requestUpdate();
  }
  private groupSelectRoom(binding:string,expected:string){
    if(!this.groupActionMatches(binding)||!this.snapshot)return;
    const instance=this.snapshot.instance_id,lamps=this.groupRoomChoices();
    if(lamps.length<2||new Set(lamps.map(l=>l.id)).size!==lamps.length||this.groupRoomBinding(lamps)!==expected){this.status="Die freien Leuchten haben sich geändert. Bitte Sammelauswahl erneut prüfen.";this.requestUpdate();return;}
    this.groupSelection=lamps.map(l=>({id:l.id,entity:l.entity_id,instance}));
    if(this.groupSelection.length&&(!this.groupColourAllowed||this.groupNeutralDevices.length))this.groupMode="white";
    this.requestUpdate();
  }
  private groupProblem(){
    const s=this.snapshot;
    if(!s||!this.online||this.busy||this.pendingStart)return "Laufende Anfrage oder Verbindung zuerst prüfen.";
    if(this.groupSelection.length<2)return "Mindestens zwei Leuchten auswählen.";
    if(new Set(this.groupSelection.map(x=>x.id)).size!==this.groupSelection.length)return "Leuchtenauswahl ist nicht eindeutig. Auswahl erneuern.";
    if(this.groupSelection.some(x=>x.instance!==s.instance_id||!this.controlLights.some(l=>l.id===x.id&&l.entity_id===x.entity&&this.groupLampAllowed(l))))return "Mindestens eine ausgewählte Leuchte ist nicht mehr frei oder ihre Zuordnung hat sich geändert. Auswahl erneuern.";
    if(this.groupMode==="rgb"&&(!this.groupColourAllowed||!/^#[0-9a-f]{6}$/i.test(this.groupColour)||this.groupColour==="#000000"))return "Diese Auswahl benötigt Weißlicht oder eine gültige gemeinsame Farbe.";
    if(!Number.isInteger(this.groupBrightness)||this.groupBrightness<1||this.groupBrightness>100)return "Gültige Helligkeit auswählen.";
    return "";
  }
  private stageGroupShow(binding:string){
    if(!this.groupActionMatches(binding)||this.groupProblem()||!this.snapshot)return;
    const ids=this.groupSelection.map(row=>row.id),lib=this.snapshot.library;
    const matches=lib&&!lib.fault?lib.zones.filter(z=>z.devices.length===ids.length&&z.devices.every((id,i)=>id===ids[i])):[];
    const kelvin=this.groupMode==="white"?this.groupWhiteTarget:undefined;
    this.setSelection(ids);
    this.selectedZone=matches.length===1?matches[0].id:"";
    this.zone=matches.length===1?matches[0].name:"Gemeinsames Licht";
    this.sceneName="";this.selectedScene="";this.spatialPath="";this.loadedLibraryRevision=lib?.revision??-1;
    this.effect=kelvin===undefined?"static":"white";
    this.effectColor=this.groupMode==="white"||this.groupNeutralDevices.length?[1,1,1]:this.fromHex(this.groupColour);
    this.effectKelvin=kelvin??3000;this.brightness=this.groupBrightness/100;
    this.period=4;this.effectWidth=.25;this.stopPolicy="restore";this.audioSource="";
    this.layers=[];this.tracks=[];this.timing={};this.timelineLoop=true;this.timelineAutoEnd=false;
    this.templateSample="";this.resetTimelineHistory();
    this.status=this.groupMode==="rgb"&&this.groupNeutralDevices.length?"Auswahl übernommen. Der Show-Entwurf beginnt mit gemeinsamem Weißlicht; die laufende Farbauswahl wird nicht als Show gespeichert.":"Auswahl für neue Show übernommen. Noch nichts gestartet oder gespeichert.";
    this.jump("setup");
  }
  private stageGroupScene(binding:string){
    if(!this.groupActionMatches(binding))return;
    const selectionBinding=this.groupSelectionBinding();
    const state=this.snapshot,lib=state?.library;
    if(!this.online||this.busy||this.pendingStart||this.hasOutstandingManual||!state||!lib||lib.fault||!lib.scene_drafts||!this.groupSelection.length||new Set(this.groupSelection.map(x=>x.id)).size!==this.groupSelection.length)return;
    const bindings=this.groupSelection.map(x=>({id:x.id,entity_id:x.entity}));
    if(this.groupSelection.some(x=>x.instance!==state.instance_id||!this.homeLamps().some(l=>l.id===x.id&&l.entity_id===x.entity)))return;
    const instance=state.instance_id,revision=lib.revision,entry=this.entry;
    this.jump("library");
    void this.updateComplete.then(()=>{
      if(this.view!=="library"||!this.online||this.busy||this.pendingStart||this.hasOutstandingManual||this.entry!==entry||this.snapshot?.instance_id!==instance||this.snapshot.library?.revision!==revision||this.snapshot.library?.fault||this.groupSelectionBinding()!==selectionBinding)return;
      const editor=this.renderRoot.querySelector("lightcadence-scene-drafts") as LightCadenceSceneDrafts|null;
      if(!editor?.seedAuthor(bindings,instance,revision))this.status="Leuchtenauswahl nicht übernommen. Prüfe den offenen Entwurf oder aktualisiere die Übersicht.";
    });
  }
  private groupAdjust(binding:string,change:{hex?:string;brightness?:number;kelvin?:number},commit=true){
    // Selection and mode tabs are read-only. An actual colour/brightness
    // gesture is the explicit request to start common light, not a draft.
    if(!this.groupActionMatches(binding)||this.groupProblem())return;
    if(change.hex!==undefined&&(this.groupMode!=="rgb"||!this.groupColourAllowed||!/^#[0-9a-f]{6}$/i.test(change.hex)||change.hex==="#000000"))return;
    if(change.brightness!==undefined&&(!Number.isInteger(change.brightness)||change.brightness<1||change.brightness>100))return;
    const range=this.groupWhiteRange;
    if(change.kelvin!==undefined&&(this.groupMode!=="white"||!range||!Number.isInteger(change.kelvin)||change.kelvin<range.min||change.kelvin>range.max))return;
    if(change.kelvin!==undefined)this.groupKelvin=change.kelvin;
    if(change.hex!==undefined)this.groupColour=change.hex;
    if(change.brightness!==undefined)this.groupBrightness=change.brightness;
    // A group start takes a lease. Preview a drag locally and start once
    // with its final value. Subsequent changes use the existing live controls.
    if(commit)this.groupStart(binding);else this.requestUpdate();
  }
  private groupStart(binding:string){
    if(!this.groupActionMatches(binding)||this.groupProblem()||!this.snapshot)return;
    const kelvin=this.groupMode==="white"?this.groupWhiteTarget:undefined;
    const neutral=this.groupNeutralDevices;
    const mask=kelvin===undefined&&neutral.length&&this.groupColourAllowed?{neutral_devices:neutral}:{};
    const payload:Start={op:"start",request_id:requestId(),instance_id:this.snapshot.instance_id,zone_id:"Gemeinsames Licht",devices:this.groupSelection.map(x=>x.id),
      effect:{kind:kelvin===undefined?"static":"white",period_seconds:4,brightness:this.groupBrightness/100,color:this.groupMode==="white"?[1,1,1]:this.fromHex(this.groupColour),width:.25,...(kelvin===undefined?{}:{kelvin}),...mask},stop_policy:"restore"};
    this.groupRequest=payload.request_id;this.groupDiscard=false;this.pendingStart=payload;void this.send(payload);
  }
  private groupPendingMatches(p:Start){return this.view==="home"&&this.homeMode==="rooms"&&this.pendingStart===p&&this.groupRequest===p.request_id;}
  private retryGroupStart(p:Start){
    if(this.groupPendingMatches(p)&&this.online&&!this.busy&&!!p.instance_id&&p.instance_id===this.snapshot?.instance_id)void this.send(p);
  }
  private confirmGroupDiscard(p:Start,checked:boolean){
    if(this.groupPendingMatches(p)&&this.online&&!this.busy){this.groupDiscard=checked;this.requestUpdate();}
  }
  private discardGroupStart(p:Start){
    if(!this.groupPendingMatches(p)||!this.groupDiscard||this.busy||!this.online)return;
    this.pendingStart=undefined;this.groupRequest=undefined;this.groupDiscard=false;this.groupSelection=[];this.groupMode="rgb";
    this.status="Gruppenanfrage verworfen. Keine neue Lichtänderung angefordert.";void this.refresh(true);
  }
  private renderGroup(shown:Light[]){
    const pending=this.pendingStart?.op==="start"&&this.pendingStart.request_id===this.groupRequest?this.pendingStart:undefined;
    const eligible=shown.filter(l=>this.groupLampAllowed(l));
    const binding=this.groupActionBinding(),roomBinding=this.groupRoomBinding(eligible);
    const problem=this.groupProblem();
    return html`<section class="home-group" aria-label="Leuchten gemeinsam steuern">
      <div class="home-heading"><h3>Gemeinsam steuern</h3><span>${this.groupSelection.length} ausgewählt</span></div>
      ${pending?html`<p role="alert">Gruppenstart noch nicht bestätigt: ${pending.devices.map(id=>this.name(id)).join(" / ")}. Keine neue Startanfrage senden.</p>${pending.instance_id!==this.snapshot?.instance_id?html`<p role="alert">Die Anfrage gehört zu einer früheren Lichtsteuerung und wird nicht erneut gesendet.</p>`:nothing}
        <button ?disabled=${!this.online||this.busy||pending.instance_id!==this.snapshot?.instance_id} @click=${()=>this.retryGroupStart(pending)}>Gleiche Gruppenanfrage prüfen</button>
        <button @click=${()=>this.jump("running")}>Wiedergaben prüfen</button>
        <details><summary>Offene Gruppenanfrage verwerfen</summary><label><input type="checkbox" .checked=${this.groupDiscard} @change=${(e:Event)=>this.confirmGroupDiscard(pending,(e.target as HTMLInputElement).checked)}> Ich habe die betroffenen Leuchten und Wiedergaben geprüft.</label><button ?disabled=${this.busy||!this.online||!this.groupDiscard} @click=${()=>this.discardGroupStart(pending)}>Gruppenanfrage bewusst verwerfen</button></details>`:
        html`<p>Leuchten markieren oder alle geeigneten freien Leuchten der aktuellen Ansicht auswählen. Erst die Wahl einer Lichtfarbe oder Helligkeit schaltet das gemeinsame Licht ein.</p>${this.homeSearch.trim()?html`<small>Die Sammelauswahl bezieht sich auf die aktuellen Suchtreffer.</small>`:nothing}
        <div class="group-actions"><button ?disabled=${eligible.length<2} @click=${()=>this.groupSelectRoom(binding,roomBinding)}>Alle freien Leuchten (${eligible.length})</button>
        <button ?disabled=${!this.groupSelection.length||this.busy||!!this.pendingStart} @click=${()=>{if(this.groupActionMatches(binding,false)){this.groupSelection=[];this.groupMode="rgb";this.requestUpdate();}}}>Gruppenauswahl leeren</button></div>
        ${this.groupSelection.length?html`<p>${this.groupSelection.map(x=>this.name(x.id)).join(" · ")}</p>${this.groupSelection.some(x=>!shown.some(l=>l.id===x.id&&l.entity_id===x.entity))?html`<small>Die Auswahl enthält auch Leuchten außerhalb der aktuellen Ansicht. Alle genannten Leuchten sind betroffen.</small>`:nothing}
          ${this.groupColourAllowed&&this.groupNeutralDevices.length?html`<small>Farbe für Farbleuchten · gemeinsame Helligkeit für alle. ${this.groupNeutralDevices.map(id=>this.name(id)).join(" · ")} bleiben bei Weißlicht.</small>`:nothing}
          <div class="mode-switch" role="group" aria-label="Gemeinsamer Lichtmodus"><button aria-pressed=${this.groupMode==="rgb"} ?disabled=${!this.groupColourAllowed||this.busy||!!this.pendingStart} @click=${()=>{if(this.groupActionMatches(binding,false)){this.groupMode="rgb";this.requestUpdate();}}}>Farbe</button><button aria-pressed=${this.groupMode==="white"} ?disabled=${this.busy||!!this.pendingStart} @click=${()=>{if(this.groupActionMatches(binding,false)){this.groupMode="white";this.requestUpdate();}}}>Weißlicht</button></div>
          ${this.groupMode==="white"?this.groupWhiteRange&&this.groupWhiteTarget!==undefined?this.renderWhiteChoice(this.groupWhiteTarget,this.groupWhiteRange.min,this.groupWhiteRange.max,!!problem,k=>this.groupAdjust(binding,{kelvin:k}),"Gruppe: ","Gruppenweißlichtregler",false):html`<small>Keine gemeinsame veränderbare Weißlichtfarbe für diese Auswahl. Die Leuchten verwenden ihr unterstütztes Weißlicht bzw. RGB-Weiß; nur die Helligkeit wird gemeinsam geregelt.</small>`:nothing}
          <div class="group-actions">${this.groupMode==="rgb"?html`<label>Gemeinsame Farbe <input aria-label="Gruppenfarbe" type="color" .value=${this.groupColour} ?disabled=${!!problem} @input=${(e:Event)=>this.groupAdjust(binding,{hex:(e.target as HTMLInputElement).value},false)} @change=${(e:Event)=>this.groupAdjust(binding,{hex:(e.target as HTMLInputElement).value})}></label>`:nothing}
          <label>Gemeinsame Helligkeit <input aria-label="Gruppenhelligkeit" type="range" min="1" max="100" step="1" .value=${String(this.groupBrightness)} ?disabled=${!!problem} @input=${(e:Event)=>this.groupAdjust(binding,{brightness:(e.target as HTMLInputElement).valueAsNumber},false)} @change=${(e:Event)=>this.groupAdjust(binding,{brightness:(e.target as HTMLInputElement).valueAsNumber})}><output>${this.groupBrightness}%</output></label></div>
          ${this.groupMode==="rgb"&&this.groupColourAllowed?html`<div class="colour-palette" role="group" aria-label="Gemeinsame Farbauswahl">${[["Rot","#ff0000"],["Orange","#ff8000"],["Warmweiß (RGB)","#ffd1a0"],["Weiß (RGB)","#ffffff"],["Grün","#00ff00"],["Türkis","#00ffff"],["Blau","#0000ff"],["Violett","#a000ff"]].map(([name,value])=>html`<button class="colour-choice" aria-label=${"Gruppe: "+name} ?disabled=${!!problem} @click=${()=>this.groupAdjust(binding,{hex:value})}><span style=${"background:"+value}></span>${name}</button>`)}</div>${this.renderColourWheel(this.groupColour,!!problem,hex=>this.groupAdjust(binding,{hex}),"Gruppe: ",true)}`:nothing}
          ${problem?html`<p role="status">${problem}</p>`:nothing}
          <button class="primary" ?disabled=${!!problem} @click=${()=>this.groupStart(binding)}>Gemeinsames Licht einschalten</button>
          ${this.primaryWorkspace?html`<button ?disabled=${!!problem} @click=${()=>this.stageGroupShow(binding)}>Neue Show aus Auswahl gestalten</button><small>Übernimmt die Leuchten in einen neuen, ungespeicherten Show-Entwurf. Startet nichts.</small>`:nothing}
          ${this.snapshot?.library?.scene_drafts?html`<button ?disabled=${!this.online||this.busy||!!this.pendingStart||!!this.hasOutstandingManual||!!this.snapshot?.library?.fault} @click=${()=>this.stageGroupScene(binding)}>Lichtstimmung aus Auswahl gestalten</button>`:nothing}<small>Erste Lichtwahl startet die gemeinsame Steuerung. Danach ${this.groupMode==="white"?(this.groupWhiteRange?"Weißlicht und Helligkeit":"Helligkeit"):"Farbe und Helligkeit"} direkt live ändern. Beim Beenden wird das vorherige Licht wiederhergestellt.</small>`:nothing}`}</section>`;
  }
  private homeManualBlock(l:Light,displayStable=false){
    const s=this.snapshot,c=this.controlLights.find(row=>row.id===l.id);
    if(!this.primaryWorkspace||!s?.physical_output_enabled)return "Keine reale Lichtausgabe";
    if(!this.online)return "Keine Verbindung";
    if(this.busy&&!displayStable)return "Anfrage läuft";
    if(this.flights.has(l.id))return "Lichtänderung läuft";
    if(this.manualPendingFor(l.id))return "Offene Lichtänderung prüfen";
    if(this.pendingStart&&!displayStable)return "Offene Startanfrage prüfen";
    if(!c||c.entity_id!==l.entity_id||!s.enrolled_devices?.includes(l.id))return "Gerätezuordnung prüfen";
    if(!c.available)return "Leuchte nicht verfügbar";
    if(s.recovery_journal_fault||s.recovery_required?.some(r=>!r.binding_matches||r.device_id===l.id))return "Wiederherstellung prüfen";
    if(s.maintenance_holds?.some(r=>!r.binding_matches||r.device_id===l.id))return "Wartung läuft";
    if(s.sessions.some(r=>r.phase!=="stopped"&&r.devices.includes(l.id)))return "Leuchte gehört zu einer Wiedergabe";
    return "";
  }
  private homeManualAvailable(l:Light){return !this.homeManualBlock(l);}
  private homeStreamFor(l:Light){
    const stream=this.manualStream;
    return !!stream&&stream.view==="home"&&this.manualStreamMatches&&stream.device===l.id&&stream.entity===l.entity_id&&this.manualScopeReady&&
      !this.snapshot?.sessions.some(r=>r.phase!=="stopped"&&r.devices.includes(l.id))&&(!this.busy&&!this.pendingManual||this.manualStreamSending);
  }
  private homeInputAvailable(l:Light){return this.homeManualAvailable(l)||this.homeStreamFor(l);}
  private homeDisplayTarget(l:Light){
    if(this.homeStreamFor(l)){
      const latest=this.manualStream!.next??this.manualStream!.active;
      if(latest.op==="manual_brightness"){const basis=this.manualKnownTarget??this.homeQuickTarget(l);return basis?{...basis,brightness:this.manualBrightness}:undefined;}
      return {mode:this.manualMode,color:this.manualColor,kelvin:this.manualKelvin,brightness:this.manualBrightness};
    }
    return this.homeQuickTarget(l);
  }
  private homePower(l:Light):boolean|undefined{
    const recent=this.recentManual.get(l.id);
    if(recent&&this.currentObservation(recent.request))return recent.power;
    if(this.manualDevice===l.id&&this.manualSelectionMatches&&this.manualObservation===this.manualObservationKey&&this.manualObservedPower!==undefined)return this.manualObservedPower;
    const o=this.controlLights.find(row=>row.id===l.id)?.observation;
    return o?.source==="ha_cache"?o.power??undefined:undefined;
  }
  private homeQuickTarget(l:Light){
    const c=this.controlLights.find(row=>row.id===l.id&&row.entity_id===l.entity_id),tr=c?.transport,o=c?.observation;
    if(!c||!tr||tr.kind==="ha_reported_dimmer"||this.homePower(l)!==true)return undefined;
    const recent=this.recentManual.get(l.id);
    if(recent?.target&&this.currentObservation(recent.request))return recent.target;
    if(this.manualDevice===l.id&&this.manualSelectionMatches&&this.manualObservation===this.manualObservationKey&&this.manualKnownTarget)
      return this.manualKnownTarget;
    if(o?.source!=="ha_cache"||o.power!==true||o.brightness==null||!Number.isInteger(o.brightness)||o.brightness<1||o.brightness>255)return undefined;
    const brightness=Math.max(1,Math.round(o.brightness*100/255));
    if(tr.white_kelvin!==undefined)return {mode:"ct" as const,color:"#ffffff",kelvin:tr.white_kelvin,brightness};
    if(o.status==="cached_kelvin"&&o.kelvin!=null&&Number.isInteger(o.kelvin)&&tr.ct_min_kelvin!==undefined&&tr.ct_max_kelvin!==undefined&&o.kelvin>=tr.ct_min_kelvin&&o.kelvin<=tr.ct_max_kelvin)
      return {mode:"ct" as const,color:"#ffffff",kelvin:o.kelvin,brightness};
    if(o.status==="cached_rgb"&&o.rgb?.length===3&&o.rgb.every(v=>Number.isInteger(v)&&v>=0&&v<=255))
      return {mode:"rgb" as const,color:"#"+o.rgb.map(v=>v.toString(16).padStart(2,"0")).join(""),kelvin:4000,brightness};
    return undefined;
  }
  private homeBrightness(id:string,entity:string,instance:string,observation:string,brightness:number){
    const l=this.controlLights.find(row=>row.id===id&&row.entity_id===entity);
    if(!l?.transport||l.transport.kind==="ha_reported_dimmer"||this.view!=="home"||this.snapshot?.instance_id!==instance||!this.homeInputAvailable(l)||!Number.isInteger(brightness)||brightness<1||brightness>100)return;
    const continuing=this.homeStreamFor(l);
    if(!continuing&&JSON.stringify(l.observation??null)!==observation){this.status="Lichtzustand hat sich geändert. Bitte erneut einstellen.";this.requestUpdate();return;}
    if(!continuing&&(this.manualDevice!==id||!this.manualSelectionMatches||this.manualObservation!==this.manualObservationKey))this.selectManual(id);
    this.manualBrightness=brightness;
    // Keep an explicitly queued colour change when a following brightness
    // gesture arrives before it was submitted.
    if(continuing){this.directManual("brightness");return;}
    this.queueManualTarget({op:"manual_brightness",instance_id:instance,request_id:requestId(),device_id:id,brightness_pct:brightness});
  }
  // Capabilities determine which choices are offered. Cached state is only
  // a starting value, never a prerequisite for an explicit new colour.
  private homeChoiceBrightness(l:Light){
    if(this.homeStreamFor(l))return this.manualBrightness;
    const target=this.homeDisplayTarget(l);
    if(target)return target.brightness;
    if(this.manualDevice===l.id&&this.manualSelectionMatches&&this.manualObservation===this.manualObservationKey&&this.manualKnownTarget)
      return this.manualKnownTarget.brightness;
    const o=this.controlLights.find(row=>row.id===l.id&&row.entity_id===l.entity_id)?.observation;
    return o?.source==="ha_cache"&&o.brightness!=null&&Number.isInteger(o.brightness)&&o.brightness>=1&&o.brightness<=255?Math.max(1,Math.round(o.brightness*100/255)):50;
  }
  private homeChoose(id:string,entity:string,instance:string,observation:string,brightness:number,choice:{color:string}|{kelvin:number}){
    const l=this.controlLights.find(row=>row.id===id&&row.entity_id===entity),tr=l?.transport;
    if(!l||!tr||tr.kind==="ha_reported_dimmer"||this.view!=="home"||this.snapshot?.instance_id!==instance||!this.homeInputAvailable(l))return;
    const continuing=this.homeStreamFor(l);
    if(!continuing&&(JSON.stringify(l.observation??null)!==observation||this.homeChoiceBrightness(l)!==brightness)){
      this.status="Lichtzustand hat sich geändert. Bitte erneut einstellen.";this.requestUpdate();return;
    }
    if("color" in choice){
      if(tr.white_kelvin!==undefined||!/^#[0-9a-f]{6}$/i.test(choice.color)||choice.color.toLowerCase()==="#000000")return;
    }else if(!Number.isInteger(choice.kelvin)|| (tr.white_kelvin!==undefined?choice.kelvin!==tr.white_kelvin:tr.ct_min_kelvin===undefined||tr.ct_max_kelvin===undefined||choice.kelvin<tr.ct_min_kelvin||choice.kelvin>tr.ct_max_kelvin))return;
    if(!continuing&&(this.manualDevice!==id||!this.manualSelectionMatches||this.manualObservation!==this.manualObservationKey))this.selectManual(id);
    if(!continuing)this.manualBrightness=brightness;
    if("color" in choice){this.manualMode="rgb";this.manualColor=choice.color;this.directManual("rgb");}
    else{this.manualMode="ct";this.manualKelvin=choice.kelvin;this.directManual("ct");}
  }
  private renderHomeModeChoices(l:Light){
    const c=this.controlLights.find(row=>row.id===l.id&&row.entity_id===l.entity_id),tr=c?.transport;
    if(!c||!tr||tr.kind==="ha_reported_dimmer")return nothing;
    const target=this.homeDisplayTarget(l),instance=this.snapshot?.instance_id??"",observation=JSON.stringify(c.observation??null),brightness=this.homeChoiceBrightness(l);
    const rgb=tr.white_kelvin===undefined,ct=tr.white_kelvin===undefined&&tr.ct_min_kelvin!==undefined&&tr.ct_max_kelvin!==undefined;
    const disabled=!this.homeInputAvailable(l);
    const apply=(choice:{color:string}|{kelvin:number})=>this.homeChoose(l.id,l.entity_id,instance,observation,brightness,choice);
    const colour=target?.mode==="rgb"?target.color:"#ffffff";
    const kelvin=target?.mode==="ct"?target.kelvin:Math.max(tr.ct_min_kelvin??1700,Math.min(3000,tr.ct_max_kelvin??6500));
    const wheelOpen=this.homeWheel?.id===l.id&&this.homeWheel?.entity===l.entity_id&&this.homeWheel?.instance===instance;
    return html`<div class="home-mode-choices">
      ${!target?html`<small>Farbwahl schaltet ein mit ${brightness}% Helligkeit.</small>`:nothing}
      ${rgb?html`<div class="home-colour-actions"><label>Farbe <input aria-label=${"Farbe: "+l.name} type="color" .value=${live(colour)} .disabled=${live(disabled)} @input=${(e:Event)=>apply({color:(e.target as HTMLInputElement).value})} @change=${(e:Event)=>apply({color:(e.target as HTMLInputElement).value})}></label>
        <button aria-label=${"Farbkreis: "+l.name} aria-expanded=${String(wheelOpen)} ?disabled=${disabled} @click=${()=>{this.homeWheel=wheelOpen?undefined:{id:l.id,entity:l.entity_id,instance};this.requestUpdate();}}>Farbkreis</button></div>
        <div class="home-mode-swatches" role="group" aria-label=${"Direkte Farben: "+l.name}>${[["Rot","#ff0000"],["Orange","#ff8000"],["Grün","#00ff00"],["Blau","#0000ff"],["Violett","#a000ff"],["Weiß","#ffffff"]].map(([name,value])=>html`<button aria-label=${"Direkt "+name+": "+l.name} aria-pressed=${String(target?.mode==="rgb"&&colour===value)} ?disabled=${disabled} @click=${()=>apply({color:value})}><span style=${"background:"+value}></span>${name}</button>`)}</div>
        ${wheelOpen?this.renderColourWheel(colour,disabled,hex=>apply({color:hex}),l.name+": ",true):nothing}`:nothing}
      ${ct?html`<div class="home-white-controls"><strong>Weißlicht</strong>${target?.mode!=="ct"?html`<small>Weißton wählen, um zu Weißlicht zu wechseln.</small>`:nothing}${this.renderWhiteChoice(kelvin,tr.ct_min_kelvin!,tr.ct_max_kelvin!,disabled,k=>apply({kelvin:k}),l.name+": ","Weißlicht: "+l.name,true)}</div>`:nothing}
      ${tr.white_kelvin!==undefined&&!target?html`<button ?disabled=${disabled} @click=${()=>apply({kelvin:tr.white_kelvin!})}>Weißlicht einschalten</button>`:nothing}
    </div>`;
  }
  private homeSwitch(id:string,entity:string,instance:string,off:boolean){
    const l=this.controlLights.find(row=>row.id===id);
    if(!l||l.entity_id!==entity||this.snapshot?.instance_id!==instance||!this.homeManualAvailable(l))return;
    const power=this.homePower(l);
    if(power!==undefined&&power!==off)return;
    const same=this.manualDevice===id&&this.manualSelectionMatches&&this.manualObservation===this.manualObservationKey;
    // Keep a previously read-back target for switching back on; never guess one silently.
    if(!same)this.selectManual(id);
    // The existing engine power command preserves the actual native latent
    // mode and brightness, even when HA cache lacks those values.
    if(l.transport?.kind==="ha_reported_dimmer"||!l.transport||!this.manualCanSet)return;
    const payload:Manual={op:off?"manual_off":"manual_on",instance_id:instance,request_id:requestId(),device_id:id};
    this.manualDiscard=false;this.pendingManual=payload;void this.send(payload);
  }
  private stageQuickScene(id:string){
    const s=this.snapshot,lib=s?.library;
    if(!s||!lib||lib.fault||!this.online||this.busy||this.pendingStart)return;
    const scene=lib.scenes.find(row=>row.id===id);
    if(!scene)return;
    this.quickRefusal=undefined;this.uncertainSceneRequest=undefined;
    this.quickScene={id,instance:s.instance_id,revision:lib.revision};
    if(this.primaryWorkspace)this.homeMode="scenes";
    this.jump("play");
  }
  private get quickSelection(){
    const q=this.quickScene,s=this.snapshot,lib=s?.library;
    if(!q||!s||!lib||lib.fault||q.instance!==s.instance_id||q.revision!==lib.revision)return;
    const scene=lib.scenes.find(row=>row.id===q.id),zone=lib.zones.find(row=>row.id===scene?.zone_id);
    return scene&&zone?{scene,zone}:undefined;
  }
  private effectNeedsAudio(e:PresetEffect){
    return (["audio_spectrum","audio_beat"].includes(e.kind))||!!e.layers?.some(l=>(["audio_spectrum","audio_beat"].includes(l.effect.kind)))||!!e.tracks?.some(t=>t.clips.some(c=>(["audio_spectrum","audio_beat"].includes(c.layer.effect.kind))));
  }
  private quickAudioSource(id:string){
    const q=this.quickSelection;
    if(!q||!this.quickScene||!this.online||this.busy||this.pendingStart||!this.effectNeedsAudio(q.scene.effect))return;
    if(id&&!this.snapshot?.audio_sources?.some(s=>s.id===id&&s.status==="live"))return;
    this.quickScene={...this.quickScene,audioSource:id||undefined};
  }
  private sceneAdmissionProblem(scene:Scene,zone:Zone|undefined,audioSource?:string,requireAudio=true):string{
    const s=this.snapshot;
    if(!this.online||!s)return "Keine Verbindung zur Lichtsteuerung.";
    if(s.library?.fault)return "Die gespeicherten Lichtstimmungen sind nicht verfügbar.";
    if(!zone)return "Gruppe fehlt. Prüfe die gespeicherte Lichtstimmung.";
    if(!s.physical_output_enabled||this.catalog?.simulation_only)return "Reale Lichtausgabe ist nicht verfügbar.";
    if(this.busy||this.pendingStart||zone.devices.some(id=>this.manualPendingFor(id)))return "Eine Anfrage ist noch nicht abgeschlossen.";
    if(s.recovery_journal_fault||s.recovery_required?.some(r=>!r.binding_matches)||s.maintenance_holds?.some(r=>!r.binding_matches))return "Wiederherstellung oder Wartung zuerst klären.";
    if(this.savedPathProblem(scene))return "Der gespeicherte Lichtweg fehlt oder wurde geändert. Prüfe und speichere die Lichtstimmung erneut.";
    const devices=zone.devices;
    if(!devices.length||new Set(devices).size!==devices.length||devices.some(id=>!this.controlLights.some(l=>l.id===id&&l.available)||!s.enrolled_devices?.includes(id)))return "Mindestens eine Leuchte ist nicht verfügbar oder noch nicht eingerichtet.";
    if(devices.some(id=>(s.sessions??[]).some(row=>row.phase!=="stopped"&&row.devices.includes(id))))return "Mindestens eine Leuchte gehört bereits zu einer aktiven Wiedergabe. Beende diese zuerst.";
    if(devices.some(id=>s.recovery_required?.some(r=>r.device_id===id)||s.maintenance_holds?.some(r=>r.device_id===id)))return "Für eine Leuchte ist Wiederherstellung oder Wartung erforderlich.";
    if(requireAudio&&this.effectNeedsAudio(scene.effect)&&!s.audio_sources?.some(a=>a.id===audioSource&&a.status==="live"))return "Wähle eine Musikquelle mit aktivem Signal.";
    return "";
  }
  private quickProblem():string{
    const s=this.snapshot,q=this.quickSelection;
    if(!this.online||!s)return "Keine Verbindung zur Lichtsteuerung.";
    if(!q)return "Die gespeicherte Lichtstimmung hat sich geändert. Bitte erneut auswählen.";
    return this.sceneAdmissionProblem(q.scene,q.zone,this.quickScene?.audioSource);
  }
  private playQuickScene(){
    if(this.quickProblem())return;
    const q=this.quickSelection,s=this.snapshot;if(!q||!s)return;
    const payload:SceneStart={op:"scene_start",instance_id:s.instance_id,request_id:requestId(),scene_id:q.scene.id,
      devices:[...q.zone.devices],library_revision:this.quickScene!.revision,...(this.effectNeedsAudio(q.scene.effect)?{audio_source:this.quickScene!.audioSource!}:{}),...(this.quickScene?.expectedContent?{expected_content_fingerprint:this.quickScene.expectedContent}:{})};
    this.quickRefusal=undefined;this.uncertainSceneRequest=undefined;
    this.quickRequest=payload.request_id;this.quickDiscard=false;this.pendingStart=payload;
    void this.send(payload);
  }
  private renderPendingCalibration(request:CalibrationStartRequest){
    const same=request.instance_id===this.snapshot?.instance_id;
    return html`<section id="calibration-pending" tabindex="-1" aria-labelledby="calibration-pending-title">
      <h2 id="calibration-pending-title">Lichtabgleich noch nicht bestätigt</h2>
      <p role="alert">Betroffene Leuchten: ${request.devices.map(id=>this.name(id)).join(" / ")}. Prüfe die laufenden Wiedergaben und das tatsächliche Licht. Keine neue Startanfrage wird gesendet.</p>
      ${same?html`<button class="primary" ?disabled=${!this.online||this.busy} @click=${()=>{if(this.pendingStart===request)void this.send(request);}}>Gleiche Vergleichsanfrage prüfen</button>`:html`<p role="alert">Die Anfrage gehört zu einer früheren Engine. Sie wird nicht erneut gesendet.</p>`}
      <button @click=${()=>this.jump("running")}>Aktive Wiedergaben prüfen</button>
      <details><summary>Vergleichsanfrage verwerfen</summary><p>Verwerfen stoppt keinen Vergleich und ändert kein Licht. Prüfe zuerst die beiden Leuchten und gegebenenfalls die Wiederherstellung.</p>
        <label><input type="checkbox" .checked=${!!this.calibrationDiscard} @change=${(e:Event)=>this.calibrationDiscard=(e.target as HTMLInputElement).checked}> Ich habe die Vergleichsleuchten geprüft.</label>
        <button ?disabled=${this.busy||!this.online||!this.calibrationDiscard} @click=${()=>{if(this.pendingStart===request&&this.calibrationDiscard&&!this.busy&&this.online){this.pendingStart=undefined;this.calibrationDiscard=false;this.status="Vergleichsanfrage bewusst verworfen. Keine Leuchte verändert.";void this.refresh(true);}}}>Vergleichsanfrage bewusst verwerfen</button>
      </details></section>`;
  }
  private sceneQuickPending(){
    const p=this.pendingStart;
    return p?.op==="scene_start"&&p.request_id===this.quickRequest?p:undefined;
  }
  private retryQuickSceneStart(p:SceneStart){
    if(this.sceneQuickPending()!==p||!this.online||this.busy||p.instance_id!==this.snapshot?.instance_id)return;
    this.quickDiscard=false;void this.send(p);
  }
  private discardQuickSceneStart(p:SceneStart,instance:string|undefined){
    if(this.sceneQuickPending()!==p||!this.quickDiscard||!this.online||this.busy||
       !instance||instance!==this.snapshot?.instance_id)return;
    this.pendingStart=undefined;this.quickRequest=undefined;this.quickScene=undefined;this.quickRefusal=undefined;this.uncertainSceneRequest=undefined;this.quickDiscard=false;
    this.status="Offene Anfrage bewusst verworfen. Keine neue Lichtänderung angefordert.";this.jump("home");void this.refresh(true);
  }
  private renderQuickPlay(){
    const q=this.quickSelection,problem=this.quickProblem(),pending=this.sceneQuickPending(),instance=this.snapshot?.instance_id;
    const valid=pending?.instance_id===instance;
    return html`<section class="quick-play" id="play" tabindex="-1" aria-labelledby="play-title">
      <h2 id="play-title">${q?.scene.name??"Lichtstimmung auswählen"}</h2>
      ${q?html`<div class="play-preview" style=${"background:"+(q.scene.effect.kind==="static"?this.layerHex(q.scene.effect.color):"var(--secondary-background-color)")}></div>
      <p class="play-caption">Farbvorschau der gespeicherten Einstellung – kein Live-Lichtbild.</p>
      <h3>${q.zone.name} · ${q.zone.devices.length} ${q.scene.effect.mixed_targets?"gesteuerte Leuchten":"Leuchten"}</h3>${q.scene.effect.mixed_targets?html`<div class="play-lamps">${Object.entries(q.scene.effect.mixed_targets).map(([id,t])=>html`<span>${this.name(id)}: ${t===null?"Unverändert":t.power_off?"Aus":t.kelvin!==undefined?t.kelvin+" K · "+Math.round(t.brightness*100)+" %":"Farbe · "+Math.round(t.brightness*100)+" %"}</span>`)}</div>`:html`<p>${Math.round(q.scene.effect.brightness*100)} % eingestellte Gesamthelligkeit</p>`}
      ${q.scene.effect.mixed_targets?nothing:html`<div class="play-lamps">${q.zone.devices.map(id=>html`<span>${this.name(id)}</span>`)}</div>`}
      ${q.scene.spatial_path?html`<p>Gespeicherter Lichtweg: ${this.snapshot?.library?.spatial_paths?.find(p=>p.floorplan_id===q.scene.spatial_path?.floorplan_id&&p.path_id===q.scene.spatial_path?.path_id)?.name??"Nicht verfügbar"}</p>`:nothing}${this.quickScene?.expectedContent?html`<p>Start an geprüften Inhaltsstand gebunden.</p>`:nothing}
      ${this.effectNeedsAudio(q.scene.effect)?html`<section aria-label="Musik für gespeicherte Show"><h3>Musikquelle</h3>
        <p>Die gespeicherte Show bleibt unverändert. Wähle die Quelle für diese Wiedergabe.</p>
        <label>Musikquelle für Wiedergabe <select aria-label="Musikquelle für Wiedergabe" .value=${this.quickScene?.audioSource??""} ?disabled=${!!pending||this.busy||!this.online} @change=${(e:Event)=>this.quickAudioSource((e.target as HTMLSelectElement).value)}><option value="" .selected=${!this.quickScene?.audioSource}>Quelle auswählen</option>${(this.snapshot?.audio_sources??[]).map((a,i)=>html`<option value=${a.id} .selected=${a.id===this.quickScene?.audioSource} ?disabled=${a.status!=="live"}>${a.name} · ${this.audioStatus(a)}${(this.snapshot?.audio_sources??[]).filter(s=>s.name===a.name).length>1?" · Quelle "+(i+1):""}</option>`)}</select></label>
        ${this.quickScene?.audioSource&&!(this.snapshot?.audio_sources??[]).some(a=>a.id===this.quickScene?.audioSource)?html`<p role="status">Die ausgewählte Musikquelle ist nicht mehr verbunden. Wähle eine neue Quelle.</p>`:nothing}
        ${!(this.snapshot?.audio_sources??[]).some(a=>a.status==="live")?html`<p>Kein aktives Musiksignal. Starte die lokale Audiozuführung und aktualisiere den Status.</p><button ?disabled=${this.busy||!!pending} @click=${()=>this.refresh(true)}>Musiksignal aktualisieren</button>`:nothing}
        <small>Die Quellenauswahl startet keine Musik. Bei späterem Signalverlust gilt das vorhandene Ersatzlicht.</small>
      </section>`:nothing}
      <p>Beim Beenden: <strong>${({restore:"Ursprüngliches Licht wiederherstellen",hold:"Letztes Licht beibehalten",off:"Licht ausschalten"})[q.scene.stop_policy]}</strong></p>`:nothing}
      ${pending?html`<p role="alert">${this.busy?"Start wird geprüft. Bitte warten.":valid?"Der Ausgang der Anfrage ist noch unklar. Prüfe dieselbe Anfrage, statt eine neue Wiedergabe zu starten.":"Die Anfrage gehört zu einer früheren Lichtsteuerung. Prüfe Wiedergaben und tatsächliches Licht."}</p>
        <p>Betroffene Leuchten: ${pending.devices.map(id=>this.name(id)).join(", ")}.</p>
        <button class="primary" ?disabled=${!valid||!this.online||this.busy} @click=${()=>this.retryQuickSceneStart(pending)}>Gleiche Anfrage prüfen</button>
        <button @click=${()=>this.jump("running")}>Aktive Wiedergaben prüfen</button>
        <details><summary>Offene Anfrage verwerfen</summary><p>Nur wenn du die laufenden Wiedergaben und das tatsächliche Licht geprüft hast. Verwerfen stoppt keine Wiedergabe. Ein möglicherweise ausgeführter Start wird nicht rückgängig gemacht.</p><label><input type="checkbox" .checked=${!!this.quickDiscard} @change=${(e:Event)=>{if(this.sceneQuickPending()===pending&&this.snapshot?.instance_id===instance&&!this.busy&&this.online)this.quickDiscard=(e.target as HTMLInputElement).checked;}}> Ich habe die Wiedergaben und Leuchten geprüft.</label><button ?disabled=${this.busy||!this.online||!this.quickDiscard||!instance} @click=${()=>this.discardQuickSceneStart(pending,instance)}>Anfrage bewusst verwerfen</button></details>`:
        html`${this.quickRefusal?html`<article role="alert" class="scene-refusal"><h3>${this.quickRefusal.heading}</h3>${this.quickRefusal.rows.length?html`<p>Keine neue Wiedergabe gestartet. Prüfe die betroffenen Leuchten:</p><ul>${this.quickRefusal.rows.map(row=>html`<li><strong>${row.name}</strong> · ${row.phase}: ${row.reason}</li>`)}</ul>`:nothing}<p>Keine automatische Wiederholung. Prüfe Verbindung, Gerätemodus oder Wartungsstatus und aktualisiere die Übersicht, bevor du erneut einschaltest.</p><button ?disabled=${this.busy} @click=${()=>this.refresh(true)}>Gerätestatus aktualisieren</button><button @click=${()=>this.jump("devices")}>Geräteübersicht öffnen</button></article>`:nothing}
        ${problem?html`<p role="status">${problem}</p>`:this.quickRefusal?nothing:html`<p>Bereit. Erst beim Einschalten ändert sich das Licht.</p>`}
        <button class="primary play-action" ?disabled=${!!problem} @click=${()=>this.playQuickScene()}>Lichtstimmung einschalten</button>
        ${q?.scene.effect.kind==="mixed_static"&&!this.snapshot?.library?.scene_drafts?.some(d=>d.id===q.scene.draft_source?.draft_id&&d.scenes.some(row=>row.key===q.scene.draft_source?.scene_key))?html`<p>Kein eindeutig verknüpfter Entwurf vorhanden. Die bestehende Lichtstimmung bleibt abspielbar; keine Zuordnung anhand des Namens.</p>`:nothing}
        <button ?disabled=${!q||!this.online||this.busy||!!this.pendingStart||!!this.hasOutstandingManual||(q.scene.effect.kind==="mixed_static"&&!this.snapshot?.library?.scene_drafts?.some(d=>d.id===q.scene.draft_source?.draft_id&&d.scenes.some(row=>row.key===q.scene.draft_source?.scene_key)))} @click=${()=>{if(q){if(q.scene.effect.kind==="mixed_static")this.editFixedScene(q.scene);else{this.loadScene(q.scene.id);this.jump("setup");}}}}>Bearbeiten</button>`}
      <button @click=${()=>this.primaryWorkspace?this.showHomeMode("scenes"):this.jump("home")}>Zurück zur Auswahl</button>
    </section>`;
  }
  // Preserve deliberate disclosure across catalog refresh and filtering,
  // but never carry it to a different engine or rebound HA entity.
  private homeExpandedLamps=new Set<string>();
  private homeDisclosureKey(l:Light){return JSON.stringify([this.snapshot?.instance_id??"",l.id,l.entity_id]);}
  private toggleHomeDisclosure(e:Event,l:Light){
    e.preventDefault();const key=this.homeDisclosureKey(l);
    if(this.homeExpandedLamps.has(key))this.homeExpandedLamps.delete(key);
    else this.homeExpandedLamps.add(key);
    this.requestUpdate();
  }
  private renderHome(){
    const lib=this.snapshot?.library,lamps=this.homeLamps(),ready=new Set(this.controlLights.filter(l=>l.available).map(l=>l.id));
    const enrolled=new Set(this.snapshot?.enrolled_devices??[]),physical=this.snapshot?.physical_output_enabled===true;
    const areas=new Map<string|null,{name:string;lamps:Light[]}>();
    for(const l of lamps){
      const key=l.area_id??null;
      if(!areas.has(key))areas.set(key,{name:l.area_name??"Ohne Raumzuordnung",lamps:[]});
      areas.get(key)!.lamps.push(l);
    }
    const selected=this.homeArea!==null&&areas.has(this.homeArea)?areas.get(this.homeArea):undefined;
    const roomLamps=this.homeArea===""?lamps:selected?.lamps??[];
    const query=this.homeSearch.trim().toLocaleLowerCase("de");
    const shown=roomLamps.filter(l=>!query||[l.name,l.area_name??""].some(s=>s.toLocaleLowerCase("de").includes(query))).sort((a,b)=>physical?Number(enrolled.has(b.id))-Number(enrolled.has(a.id)):0);
    const locked=this.busy||!this.online||!!this.pendingStart||!!lib?.fault;
    const sceneQuery=this.homeSceneSearch.trim().toLocaleLowerCase("de");
    const sceneRows=(lib?.scenes??[]).filter(s=>!sceneQuery||s.name.toLocaleLowerCase("de").includes(sceneQuery));
    const roomView=()=>{const groupBinding=this.groupActionBinding();return html`      <div class="home-heading"><h3 id="home-rooms" tabindex="-1">Raum wählen</h3><button @click=${()=>this.showHomeMode("scenes")}>Zu Lichtstimmungen</button></div>
      <div class="room-grid room-filters"><button class="room-card" aria-pressed=${String(this.homeArea==="")} @click=${()=>this.selectHomeArea("")}><strong>Alle Leuchten</strong><small>${lamps.length} Leuchten</small></button>
      ${[...areas.entries()].filter(([id])=>id!==null).sort((a,b)=>a[1].name.localeCompare(b[1].name,"de")).map(([id,row])=>html`<button class="room-card" aria-pressed=${String(this.homeArea===id)} @click=${()=>this.selectHomeArea(id)}><strong>${row.name}</strong><small>${row.lamps.filter(l=>enrolled.has(l.id)).length} / ${row.lamps.length} aufgenommen</small></button>`)}</div>
      ${this.homeArea!==null?html`<div class="home-heading lights-heading"><h3>${selected?.name??"Leuchten"}</h3><span>${shown.length} von ${roomLamps.length}</span></div>`:nothing}
      ${this.homeArea===null?html`<p>Wähle einen Raum, um nur dessen Leuchten anzuzeigen. Oder öffne bewusst alle Leuchten.</p>${physical&&(this.groupRequest||this.groupSelection.length)?html`<details open><summary>Offene Gruppenauswahl</summary>${this.renderGroup([])}</details>`:nothing}`:html`<div class="home-search"><label>Leuchten suchen <input type="search" aria-label="Leuchten in der Übersicht suchen" placeholder="Name oder Raum" .value=${this.homeSearch} @input=${(e:Event)=>{this.homeSearch=(e.target as HTMLInputElement).value;this.requestUpdate();}}></label>${query?html`<button @click=${()=>{this.homeSearch="";this.requestUpdate();}}>Suche zurücksetzen</button>`:nothing}</div>
      ${physical&&this.homeArea!==null?html`<details class="group-disclosure" ?open=${!!this.groupRequest||this.groupSelection.length>0}><summary>Mehrere Leuchten gemeinsam steuern</summary>${this.renderGroup(shown)}</details>`:nothing}
      ${shown.length?html`<div class="room-grid">${shown.map((l,i)=>{const power=this.homePower(l),instance=this.snapshot?.instance_id??"",target=this.homeDisplayTarget(l),brightness=this.homeChoiceBrightness(l),observation=JSON.stringify(this.controlLights.find(row=>row.id===l.id&&row.entity_id===l.entity_id)?.observation??null),inputDisabled=!this.homeInputAvailable(l),chosen=this.groupSelection.some(x=>x.id===l.id),block=this.homeManualBlock(l),groupId=l.id,groupEntity=l.entity_id;return html`${physical&&!enrolled.has(l.id)&&(i===0||enrolled.has(shown[i-1].id))?html`<h3 class="home-unconfigured-heading">Weitere Geräte · noch nicht eingerichtet</h3>`:nothing}<article class="light-card" data-enrolled=${String(!physical||enrolled.has(l.id))} data-control-block=${block} data-selected=${String(chosen)} data-power=${power===undefined?"unknown":power?"on":"off"}><div class="lamp-title"><span class="lamp-dot" style=${target?.mode==="rgb"?"--lamp-colour:"+target.color:""} aria-hidden="true"></span><strong>${l.name}</strong></div>
      ${physical&&enrolled.has(l.id)?html`<label class="group-mark"><input type="checkbox" aria-label=${"Gemeinsam steuern: "+l.name} .checked=${this.groupSelection.some(x=>x.id===l.id)} ?disabled=${this.busy||!!this.pendingStart||(!this.groupSelection.some(x=>x.id===l.id)&&!this.groupLampAllowed(l))} @change=${(e:Event)=>this.groupToggle(groupId,groupEntity,(e.target as HTMLInputElement).checked,groupBinding)}> Gemeinsam</label>`:nothing}
      <small>${this.online&&!this.busy?"":"Zuletzt bekannt: "}${!l.available?"HA meldet nicht verfügbar":power===true?(l.observation?.power===true?"Ein (HA-Status)":"Ein · Rücklesen bestätigt"):power===false?(l.observation?.power===false?"Aus (HA-Status)":"Aus · Rücklesen bestätigt"):"Zustand nicht bestätigt"}</small>
      ${physical&&enrolled.has(l.id)&&block&&!this.busy?html`<small class="lamp-control-note">${block}</small>`:nothing}
      ${physical&&enrolled.has(l.id)&&l.transport&&l.transport.kind!=="ha_reported_dimmer"?html`<label class="home-dimmer">Helligkeit <output .value=${brightness+"%"}></output><input aria-label=${"Helligkeit: "+l.name} type="range" min="1" max="100" step="1" .value=${String(brightness)} .disabled=${live(inputDisabled)} @input=${(e:Event)=>{this.previewRange(e,v=>v+"%");this.homeBrightness(l.id,l.entity_id,instance,observation,(e.target as HTMLInputElement).valueAsNumber);}} @change=${(e:Event)=>this.homeBrightness(l.id,l.entity_id,instance,observation,(e.target as HTMLInputElement).valueAsNumber)}></label>${!target?html`<small>Regler zeigt den Ausgangswert für die nächste Änderung. Dimmen erhält die native Lichtfarbe.</small>`:nothing}`:nothing}
      ${physical&&enrolled.has(l.id)?html`<details class="lamp-advanced" ?open=${this.homeExpandedLamps.has(this.homeDisclosureKey(l))}><summary @click=${(e:Event)=>this.toggleHomeDisclosure(e,l)}>Farbe oder Weißton</summary>${this.renderHomeModeChoices(l)}</details>`:nothing}
      ${physical&&enrolled.has(l.id)&&l.transport?.kind==="ha_reported_dimmer"?html`<small>HA-Dimmer: derzeit gemeinsam dimmbar, Einzelsteuerung noch nicht unterstützt.</small>`:nothing}
      ${physical&&enrolled.has(l.id)?html`<div class="home-light-actions"><button ?disabled=${this.busy||!this.online||!!this.pendingStart||!ready.has(l.id)||l.transport?.kind==="ha_reported_dimmer"} @click=${()=>{this.selectManual(l.id);this.jump("manual");}}>Licht einstellen</button>${this.manualPendingFor(l.id)?html`<button ?disabled=${this.busy} @click=${()=>this.reviewOutstandingManual(l.id)}>Offene Änderung prüfen: ${l.name}</button>`:nothing}
      ${l.transport&&l.transport.kind!=="ha_reported_dimmer"?html`${power!==true?html`<button aria-label=${"Einschalten: "+l.name} ?disabled=${!this.homeManualAvailable(l)} @click=${()=>this.homeSwitch(l.id,l.entity_id,instance,false)}>Ein</button>`:nothing}${power!==false?html`<button aria-label=${"Ausschalten: "+l.name} ?disabled=${!this.homeManualAvailable(l)} @click=${()=>this.homeSwitch(l.id,l.entity_id,instance,true)}>Aus</button>`:nothing}`:nothing}</div>`:html`<small>${physical?"Noch nicht in LightCadence aufgenommen":"Keine physische Ausgabe"}</small><button @click=${()=>{this.deviceSearch=l.name;this.deviceFilter="all";this.jump("devices");}}>Geräteübersicht</button>`}</article>`;})}</div>`:this.homeArea!==null?html`<p>Keine Leuchten in dieser Auswahl.</p>`:nothing}
      `}
`;};
    const sceneView=()=>html`      <div class="home-heading"><h3 id="home-scenes" tabindex="-1">Lichtstimmungen</h3><div class="group-actions"><button @click=${()=>this.showHomeMode("rooms")}>Zur Raumübersicht</button><button @click=${()=>this.jump("library")}>Lichtstimmung gestalten</button></div></div>
      <label>Lichtstimmung suchen <input type="search" aria-label="Lichtstimmungen suchen" .value=${this.homeSceneSearch} @input=${(e:Event)=>this.homeSceneSearch=(e.target as HTMLInputElement).value}></label>
      ${sceneRows.length?html`<div class="room-grid">${sceneRows.map(s=>{
        if(!lib)return nothing;
        const zone=lib.zones.find(z=>z.id===s.zone_id),instance=this.snapshot?.instance_id??"",revision=lib.revision;
        const sceneId=s.id,active=this.sceneActiveSessions(sceneId),session=active.length===1?active[0]:undefined;
        const sessionId=session?.id,sessionRevision=session?.revision;
        const problem=this.sceneAdmissionProblem(s,zone,undefined,false),audio=this.effectNeedsAudio(s.effect);
        const liveAudio=this.snapshot?.audio_sources?.some(a=>a.status==="live");
        const runningLabel=active.length>1?"Mehrere Wiedergaben":session?.timeline?.ending?"Wird automatisch beendet":session?.phase==="stopping"?"Beenden ausstehend":session?.phase==="running"?"Läuft":"Zustand prüfen";
        const status=active.length?((!this.online||this.busy?"Zuletzt gemeldet: ":"")+runningLabel):problem||(audio?(liveAudio?"Musikquelle auswählen":"Noch kein aktives Musiksignal"):"Startbereit");
        return html`<article class="scene-card" data-scene-state=${active.length?"active":problem?"blocked":"ready"}><span class="scene-sample" style=${"background:"+(s.effect.kind==="static"?this.layerHex(s.effect.color):"var(--primary-color)")}></span><strong>${s.name}</strong><small>${zone?.name??"Gruppe fehlt"} · ${zone?.devices.length??0} Leuchten</small>
          <p class="scene-card-state">${status}</p>
          ${session?html`<button class="primary" aria-label=${"Lichtstimmung beenden: "+s.name} ?disabled=${!this.online||this.busy||session.timeline?.ending===true} @click=${()=>this.stopSceneFromCard(sceneId,instance,sessionId!,sessionRevision!)}>${session.phase==="stopping"?"Beenden erneut prüfen":"Beenden"}</button>`:active.length?html`<button @click=${()=>this.jump("running")}>Wiedergaben verwalten</button>`:html`<button class="primary" aria-label=${(audio?"Musikquelle wählen: ":"Einschalten: ")+s.name} ?disabled=${!!problem} @click=${()=>this.homeSceneStart(sceneId,instance,revision)}>${audio?"Musikquelle wählen":"Einschalten"}</button>`}
          <button ?disabled=${locked||!zone} @click=${()=>this.homeSceneDetails(sceneId,instance,revision)}>Details ansehen</button></article>`;
      })}</div>`:html`<p>${lib?.scenes.length?"Keine Lichtstimmungen passen zur Suche.":"Noch keine LightCadence-Lichtstimmungen gespeichert. Vorhandene HA-Szenen können getrennt geprüft und importiert werden."}</p>`}
      ${this.primaryWorkspace&&!this.catalog?.simulation_only&&lib?html`<div class="home-scene-actions"><button ?disabled=${locked} @click=${()=>this.openNativeScenes()}>HA-Szenen anzeigen</button><button @click=${()=>this.jump("devices")}>Geräteübersicht öffnen</button></div>`:html`<button @click=${()=>this.jump("devices")}>Geräteübersicht öffnen</button>`}
`;
    return html`<section class="home-summary"><h2>Dein Licht im Überblick</h2>
      ${!this.online?html`<p>Lokale Verbindung prüfen. Auswahl schaltet kein Licht ein.</p>`:nothing}
      ${this.homeMode==="scenes"?sceneView():roomView()}
    </section>`;
  }
  private buildManual(off:boolean):Manual|undefined {
    if(!this.catalog||!this.snapshot)return;
    const common={instance_id:this.snapshot.instance_id,request_id:requestId(),device_id:this.manualDevice};
    if(off) return {...common,op:"manual_off"};
    else {
      if(!Number.isInteger(this.manualBrightness) || this.manualBrightness<1 || this.manualBrightness>100) return;
      const transport=this.catalog.lights.find(l=>l.id===this.manualDevice)?.transport;
      if(transport?.white_kelvin!==undefined||(this.manualMode==="ct"&&transport?.ct_min_kelvin!==undefined&&transport?.ct_max_kelvin!==undefined)) {
        if(!Number.isInteger(this.manualKelvin)||this.manualKelvin<(transport.ct_min_kelvin??1700)||this.manualKelvin>(transport.ct_max_kelvin??6500)) return;
        return {...common,op:"manual_set",state:{power:true,kelvin:this.manualKelvin,brightness_pct:this.manualBrightness}};
      } else {
        if(!/^#[0-9a-f]{6}$/i.test(this.manualColor)) return;
        const rgb=[1,3,5].map(i=>parseInt(this.manualColor.slice(i,i+2),16));
        return {...common,op:"manual_set",state:{power:true,rgb,brightness_pct:this.manualBrightness}};
      }
    }
  }
  private manual(off:boolean){
    if(this.pendingManual){if(this.directContexts.has(this.pendingManual))this.retryManualReadback(this.pendingManual);else if(this.manualRetryReady)void this.send(this.pendingManual);return;}
    if(!this.manualCanSet||this.manualPendingFor(this.manualDevice))return;
    this.cancelManualStream();
    const target=this.buildManual(off);
    if(!target)return;
    if(this.snapshot?.sessions.some(s=>s.phase!=="stopped"&&s.devices.includes(target.device_id)))
      this.explicitHandover.add(target);
    this.manualDiscard=false;this.pendingManual=target;void this.send(target);
  }
  private setSelection(ids:string[]){
    this.chosen=[...ids];this.selectionBindings=new Map(ids.flatMap(id=>{const l=this.controlLights.find(row=>row.id===id);return l?[[id,l.entity_id] as [string,string]]:[];}));
    this.selectionIssue="";this.checkSelection();
  }
  private checkSelection(){
    if(!this.chosen.length)return;
    const invalid=this.chosen.filter(id=>{const l=this.controlLights.find(row=>row.id===id);return !l||l.entity_id!==this.selectionBindings.get(id);});
    if(invalid.length)this.selectionIssue=this.ui("Teilnehmer fehlen oder ihre Zuordnung hat sich geändert. Auswahl ausdrücklich prüfen und bestätigen.","Selected lamps missing or rebound. Explicitly confirm the selection.");
  }
  private get selectionUnavailable(){
    return this.chosen.filter(id=>{const l=this.controlLights.find(row=>row.id===id);return !l||!l.available||l.entity_id!==this.selectionBindings.get(id);});
  }
  private startProblem(devices:string[],retry=false){
    if(this.pendingStart&&!retry)return this.ui("Offene Startanfrage zuerst prüfen.","Resolve the outstanding start request first.");
    if(devices.some(id=>this.manualPendingFor(id)))return this.ui("Offene Lichtänderung zuerst prüfen.","Resolve the outstanding manual request first.");
    if(!retry&&devices.some(id=>!this.controlLights.some(l=>l.id===id&&l.available)))return this.ui("Mindestens eine gewählte Leuchte ist nicht verfügbar.","A selected lamp is unavailable.");
    return "";
  }
  private toggle(id:string, checked:boolean) {
    // Removing one lamp must not silently accept a changed identity of another.
    this.chosen=checked?[...this.chosen,id]:this.chosen.filter(d=>d!==id);
    if(checked){const l=this.controlLights.find(row=>row.id===id);if(l)this.selectionBindings.set(id,l.entity_id);}
    else this.selectionBindings.delete(id);
    if(!this.chosen.length)this.selectionIssue="";
    this.checkSelection();
  }
  private get haBatchCurrent(){
    const lights=this.catalog?.spatial_lights??[];
    return this.haBatch.length>0&&this.haBatch.every(x=>lights.some(l=>l.id===x.id&&!l.setup?.configured&&l.setup?.ha_candidate_digest===x.binding_sha256&&!this.relatedLights.has(l.id)));
  }
  private toggleHABatch(l:Light,checked:boolean){
    this.haBatchReview=undefined;this.haBatchMessage="";
    this.haBatch=this.haBatch.filter(x=>x.id!==l.id);
    if(checked&&l.setup?.ha_candidate_digest&&!l.setup.configured&&!this.relatedLights.has(l.id))
      this.haBatch=[...this.haBatch,{id:l.id,binding_sha256:l.setup.ha_candidate_digest}];
  }
  private haBatchMatches(review:HAProfileReview,selection:HAProfileSelection[]=this.haBatch){
    const baseline=this.snapshot?.ha_extension_profiles??[];
    const expected=[...baseline,...selection.map(x=>({ha_registry_id:x.id,binding_sha256:x.binding_sha256,transport:"ha_reported_dimmer",interval:1}))];
    const actual=review.document.devices;
    return review.instance_id===this.snapshot?.instance_id&&actual.length===expected.length&&
      new Set(expected.map(x=>x.ha_registry_id)).size===expected.length&&
      expected.every(x=>actual.some(r=>r.ha_registry_id===x.ha_registry_id&&r.binding_sha256===x.binding_sha256&&r.transport===x.transport&&r.interval===x.interval));
  }
  private async prepareHABatch(){
    const state=this.snapshot,entry=this.entry;
    if(!this.primaryWorkspace||!this.hass||!entry||!state?.physical_output_enabled||!this.online||this.busy||!this.haBatchCurrent||this.pendingStart||this.hasOutstandingManual)return;
    const selection=structuredClone(this.haBatch),epoch=++this.epoch;
    this.refreshing=false;this.busy=true;this.haBatchReview=undefined;this.haBatchMessage="";
    try{
      const result=await this.hass.callWS<HAProfileReview>({type:"lightcadence/prepare_ha_batch",entry_id:entry,instance_id:state.instance_id,devices:selection});
      if(epoch!==this.epoch)return;
      if(result.instance_id!==state.instance_id||result.activated!==false||result.device_io!==false||result.hardware_qualified!==false||
        result.document.schema_version!==1||result.document.owner_hardware_test!==true||!this.haBatchMatches(result,selection))throw new Error("invalid preparation");
      this.haBatchReview=structuredClone(result);
      this.haBatchMessage="Aufnahme vorbereitet – noch keine Leuchte aktiviert.";
    }catch{if(epoch===this.epoch)this.haBatchMessage="Auswahl oder Gerätezuordnung geändert. Bitte aktualisieren und erneut auswählen.";}
    finally{if(epoch===this.epoch)this.busy=false;}
  }
  private exportHABatch(){
    const review=this.haBatchReview;
    if(!review||!this.haBatchCurrent||!this.online||this.busy||!this.haBatchMatches(review))return;
    const url=URL.createObjectURL(new Blob([JSON.stringify(review.document,null,2)+"\n"],{type:"application/json"}));
    const link=document.createElement("a");link.href=url;link.download="LightCadence-HA-Aufnahmekandidat.json";link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  private deviceTestAllowed(l:Light){
    const s=this.snapshot;
    return !!s?.physical_output_enabled&&this.online&&!this.busy&&!this.pendingStart&&!this.hasOutstandingManual&&
      !s.recovery_journal_fault&&!s.recovery_required?.some(r=>!r.binding_matches||r.device_id===l.id)&&
      !s.maintenance_holds?.some(r=>!r.binding_matches||r.device_id===l.id)&&
      !s.sessions.some(row=>row.phase!=="stopped"&&row.devices.includes(l.id))&&
      !!l.setup?.configured&&!l.setup.shared_ha_device&&!this.relatedLights.has(l.id)&&
      ["tuya_v35","chroma_v2","yeelight_tcp","ha_reported_dimmer"].includes(l.setup.configured_transport??"")&&
      (l.setup.configured_transport!=="ha_reported_dimmer"||l.setup.ha_channel_connected===true)&&
      this.controlLights.some(row=>row.id===l.id&&row.entity_id===l.entity_id&&row.available);
  }
  private deviceCalibrationAllowed(l:Light){
    return this.deviceTestAllowed(l)&&!!this.snapshot?.library?.calibrations&&
      !!this.snapshot?.calibration_bindings?.[l.id]&&!this.snapshot?.library?.fault&&
      l.setup?.configured_transport!=="ha_reported_dimmer"&&
      this.controlLights.find(row=>row.id===l.id)?.transport?.white_kelvin===undefined;
  }
  private prepareDeviceCalibration(l:Light){
    const s=this.snapshot;
    if(!s?.library||!this.deviceCalibrationAllowed(l))return;
    this.floorSelection={device:l.id,entity:l.entity_id,instance:s.instance_id,revision:s.library.revision,from:"devices"};
    this.calibrationOpen=true;this.jump("calibration-title");
  }
  private prepareDeviceTest(l:Light){
    if(!this.deviceTestAllowed(l))return;
    // The existing editor, start and stop paths remain the only writers.
    // This explicit selection replaces only the unsaved effect editor values.
    this.selectedZone="";this.selectedScene="";this.spatialPath="";this.loadedLibraryRevision=-1;
    this.setSelection([l.id]);this.zone="Einzeltest: "+l.name;
    this.effect="static";this.effectColor=[1,1,1];this.brightness=.3;this.period=4;
    this.stopPolicy="restore";this.audioSource="";this.templateSample="";
    this.jump("setup");
  }
  private staticTuyaReport(s:Session,id:string){
    const row=this.snapshot?.tuya_static_readback?.[id];
    if(!row||row.session_id!==s.id||row.generation!==s.generation)return nothing;
    return html`<small role="status"> · ${!this.online?"Zuletzt gemeldet: ":""}${row.outcome==="confirmed"?(row.readback_generation===undefined?"Farbe und Helligkeit nativ zurückgelesen (keine optische Bestätigung)":"Unverändertes Ziel – zuletzt nativ zurückgelesen (keine neue Messung)"):"Farb-/Helligkeitsrücklesung nicht bestätigt – Beenden und Wiederherstellung prüfen"}</small>`;
  }
  private renderDeviceCatalog(){
    const lights=this.catalog?.spatial_lights??this.catalog?.lights??[];
    const configured=(l:Light)=>l.setup?.configured??this.snapshot?.enrolled_devices?.includes(l.id)??false;
    const count=lights.filter(configured).length;
    const routeLabels:Record<string,string>={chroma_v2:"Yeelight Chroma",yeelight_tcp:"Yeelight LAN",tuya_v35:"Tuya LAN 3.5",ha_reported_dimmer:"HA-Dimmer"};
    const modeLabels:Record<string,string>={onoff:"Ein/Aus",brightness:"Dimmen",white:"Weiß",color_temp:"Farbtemperatur",hs:"Farbe (HS)",xy:"Farbe (XY)",rgb:"RGB",rgbw:"RGBW",rgbww:"RGBWW"};
    const controlsLabels:Record<string,string>={brightness:"Helligkeit",rgb:"Farben",color_temp:"Weißlicht"};
    const hintLabels:Record<string,string>={yeelight_native:"Yeelight: lokales Profil prüfen",tuya_native:"Tuya: lokales Profil prüfen",ha_output:"HA-Ausgabeweg noch nicht eingerichtet"};
    const reportReasons:Record<string,string>={unavailable:"HA meldet keinen verfügbaren Zustand",capabilities_unknown:"Fähigkeiten unbekannt",effect_active:"Geräteeigener Effekt aktiv",off_latent_state_unknown:"Ausgeschaltet – verborgene Farb-/Dimmwerte nicht sicher wiederherstellbar",mode_unknown:"Aktueller Lichtmodus unbekannt",incomplete_brightness:"Helligkeit fehlt oder ist ungültig",incomplete_color:"Farbwerte fehlen oder sind ungültig"};
    const groups=new Map<string,{name:string;rows:Light[]}>();
    const needle=this.deviceSearch.trim().toLocaleLowerCase();
    for(const light of lights){
      if(this.deviceFilter==="configured"&&!configured(light)||this.deviceFilter==="missing"&&configured(light)||this.deviceFilter==="unavailable"&&light.available)continue;
      if(needle&&![light.name,light.area_name??"",light.platform??"",light.entity_id].some(value=>value.toLocaleLowerCase().includes(needle)))continue;
      const key=light.area_id??"";
      if(!groups.has(key))groups.set(key,{name:light.area_name??"Ohne Raumzuordnung",rows:[]});
      groups.get(key)!.rows.push(light);
    }
    const sorted=[...groups.values()].sort((a,b)=>a.name.localeCompare(b.name,"de"));
    return html`<p><strong>${lights.length} sichtbare HA-Leuchten · ${count} eingerichtet · ${lights.length-count} noch nicht eingerichtet</strong></p>
      <p>${this.lastCatalogAt?"HA-Katalog empfangen um "+this.lastCatalogAt+". ":""}${!this.online||this.busy?"Zuletzt bekannter Stand. ":""}HA meldet Fähigkeiten und Zustand; das ist keine physische Prüfung. Eingerichtet bedeutet nicht hardwarequalifiziert. Ausgeblendete und deaktivierte Leuchten erscheinen bei Bedarf unter Systemdiagnose.</p>
      <label>Leuchten suchen <input type="search" aria-label="Leuchten suchen" .value=${this.deviceSearch} @input=${(e:Event)=>this.deviceSearch=(e.target as HTMLInputElement).value}></label>
      <label>Anzeige <select aria-label="Gerätestatus filtern" .value=${this.deviceFilter} @change=${(e:Event)=>this.deviceFilter=(e.target as HTMLSelectElement).value}><option value="all">Alle Leuchten</option><option value="configured">Eingerichtet</option><option value="missing">Noch nicht eingerichtet</option><option value="unavailable">HA meldet nicht verfügbar</option></select></label>
      ${this.haBatch.length?html`<section aria-label="Gemeinsame Aufnahme"><h3>${this.haBatch.length} HA-Dimmer ausgewählt</h3><p>Neue Auswahl ergänzt die vorhandenen HA-Profile. Keine Aktivierung; bestehende Profile bleiben unverändert.</p><button ?disabled=${!this.haBatchCurrent||!this.online||this.busy||!!this.pendingStart||!!this.hasOutstandingManual} @click=${()=>this.prepareHABatch()}>Auswahl gemeinsam vorbereiten</button><button ?disabled=${this.busy} @click=${()=>{this.haBatch=[];this.haBatchReview=undefined;this.haBatchMessage="";}}>Auswahl leeren</button>${this.haBatchReview&&(!this.haBatchCurrent||!this.haBatchMatches(this.haBatchReview))?html`<p role="status">Die Geräteprofile haben sich geändert. Auswahl erneut vorbereiten.</p>`:this.haBatchMessage?html`<p role="status">${this.haBatchMessage}</p>`:nothing}${this.haBatchReview&&this.haBatchCurrent&&this.haBatchMatches(this.haBatchReview)?html`<p>${this.haBatch.length} neue · ${this.haBatchReview.document.devices.length-this.haBatch.length} erhaltene Profile. Lokale Aktivierung ist ein separater Schritt.</p><button ?disabled=${!this.online||this.busy} @click=${()=>this.exportHABatch()}>Inaktiven Aufnahmekandidaten speichern</button>`:nothing}</section>`:nothing}
      ${!sorted.length?html`<p role="status">Keine Leuchten passen zur Auswahl.</p>`:nothing}
      ${sorted.map(group=>html`<section aria-label=${group.name}><h3>${group.name} · ${group.rows.length}</h3>
        ${group.rows.map(l=>html`<article><h4>${l.name}</h4>
          <p>${this.relatedLights.has(l.id)?"Zugeordnetes Teilgerät – keine separate Steuerung":configured(l)?"Eingerichtet":"Noch nicht eingerichtet"} · ${l.available?"HA meldet verfügbar":"HA meldet nicht verfügbar"}</p>
          <p>${configured(l)?(routeLabels[l.setup?.configured_transport??""]??"Ausgabeweg noch nicht gemeldet"):(hintLabels[l.setup?.suggested_route??""]??"Klassifizierung noch nicht verfügbar")}</p>
          ${l.setup?.configured_transport==="ha_reported_dimmer"?html`<p>${l.setup.ha_channel_retired?"HA-Verbindung nach Unterbrechung gesperrt – Wiederherstellung prüfen":l.setup.ha_channel_connected?"HA-Verbindung aktiv – nur statisches Dimmen":"HA-Verbindung nicht aktiv – Einrichtung prüfen"}</p>`:nothing}
          ${configured(l)&&l.setup?.configured_controls?html`<p><strong>In LightCadence: ${l.setup.configured_controls.controls.map(m=>controlsLabels[m]).filter(Boolean).join(" · ")}</strong>${l.setup.configured_controls.white_kelvin!==undefined?" · Festes Weißlicht":""}${l.setup.configured_controls.static_only?" · Nur statisch":""}</p><small>Aus vorhandenem Geräteprofil, keine neue Geräteabfrage.</small>`:html`<p>Gemeldete Fähigkeiten: ${l.setup?.capabilities.color_modes.map(m=>modeLabels[m]).filter(Boolean).join(" · ")||"Nicht bekannt"}</p>`}
          ${configured(l)&&this.snapshot?.calibration_coverage?.devices[l.id]?.profile?html`<p>Vorhandene Kalibrierung: ${this.snapshot.calibration_coverage.devices[l.id].profile!.name}</p>`:nothing}
          ${!configured(l)&&l.setup?.suggested_route==="ha_output"&&l.setup.ha_reported_review?html`<p>HA-Zustandsprüfung: ${l.setup.ha_reported_review.status==="reported_snapshot"?"Gemeldeter Zustand auswertbar – Ausgabeweg noch nicht aktiv":reportReasons[l.setup.ha_reported_review.reason??""]??"Nicht auswertbar"}</p>`:nothing}
          ${l.setup?.shared_ha_device?html`<p>Mehrere Lichtentitäten am selben HA-Gerät – Zuordnung vor separater Aufnahme prüfen.</p>`:nothing}
          ${!configured(l)&&l.setup?.ha_candidate_digest&&!this.relatedLights.has(l.id)?html`<label><input type="checkbox" aria-label=${"Aufnahme auswählen: "+l.name} .checked=${this.haBatch.some(x=>x.id===l.id&&x.binding_sha256===l.setup?.ha_candidate_digest)} ?disabled=${!this.online||this.busy} @change=${(e:Event)=>this.toggleHABatch(l,(e.target as HTMLInputElement).checked)}> HA-Dimmer aufnehmen (vorbereiten)</label>`:nothing}
          ${configured(l)&&!this.relatedLights.has(l.id)?html`<button ?disabled=${!this.deviceTestAllowed(l)} @click=${()=>this.prepareDeviceTest(l)}>Einzeltest vorbereiten: ${l.name}</button><small>Ersetzt nur den ungespeicherten Effektentwurf; Licht ändert sich erst beim Start. Beim Beenden wird Wiederherstellung gewählt.</small>${this.snapshot?.calibration_bindings?.[l.id]?html`<button ?disabled=${!this.deviceCalibrationAllowed(l)} @click=${()=>this.prepareDeviceCalibration(l)}>Farbe und Helligkeit abgleichen: ${l.name}</button>`:nothing}`:nothing}
          <details><summary>Technische Details</summary><p>${l.entity_id} · ${l.platform??"HA-Integration unbekannt"} · ${observationLabel(l)}</p>
          <p>HA-Fähigkeiten: ${l.setup?.capabilities.color_modes.map(m=>modeLabels[m]).filter(Boolean).join(" · ")||"Nicht bekannt"} · Quelle: ${l.setup?.capabilities.source==="ha_state"?"HA-Zustandsattribute":l.setup?.capabilities.source==="ha_registry"?"HA-Geräteregister":"Nicht gemeldet"}</p>${l.setup?.configured_controls?.ct_min_kelvin!==undefined?html`<p>Nativer Weißlichtbereich: ${l.setup.configured_controls.ct_min_kelvin}–${l.setup.configured_controls.ct_max_kelvin} K</p>`:nothing}</details>
        </article>`)}
      </section>`)}
      <p>Die Übersicht ändert keine Leuchten. Geeignete HA-Dimmer können gemeinsam vorbereitet werden; native Profile und Aktivierung bleiben separat geprüft.</p>`;
  }
  private name(id:string) {return this.catalog?.lights.find(l=>l.id===id)?.name ?? id;}
  render() {
    const white=this.catalog?.lights.find(l=>l.id===this.manualDevice)?.transport;
    const manualLamp=this.controlLights.find(l=>l.id===this.manualDevice);
    const manualCT=white?.white_kelvin!==undefined||(this.manualMode==="ct"&&white?.ct_min_kelvin!==undefined&&white?.ct_max_kelvin!==undefined);
    const physical=this.candidateMode;
    const simulated=this.catalog?.simulation_only===true;
    const enrollment=this.catalog?.enrollment;
    const enrollmentIssues=enrollment?.filter(r=>r.status!=="registered"||r.shared_ha_device)??[];
    const active=this.snapshot?.sessions.filter(s=>s.phase!=="stopped")??[];
    const recovery=this.snapshot?.recovery_required??[];
    const maintenance=this.snapshot?.maintenance_holds??[];
    const unmatchedMaintenance=maintenance.some(r=>!r.binding_matches);
    const maintenanceBlocked=new Set(unmatchedMaintenance?(this.snapshot?.enrolled_devices??[]):maintenance.map(r=>r.device_id));
    const unmatchedRecovery=recovery.some(r=>!r.binding_matches);
    const blocked=new Set([...(unmatchedRecovery?(this.snapshot?.enrolled_devices??[]):recovery.map(r=>r.device_id)),...maintenanceBlocked]);
    const fault=this.snapshot?.recovery_journal_fault===true;
    const locked=new Set(active.flatMap(s=>s.devices));
    const formLocked=this.busy||!!this.pendingStart||fault;
    const sources=this.snapshot?.audio_sources??[];
    const lib=this.snapshot?.library;
    const libraryLocked=formLocked||!this.online||!!this.hasOutstandingManual||!!lib?.fault;
    const paths=lib?.spatial_paths?.filter(p=>p.zone_id===this.selectedZone)??[];
    const validZone=!!this.zone.trim()&&this.chosen.length>0&&!this.selectionIssue&&!this.selectionUnavailable.length;
    const validScene=!this.selectionIssue&&!this.selectionUnavailable.length&&(!this.spatialPath||!!this.editorPath)&&this.matchingZone&&this.validWhite()&&this.validTargetMasks(lib?.zones.find(z=>z.id===this.selectedZone)?.devices??[])&&(this.effect!=="timeline"||this.validTimeline())&&(this.effect!=="layered"||this.validLayers())&&!!this.sceneName.trim()&&!!lib?.zones.some(z=>z.id===this.selectedZone)&&Number.isFinite(this.period)&&this.period>0&&Number.isFinite(this.brightness)&&this.brightness>=0&&this.brightness<=1;
    const localDJPage=this.primaryWorkspace&&this.view==="audio";
    const globalActive=localDJPage?active.filter(row=>!["audio_spectrum","audio_beat"].includes(row.effect.kind)):active;
    const globalStatus=html`
        <div class="session-bar" aria-label="Aktive Wiedergabe"><strong>${this.primaryWorkspace&&!this.online?"Aktueller Wiedergabestatus unbekannt":this.primaryWorkspace&&this.busy?"Anfrage läuft – letzter gemeldeter Stand":active.length+" aktive Wiedergaben"}</strong>
          ${this.primaryWorkspace&&(!this.online||this.busy)?html`<p class="freshness" role="status">${this.snapshot?"Zuletzt gemeldet: "+active.length+" aktive Wiedergaben · Engine-Antwort "+this.lastStateAt:"Noch keine Engine-Antwort erhalten."} ${this.catalog?"HA-Katalog zuletzt empfangen: "+this.lastCatalogAt+".":""} ${!this.online?"Alle angezeigten Leuchten-, Sitzungs- und Wiederherstellungsdaten sind zuletzt bekannte Werte, keine aktuelle Bestätigung. Aktualisieren oder bei ausbleibender Antwort die Seite neu öffnen.":"Bis zur Antwort ist die neue Aktion nicht bestätigt."}</p>`:nothing}
          ${this.primaryWorkspace&&!this.online&&active.some(row=>row.scene_origin?.scene_id)?html`<details class="freshness"><summary>Alternativer Stoppweg für gespeicherte Lichtstimmungen</summary><p>Nur wenn Home Assistant die lokale Engine noch erreicht: In den HA-Entwicklerwerkzeugen die Aktion <code>lightcadence.stop_scene</code> mit der passenden <code>scene_id</code> ausführen. Die Aktion prüft die aktuelle eindeutige Sitzung. Kein garantierter Stopp bei gemeinsamem Verbindungsausfall; danach Zustand erneut prüfen.</p>${active.filter(row=>row.scene_origin?.scene_id&&active.filter(other=>other.scene_origin?.scene_id===row.scene_origin?.scene_id).length===1).map(row=>html`<p>${row.scene_origin!.scene_name}: <code>${row.scene_origin!.scene_id}</code></p>`)}</details>`:nothing}
          ${this.focused&&this.pendingStart?.request_id===this.quickRequest&&this.quickRequest?html`<button @click=${()=>this.jump("play")}>Offene Lichtstimmungsanfrage prüfen</button>`:nothing}
          ${this.focused&&this.pendingStart?.op==="calibration_start"?html`<button @click=${()=>this.jump("calibration-title")}>Offenen Lichtabgleich prüfen</button>`:nothing}
          ${this.focused&&this.musicQuickPending()?html`<button @click=${()=>this.jump("audio")}>Offene Musikstartanfrage prüfen</button>`:nothing}
          ${this.focused&&this.hasOutstandingManual&&!(this.view==="manual"&&!!this.pendingManual&&this.directContexts.has(this.pendingManual))?html`<button ?disabled=${this.busy} @click=${()=>this.reviewOutstandingManual()}>Offene Lichtänderung prüfen</button>${this.parkedManual.size?html`<small>${this.parkedManual.size+(this.pendingManual?1:0)} offene Lichtänderungen</small>`:nothing}`:nothing}
          ${this.focused&&this.pendingStart?.request_id===this.groupRequest&&this.groupRequest?html`<button @click=${()=>this.showHomeMode("rooms")}>Offene Gruppenanfrage prüfen</button>`:nothing}
          ${this.focused&&globalActive.length?html`<button @click=${()=>this.jump("running")}>Wiedergaben verwalten</button>`:nothing}
          ${this.primaryWorkspace&&!localDJPage&&sources.some(a=>a.kind==="browser_file"||a.kind==="ha_line_input")?html`<button @click=${()=>this.jump("audio")}>${sources.some(a=>a.kind==="browser_file")?"Musikdatei verwalten":"Musikquelle verwalten"}</button>`:nothing}
          ${this.simulationOpened?html`<button @click=${()=>this.jump("simulation")}>Virtuelle Vorschau</button>`:nothing}
          ${globalActive.map(row=>html`<button ?disabled=${!this.online||this.busy||row.timeline?.ending===true} @click=${()=>this.send({op:"stop",session_id:row.id,revision:row.revision})}>${this.focused&&row.phase==="stopping"?"Beenden erneut prüfen":"Beenden"}: ${row.scene_origin?.scene_name??row.zone_id}</button>`)}
          ${recovery.length||fault?html`<button @click=${()=>this.jump("recovery")}>Wiederherstellung prüfen</button>`:nothing}
        </div>
        <div class="toolbar" id="system" tabindex="-1"><p role="status" aria-live="polite">${this.focused&&this.status==="Connecting to local engine…"?"Verbindung zur lokalen Lichtsteuerung wird aufgebaut …":this.status}</p><button @click=${()=>this.refresh(true)} ?disabled=${this.busy}>${this.ui("Aktualisieren","Refresh")}</button></div>`;
    return html`
      <main class=${this.primaryWorkspace?"primary-workspace":""}>
        <header id=${this.primaryWorkspace?"home":nothing} tabindex=${this.primaryWorkspace?"-1":nothing}><div><h1>LightCadence</h1><p>${simulated?(this.catalog?.native_simulation?"Isolated HA simulation":"Synthetic local workbench"):physical?this.ui("Lokale Lichtgestaltung","Hardware test workspace"):this.ui("Virtuelle Vorschau","Live preview workspace")}</p></div><span class="badge" data-connected=${this.online?"yes":"no"}>${this.online?this.ui("Verbunden","Connected"):this.ui("Nicht verbunden","Disconnected")}</span></header>
        ${this.primaryWorkspace&&physical&&!simulated?html`<details class="notice safety-notice"><summary>Reale Lichtausgabe · Geräteabnahme offen</summary><p>Home Assistant und Google Home können das Licht unabhängig verändern. Angezeigte Farben sind Zielwerte, keine Messung. Die praktische Geräteabnahme ist noch offen; nur eingerichtete Leuchten werden gesteuert.</p></details>`:html`<p class="notice">${simulated?"SIMULATION ONLY — no real device output, hardware measurements or optical feedback. All lamps, calibration values and transport timings are synthetic. Do not reuse this library in a real installation.":physical?this.ui("Reale Lichtsteuerung für eingerichtete Leuchten. Die praktische Geräteabnahme ist noch offen. Home Assistant und Google Home können das Licht unabhängig verändern. Angezeigte Farben sind Zielwerte, keine Messung.","Hardware candidate — real lamp commands are enabled for enrolled devices only. Not hardware-qualified. Use explicit LightCadence HA actions for cooperating automations. Ordinary light services and Google Home are not intercepted. Colours are targets, not optical feedback."):this.ui("Vorschau: Es werden keine realen Leuchten gesteuert.","Preview only — no physical lamps are controlled. Colours below are engine targets, not device feedback.")}</p>`}
        ${this.primaryWorkspace?globalStatus:nothing}
        <section class="quickstart" aria-label="Schnellstart" data-overview=${String(this.primaryWorkspace&&this.view==="home")}>
          <div class="quickstart-heading"><h2 id=${this.primaryWorkspace?nothing:"home"} tabindex="-1">${this.primaryWorkspace?"Arbeitsbereiche":"Dein Licht, deine Atmosphäre"}</h2>
          ${this.focused&&this.view!=="home"?html`<button class="home-link" @click=${()=>this.jump("home")}>Zur Übersicht</button>`:nothing}</div>
          ${this.primaryWorkspace?nothing:html`<p>Wähle einen Bereich. Alle Funktionen verwenden dieselbe lokale Engine.</p>`}
          <nav aria-label="Funktionsbereiche" class=${this.focused?"focused-nav":"quick-grid"}>
          ${this.renderNavigation([{id:"manual",name:"Licht steuern",info:"Farbe und Helligkeit",available:physical},{id:"library",name:this.primaryWorkspace?"Lichtstimmungen gestalten":"Szenen",info:"Bearbeiten, speichern und vergleichen",available:!!lib},{id:"setup",name:"Effekte und Shows",info:"Verläufe, Bewegung und Timeline",available:true},{id:"audio",name:"Musik",info:"Lokale Audioquelle",available:true},{id:"floorplan",name:"Grundriss",info:"Räume und Lichtwege",available:!!lib?.floorplans},{id:"calibration-title",name:"Kalibrierung",info:"Farben und Weißlicht abstimmen",available:physical&&!!lib?.calibrations&&!!this.snapshot?.calibration_bindings},{id:"devices",name:this.primaryWorkspace?"Geräte verwalten":"Geräte",info:"Leuchten hinzufügen und testen",available:!!this.catalog},{id:"teststudio",name:"Teststudio",info:"Gezielte Vergleiche und Diagnose",available:physical&&!simulated},{id:"system",name:"System und Wartung",info:"Verbindung, Schutz und Diagnose",available:true}])}
          </nav>
        </section>
        ${!this.primaryWorkspace?globalStatus:nothing}
        ${this.primaryWorkspace?html`<section class="device-page" aria-labelledby="devices" ?hidden=${!this.visible("devices")}><h2 id="devices" tabindex="-1">Geräte verwalten</h2>${this.renderDeviceCatalog()}</section>`:html`<details id="devices" tabindex="-1" ?hidden=${!this.visible("devices")}><summary>Gerätekatalog · alle registrierten Leuchten</summary>
          <p>${this.primaryWorkspace&&this.lastCatalogAt?"HA-Katalog empfangen um "+this.lastCatalogAt+". ":""}${this.primaryWorkspace&&(!this.online||this.busy)?"Zuletzt bekannter Katalog. ":""}HA-Status ist keine Live-Erreichbarkeitsprüfung. Nicht aufgenommene Geräte bleiben sichtbar und beeinträchtigen andere Funktionen nicht.</p>
          ${(this.catalog?.spatial_lights??this.catalog?.lights??[]).map(l=>html`<article><h3>${l.name}</h3><p>${this.relatedLights.has(l.id)?"Zugeordnetes Teilgerät":this.snapshot?.enrolled_devices?.includes(l.id)?"Für LightCadence konfiguriert":"Noch kein lokaler Ausgabepfad konfiguriert"} · ${l.available?"HA meldet verfügbar":"HA meldet nicht verfügbar"}</p><details><summary>Technische Details</summary><p>${l.entity_id} · ${l.platform??"HA-Integration unbekannt"} · ${observationLabel(l)}</p>${!this.snapshot?.enrolled_devices?.includes(l.id)&&["tuya","localtuya","tuya_local"].includes(l.platform??"")?html`<p>Tuya: Der lokale Treiber ist vorhanden. Für diese Leuchte fehlt noch ein geprüftes lokales Geräteprofil. HA-Verfügbarkeit allein bestätigt keine kompatible LAN-Version, Datenpunkte oder Wiederherstellung. Einrichtung erfolgt separat lokal; keine Zugangsdaten im Panel eingeben.</p>`:nothing}</details></article>`)}
        </details>`}
        ${physical&&!simulated&&this.visible("teststudio")?this.renderStudio():nothing}
        <div class="system-details" ?hidden=${!this.visible("system")}>
        ${physical&&enrollment?html`<details><summary>Enrollment diagnostics · ${enrollment.length} enrolled · ${enrollmentIssues.length} need review</summary>
          <p>Read-only HA registry and cached light state, as of the last full refresh. Refresh to inspect changes. No live LAN probe or optical confirmation. Shared HA devices may represent independent channels; verify their physical identity before enrollment.</p>
          ${enrollment.map(r=>html`<article><h3>${r.name??"Missing enrolled registry ID"}</h3><p>${r.entity_id??r.id} · ${({registered:"Registered in HA",missing_registry:"Missing registry entry",not_light:"Not a light entity",disabled:"Disabled in HA",hidden:"Hidden in HA",unavailable:"Unavailable in HA"} as Record<string,string>)[r.status]??"Unknown registration status"}${r.shared_ha_device?" · Shares an HA device — verify mapping":""}</p><p>${observationLabel(r)}</p></article>`)}
        </details>`:nothing}

        ${physical&&!simulated&&this.snapshot?.communication_budgets&&Object.keys(this.snapshot.communication_budgets).length?html`<details><summary>Local communication budgets</summary><p>Rolling native TCP attempts include state reads and control writes by this engine. External clients are not measured; a configured reserve is not a shared HA quota guarantee. Restart loses process-local history.</p>${Object.entries(this.snapshot.communication_budgets).map(([id,b])=>html`<article><h3>${this.name(id)}</h3><p>${b.attempts}/${b.local_limit} local attempts per ${b.window_seconds} s · ${b.reserved} reserved · ${b.remaining} remaining · ${b.rejected} budget denials</p><p>Native device cap ${b.native_device_limit} · connection cap ${b.native_connection_limit} · external reserve ${b.external_reserve} · control headroom ${b.control_headroom} · continuous local ceiling ${b.continuous_limit}</p></article>`)}</details>`:nothing}
        ${physical&&!simulated&&this.snapshot?.communication_budgets&&Object.keys(this.snapshot.communication_budgets).length?html`<details><summary>Yeelight quota maintenance</summary><p>Preventive uptime review using the already-loaded diagnostic-only Quota Guard. Automatic HA cache review does not poll lamps or restart them. Evidence is not hardware acceptance.</p>${this.online&&this.snapshot?.quota_monitor?html`<p role="status">Automatic cache review: ${this.snapshot.quota_monitor.status.replaceAll("_"," ")}${this.snapshot.quota_monitor.review_age_seconds!==undefined?" · "+Math.round(this.snapshot.quota_monitor.review_age_seconds)+" s since review":""}</p>${this.snapshot.quota_monitor.fleet_plan?this.renderFleetPlan(this.snapshot.quota_monitor.fleet_plan):nothing}`:nothing}<button ?disabled=${!this.online||this.busy||this.quotaPending} @click=${()=>this.reviewQuota()}>Review quota maintenance</button><p role="status">${this.quotaMessage}</p>${this.online&&this.quotaReview?.instance_id===this.snapshot.instance_id?html`<p>Historical manual evidence — not a current maintenance plan. Provider at review: ${this.quotaReview.provider_status.replaceAll("_"," ")}</p>${Object.entries(this.quotaReview.quota_maintenance_review.devices).map(([id,r])=>html`<article><h3>${this.name(id)}</h3><p>${r.uptime_status.replaceAll("_"," ")} · ${r.provider_status.replaceAll("_"," ")}</p><p>Reported uptime at review: ${r.reported_uptime_seconds===null?"unknown":(r.reported_uptime_seconds/86400).toFixed(2)+" days"} · observation age at review: ${r.sample_age_seconds===null?"unknown":Math.round(r.sample_age_seconds)+" s"}</p><p>Native quota rejections at review: ${r.native_quota_rejections} · admission hold: ${Math.ceil(r.native_quota_hold_seconds)} s</p><p>Restart blocked at review: ${r.maintenance_blockers.map(x=>x.replaceAll("_"," ")).join(" · ")}</p></article>`) }`:nothing}</details>`:nothing}
        ${physical&&!simulated&&(maintenance.length||(this.snapshot?.maintenance_supported_devices?.length??0)>0)?html`<details ?open=${maintenance.length>0}><summary>Local maintenance reservation · ${maintenance.length} active</summary><p>Durable LightCadence exclusion only. No reboot is dispatched or authorized. Ordinary HA light services, OEM apps and the external Quota Guard are not locked. Do not execute an external restart using this reservation as permission.</p>${unmatchedMaintenance?html`<p role="alert">Maintenance binding changed — new LightCadence operations blocked until the original binding is reconciled.</p>`:nothing}${maintenance.map(r=>html`<article><h3>${this.name(r.device_id)}</h3><p>${r.phase==="reserved_no_dispatch"?"Reserved — no restart dispatched":"Restart outcome uncertain — keep reservation until verified"} · ${r.binding_matches?"Binding matches":"Binding unresolved"}</p>${r.phase!=="reserved_no_dispatch"?html`<p>Cancellation unavailable: independent reconciliation required.</p>`:this.maintenanceCancelId===r.record_id?html`<p>Confirm only if no restart or other external maintenance was attempted.</p><button ?disabled=${!this.online||this.busy||fault||!r.binding_matches} @click=${()=>this.send({op:"maintenance_cancel_unused",instance_id:this.snapshot!.instance_id,device_id:r.device_id,record_id:r.record_id,no_restart_attempted:true})}>Confirm unused reservation cancellation</button><button @click=${()=>this.maintenanceCancelId=undefined}>Keep reservation</button>`:html`<button ?disabled=${!this.online||this.busy||fault||!r.binding_matches} @click=${()=>this.maintenanceCancelId=r.record_id}>Cancel unused reservation</button>`}</article>`)}${!maintenance.length?this.controlLights.filter(l=>this.snapshot?.maintenance_supported_devices?.includes(l.id)).map(l=>html`<button ?disabled=${!this.online||this.busy||fault||!!this.pendingStart||!!this.pendingManual||!!active.length||!!recovery.length} @click=${()=>this.send({op:"maintenance_hold",instance_id:this.snapshot!.instance_id,device_id:l.id})}>Reserve ${l.name} for maintenance (no restart)</button>`):nothing}</details>`:nothing}
        ${physical&&this.snapshot?.transport_metrics?html`<details><summary>Transport diagnostics</summary><p>Local transport submission timing, not optical latency. Recent bounded samples; errors and native duplicates are excluded from percentiles. Queue discards reset on lease release; other counters are process-local.</p>${Object.entries(this.snapshot.transport_metrics).map(([id,m])=>html`<article><h3>${this.name(id)}</h3><p>Samples ${m.sample_count??0}/${m.sample_capacity??256} · Submitted ${m.submitted} · Deduplicated ${m.deduplicated} · Safety blocked ${m.safety_blocked??0} · Local capacity deferrals ${m.capacity_deferred??0}</p>${(m.local_capacity_wait_seconds??0)>0?html`<p role="status">Local TCP budget: next possible capacity in ${Math.ceil(m.local_capacity_wait_seconds!)} s; no retry or reconnect queued. Newest targets only.</p>`:nothing}<p>Latency p50 / p95 / p99: ${[m.latency_p50_ms,m.latency_p95_ms,m.latency_p99_ms].map(v=>v==null?"—":v.toFixed(1)+" ms").join(" / ")}</p><p>Queue age p95: ${m.queue_age_p95_ms==null?"—":m.queue_age_p95_ms.toFixed(1)+" ms"} · Jitter p95: ${m.jitter_p95_ms==null?"—":m.jitter_p95_ms.toFixed(1)+" ms"}</p>${m.terminal_fenced||m.recovery_pending||m.recovery_checking?html`<p role="status">${this.transportRecoveryText(m)}</p>`:nothing}${m.last_error_category?html`<p>Letzter Übertragungsfehler: ${this.transportReason(m.last_error_category)} · Wiederverbindungen ${m.recovery_successes??0}/${m.recovery_attempts??0} · ohne Erfolg ${m.recovery_failures??0}</p>`:nothing}${m.last_stop_error_category?html`<p>Letzter Wiederherstellungsfehler: ${this.transportReason(m.last_stop_error_category)}</p>`:nothing}<p>Queued ${m.queued} · In flight ${m.in_flight} · Discarded ${m.discarded} · Errors ${m.errors+m.prepare_errors} · Unconfirmed stops ${m.stop_unconfirmed} · Cleanup errors ${m.cleanup_errors}</p></article>`)}</details>`:nothing}
        </div>
        ${!this.focused&&lib?.floorplans?html`<button aria-expanded=${String(this.floorplanOpen)} @click=${()=>this.floorplanOpen=!this.floorplanOpen}>${this.floorplanOpen?"Hide floorplan editor":"Open floorplan editor"}</button>`:nothing}
        ${lib?.floorplans?html`<section ?hidden=${!this.floorplanOpen||!this.visible("floorplan")} aria-labelledby="floorplan"><h2 id="floorplan" tabindex="-1">${this.ui("Grundriss und Lichtgestaltung","Floorplan editor")}</h2>
          ${this.focused?html`<p>Leuchten und Lichtwege auswählen, ohne dadurch Licht einzuschalten.</p><button @click=${()=>this.jump("setup")}>Auswahl im Effekteditor öffnen</button>${this.workspaceScope==="primary"?html`<button @click=${()=>{this.simulationOpened=true;this.jump("simulation");}}>Optionale virtuelle Vorschau</button>`:nothing}`:nothing}<lightcadence-floorplan .library=${lib} .lights=${this.catalog?.spatial_lights??this.catalog?.lights??[]} .instanceId=${this.snapshot?.instance_id??""} .disabled=${libraryLocked} .targetColors=${Object.fromEntries(Object.entries(this.snapshot?.targets??{}).map(([id,v])=>[id,color(v.target)]))} .coverage=${this.online?this.snapshot?.calibration_coverage:undefined} .sceneReview=${this.spatialReview} .calibrationDisabled=${libraryLocked||!physical} @floorplan-calibration=${(e:CustomEvent<{device:string;instance:string;revision:number}>)=>this.stageFloorCalibration(e)} .selectionDisabled=${formLocked||!this.online} @floorplan-selection=${(e:CustomEvent<{devices:string[];zone_id:string|null;name:string}>)=>this.selectFloor(e)} @floorplan-command=${(e:CustomEvent<LibraryCommand>)=>this.send(e.detail)}></lightcadence-floorplan></section>`:nothing}
        ${this.primaryWorkspace&&this.pendingStart?.op==="calibration_start"&&this.visible("calibration-title")?this.renderPendingCalibration(this.pendingStart):nothing}
        ${physical&&lib?.calibrations&&this.snapshot?.calibration_bindings?html`${!this.focused?html`<button aria-expanded=${String(this.calibrationOpen)} @click=${()=>this.calibrationOpen=!this.calibrationOpen}>${this.calibrationOpen?"Hide calibration":"Open calibration assistant"}</button>`:nothing}<section ?hidden=${!this.calibrationOpen||!this.visible("calibration-title")} aria-labelledby="calibration-title"><h2 id="calibration-title" tabindex="-1">${this.ui("Farben und Weißlicht abstimmen","Calibration assistant")}</h2>${this.focused?html`<p>Referenz und Vergleichsleuchte auswählen. Erst ein ausdrücklicher Vergleich startet Licht; Entwürfe bleiben bis zur Freigabe inaktiv.</p>`:nothing}<lightcadence-calibration .german=${this.focused} .floorSelection=${this.floorSelection} .lights=${this.controlLights} .snapshot=${this.snapshot} .projection=${this.calibrationProjection} .disabled=${formLocked||!this.online||!!this.hasOutstandingManual} .stopDisabled=${!this.online||this.busy} @calibration-command=${(e:CustomEvent<CalibrationCommand>)=>this.send(e.detail)} @calibration-selection-consumed=${(e:CustomEvent<CalibrationSelection>)=>{if(e.detail===this.floorSelection)this.floorSelection=undefined;}}></lightcadence-calibration></section>`:nothing}
        ${this.simulationOpened&&this.workspaceScope==="primary"?html`<section id="simulation" tabindex="-1" ?hidden=${!this.visible("simulation")}><h2>Virtuelle Vorschau · optional</h2><p>Benötigt eine separat eingerichtete Simulationsengine. Diese Vorschau verwendet keine realen Geräte und keine produktive Bibliothek. Für die reale Anwendung ist sie nicht erforderlich.</p><button @click=${()=>this.jump("floorplan")}>Zurück zum Grundriss</button><lightcadence-simulation-panel .hass=${this.hass}></lightcadence-simulation-panel></section>`:nothing}
        ${this.view==="home"?this.renderHome():nothing}
        ${this.view==="play"?this.renderQuickPlay():nothing}
        <div class="workspace ${this.focused?"focused-workspace":""}" ?hidden=${this.focused&&!["setup","library","running","audio","system","manual"].includes(this.view)}>
          <section ?hidden=${!this.visible("setup")} aria-labelledby="setup"><h2 id="setup" tabindex="-1">${this.ui("Effekte und Shows",physical?"New zone show":"New zone preview")}</h2>${this.focused?html`<p>Wähle die Leuchten und gestalte ihren Effekt. Änderungen werden erst durch Start oder Speichern wirksam.</p><div class="group-actions"><button @click=${()=>this.jump("library")}>Zu Szenen und Gruppen</button>${this.primaryWorkspace?html`<button @click=${()=>this.jump("audio")}>Musikquellen öffnen</button>`:nothing}</div>`:nothing}
            ${this.focused&&lib?html`<label>Vorhandene Gruppe <select aria-label="Showgruppe laden" .value=${this.selectedZone} ?disabled=${libraryLocked} @change=${(e:Event)=>{const id=(e.target as HTMLSelectElement).value;if(id)this.loadZone(id);}}><option value="">Gruppe auswählen</option>${lib.zones.map(z=>html`<option value=${z.id}>${z.name}</option>`)}</select></label>`:nothing}
            <label>${this.ui("Gruppenname","Zone name")} <input aria-label=${this.ui("Gruppenname","Zone name")} title="Label for this independent preview session" .value=${this.zone} ?disabled=${formLocked} @input=${(e:Event)=>this.zone=(e.target as HTMLInputElement).value}></label>
            <label>${this.ui("Lichteffekt","Effect")} <select aria-label=${this.ui("Lichteffekt","Effect")} .value=${this.effect} ?disabled=${formLocked} @change=${(e:Event)=>this.effect=(e.target as HTMLSelectElement).value}>${Object.entries(descriptions).map(([key,title])=>html`<option value=${key} .selected=${key===this.effect}>${this.focused?({rainbow:"Regenbogen",scanner:"Lauflicht",pulse:"Pulsieren",audio_spectrum:"Musikreaktiv",audio_beat:"Beat-Akzente",static:"Einfarbig",white:"Weißlicht",layered:"Mehrschichtige Szene",timeline:"Zeitablauf-Studio"} as Record<string,string>)[key]??title:title}</option>`)}</select></label>
            ${this.needsAudio()?this.primaryWorkspace?html`<label>Musikquelle <select aria-label="Musikquelle" .value=${this.audioSource} ?disabled=${formLocked} @change=${(e:Event)=>this.audioSource=(e.target as HTMLSelectElement).value}><option value="">Musikquelle auswählen</option>${sources.map(s=>html`<option value=${s.id} .selected=${s.id===this.audioSource}>${s.name} · ${this.audioStatus(s)}</option>`)}</select></label>${!this.audioReady()?html`<p role="status">Für einen neuen Musikshow-Start wird ein aktives Signal benötigt.</p><button @click=${()=>this.jump("audio")}>Musikquellen prüfen</button>`:html`<p role="status">Musiksignal bereit. Wähle die Leuchten und starte die Show.</p>`}`:html`<label>Audio source <select aria-label="Audio source" .value=${this.audioSource} ?disabled=${formLocked} @change=${(e:Event)=>this.audioSource=(e.target as HTMLSelectElement).value}><option value="" .selected=${this.audioSource===""}>Select local PCM source</option>${sources.map(s=>html`<option value=${s.id} .selected=${s.id===this.audioSource}>${s.name} · ${s.status}</option>`)}</select></label>${!this.audioReady()?html`<p role="status">A new audio show requires an active PCM signal.</p>`:nothing}<p>No audio is captured by this panel. ${simulated?(this.catalog?.native_simulation?"Use an authorized local PCM sender; no HA audio capture.":"Use the standalone workbench local-file player above."):"Start an authorized local PCM sender or PulseAudio/PipeWire adapter first."}</p>`:html`<label>${this.ui("Dauer eines Durchlaufs (Sekunden)","Period (seconds)")} <input type="number" step="any" .value=${String(this.period)} ?disabled=${formLocked} @input=${(e:Event)=>this.period=(e.target as HTMLInputElement).valueAsNumber}></label>`}
            ${this.effect==="white"?this.primaryWorkspace?html`${this.renderWhiteChoice(this.validWhite()?this.effectKelvin:3000,1700,6500,formLocked,k=>this.effectKelvin=k,"Show: ","Show-Weißlichtregler",true)}<details class="white-expert"><summary>Erweitert · genaue Farbtemperatur</summary><label>Farbtemperatur (K) <input aria-label="Show-Farbtemperatur (K)" type="number" min="1700" max="6500" step="1" .value=${String(this.effectKelvin)} ?disabled=${formLocked} @input=${(e:Event)=>this.effectKelvin=(e.target as HTMLInputElement).valueAsNumber}></label></details><p>Gewünschter Weißton. Native Unterstützung oder kalibrierte RGB-Projektion wird beim Start geprüft.</p>`:html`<label>White temperature (K) <input aria-label="White temperature (K)" type="number" min="1700" max="6500" step="1" .value=${String(this.effectKelvin)} ?disabled=${formLocked} @input=${(e:Event)=>this.effectKelvin=(e.target as HTMLInputElement).valueAsNumber}></label><p>Native Kelvin or measured RGB white projection; overlapping white and RGB targets on the same lamp are not supported.</p>`:nothing}
            ${(["static","audio_beat"].includes(this.effect))?html`<label>${this.ui("Farbe","Static colour")} <input type="color" .value=${this.layerHex(this.effectColor)} ?disabled=${formLocked} @input=${(e:Event)=>{this.effectColor=this.fromHex((e.target as HTMLInputElement).value);this.requestUpdate();}}></label>`:nothing}
            ${this.effect==="layered"?html`<section aria-label="Layer editor"><h3>Scene layers</h3><p>Bottom to top. One mixed light target per lamp. No changes until an explicit start or save.</p>
              ${this.layers.map((l,i)=>html`<article><h3>Layer ${i+1}</h3>
                <label>Layer ${i+1} effect <select aria-label=${"Layer "+(i+1)+" effect"} .value=${l.effect.kind} ?disabled=${formLocked} @change=${(e:Event)=>this.setLeaf(i,{kind:(e.target as HTMLSelectElement).value})}>${Object.entries(descriptions).filter(([k])=>k!=="layered"&&k!=="timeline").map(([k,v])=>html`<option value=${k} .selected=${k===l.effect.kind}>${v}</option>`)}</select></label>
                ${l.effect.kind==="white"?html`<label>White temperature (K) <input aria-label=${"Layer "+(i+1)+" Kelvin"} type="number" min="1700" max="6500" step="1" .value=${String(l.effect.kelvin)} ?disabled=${formLocked} @input=${(e:Event)=>this.setLeaf(i,{kelvin:(e.target as HTMLInputElement).valueAsNumber})}></label>`:html`<label>Colour <input aria-label=${"Layer "+(i+1)+" colour"} type="color" .value=${this.layerHex(l.effect.color)} ?disabled=${formLocked} @input=${(e:Event)=>this.setLeaf(i,{color:this.fromHex((e.target as HTMLInputElement).value)})}></label>`}
                <label>Period (s) <input aria-label=${"Layer "+(i+1)+" period"} type="number" step="any" .value=${String(l.effect.period_seconds)} ?disabled=${formLocked} @input=${(e:Event)=>this.setLeaf(i,{period_seconds:(e.target as HTMLInputElement).valueAsNumber})}></label>
            <label>Brightness <input type="range" min="0" max="1" step=".01" .value=${String(l.effect.brightness)} ?disabled=${formLocked} @input=${(e:Event)=>this.setLeaf(i,{brightness:(e.target as HTMLInputElement).valueAsNumber})}> ${Math.round(l.effect.brightness*100)}%</label>
                <label>Scanner width <input type="number" min=".01" max="1" step=".01" .value=${String(l.effect.width)} ?disabled=${formLocked} @input=${(e:Event)=>this.setLeaf(i,{width:(e.target as HTMLInputElement).valueAsNumber})}></label>
                <label>Opacity <input type="range" min="0" max="1" step=".01" .value=${String(l.opacity)} ?disabled=${formLocked} @input=${(e:Event)=>this.setLayer(i,{opacity:(e.target as HTMLInputElement).valueAsNumber})}> ${Math.round(l.opacity*100)}%</label>
                <label>Blend <select aria-label=${"Layer "+(i+1)+" blend"} .value=${l.blend} ?disabled=${formLocked} @change=${(e:Event)=>this.setLayer(i,{blend:(e.target as HTMLSelectElement).value as Layer["blend"]})}><option value="over">Over</option><option value="add">Add</option><option value="max">Maximum</option></select></label>
                <p>Targets: ${l.devices===undefined?"All selected lamps":l.devices.length+" specific lamps"}</p>
                <button ?disabled=${formLocked||(!this.chosen.length&&l.devices===undefined)} @click=${()=>{const next={...l};if(next.devices===undefined)next.devices=[...this.chosen];else delete next.devices;this.layers=this.layers.map((x,j)=>i===j?next:x);}}>${l.devices===undefined?"Choose layer lamps":"Use all layer lamps"}</button>
                ${l.devices!==undefined?html`<div class="timeline-controls">${[...new Set([...this.chosen,...l.devices])].map(id=>html`<button aria-label=${"Layer "+(i+1)+" target "+this.name(id)} aria-pressed=${l.devices?.includes(id)===true} ?disabled=${formLocked} @click=${()=>this.setLayer(i,{devices:l.devices?.includes(id)?l.devices.filter(d=>d!==id):[...(l.devices??[]),id]})}>${this.name(id)}</button>`)}</div>`:nothing}
                <button aria-label=${"Move layer "+(i+1)+" down"}  ?disabled=${formLocked||i===0} @click=${()=>this.moveLayer(i,-1)}>Move down</button> <button aria-label=${"Move layer "+(i+1)+" up"} ?disabled=${formLocked||i===this.layers.length-1} @click=${()=>this.moveLayer(i,1)}>Move up</button> <button aria-label=${"Remove layer "+(i+1)} ?disabled=${formLocked} @click=${()=>this.layers=this.layers.filter((_,j)=>i!==j)}>Remove</button>
              </article>`)}
              <button ?disabled=${formLocked} @click=${()=>this.addLayer()}>Add layer</button></section>`:nothing}
            ${this.effect==="timeline"?html`<div><button ?disabled=${formLocked||!this.timelineUndo.length} @click=${()=>this.timelineHistory(false)}>${this.ui("Zeitablauf rückgängig","Undo timeline edit")}</button> <button ?disabled=${formLocked||!this.timelineRedo.length} @click=${()=>this.timelineHistory(true)}>${this.ui("Zeitablauf wiederholen","Redo timeline edit")}</button></div><lightcadence-timeline .guided=${this.primaryWorkspace} .sampleAllowed=${!libraryLocked&&!this.spatialPath&&!this.needsAudio()} @timeline-sample-select=${(e:CustomEvent<number>)=>{if(this.primaryWorkspace&&!libraryLocked&&!this.spatialPath&&!this.needsAudio()&&!this.timing.tempo_map&&Number.isFinite(e.detail)&&e.detail>=0){this.templateSample=String(e.detail);this.focusSection("prepared-effect-review");}}} .documentRevision=${this.timelineDocumentRevision} .timing=${this.timing} @timing-change=${(e:CustomEvent<Timing>)=>this.editTimeline(()=>this.timing=e.detail)} .tracks=${this.tracks} .loop=${this.timelineLoop} .locked=${formLocked} .lamps=${this.chosen.map(id=>({id,name:this.name(id)}))} @timeline-change=${(e:CustomEvent<{tracks:Track[];loop:boolean}>)=>this.editTimeline(()=>{this.tracks=e.detail.tracks;this.timelineLoop=e.detail.loop;if(this.timelineLoop)this.timelineAutoEnd=false;})}></lightcadence-timeline>${!this.timelineLoop?html`<label>${this.ui("Verhalten am Showende","End action")} <select aria-label=${this.ui("Verhalten am Showende","Timeline end action")} .value=${this.timelineAutoEnd?"stop":"wait"} ?disabled=${formLocked} @change=${(e:Event)=>this.editTimeline(()=>this.timelineAutoEnd=(e.target as HTMLSelectElement).value==="stop")}><option value="wait">${this.ui("Dunkel enden, auf Stopp warten","End dark, wait for explicit Stop")}</option><option value="stop">${this.ui("Automatisch beenden und Stoppverhalten anwenden","Automatically apply stop behaviour")}</option></select></label><p>${this.timelineAutoEnd?"At natural end, release using the selected stop behaviour. Unconfirmed device restoration requires explicit retry.":"Lamps remain reserved until Stop."}</p>`:nothing}`:nothing}
            <label>${this.ui("Helligkeit","Brightness")} <input type="range" min="0" max="1" step="0.01" .value=${String(this.brightness)} ?disabled=${formLocked} @input=${(e:Event)=>this.brightness=(e.target as HTMLInputElement).valueAsNumber}> <output>${Math.round(this.brightness*100)}%</output></label>
            ${physical?html`<label>${this.ui("Beim Beenden","Stop behaviour")} <select .value=${this.stopPolicy} ?disabled=${formLocked} @change=${(e:Event)=>this.stopPolicy=(e.target as HTMLSelectElement).value as StopPolicy}><option value="restore">${this.ui("Ursprüngliches Licht wiederherstellen","Restore original state")}</option><option value="hold">${this.ui("Letztes Licht beibehalten","Hold last state")}</option><option value="off">${this.ui("Licht ausschalten","Turn off")}</option></select></label>`:nothing}
            ${this.spatialPath&&this.editorPath&&this.snapshot?.library?.scenes.some(s=>s.id===this.selectedScene&&this.spatialKey(s.spatial_path)===this.spatialPath&&this.savedPathProblem(s))?html`<p role="alert">${this.ui("Die Geometrie dieses gespeicherten Lichtwegs hat sich geändert. Prüfe sie im Grundriss und speichere die Show bewusst erneut.","Saved spatial geometry changed. Review the floor and explicitly save the scene again.")}</p>`:nothing}
            ${this.spatialPath&&!this.editorPath?html`<p role="alert">${this.ui("Gespeicherter Lichtweg fehlt. Wähle bewusst einen anderen Weg oder die Reihenfolge.","Saved path missing. Explicitly choose a replacement or ordered lamps.")}</p><button ?disabled=${formLocked} @click=${()=>this.spatialPath=""}>${this.ui("Reihenfolge der Leuchten wählen","Use ordered lamps")}</button>`:nothing}
            ${paths.length?html`<label>Spatial effect path <select aria-label="Spatial effect path" .value=${this.spatialPath} ?disabled=${formLocked} @change=${(e:Event)=>this.spatialPath=(e.target as HTMLSelectElement).value}><option value="" .selected=${this.spatialPath===""}>Ordered lamps</option>${paths.map(p=>html`<option value=${p.floorplan_id+"/"+p.path_id} .selected=${p.floorplan_id+"/"+p.path_id===this.spatialPath} ?disabled=${!p.positions}>${p.name}${p.positions?"":" · missing placements"}</option>`)}</select></label>`:nothing}
            ${(this.effect==="timeline"||this.effect==="layered")&&!this.validTargetMasks(this.chosen)?html`<p role="alert">Every selected lamp must be targeted by a layer or nonempty track. Remove targets outside this selection.</p>`:nothing}
            <h3>${this.ui("Leuchten","Lamps")} · ${this.chosen.length} ${this.ui("ausgewählt","selected")}</h3>
            ${this.selectionIssue?html`<p role="alert">${this.selectionIssue}</p><button ?disabled=${formLocked||!this.online||this.chosen.some(id=>!this.controlLights.some(l=>l.id===id&&l.available))} @click=${()=>this.setSelection(this.chosen)}>${this.ui("Aktuelle Teilnehmer ausdrücklich bestätigen","Confirm current participants")}</button>`:nothing}
            ${this.selectionUnavailable.map(id=>html`<p>${this.name(id)} · ${this.ui("Nicht verfügbar oder Zuordnung geändert","Unavailable or rebound")} <button ?disabled=${formLocked} @click=${()=>this.toggle(id,false)}>${this.ui("Aus Auswahl entfernen","Remove from selection")}: ${this.name(id)}</button></p>`)}
            ${(!this.primaryWorkspace||this.pendingStart)&&this.startProblem(this.chosen)?html`<p role="status">${this.startProblem(this.chosen)}</p>`:nothing}
            ${this.relatedLights.size?html`<p>Related light entities are represented with their primary device on the floor, not as separate show targets.</p>`:nothing}
            ${this.controlLights.length?this.controlLights.map(l=>html`<label class="lamp"><input type="checkbox" .checked=${this.chosen.includes(l.id)} ?disabled=${formLocked||blocked.has(l.id)||(locked.has(l.id)&&!this.chosen.includes(l.id))} @change=${(e:Event)=>this.toggle(l.id,(e.target as HTMLInputElement).checked)}><span>${l.name}<small>${l.entity_id} · ${maintenanceBlocked.has(l.id)?"Maintenance reserved":blocked.has(l.id)?"Recovery required":locked.has(l.id)?(physical?"In show":"In preview"):l.available?"Available":"Unavailable in HA"}</small><small>${observationLabel(l)}</small>${l.transport?html`<small>${l.transport.kind==="tuya_v35"?"Tuya LAN 3.5":l.transport.kind==="yeelight_tcp"?"Normal Yeelight TCP":"Chroma V2 UDP"} · ${l.transport.interval_seconds}s cadence${l.transport.white_kelvin!==undefined?` · White only ${l.transport.white_kelvin} K`:""}</small>`:nothing}</span></label>`):html`<p>No registered lights available.</p>`}
            ${lib?this.renderLocalCandidates(libraryLocked):nothing}
            ${lib?this.renderEffectTemplateReview(libraryLocked):nothing}
            ${this.focused&&lib?html`<section aria-label="Show speichern und prüfen"><h3>Show speichern und prüfen</h3><p>Speichern ändert kein Licht. Wähle zuerst eine feste Gruppe, speichere die Show und prüfe dann die gespeicherte Definition.</p><button ?disabled=${libraryLocked||!validZone} @click=${()=>this.libraryWrite("zones",false,true)}>Auswahl als neue Gruppe speichern</button><label>Gespeicherte Show <select aria-label="Show laden" .value=${this.selectedScene} ?disabled=${libraryLocked} @change=${(e:Event)=>{const id=(e.target as HTMLSelectElement).value;if(id)this.loadScene(id);}}><option value="">Show auswählen</option>${lib.scenes.map(s=>html`<option value=${s.id}>${s.name}</option>`)}</select></label><label>Showname <input aria-label="Showname" .value=${this.sceneName} ?disabled=${libraryLocked} @input=${(e:Event)=>this.sceneName=(e.target as HTMLInputElement).value}></label><button ?disabled=${libraryLocked||!validScene} @click=${()=>this.libraryWrite("scenes",false,true)}>Als neue Show speichern</button><button ?disabled=${libraryLocked||!validScene||!this.selectedScene} @click=${()=>this.libraryWrite("scenes")}>Gespeicherte Show aktualisieren</button>${this.selectedScene&&physical?this.renderSavedReview(libraryLocked):nothing}</section>`:nothing}
            ${this.primaryWorkspace&&!this.pendingStart&&!this.selectionIssue?html`<p role="status">${this.startProblem(this.chosen)||(!this.online?"Engine verbinden.":fault?"Wiederherstellung zuerst klären.":!this.zone.trim()?"Einen Namen für die Show eingeben.":!this.chosen.length?"Mindestens eine Leuchte auswählen.":this.chosen.some(id=>blocked.has(id))?"Wartung oder Wiederherstellung der ausgewählten Leuchten prüfen.":this.chosen.some(id=>locked.has(id))?"Ausgewählte Leuchten gehören bereits zu einer Wiedergabe.":!this.validWhite()?"Gültigen Weißton wählen.":this.needsAudio()&&!this.audioReady()?"Aktives Musiksignal auswählen.":this.effect==="timeline"&&!this.validTimeline()?"Zeitablauf und Teilnehmer prüfen.":this.effect==="layered"&&!this.validLayers()?"Szenenschichten und Teilnehmer prüfen.":!Number.isFinite(this.period)||this.period<=0?"Gültige Durchlaufdauer wählen.":!Number.isFinite(this.brightness)||this.brightness<0||this.brightness>1?"Gültige Helligkeit wählen.":this.editorPathProblem()||"Bereit zum Starten. Die Auswahl allein verändert kein Licht.")}</p>`:nothing}
            <button class="primary" ?disabled=${!this.online||this.busy||fault||(this.pendingStart?.devices??this.chosen).some(id=>blocked.has(id))||(!this.pendingStart&&(!!this.selectionIssue||!!this.startProblem(this.chosen)||!this.zone.trim()||!this.chosen.length||this.chosen.some(id=>locked.has(id))||!(this.period>0)||!this.validWhite()||(this.primaryWorkspace&&(!Number.isFinite(this.period)||!Number.isFinite(this.brightness)||this.brightness<0||this.brightness>1||!!this.editorPathProblem()))||(this.needsAudio()&&!this.audioReady())||(this.effect==="layered"&&!this.validLayers())||(this.effect==="timeline"&&!this.validTimeline())))} @click=${()=>this.start()}>${this.pendingStart?this.ui("Gleiche Anfrage prüfen","Retry same start"):simulated?"Start simulated show":physical?this.ui("Lichtshow starten","Start hardware test"):this.ui("Vorschau starten","Start preview")}</button>
            ${this.pendingStart&&!this.busy&&this.pendingStart.op!=="calibration_start"&&this.pendingStart.request_id!==this.quickRequest&&this.pendingStart.request_id!==this.groupRequest&&!this.musicQuickPending()?html`<button @click=${()=>{this.pendingStart=undefined;this.status="Start retry cleared; refresh server state before a new start.";void this.refresh(true);this.requestUpdate();}}>Clear retry</button>`:nothing}
          </section>
          <div class="right-stack" ?hidden=${this.focused&&this.view==="setup"}>
          ${lib?html`<section ?hidden=${!this.visible("library")} aria-labelledby="library"><h2 id="library" tabindex="-1">${this.ui("Szenen und Gruppen","Zones and scenes")}</h2>${this.focused?html`<p>Gestalte eine neue Lichtstimmung oder bearbeite einen bestehenden Entwurf. Die Wiedergabe gespeicherter Lichtstimmungen findest du auf der Übersicht.</p>`:nothing}
            ${this.primaryWorkspace&&!simulated?this.renderNativeImport(libraryLocked):nothing}
            ${lib.scene_drafts?html`<lightcadence-scene-drafts .guided=${this.focused} .library=${lib} .authorLights=${this.homeLamps()} .lights=${this.catalog?.spatial_lights??this.catalog?.lights??[]} .enrolled=${this.snapshot?.enrolled_devices??[]} .instanceId=${this.snapshot?.instance_id??""} .physical=${physical} .privateReference=${this.catalog?.private_reference===true} .disabled=${libraryLocked} @scene-draft-command=${(e:CustomEvent<SceneDraftCommand>)=>this.send(e.detail)} @scene-draft-spatial=${(e:CustomEvent<SceneReview|undefined>)=>{this.draftSpatialReview=e.detail;if(this.floorSelection?.sceneGoal)this.floorSelection=undefined;if(e.detail)this.reviewSource="draft";}} @scene-draft-seed=${(e:CustomEvent<DraftSeed>)=>this.stageDraftSeed(e)} @scene-draft-calibration=${(e:CustomEvent<CalibrationSelection>)=>this.stageFloorCalibration(e)}></lightcadence-scene-drafts>`:nothing}
            <details ?open=${!this.focused}><summary>${this.ui("Gespeicherte Wiedergaben, Gruppen und HA-Import","Saved scenes, groups and HA import")}</summary>
            ${this.focused?html`<button @click=${()=>this.jump("setup")}>Im Effekteditor bearbeiten / starten</button>`:nothing}
            <p>${lib.fault?"Storage fault — editing disabled":lib.persistent?"Stored locally on engine":"Temporary library — configure local storage for persistence"}. Loading only fills the show controls.</p>
            <label>${this.ui("Gespeicherte Gruppe","Saved zone")} <select aria-label=${this.ui("Gespeicherte Gruppe","Saved zone")} .value=${this.selectedZone} ?disabled=${libraryLocked} @change=${(e:Event)=>{const id=(e.target as HTMLSelectElement).value;if(id)this.loadZone(id);else this.selectedZone="";}}><option value="" .selected=${this.selectedZone===""}>Select zone</option>${lib.zones.map(z=>html`<option value=${z.id} .selected=${z.id===this.selectedZone}>${z.name} · ${z.devices.length} lamps</option>`)}</select></label>
            <button ?disabled=${libraryLocked||!validZone} @click=${()=>this.libraryWrite("zones",false,true)}>${this.ui("Neue Gruppe speichern","Save new zone")}</button>
            <button ?disabled=${libraryLocked||!validZone||!this.selectedZone} @click=${()=>this.libraryWrite("zones")}>${this.ui("Gruppe aktualisieren","Update zone")}</button>
            <button ?disabled=${libraryLocked||!this.selectedZone||lib.scenes.some(s=>s.zone_id===this.selectedZone)} @click=${()=>this.libraryWrite("zones",true)}>${this.ui("Gruppe löschen","Delete zone")}</button>
            <label>${this.ui("Gespeicherte Lichtstimmung","Saved scene")} <select aria-label=${this.ui("Gespeicherte Lichtstimmung","Saved scene")} .value=${this.selectedScene} ?disabled=${libraryLocked} @change=${(e:Event)=>{const id=(e.target as HTMLSelectElement).value;if(id)this.loadScene(id);else this.selectedScene="";}}><option value="" .selected=${this.selectedScene===""}>Select scene</option>${lib.scenes.map(s=>html`<option value=${s.id} .selected=${s.id===this.selectedScene}>${s.name}</option>`)}</select></label>
            <label>${this.ui("Name der Lichtstimmung","Scene name")} <input aria-label=${this.ui("Name der Lichtstimmung","Scene name")} .value=${this.sceneName} ?disabled=${libraryLocked} @input=${(e:Event)=>this.sceneName=(e.target as HTMLInputElement).value}></label>
            <button ?disabled=${libraryLocked||!validScene} @click=${()=>this.libraryWrite("scenes",false,true)}>${this.ui("Neue Lichtstimmung speichern","Save new scene")}</button>
            <button ?disabled=${libraryLocked||!validScene||!this.selectedScene} @click=${()=>this.libraryWrite("scenes")}>${this.ui("Lichtstimmung aktualisieren","Update scene")}</button>
            <button ?disabled=${libraryLocked||!this.selectedScene} @click=${()=>this.libraryWrite("scenes",true)}>${this.ui("Lichtstimmung löschen","Delete scene")}</button>
            ${lib.scenes.find(s=>s.id===this.selectedScene)?.ha_source?html`<p>Imported from a native HA scene — independent copy, not synchronized.</p>`:nothing}
            ${simulated?html`<p>Native HA scene access is not available in simulation.</p>`:this.primaryWorkspace?nothing:this.renderNativeImport(libraryLocked)}
            ${physical&&this.selectedScene?this.renderSavedReview(libraryLocked):nothing}
            ${this.selectedScene&&!simulated?html`<p>HA automation scene UUID: <code style="overflow-wrap:anywhere">${this.selectedScene}</code></p><p>Use LightCadence start_scene and stop_scene actions for saved-scene automation. Quick starts use the saved scene definition, not the current editor settings.</p>`:nothing}
            </details>
          </section>`:nothing}
          <section ?hidden=${!this.visible("running")} aria-labelledby="running"><h2 id="running" tabindex="-1">${this.ui("Aktive Wiedergaben",physical?"Running shows":"Running previews")} · ${active.length}</h2>
          ${active.length?active.map(s=>html`<article data-phase=${s.phase}><h3>${s.scene_origin?.scene_name??s.zone_id}</h3><p>${this.focused?({static:"Einfarbig",mixed_static:"Feste Lichtstimmung",white:"Weißlicht",rainbow:"Regenbogen",scanner:"Lauflicht",pulse:"Pulsieren",audio_spectrum:"Musikreaktiv",audio_beat:"Beat-Akzente",layered:"Mehrschichtige Szene",timeline:"Zeitablauf"} as Record<string,string>)[s.effect.kind]??"Lichteffekt":descriptions[s.effect.kind]??s.effect.kind} · ${this.focused?(s.phase==="running"?"Läuft":s.phase==="stopping"?"Beenden ausstehend":"Zustand prüfen"):s.phase} · ${s.devices.length} ${this.ui("Leuchten","lamps")}</p>${s.effect.audio_source?html`<p>${this.focused?"Musik":"Audio"}: ${sources.find(a=>a.id===s.effect.audio_source)?.name??this.ui("Quelle nicht verbunden","Source disconnected")} · ${this.focused?(sources.find(a=>a.id===s.effect.audio_source)?this.audioStatus(sources.find(a=>a.id===s.effect.audio_source)!):"Ersatzlicht"):sources.find(a=>a.id===s.effect.audio_source)?.status??"ambient"}</p>`:nothing}
            ${s.timeline?html`<p>Timeline · ${s.timeline.playhead.toFixed(2)} / ${s.timeline.duration.toFixed(2)} s · ${s.timeline.ending?"Automatic stop in progress":s.phase==="stopping"?"Stop pending — inspect or retry explicitly":s.timeline.paused?"Paused":s.timeline.ended?"Ended — stop to release lamps":s.timeline.loop?"Looping":"Playing"}</p><progress aria-label="Timeline playhead" max=${s.timeline.duration} .value=${s.timeline.playhead}></progress>${s.timeline.clock_locked?html`<p>Absolute-time timeline · pause and seek disabled; Stop and manual lamp control remain available.</p>`:nothing}${s.timeline.beat!==undefined?html`<p>Beat ${s.timeline.beat.toFixed(2)} / ${s.timeline.duration_beats?.toFixed(2)}</p>`:nothing}${s.timeline.markers?.length?html`<div class="timeline-controls">${s.timeline.markers.map(m=>html`<button ?disabled=${!this.online||this.busy||s.phase!=="running"||!!s.timeline?.clock_locked} @click=${()=>this.controlTimeline(s,"seek",m.seconds)}>${this.ui("Zeitmarke: ","Seek marker: ")}${m.name}</button>`)}</div>`:nothing}
            <div class="timeline-controls"><button ?disabled=${!this.online||this.busy||s.phase!=="running"||!!s.timeline?.clock_locked} @click=${()=>this.controlTimeline(s,s.timeline?.paused?"resume":"pause")}>${s.timeline.paused?this.ui("Fortsetzen","Resume timeline"):this.ui("Pausieren","Pause timeline")}</button>
            <button ?disabled=${!this.online||this.busy||s.phase!=="running"||!!s.timeline?.clock_locked} @click=${()=>this.controlTimeline(s,"seek",0)}>${this.ui("Zum Anfang","Seek to start")}</button>
            <form @submit=${(e:SubmitEvent)=>{e.preventDefault();const input=(e.currentTarget as HTMLFormElement).querySelector("input");if(input)this.controlTimeline(s,"seek",input.valueAsNumber);}}>
            <label>Seek to seconds <input aria-label="Seek to seconds" type="number" required min="0" max=${s.timeline.duration} step="any" ?disabled=${!this.online||this.busy||s.phase!=="running"||!!s.timeline?.clock_locked}></label>
            <button type="submit" ?disabled=${!this.online||this.busy||s.phase!=="running"||!!s.timeline?.clock_locked}>Seek timeline</button></form></div>`:nothing}
            ${this.renderLiveStatic(s)}
            ${this.renderMixer(s)}
            <div class="targets">${s.devices.map(id=>html`<div class="target"><span class="swatch" style=${"background:"+color(this.snapshot?.targets[id]?.target)}></span><span>${this.name(id)}${this.snapshot?.targets[id]?.target.kelvin!==undefined?` · ${this.snapshot.targets[id].target.kelvin} K`:""}${this.snapshot?.transport_status?.[id]?.session_id===s.id&&this.snapshot.transport_status[id]?.generation===s.generation&&this.snapshot.transport_status[id]?.outcome==="safety_blocked"?html`<strong role="status"> · ${this.ui("Ausgabe wegen ausgeschlossener Weißlichteinstellung gesperrt; vorheriges Licht kann bestehen bleiben","Output blocked by CT exclusion; previous light state may remain")}</strong>`:nothing}${this.snapshot?.transport_status?.[id]?.session_id===s.id&&this.snapshot.transport_status[id]?.generation===s.generation&&this.snapshot.transport_status[id]?.outcome==="transport_error"?html`<strong role="status"> · ${this.transportRecoveryText(this.snapshot?.transport_metrics?.[id])}</strong>`:nothing}${this.staticTuyaReport(s,id)}</span><button title="Remove this lamp from this preview only; other sessions are unaffected" ?disabled=${!this.online||this.busy} @click=${()=>this.send({op:"detach",session_id:s.id,revision:s.revision,device_id:id})}>${this.ui("Leuchte freigeben","Detach")}</button></div>`)}</div>
            ${s.comparison?.variant?html`<p role="status">Scene comparison ${s.comparison.variant} · ${s.devices.filter(id=>{const v=this.snapshot?.transport_status?.[id];return v?.session_id===s.id&&v.generation===s.generation&&(v.outcome==="submitted_unverified"||v.outcome==="deduplicated_unverified");}).length}/${s.devices.length} current transport submissions (not optical confirmation)</p><button ?disabled=${!this.online||this.busy||s.phase!=="running"||s.comparison.variant==="A"} @click=${()=>this.send({op:"calibration_scene_switch",instance_id:this.snapshot!.instance_id,session_id:s.id,revision:s.revision,variant:"A"})}>Apply A — original</button><button ?disabled=${!this.online||this.busy||s.phase!=="running"||s.comparison.variant==="B"} @click=${()=>this.send({op:"calibration_scene_switch",instance_id:this.snapshot!.instance_id,session_id:s.id,revision:s.revision,variant:"B"})}>Apply B — calibrated</button>`:nothing}
            <button class="primary" ?disabled=${!this.online||this.busy||s.timeline?.ending===true} @click=${()=>this.send({op:"stop",session_id:s.id,revision:s.revision})} title="Stop only this preview session">${this.ui(s.phase==="stopping"?"Beenden erneut prüfen":"Wiedergabe beenden",physical?"Stop show":"Stop preview")}</button>
          </article>`):html`<p>${this.ui("Keine aktive Wiedergabe. Wähle eine Lichtstimmung oder gestalte einen Effekt.",physical?"No active shows. Choose enrolled lamps and an effect to begin.":"No active previews. Choose lamps and an effect to begin.")}</p>`}
          </section>
        ${this.primaryWorkspace?this.renderPrimaryAudio(sources):html`<section ?hidden=${!this.visible("audio")} aria-labelledby="audio"><h2 id="audio" tabindex="-1">${this.ui("Musik und Audioquellen","Audio analysis")}</h2>${this.focused?html`<button @click=${()=>{this.effect="audio_spectrum";this.jump("setup");}}>Musikeffekt gestalten</button>`:nothing}<p>Local PCM · playback synchronization unverified</p>${sources.length?sources.map(s=>html`<article><h3>${s.name}</h3><p>${s.status==="live"?"Live":s.status==="lost"?"Source lost — fading to ambient":"Waiting for PCM"} · BPM ${s.bpm??"—"} · ${s.beat_count} onsets</p><p>${s.kind==="pulse_monitor"?"Digital monitor":s.kind==="pulse_microphone"?"Microphone":"PCM input"} · ${s.clock_mapping==="local_read_monotonic"?"Local read clock":"Arrival clock only"}${s.read_to_engine_seconds!=null?html` · Read-to-engine ${Math.round(s.read_to_engine_seconds*1000)} ms`:nothing}${s.transport_jitter_seconds!=null?html` · Transport jitter ${Math.round(s.transport_jitter_seconds*1000)} ms`:nothing}</p>${s.bands?.map((v,i)=>html`<label>${["Bass","Mid","Treble"][i]} <meter min="0" max="1" .value=${v}>${Math.round(v*100)}%</meter></label>`)}</article>`):html`<p>No local audio source connected.</p>`}</section>`}
        ${physical&&!simulated&&(fault||recovery.length)?html`<section ?hidden=${!this.visible("system")} aria-labelledby="recovery"><h2 id="recovery" tabindex="-1">${this.ui("Wiederherstellung erforderlich","Recovery required")}</h2><p>${this.ui("Unterbrochene Wiedergaben werden nicht automatisch neu gestartet. Prüfe die Leuchte und entscheide dann, ob ihr aktuelles Licht bleiben oder der gespeicherte ursprüngliche Zustand wiederhergestellt werden soll. Das kann zwischenzeitliche Änderungen überschreiben.","Interrupted shows are never restarted automatically. Check the actual lamp before choosing to keep its current state or explicitly restore its recorded original state. Restoring may overwrite changes made outside LightCadence.")}</p>${fault?html`<p role="alert">${this.ui("Wiederherstellungsdaten nicht verfügbar. Neue Starts und Lichtänderungen sind gesperrt. Prüfe den lokalen Speicher.","Journal unavailable. New starts and manual actions are blocked. Inspect local storage and restart safely.")}</p>`:nothing}${unmatchedRecovery?html`<p role="alert">${this.ui("Gerätezuordnung der Wiederherstellung unklar. Alle neuen Lichtänderungen sind gesperrt. Prüfe die ursprüngliche Zuordnung.","Unresolved recovery binding — new starts and manual actions are blocked for all enrolled lamps. Restore the original enrollment identity before continuing.")}</p>`:nothing}${recovery.map(r=>html`<article><h3>${this.name(r.device_id)}</h3><p>Recorded: ${r.original.power?"On":"Off"} · ${Math.round(r.original.target.brightness*100)}%${r.original.kelvin!==undefined?` · ${r.original.kelvin} K`:""} · ${r.policy}</p><p>${r.binding_matches?"Identity will be rechecked":"Binding changed — recovery blocked"}</p>${(["keep","restore"] as const).map(decision=>html`<button ?disabled=${!this.online||this.busy||fault||!r.binding_matches||!this.catalog?.lights.some(l=>l.id===r.device_id)} @click=${()=>this.snapshot&&this.send({op:"recover",instance_id:this.snapshot.instance_id,device_id:r.device_id,record_id:r.record_id,decision})}>${decision==="keep"?this.ui("Aktuelles Licht beibehalten","Keep current state"):this.ui("Ursprüngliches Licht wiederherstellen","Restore recorded state")}</button> `)}</article>`)}</section>`:nothing}
        ${physical?html`<section ?hidden=${!this.visible("manual")} class="manual" aria-labelledby="manual"><h2 id="manual" tabindex="-1">${this.ui("Licht steuern","Manual lamp control")}</h2><p>${this.ui("Leuchte wählen, Farbe und Helligkeit einstellen.","Take the selected lamp out of any running show before changing it. Other lamps continue. No automatic retry after an uncertain result.")}</p>
          <label>${this.ui("Leuchte","Manual lamp")} <select aria-label=${this.ui("Leuchte","Manual lamp")} .value=${this.manualDevice} ?disabled=${this.busy} @change=${(e:Event)=>this.selectManual((e.target as HTMLSelectElement).value)}><option value="" .selected=${!this.manualDevice}>${this.ui("Leuchte auswählen","Select a lamp")}</option>${this.controlLights.map(l=>html`<option value=${l.id} .selected=${l.id===this.manualDevice}>${l.name}</option>`)}</select></label>
          ${this.primaryWorkspace?this.renderDirectManualResolution():nothing}
          ${this.focused&&white?.white_kelvin===undefined&&white?.ct_min_kelvin!==undefined&&white?.ct_max_kelvin!==undefined?html`<div class="mode-switch"><button aria-pressed=${this.manualMode==="rgb"} ?disabled=${this.busy||!!this.pendingManual} @click=${()=>{this.cancelManualStream();this.manualMode="rgb";}}>Farbe</button><button aria-pressed=${this.manualMode==="ct"} ?disabled=${this.busy||!!this.pendingManual} @click=${()=>{this.cancelManualStream();this.manualMode="ct";}}>Weißlicht</button></div>`:nothing}
          ${manualCT?this.primaryWorkspace?html`${white?.white_kelvin!==undefined?html`<p>Festes Weißlicht · ${this.whiteTone(white.white_kelvin)}</p>`:this.renderWhiteChoice(this.manualKelvin,white?.ct_min_kelvin??1700,white?.ct_max_kelvin??6500,!this.manualEditorReady,k=>{if(!this.manualEditorReady)return;this.manualKelvin=k;this.directManual("ct");},"","Weißlichtregler",true)}
<details class="white-expert"><summary>Erweitert · genaue Farbtemperatur</summary><label>${this.ui("Farbtemperatur (K)","Manual temperature (K)")} <input aria-label=${this.ui("Farbtemperatur (K)","Manual temperature (K)")} type="number" min=${white.ct_min_kelvin??1700} max=${white.ct_max_kelvin??6500} step="1" .value=${String(this.manualKelvin)} ?disabled=${!this.manualEditorReady||white.white_kelvin!==undefined} @input=${(e:Event)=>this.manualKelvin=(e.target as HTMLInputElement).valueAsNumber} @change=${()=>this.directManual("ct")}></label></details>`:html`<label>${this.ui("Farbtemperatur (K)","Manual temperature (K)")} <input aria-label=${this.ui("Farbtemperatur (K)","Manual temperature (K)")} type="number" min=${white.ct_min_kelvin??1700} max=${white.ct_max_kelvin??6500} step="1" .value=${String(this.manualKelvin)} ?disabled=${this.busy||!!this.pendingManual} @input=${(e:Event)=>this.manualKelvin=(e.target as HTMLInputElement).valueAsNumber} @change=${()=>this.directManual("ct")}></label>`:html`<label>${this.ui("Farbe","Manual colour")} <input aria-label=${this.ui("Leuchtenfarbe","Manual colour")} type="color" .value=${this.manualColor} ?disabled=${this.primaryWorkspace?!this.manualEditorReady:this.busy||!!this.pendingManual} @input=${(e:Event)=>{this.manualColor=(e.target as HTMLInputElement).value;this.directManual("rgb");}} @change=${()=>this.directManual("rgb")}></label>`}
          ${this.primaryWorkspace&&this.manualDevice&&!manualCT?this.renderColourWheel(this.manualColor,!this.manualEditorReady,hex=>{if(!this.manualEditorReady)return;this.manualColor=hex;this.directManual("rgb");},"",true):nothing}
          ${this.manualInputReady&&!manualCT?html`<div class="manual-swatches" role="group" aria-label="Direkte Farbauswahl">${[["Rot","#ff3030"],["Orange","#ff9933"],["Gelb","#ffe040"],["Grün","#40d060"],["Blau","#4080ff"],["Violett","#a060ff"],["Weiß","#ffffff"]].map(([name,value])=>html`<button aria-label=${name} aria-pressed=${String(this.manualColor===value)} style=${"background:"+value} @click=${()=>{this.manualColor=value;this.directManual("rgb");}}></button>`)}</div>`:nothing}
          <label>${this.ui("Helligkeit (%)","Manual brightness (%)")} <input aria-label=${this.ui("Leuchtenhelligkeit (%)","Manual brightness (%)")} type=${this.focused?"range":"number"} min="1" max="100" step="1" .value=${String(this.manualBrightness)} ?disabled=${this.primaryWorkspace?!this.manualEditorReady:this.busy||!!this.pendingManual} @input=${(e:Event)=>{this.manualBrightness=(e.target as HTMLInputElement).valueAsNumber;this.directManual("brightness");}} @change=${()=>this.directManual("brightness")}></label>
          ${this.focused&&manualLamp&&locked.has(manualLamp.id)?html`<p role="alert">Diese Leuchte gehört zu einer laufenden Wiedergabe. Anwenden oder Ausschalten löst nur diese Leuchte aus der Wiedergabe; die übrigen laufen weiter.</p>`:nothing}
           ${this.focused&&!(this.primaryWorkspace&&this.pendingManual&&this.directContexts.has(this.pendingManual))?html`<p>${this.manualDirectReady?(this.manualBasis?"Direkte Änderung · Farbflächen sind Vorschauen, keine optische Messung.":"Ausgangsfarbe nicht bekannt. Deine gewählte Lichtfarbe und die angezeigte Helligkeit werden verwendet."):this.manualDevice&&!this.manualSelectionMatches?"Die Gerätezuordnung oder Engine hat sich geändert. Leuchte erneut auswählen.":"Bei laufender Wiedergabe zuerst die Leuchte übernehmen. Ein geänderter Lichtzustand wird automatisch übernommen, sobald die Verbindung bereit ist."}</p><output>${this.manualBrightness}%${manualCT?" · "+(this.primaryWorkspace?this.whiteTone(this.manualKelvin):this.manualKelvin+" K"):""}</output><p role="status">${!this.online?"Keine Verbindung.":!this.manualDevice?"Zuerst eine Leuchte auswählen.":!manualLamp?.available?"HA meldet die Leuchte als nicht verfügbar.":fault||blocked.has(this.manualDevice)?"Wiederherstellung oder Wartung zuerst klären.":this.pendingStart||this.pendingManual||this.busy?"Laufende Anfrage zuerst abschließen.":!this.manualSelectionMatches?"Leuchte erneut auswählen.":this.manualDirectReady?"Direktsteuerung bereit.":"Bereit für eine ausdrückliche Änderung."}</p>`:nothing}
          ${(this.manualStreamSending||this.flights.has(this.manualDevice)&&!!this.pendingManual)?html`<p role="status">Lichtänderung läuft. Andere freie Leuchten bleiben bedienbar.</p>`:this.pendingManual&&this.primaryWorkspace&&this.directContexts.has(this.pendingManual)?nothing:this.pendingManual?html`<p>${this.ui("Betroffene Leuchte","Affected lamp")}: ${this.name(this.pendingManual.device_id)}</p>${this.pendingManual.instance_id!==this.snapshot?.instance_id?html`<p role="alert">${this.ui("Die Anfrage gehört zu einer früheren Engine. Prüfe die Leuchte und verwerfe die alte Anfrage bewusst; sie wird nicht erneut gesendet.","Old engine request; inspect the lamp and explicitly discard. No replay.")}</p>`:nothing}<button ?disabled=${!this.online||this.busy||!this.manualRetryReady} @click=${()=>this.manual(false)}>${this.ui("Gleiche Lichtänderung prüfen","Check same manual request")}</button>${this.focused?html`<p role="alert">Die vorherige Lichtänderung ist noch nicht bestätigt. Prüfe dieselbe Anfrage mit unveränderten Zielwerten, statt eine weitere Anfrage zu erstellen.</p><details><summary>Offene Anfrage verwerfen</summary><p>Das Verwerfen ändert das Licht nicht und macht eine möglicherweise ausgeführte Änderung nicht rückgängig.</p><label><input type="checkbox" .checked=${!!this.manualDiscard} @change=${(e:Event)=>this.manualDiscard=(e.target as HTMLInputElement).checked}> Ich habe die betroffene Leuchte geprüft.</label><button ?disabled=${this.busy||!this.online||!this.manualDiscard} @click=${()=>{if(!this.busy&&this.online&&this.manualDiscard&&this.pendingManual){this.pendingManual=undefined;this.pendingManualEntity=undefined;this.manualDiscard=false;this.manualBasis=undefined;this.manualKnownTarget=undefined;this.manualObservedPower=undefined;this.status="Offene Anfrage verworfen. Keine neue Lichtänderung angefordert.";}}}>Anfrage bewusst verwerfen</button></details>`:html`<button ?disabled=${this.busy} @click=${()=>{this.pendingManual=undefined;this.pendingManualEntity=undefined;this.status="Manual outcome may be uncertain. Inspect the device before a new action.";}}>Clear pending request</button>`}`:html`${!this.primaryWorkspace||!!manualLamp&&locked.has(manualLamp.id)?html`<button ?disabled=${!this.online||this.busy||fault||blocked.has(this.manualDevice)||!manualLamp?.available||!!this.pendingStart||!this.manualSelectionMatches} @click=${()=>this.manual(false)}>${this.ui(this.primaryWorkspace?"Leuchte aus Wiedergabe übernehmen":manualCT?"Weißlicht anwenden":"Farbe anwenden",manualCT?"Apply temperature and turn on":"Apply colour and turn on")}</button>`:nothing} <button ?disabled=${!this.online||this.busy||fault||blocked.has(this.manualDevice)||!manualLamp?.available||!!this.pendingStart||!this.manualSelectionMatches} @click=${()=>this.manual(true)}>${this.ui("Ausschalten","Turn off lamp")}</button>`}
        </section>`:nothing}
        </div>
        </div>
      </main>`;
  }
  static styles=workspaceStyles;
}
// The same production component, with immutable workspace selection per HA panel.
// A disconnected simulation cannot fall through to the physical catalog.
class LightCadenceHAPanel extends LightCadencePanel {constructor(){super();this.view="home";}protected override get workspaceScope(){return "primary" as const;}}
class LightCadenceSimulationPanel extends LightCadencePanel {protected override get workspaceScope(){return "simulation" as const;}}
if (!customElements.get("lightcadence-panel")) customElements.define("lightcadence-panel",LightCadencePanel);
if (!customElements.get("lightcadence-ha-panel")) customElements.define("lightcadence-ha-panel",LightCadenceHAPanel);
if (!customElements.get("lightcadence-simulation-panel")) customElements.define("lightcadence-simulation-panel",LightCadenceSimulationPanel);
