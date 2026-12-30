"""Read-only HA registry projection for preview selection.

Do not infer physical identity, LAN credentials, or transport readiness from
an entity registry entry. Multi-channel devices and groups need later mapping.
"""
from math import isfinite
import re

from .ha_output import MODES, reported_setup_review

from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er


def cached_light_state(state):
    """Describe HA's cached state, never infer fresh device feedback.

    Off lights frequently omit their previous colour/brightness. No fallback
    values are invented. The projection is diagnostic only, not a StatePort.
    """
    if state is None or state.state not in ("on", "off"):
        return {"source": "ha_cache", "status": "unavailable", "power": None,
                "color_mode": None, "rgb": None, "brightness": None}
    attrs = state.attributes
    mode = attrs.get("color_mode")
    mode = mode if isinstance(mode, str) else None
    rgb = attrs.get("rgb_color")
    brightness = attrs.get("brightness")
    rgb_valid = (isinstance(rgb, (list, tuple)) and len(rgb) == 3
                 and all(type(x) is int and 0 <= x <= 255 for x in rgb))
    brightness_valid = type(brightness) is int and 1 <= brightness <= 255
    kelvin = attrs.get("color_temp_kelvin")
    kelvin_valid = type(kelvin) is int and kelvin > 0
    hs = attrs.get("hs_color")
    hs_valid = (isinstance(hs, (list, tuple)) and len(hs) == 2
                and all(type(v) in (int, float) and isfinite(v) for v in hs)
                and 0 <= hs[0] <= 360 and 0 <= hs[1] <= 100)
    effect = attrs.get("effect")
    if effect not in (None, "off"):
        status = "effect_active"
    elif mode == "color_temp":
        status = "cached_kelvin" if kelvin_valid and brightness_valid else "incomplete_kelvin"
    elif mode == "hs":
        status = "cached_hs" if hs_valid and brightness_valid else "incomplete_hs"
    elif mode != "rgb":
        status = "unsupported_or_unknown_mode"
    elif not rgb_valid or not brightness_valid:
        status = "incomplete_rgb"
    else:
        status = "cached_rgb"
    return {"source": "ha_cache", "status": status, "power": state.state == "on",
            "color_mode": mode,
            "rgb": list(rgb) if mode == "rgb" and rgb_valid else None,
            "brightness": brightness if brightness_valid else None,
            **({"kelvin": kelvin if kelvin_valid else None} if mode == "color_temp" else {}),
            **({"hs": list(hs) if hs_valid else None} if mode == "hs" else {})}


def visible_light_bindings(hass):
    """Identity fence only; no state or capability projection on command paths."""
    return {entry.id:entry.entity_id for entry in er.async_get(hass).entities.values()
            if entry.domain=="light" and not entry.disabled and not entry.hidden}


def light_catalog(hass, *, entries=None, states=None):
    lights = []
    areas, devices = ar.async_get(hass), dr.async_get(hass)
    if entries is None:
        entries=er.async_get(hass).entities.values()
    for entry in entries:
        if entry.domain != "light" or entry.disabled or entry.hidden:
            continue
        state = hass.states.get(entry.entity_id) if states is None else states.get(entry.id)
        name = entry.name or (state.name if state is not None else None)
        name = name or entry.original_name or entry.entity_id
        device = devices.async_get(entry.device_id) if entry.device_id else None
        area_id = entry.area_id or (device.area_id if device else None)
        area = areas.async_get_area(area_id) if area_id else None
        lights.append({
            "id": entry.id,
            "entity_id": entry.entity_id,
            "name": name,
            "area_id": area.id if area else None,
            "area_name": area.name if area else None,
            "platform": entry.platform,
            "available": state is not None and state.state not in ("unavailable", "unknown"),
            "physical_output_enabled": False,
            "observation": cached_light_state(state),
        })
    return sorted(lights, key=lambda item: (item["name"].casefold(), item["id"]))


def floor_devices(value):
    features = value.get("features") if isinstance(value, dict) else None
    if not isinstance(features,list) or not all(isinstance(f,dict) for f in features):
        raise ValueError("invalid geometry")
    devices=[]
    for feature in features:
        if feature.get("kind") in ("lamp","strip"):
            related=feature.get("related_device_ids",[])
            if not isinstance(related,list):
                raise ValueError("invalid related light identities")
            devices.extend([feature.get("device_id"),*related])
    return devices


