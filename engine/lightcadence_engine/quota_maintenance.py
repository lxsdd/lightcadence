"""Read-only quota maintenance review. No discovery, miIO or restart operation.

Input is externally reported evidence, not authenticated device telemetry.
A report is never permission to reboot, even when the local runtime is idle.
"""

PREVENTIVE_SECONDS = 45 * 86400
OVERFLOW_MS = 2 ** 32
MAX_SAMPLE_AGE_SECONDS = 900
RESEARCH_PROFILE = ("color4", "2.1.7_0039")


def review_uptime(profile, sample, now):
    """Classify a bound, caller-reported sample without guessing counter units."""
    applicable = (profile.model, profile.firmware) == RESEARCH_PROFILE
    result = {"risk_profile": "reported_color4_firmware" if applicable else "unestablished",
              "preventive_threshold_seconds": PREVENTIVE_SECONDS if applicable else None,
              "hypothesized_overflow_ms": OVERFLOW_MS if applicable else None,
              "uptime_status": "unknown", "reported_uptime_seconds": None,
              "sample_age_seconds": None, "device_verified": False}
    if sample is None:
        return result
    expected = {"ha_registry_id", "model", "firmware", "uptime_seconds", "observed_at"}
    if (not isinstance(sample, dict) or set(sample) != expected
            or (sample["ha_registry_id"], sample["model"], sample["firmware"])
            != (profile.ha_registry_id, profile.model, profile.firmware)):
        raise ValueError("maintenance sample binding mismatch")
    uptime, observed = sample["uptime_seconds"], sample["observed_at"]
    if (type(uptime) is not int or not 0 <= uptime <= 2**53-1
            or type(observed) is not int or not 0 <= observed <= now):
        raise ValueError("invalid reported uptime or observation time")
    age = now - observed
    result.update(reported_uptime_seconds=uptime, sample_age_seconds=age)
    if age > MAX_SAMPLE_AGE_SECONDS:
        result["uptime_status"] = "stale"
    elif not applicable:
        result["uptime_status"] = "risk_unestablished"
    elif uptime * 1000 >= OVERFLOW_MS:
        result["uptime_status"] = "reported_overflow_window"
    elif uptime >= PREVENTIVE_SECONDS:
        result["uptime_status"] = "reported_maintenance_due"
    else:
        result["uptime_status"] = "reported_below_preventive_threshold"
    return result

# Internal execution contract. No production transport is configured here.
# The injected authority must hold an actual exclusive external writer lease
# and return fresh authenticated raw miIO observations, NOT Guard cache rows.
from datetime import datetime
from .sessions import Conflict

MIN_RESTART_GAP_SECONDS=6*3600
EXECUTION_SAMPLE_AGE_SECONDS=30
BOOT_AFTER_DISPATCH_MAX_SECONDS=180


def _now(local_clock, require_window=False):
    dt=local_clock()
    if not isinstance(dt,datetime) or dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("explicit local timezone required")
    if require_window and not 3<=dt.hour<5:
        raise ValueError("outside preventive maintenance window")
    now=int(dt.timestamp())
    if not 0<=now<=2**53-1:
        raise ValueError("invalid maintenance clock")
    return now


def _raw_sample(adapter, sample, now):
    p=adapter.profile
    expected={"miio_did","model","firmware","ha_registry_id","uptime_seconds","observed_at","power"}
    if (not isinstance(sample,dict) or set(sample)!=expected
            or type(sample["miio_did"]) is not int
            or not adapter.state_port.maintenance_did_matches(p,sample["miio_did"])
            or type(sample["power"]) is not bool):
        raise ValueError("unbound raw maintenance observation")
    evidence={k:v for k,v in sample.items() if k not in ("miio_did","power")}
    review=review_uptime(p,evidence,now)
    if review["sample_age_seconds"]>EXECUTION_SAMPLE_AGE_SECONDS:
        raise ValueError("raw maintenance observation stale")
    return review


def _admit(sessions, device, record_id, phase):
    if not isinstance(device,str) or not sessions.maintenance_supported(device):
        raise ValueError("maintenance unsupported")
    journal=sessions.journal
    journal.maintenance_record(device,record_id,phase)
    if device in sessions._reserved or sessions.manager.owner(device) is not None:
        raise Conflict({device:"maintenance_operation_pending"})
    return journal,sessions._adapters[device]


async def _verify(journal, adapter, device, record_id, channel, local_clock):
    attempt=journal.maintenance_record(device,record_id,"dispatch_uncertain")
    dispatched=journal.maintenance_history[device]["dispatched_at"]
    original=journal.maintenance_original(device,record_id)
    sample=await channel.read_uptime(adapter.profile)
    now=_now(local_clock)
    _raw_sample(adapter,sample,now)
    life=sample["uptime_seconds"]
    # Bound the *boot epoch*, not the current uptime. After HA/engine
    # downtime the same boot may be hours old. A much later unrelated power
    # cycle must not be attributed to this attempt. This is compatible
    # evidence of recovery, not proof of what caused the boot.
    boot=sample["observed_at"]-life
    if (sample["power"] is not False
            or sample["miio_did"]!=attempt["baseline"]["miio_did"]
            or life<=0 or not dispatched<=boot<=dispatched+BOOT_AFTER_DISPATCH_MAX_SECONDS):
        return False
    # Independent fresh protocol state, not the restart provider's own claim.
    # Do not consume a LAN quota slot before evidence of a compatible boot.
    observed=await adapter.observe()
    _raw_sample(adapter,sample,_now(local_clock))
    return observed==original


async def execute_preventive(sessions, device, record_id, authority, local_clock):
    journal,adapter=_admit(sessions,device,record_id,"reserved_no_dispatch")
    _now(local_clock,True)
    if (adapter.profile.model,adapter.profile.firmware)!=RESEARCH_PROFILE:
        raise ValueError("preventive firmware policy unestablished")
    sessions._reserved.add(device)
    try:
        # External exclusivity is an adapter capability, not a caller boolean.
        # No implementation of this authority is installed in this revision.
        async with authority.exclusive(adapter.profile) as channel:
            original=await adapter.observe()
            sample=await channel.read_uptime(adapter.profile)
            now=_now(local_clock,True)
            status=_raw_sample(adapter,sample,now)
            if original.power or sample["power"] is not False or status["uptime_status"]!="reported_maintenance_due":
                raise ValueError("preventive maintenance requires fresh due and off state")
            if (sessions._reserved-{device} or
                    any(sessions.manager.owner(d) is not None for d in sessions._adapters)):
                raise Conflict({device:"local_show_or_operation_active"})
            baseline={k:sample[k] for k in ("miio_did","uptime_seconds","observed_at")}
            journal.begin_maintenance_attempt(device,record_id,baseline,original,now)
            # One possible dispatch, never repeat on any exception or timeout.
            await channel.restart(adapter.profile)
            verified=await _verify(journal,adapter,device,record_id,channel,local_clock)
        if verified:
            journal.finish_verified_maintenance(device,record_id)
        return "verified" if verified else "unconfirmed"
    finally:
        sessions._reserved.discard(device)


async def reconcile_preventive(sessions, device, record_id, authority, local_clock):
    journal,adapter=_admit(sessions,device,record_id,"dispatch_uncertain")
    sessions._reserved.add(device)
    try:
        async with authority.exclusive(adapter.profile) as channel:
            verified=await _verify(journal,adapter,device,record_id,channel,local_clock)
        if verified:
            journal.finish_verified_maintenance(device,record_id)
        return "verified" if verified else "unconfirmed"
    finally:
        sessions._reserved.discard(device)
