"""Read-only adapter for the reviewed Quota Guard 1.2.0 coordinator cache.

No provider installation, external module import, token read, network refresh,
forced provider schedule, service invocation or restart. Installed version is not a SHA proof.
"""
from datetime import datetime
import re
from time import time

GUARD = "yeelight_quota_guard"
REVIEWED_VERSION = "1.2.0"
MAX_OBSERVATION_AGE=900
FLEET_CLASSES=("preventive_due","overflow_attention","reported_below_threshold","unknown","risk_unestablished")


def parse_did(value):
    if type(value) is int:
        n = value
    elif isinstance(value,str) and re.fullmatch(r"(?:0[xX][0-9a-fA-F]{1,16}|[0-9]{1,20})",value):
        n = int(value,16 if value.lower().startswith("0x") else 10)
    else:
        return None
    return n if 0 < n <= 0xffffffff else None


def collect_samples(state, registry, config_entries, coordinator, now, facts=None):
    """Synchronous cache read; no await or device operation in this section."""
    devices = state.get("communication_budgets", {})
    bindings = state.get("calibration_bindings", {})
    entries = {entry.id:entry for entry in registry.values()}
    rows, samples = {}, {}
    data = getattr(coordinator,"data",None)
    current = getattr(coordinator,"_states",None)
    settings = getattr(coordinator,"settings",None)
    if getattr(settings,"prevent",None) is not False or getattr(settings,"repair",None) is not False:
        mode = "autonomous_restart_enabled_or_unknown"
    elif (getattr(coordinator,"_acting",None) is not False
            or not callable(getattr(getattr(coordinator,"_lock",None),"locked",None))
            or coordinator._lock.locked() is not False):
        mode = "restart_activity_unknown_or_active"
    # The reviewed source mutates shared BulbState records, setting checked
    # before awaiting miIO. Only examine them with all four original polling
    # semaphore slots idle; absent/changed internals fail closed.
    elif getattr(getattr(coordinator,"_parallel",None),"_value",None) != 4:
        mode = "provider_poll_active_or_unknown"
    elif getattr(coordinator,"last_update_success",None) is not True or not isinstance(data,dict) or not isinstance(current,dict):
        mode = "provider_cache_unavailable"
    else:
        mode = "diagnostic_only"
    for device in devices:
        rows[device] = mode
        if mode != "diagnostic_only":
            continue
        entry = entries.get(device)
        if (entry is None or entry.domain != "light" or entry.platform != "yeelight"
                or entry.disabled or entry.hidden or not entry.config_entry_id):
            rows[device] = "native_registry_unbound"
            continue
        core = config_entries.async_get_entry(entry.config_entry_id)
        if core is None or core.domain != "yeelight" or core.disabled_by is not None:
            rows[device] = "native_registry_unbound"
            continue
        ids = [parse_did(v) for v in (core.data.get("id"),core.unique_id) if v is not None]
        if not ids or None in ids or len(set(ids)) != 1:
            rows[device] = "native_identity_ambiguous"
            continue
        did = ids[0]
        record = data.get(did)
        if record is None or current.get(did) is not record or type(getattr(record,"did",None)) is not int or record.did != did:
            rows[device] = "provider_device_unbound"
            continue
        if getattr(record,"reachable",None) is not True:
            rows[device] = "provider_device_unreachable"
            continue
        binding = bindings.get(device,{})
        model, firmware = binding.get("model"), binding.get("firmware")
        if (not isinstance(model,str) or not model or not isinstance(firmware,str) or not firmware
                or getattr(record,"model",None) not in (model, "yeelink.light."+model)
                or getattr(record,"firmware",None) != firmware):
            rows[device] = "provider_model_or_firmware_mismatch"
            continue
        checked, life = getattr(record,"checked",None), getattr(record,"life_s",None)
        if (type(life) is not int or not 0 <= life <= 2**53-1 or not isinstance(checked,datetime)
                or checked.tzinfo is None or checked.utcoffset() is None):
            rows[device] = "provider_uptime_unknown"
            continue
        try:
            checked_at = checked.timestamp()
        except (ValueError, OverflowError, OSError):
            rows[device] = "provider_uptime_unknown"
            continue
        if not 0 <= checked_at <= now:
            rows[device] = "provider_clock_invalid"
            continue
        last_restart=getattr(record,"last_restart",None)
        if last_restart is not None and (not isinstance(last_restart,datetime)
                or last_restart.tzinfo is None or last_restart.utcoffset() is None
                or last_restart>=checked):
            rows[device]="provider_restart_after_observation"
            continue
        samples[device] = {"ha_registry_id":device,"model":model,"firmware":firmware,
                           "miio_did":did,"uptime_seconds":life,"observed_at":int(checked_at)}
        rows[device] = "provider_reported"
        if facts is not None:
            power=getattr(record,"power",None)
            facts[device]={"observed_at":int(checked_at),
                           "reported_power":power if power in ("on","off") else "unknown",
                           "native_ha_entry_loaded":getattr(getattr(core,"state",None),"value",None)=="loaded",
                           "provider_reported_immune":getattr(record,"immune",None) is True}
    return mode, rows, samples