def validate_floor_identity_review(hass,payload):
    """Fence the browser's explicit import mapping against the live registry.

    Review metadata is not a second persisted identity store or a hardware
    claim. Strip it before forwarding the existing library command.
    """
    floor_save=payload.get("op")=="library_save" and payload.get("kind")=="floorplans"
    value=payload.get("value")
    required=(floor_save and payload.get("id") is None and isinstance(value,dict)
              and "source_scale" in value)
    if "identity_review" not in payload:
        if required:
            raise ValueError("import requires explicit identity review")
        return payload
    if not floor_save:
        raise ValueError("unexpected identity review")
    devices=floor_devices(value)
    review=payload["identity_review"]
    if (not devices or not all(isinstance(d,str) for d in devices)
            or len(set(devices))!=len(devices) or not isinstance(review,list)
            or not all(isinstance(row,dict) and set(row)=={"id","entity_id"}
                       and all(isinstance(v,str) and v for v in row.values()) for row in review)
            or len(review)!=len(devices) or {row["id"] for row in review}!=set(devices)):
        raise ValueError("invalid import identity review")
    actual=visible_light_bindings(hass)
    if any(actual.get(row["id"])!=row["entity_id"] for row in review):
        raise ValueError("import identity changed")
    return {k:v for k,v in payload.items() if k!="identity_review"}


def validate_dj_member_bindings(hass,payload):
    """Only new members require the exact visible registry + availability fence.

    Existing member removal must remain available after registry changes.
    HA device identifiers do not cross the physical engine boundary.
    """
    if payload.get("op")!="dj_members" or payload.get("action")!="add":
        return payload
    bindings=payload.get("expected_bindings")
    devices=payload.get("devices")
    visible=visible_light_bindings(hass)
    if (not isinstance(devices,list) or not devices or not all(isinstance(d,str) for d in devices)
            or len(set(devices))!=len(devices) or not isinstance(bindings,dict)
            or set(bindings)!=set(devices) or any(visible.get(d)!=bindings[d]
                or not isinstance(bindings[d],str) or (state:=hass.states.get(bindings[d])) is None
                or state.state in ("unavailable","unknown") for d in devices)):
        raise ValueError("DJ lamp selection changed")
    return {k:v for k,v in payload.items() if k!="expected_bindings"}


def validate_preview_selection(hass, payload):
    """Only new starts require a current catalog selection.

    Existing sessions can always be stopped or detached after a registry change.
    Registry selection is not physical access authorization. Output is preview
    only; no HA service calls, registry mutations, or device network I/O.
    """
    if payload.get("op")=="scene_draft_create":
        current=visible_light_bindings(hass)
        bindings=payload.get("bindings")
        if (not isinstance(bindings,list) or not bindings or
                not all(isinstance(b,dict) and set(b)=={"id","entity_id"} and isinstance(b["id"],str)
                        and isinstance(b["entity_id"],str) and current.get(b["id"])==b["entity_id"] for b in bindings)
                or len({b["id"] for b in bindings})!=len(bindings)):
            raise ValueError("invalid authored scene identities")
        return
    if payload.get("op") in ("scene_draft_review","scene_draft_ab_start","scene_draft_publish") or (payload.get("op")=="library_save" and payload.get("kind")=="scene_drafts"):
        value=payload.get("value")
        rows=value.get("devices") if isinstance(value,dict) else None
        if not isinstance(rows,list) or not all(isinstance(row,dict) and "binding" in row for row in rows):
            raise ValueError("invalid draft identities")
        current=visible_light_bindings(hass)
        bindings=[row["binding"] for row in rows if row["binding"] is not None]
        if not all(isinstance(b,dict) and set(b)=={"id","entity_id"} and isinstance(b["id"],str)
                   and isinstance(b["entity_id"],str) and current.get(b["id"])==b["entity_id"] for b in bindings):
            raise ValueError("draft registry identity changed")
        if len({b["id"] for b in bindings})!=len(bindings):
            raise ValueError("duplicate draft binding")
        return
    if payload.get("op") == "library_save" and payload.get("kind") == "zones":
        value = payload.get("value")
        devices = value.get("devices") if isinstance(value, dict) else None
    elif payload.get("op") == "library_save" and payload.get("kind") == "floorplans":
        devices = floor_devices(payload.get("value"))
        if not devices:
            return
    elif payload.get("op") == "library_save" and payload.get("kind") == "calibration_drafts":
        value = payload.get("value")
        devices = [value.get("reference"), value.get("device")] if isinstance(value, dict) else None
    elif payload.get("op") == "library_save" and payload.get("kind") == "calibrations":
        value = payload.get("value")
        sel = value.get("selector") if isinstance(value, dict) else None
        if not isinstance(sel, dict):
            raise ValueError("invalid calibration selector")
        if "device_id" not in sel:
            return
        devices = [sel["device_id"]]
    elif payload.get("op") in ("start", "scene_start", "scene_review", "effect_template_review", "calibration_start", "calibration_project", "calibration_scene_project", "calibration_scene_start", "admission_review", "trial_prepare"):
        devices = payload.get("devices")
    else:
        return
    allowed = visible_light_bindings(hass)
    if (not isinstance(devices, list) or not devices
            or not all(isinstance(device, str) and device in allowed for device in devices)
            or len(devices) != len(set(devices))):
        raise ValueError("invalid preview selection")


