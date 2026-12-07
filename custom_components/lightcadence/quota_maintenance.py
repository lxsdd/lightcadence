"""Read-only adapter for the reviewed Quota Guard 1.2.0 coordinator cache.

No provider installation, external module import, token read, network refresh,
schedule, service invocation or restart. Installed version is not a SHA proof.
"""
from datetime import datetime
import re
from time import time

GUARD = "yeelight_quota_guard"
REVIEWED_VERSION = "1.2.0"


def parse_did(value):
    if type(value) is int:
        n = value
    elif isinstance(value,str) and re.fullmatch(r"(?:0[xX][0-9a-fA-F]{1,16}|[0-9]{1,20})",value):
        n = int(value,16 if value.lower().startswith("0x") else 10)
    else:
        return None
    return n if 0 < n <= 0xffffffff else None


def collect_samples(state, registry, config_entries, coordinator, now):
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
    return mode, rows, samples


async def async_review(hass, client):
    from homeassistant import loader
    from homeassistant.helpers import entity_registry as er
    state = await client.state()
    devices = state.get("communication_budgets",{})
    mode, rows, samples = "provider_not_loaded", {}, {}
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
                getattr(entries[0],"runtime_data",None),time())
    rows = {d:rows.get(d,mode) for d in devices}
    response = await client.physical_command({"op":"quota_maintenance_review",
        "instance_id":state["instance_id"],"samples":samples})
    report = response["quota_maintenance_review"]
    for d,row in report["devices"].items():
        row["provider_status"] = ("provider_did_mismatch" if row["sample_source"] == "provider_did_mismatch"
                                  else rows.get(d,"provider_unavailable"))
    return {"instance_id":response["instance_id"],"provider_status":mode,
            "provider_version_reviewed":REVIEWED_VERSION,"quota_maintenance_review":report}