def build_fleet_plan(response, facts, local_now):
    """Prioritize diagnostic review, never decide or schedule a restart."""
    from math import isfinite
    report=response["quota_maintenance_review"]
    if (report.get("automatic_restart_enabled") is not False
            or not isinstance(report["devices"],dict)
            or not isinstance(local_now,datetime) or local_now.tzinfo is None
            or local_now.utcoffset() is None):
        raise ValueError("invalid maintenance planning evidence")
    now=local_now.timestamp()
    window=3<=local_now.hour<5
    attempts={r["device_id"]:r for r in response.get("maintenance_attempts",[])}
    holds=response.get("maintenance_holds",[])
    rows={}
    for device, row in report["devices"].items():
        if row.get("reboot_authorized") is not False:
            raise ValueError("unexpected restart authorization")
        status=row["uptime_status"]
        fact=facts.get(device,{})
        life,age=row.get("reported_uptime_seconds"),row.get("sample_age_seconds")
        observed=fact.get("observed_at")
        matched=(row.get("sample_source")=="provider_did_matched_reported"
                 and row.get("provider_status")=="provider_reported"
                 and type(life) is int and life>=0 and type(age) in (int,float)
                 and isfinite(age) and 0<=age<=MAX_OBSERVATION_AGE
                 and type(observed) is int and 0<=now-observed<=MAX_OBSERVATION_AGE)
        classification=({"reported_maintenance_due":"preventive_due",
                         "reported_overflow_window":"overflow_attention",
                         "reported_below_preventive_threshold":"reported_below_threshold",
                         "risk_unestablished":"risk_unestablished"}.get(status,"unknown")
                        if matched else "unknown")
        blockers=list(row["maintenance_blockers"])
        # These are observed routes, never proof that every client is fenced.
        if fact.get("native_ha_entry_loaded") is True:
            blockers.append("native_ha_writer_loaded")
        blockers.append("external_guard_manual_path_unfenced")
        power=fact.get("reported_power","unknown") if matched else "unknown"
        if power!="off":
            blockers.append("cached_power_not_off")
        if not window:
            blockers.append("outside_local_preventive_window")
        if holds:
            blockers.append("another_or_existing_maintenance_hold")
        attempt=attempts.get(device)
        if attempt is not None:
            timestamp=attempt.get("dispatched_at")
            if (attempt.get("binding_matches") is not True or type(timestamp) is not int
                    or now-timestamp<6*3600 or attempt.get("outcome")!="verified"):
                blockers.append("maintenance_history_unresolved_or_cooldown")
        remaining=None
        if classification in ("preventive_due","overflow_attention","reported_below_threshold"):
            remaining=max(0,4294968-life-int(now-observed))
        rows[device]={"classification":classification,"reported_power":power,
                      "observed_at":observed if matched else None,
                      "sample_age_seconds":now-observed if matched else None,
                      "provider_reported_immune":fact.get("provider_reported_immune") is True and matched,
                      "seconds_until_rollover_if_continuous":remaining,
                      "blockers":list(dict.fromkeys(blockers))}
    return _summarize({"mode":"diagnostic_plan_only","automatic_restart_enabled":False,
                       "reviewed_at":now,"window_open":window},rows,0)