def enrollment_report(hass, enrolled, *, entries=None, states=None):
    """Account for all enrolled IDs, even those omitted from light selection.

    Only the HA registry and state cache are read. A shared HA device is an
    advisory identity ambiguity (e.g. independent segments), not proof of a
    duplicate lamp. No live network probe or automatic registry modification.
    """
    if entries is None:
        entries = {entry.id: entry for entry in er.async_get(hass).entities.values()}
    groups = {}
    for identity in enrolled:
        entry = entries.get(identity)
        if entry is not None and entry.device_id is not None:
            groups.setdefault(entry.device_id, []).append(identity)
    shared = {identity for group in groups.values() if len(group) > 1
              for identity in group}
    rows = []
    for identity in sorted(enrolled):
        entry = entries.get(identity)
        state = (hass.states.get(entry.entity_id) if states is None else states.get(identity)) if entry is not None else None
        if entry is None:
            status = "missing_registry"
        elif entry.domain != "light":
            status = "not_light"
        elif entry.disabled:
            status = "disabled"
        elif entry.hidden:
            status = "hidden"
        elif state is None or state.state not in ("on", "off"):
            status = "unavailable"
        else:
            status = "registered"
        rows.append({"id": identity, "entity_id": entry.entity_id if entry else None,
                     "name": (entry.name or (state.name if state is not None else None)
                              or entry.original_name or entry.entity_id) if entry else None,
                     "status": status, "shared_ha_device": identity in shared,
                     "observation": cached_light_state(state) if entry and entry.domain == "light" else None})
    return rows


# HA colour modes are capability declarations, never live physical readback.
_COLOR_MODES=MODES
_NATIVE_ROUTES={"yeelight":"yeelight_native","tuya_local":"tuya_native"}
_TRANSPORTS=frozenset(("chroma_v2","yeelight_tcp","tuya_v35","ha_reported_dimmer"))


def declared_light_modes(state, entry):
    """Project only known HA capability declarations; no inferred RGB or CT."""
    for source, attrs in (("ha_state",state.attributes if state is not None else {}),
                          ("ha_registry",entry.capabilities or {})):
        value=attrs.get("supported_color_modes")
        if isinstance(value,(list,tuple,set,frozenset)) and all(isinstance(v,str) for v in value):
            modes=[mode for mode in _COLOR_MODES if mode in value]
            if modes:
                return {"source":source,"color_modes":modes}
    return {"source":"unknown","color_modes":[]}


def light_device_counts(entries):
    """Count all light entities, including hidden/disabled siblings."""
    counts={}
    for entry in entries:
        if entry.domain=="light" and entry.device_id:
            counts[entry.device_id]=counts.get(entry.device_id,0)+1
    return counts


def dimmer_binding(hass,entry,entries, *, counts=None, modes=None):
    """One exact identity/capability fence for preparation and connection.

    A caller may reuse counts and modes from the same synchronous snapshot;
    no persistent cache or stale capability permission is introduced.
    """
    if counts is None:
        counts=light_device_counts(entries)
    from .ha_service_authority import HABinding
    if (entry is None or entry.domain!="light" or entry.hidden or entry.disabled
            or not entry.device_id or entry.platform=="group"
            or counts.get(entry.device_id)!=1):
        raise ValueError("HA dimmer identity unavailable")
    if modes is None:
        modes=declared_light_modes(hass.states.get(entry.entity_id),entry)["color_modes"]
    if modes!=["brightness"]:
        raise ValueError("HA dimmer capabilities not declared")
    return HABinding(entry.id,entry.entity_id,entry.device_id,entry.platform,entry.unique_id,("brightness",))


