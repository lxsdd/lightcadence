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