def _summarize(plan, rows, expired):
    counts=dict.fromkeys(FLEET_CLASSES,0)
    for row in rows.values():
        counts[row["classification"]]+=1
    # Stable tie break; past-overflow attention is separate from prevention.
    order=sorted((d for d,r in rows.items() if r["classification"]=="preventive_due"),
                 key=lambda d:(rows[d]["seconds_until_rollover_if_continuous"],d))
    attention=sorted(d for d,r in rows.items() if r["classification"]=="overflow_attention")
    return {**plan,"counts":counts,"preventive_review_order":order,
            "overflow_attention":attention,"expired_observations":expired,"devices":rows}


def project_fleet_plan(plan, now):
    """Age original observations, not the review timestamp. No new evidence or I/O.

    Retain reported classification only while the original sample is fresh.
    Do not infer a new threshold crossing merely from elapsed time.
    The window and other blockers remain explicitly review-time observations.
    """
    from math import isfinite
    reviewed=plan["reviewed_at"]
    if (type(now) not in (int,float) or not isfinite(now)
            or type(reviewed) not in (int,float) or not isfinite(reviewed)
            or not 0<=now-reviewed<=MAX_OBSERVATION_AGE):
        raise ValueError("maintenance review expired or clock reversed")
    rows={}
    expired=0
    for device, original in plan["devices"].items():
        row=dict(original)
        observed=row.get("observed_at")
        if observed is not None:
            if type(observed) is not int or observed>reviewed:
                raise ValueError("invalid original maintenance observation")
            age=now-observed
            row["sample_age_seconds"]=age
            if age>MAX_OBSERVATION_AGE:
                expired+=1
                row.update(classification="unknown",reported_power="unknown",
                           provider_reported_immune=False,seconds_until_rollover_if_continuous=None,
                           blockers=list(dict.fromkeys([*row["blockers"],"observation_expired","cached_power_not_off"])))
            elif row["seconds_until_rollover_if_continuous"] is not None:
                row["seconds_until_rollover_if_continuous"]=max(
                    0,row["seconds_until_rollover_if_continuous"]-int(age)+int(reviewed-observed))
        elif row["classification"]!="unknown":
            raise ValueError("maintenance classification without observation")
        rows[device]=row
    return _summarize(plan,rows,expired)


async def async_collect_review(hass, client):
    from homeassistant import loader
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util
    state = await client.state()
    devices = state.get("communication_budgets",{})
    mode, rows, samples = "provider_not_loaded", {}, {}
    facts = {}
    entries = hass.config_entries.async_entries(GUARD)
    if len(entries) > 1:
        mode = "provider_ambiguous"
    elif len(entries) == 1 and entries[0].state.value == "loaded":
        integration = await loader.async_get_integration(hass,GUARD)
        # Recheck after await; do not read a stale unloaded runtime.
        if entries[0].state.value != "loaded":
            mode = "provider_not_loaded"
        elif str(integration.version) != REVIEWED_VERSION:
            mode = "provider_version_unreviewed"
        else:
            mode, rows, samples = collect_samples(
                state,er.async_get(hass).entities,hass.config_entries,
                getattr(entries[0],"runtime_data",None),time(),facts)
    rows = {d:rows.get(d,mode) for d in devices}
    response = await client.physical_command({"op":"quota_maintenance_review",
        "instance_id":state["instance_id"],"samples":samples})
    report = response["quota_maintenance_review"]
    for d,row in report["devices"].items():
        row["provider_status"] = ("provider_did_mismatch" if row["sample_source"] == "provider_did_mismatch"
                                  else rows.get(d,"provider_unavailable"))
    return {"instance_id":response["instance_id"],"provider_status":mode,
            "provider_version_reviewed":REVIEWED_VERSION,"quota_maintenance_review":report,
            "fleet_plan":build_fleet_plan(response,facts,dt_util.now())}


async def async_review(hass,client):
    monitor=getattr(client,"quota_monitor",None)
    if monitor is not None:
        return await monitor.review()
    return await async_collect_review(hass,client)