def retained_dimmer_profiles(state):
    """Return exact engine-bound rows or refuse an incomplete baseline."""
    enrolled=state.get("enrolled_devices")
    transports=state.get("device_transports")
    if (not isinstance(enrolled,(tuple,list)) or not all(isinstance(d,str) for d in enrolled)
            or len(set(enrolled))!=len(enrolled) or not isinstance(transports,dict)):
        raise ValueError("invalid enrollment")
    existing={d for d in enrolled if isinstance(transports.get(d),dict)
              and transports[d].get("kind")=="ha_reported_dimmer"}
    channel=state.get("ha_channel")
    rows=state.get("ha_extension_profiles",[])
    if not isinstance(rows,list) or bool(existing)!=(channel is not None):
        raise ValueError("incomplete HA extension baseline")
    seen=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"ha_registry_id","transport","binding_sha256","interval"}:
            raise ValueError("invalid retained HA row")
        d=row["ha_registry_id"]
        digest=row["binding_sha256"]
        interval=row["interval"]
        if (not isinstance(d,str) or d not in existing or d in seen
                or row["transport"]!="ha_reported_dimmer"
                or not isinstance(digest,str) or re.fullmatch(r"[a-f0-9]{64}",digest) is None
                or type(interval) not in (int,float) or not isfinite(interval) or interval<1
                or interval!=transports[d].get("interval_seconds")):
            raise ValueError("retained HA profile mismatch")
        seen.add(d)
    if seen!=existing:
        raise ValueError("incomplete retained HA profile set")
    return [dict(row) for row in rows]


def prepare_dimmer_batch(hass,state,selected):
    """Prepare an inactive complete additive extension, retaining old rows."""
    if state.get("physical_output_enabled") is not True or state.get("simulation_only") is True:
        raise ValueError("physical workspace required")
    rows=retained_dimmer_profiles(state)
    enrolled=state["enrolled_devices"]
    # The actual registry, not an arbitrary participant limit, bounds a batch.
    entries=tuple(er.async_get(hass).entities.values())
    if (not isinstance(selected,list) or not selected or len(selected)>len(entries)
            or not all(isinstance(x,dict) and set(x)=={"id","binding_sha256"}
                       and isinstance(x["id"],str) and isinstance(x["binding_sha256"],str) for x in selected)
            or len({x["id"] for x in selected})!=len(selected)):
        raise ValueError("explicit distinct selection required")
    by_id={e.id:e for e in entries}
    counts=light_device_counts(entries)
    enrolled=set(enrolled)
    related={d for floor in state.get("library",{}).get("floorplans",[])
             for feature in floor["features"] for d in feature.get("related_device_ids",[])}
    # Retain exact old bindings; never silently refresh a changed digest.
    for row in rows:
        binding=dimmer_binding(hass,by_id.get(row["ha_registry_id"]),entries,counts=counts)
        if binding.binding_sha256!=row["binding_sha256"]:
            raise ValueError("existing HA binding changed")
    for choice in selected:
        identity=choice["id"]
        if identity in enrolled or identity in related:
            raise ValueError("already enrolled or related light")
        entry=by_id.get(identity)
        binding=dimmer_binding(hass,entry,entries,counts=counts)
        if binding.binding_sha256!=choice["binding_sha256"]:
            raise ValueError("HA binding changed")
        rows.append({"ha_registry_id":identity,"transport":"ha_reported_dimmer",
                     "binding_sha256":binding.binding_sha256,"interval":1.0})
    return {"schema_version":1,"owner_hardware_test":True,"devices":rows}


def configured_light_controls(transport):
    """Project only the existing validated engine output contract.

    This is distinct from HA's declared capabilities and live state. Native
    fixed white is not variable CT; the HA dimmer route is static only.
    No discovery, calibration guesses or physical qualification.
    """
    if not isinstance(transport,dict):
        return None
    kind=transport.get("kind")
    if kind not in _TRANSPORTS:
        return None
    modes=["brightness"]
    if kind!="ha_reported_dimmer" and transport.get("white_kelvin") is None:
        modes.append("rgb")
    result={"source":"enrolled_profile","controls":modes,"static_only":kind=="ha_reported_dimmer"}
    if kind=="yeelight_tcp":
        lo,hi=transport.get("ct_min_kelvin"),transport.get("ct_max_kelvin")
        if type(lo) is int and type(hi) is int and 1700<=lo<=hi<=6500:
            if transport.get("white_kelvin") is None and transport.get("dual_mode") is True:
                modes.append("color_temp")
                result["ct_min_kelvin"],result["ct_max_kelvin"]=lo,hi
            elif type(transport.get("white_kelvin")) is int:
                result["white_kelvin"]=transport["white_kelvin"]
    return result


def device_setup_catalog(hass, lights, enrolled, transports, *, ha_channel=None, additive_ready=False, entries=None, states=None):
    """Classify visible HA lights using only registry and cache, not credentials.

    Route hints identify a supported integration family, not a compatible
    endpoint. Count shared registry devices across all light entities, even
    hidden ones. No assumptions about independent physical segments.
    """
    if entries is None:
        entries={entry.id:entry for entry in er.async_get(hass).entities.values()}
    counts=light_device_counts(entries.values())
    result=[]
    for light in lights:
        entry=entries.get(light["id"])
        if entry is None or entry.domain!="light" or entry.entity_id!=light["entity_id"]:
            # The input was taken before an awaited engine read. Never use an
            # old entity binding as a current setup review.
            continue
        if entry.disabled or entry.hidden:
            continue
        state=hass.states.get(entry.entity_id) if states is None else states.get(entry.id)
        configured=light["id"] in enrolled
        transport=transports.get(light["id"])
        kind=transport.get("kind") if isinstance(transport,dict) else None
        kind=kind if isinstance(kind,str) and kind in _TRANSPORTS else None
        capabilities=declared_light_modes(state,entry)
        candidate=None
        if not configured and (ha_channel is None or additive_ready) and capabilities["color_modes"]==["brightness"]:
            try:
                binding=dimmer_binding(hass,entry,entries.values(),counts=counts,modes=capabilities["color_modes"])
                candidate=binding.binding_sha256
            except ValueError:
                pass
        result.append({**light,"available":state is not None and state.state in ("on","off"),
            "observation":cached_light_state(state),"setup":{
                "configured":configured,
                "configured_transport":kind if configured else None,
                "ha_candidate_digest":candidate,
                **({"ha_channel_connected":isinstance(ha_channel,dict) and ha_channel.get("connected") is True,
                    "ha_channel_retired":isinstance(ha_channel,dict) and ha_channel.get("retired") is True}
                   if configured and kind=="ha_reported_dimmer" else {}),
                "suggested_route":None if configured else _NATIVE_ROUTES.get(entry.platform,"ha_output"),
                "shared_ha_device":bool(entry.device_id and counts.get(entry.device_id,0)>1),
                "capabilities":capabilities,
                "configured_controls":configured_light_controls(transport) if configured else None,
                "ha_reported_review":reported_setup_review(state,capabilities["color_modes"])}})
    return result


def physical_catalog(hass, state):
    """One request-local projection after the engine await.

    Reuse HA's authoritative cached state and the enrolled profiles without
    new device reads. A later request reads fresh registry/state references;
    an entity rename or disabled sibling is never hidden by a long-lived cache.
    """
    enrolled=set(state["enrolled_devices"])
    transports=state.get("device_transports",{})
    entries={entry.id:entry for entry in er.async_get(hass).entities.values()}
    states={entry.id:hass.states.get(entry.entity_id) for entry in entries.values()
            if entry.id in enrolled or (entry.domain=="light" and not entry.hidden and not entry.disabled)}
    try:
        retained_dimmer_profiles(state)
        additive_ready=True
    except ValueError:
        additive_ready=False
    spatial=device_setup_catalog(hass,light_catalog(hass,entries=entries.values(),states=states),
        enrolled,transports,ha_channel=state.get("ha_channel"),additive_ready=additive_ready,entries=entries,states=states)
    # Keep one projection of an enrolled identity in the two catalog views.
    # Otherwise the overview (spatial_lights) lacks the very capability
    # contract used by the control view (lights).
    spatial=[dict(light,physical_output_enabled=True,transport=transports.get(light["id"]))
             if light["id"] in enrolled else light for light in spatial]
    lights=[light for light in spatial if light["id"] in enrolled]
    return lights,spatial,enrollment_report(hass,enrolled,entries=entries,states=states)
