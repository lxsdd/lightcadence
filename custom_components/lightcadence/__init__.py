"""Native Home Assistant entry and administrator-only preview WebSocket bridge."""
import asyncio
import probatio as vol
from aiohttp import ClientError

from homeassistant.components import websocket_api
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .catalog import light_catalog, validate_preview_selection, validate_floor_identity_review, prepare_dimmer_batch, physical_catalog, visible_light_bindings, validate_dj_member_bindings
from .client import EngineClient, EngineError, active_clients
from .const import DOMAIN, CONF_PORT, CONF_TOKEN, CONF_PHYSICAL, CONF_SIMULATION, CONF_HA_CHANNEL_TOKEN
from .panel import register_panel
from .actions import register_actions
from .ha_scenes import scene_catalog, inspect_scene, import_payload


async def async_setup(hass, config):
    if not await register_panel(hass):
        return False
    websocket_api.async_register_command(hass, ws_state)
    websocket_api.async_register_command(hass, ws_browser_audio)
    websocket_api.async_register_command(hass, ws_dj_capture)
    async def stop_capture(event):
        for client in tuple(active_clients(hass).values()):
            controller=getattr(client,"dj_capture",None)
            if controller is not None:
                await controller.unload()
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP,stop_capture)
    websocket_api.async_register_command(hass, ws_audio_meter)
    websocket_api.async_register_command(hass, ws_quota_maintenance)
    websocket_api.async_register_command(hass, ws_preview)
    websocket_api.async_register_command(hass, ws_catalog)
    websocket_api.async_register_command(hass, ws_prepare_ha_batch)
    websocket_api.async_register_command(hass, ws_physical)
    websocket_api.async_register_command(hass, ws_simulation)
    websocket_api.async_register_command(hass, ws_ha_scenes)
    websocket_api.async_register_command(hass, ws_ha_scene_inspect)
    websocket_api.async_register_command(hass, ws_ha_scene_import)
    websocket_api.async_register_command(hass, ws_ha_scene_project)
    websocket_api.async_register_command(hass, ws_ha_scene_compare)
    register_actions(hass)
    return True


async def async_setup_entry(hass, entry):
    try:
        client = EngineClient(async_get_clientsession(hass), entry.data[CONF_PORT], entry.data[CONF_TOKEN], entry.data.get(CONF_PHYSICAL, False), simulation=entry.data.get(CONF_SIMULATION, False))
        state=await client.state()
        peers=[c for eid,c in hass.data.get(DOMAIN,{}).items() if eid!=entry.entry_id]
        if any(c.simulation==client.simulation or c.base==client.base for c in peers):
            raise ValueError("duplicate engine workspace")
    except ValueError:
        raise ConfigEntryAuthFailed("Invalid local engine configuration") from None
    except EngineError as exc:
        if exc.code == "unauthorized":
            raise ConfigEntryAuthFailed("Local engine authentication failed") from None
        raise ConfigEntryNotReady("Local engine unavailable") from None
    clients = hass.data.setdefault(DOMAIN, {})
    clients[entry.entry_id] = client
    try:
        if client.physical:
            from .quota_monitor import QuotaMonitor
            client.quota_monitor = QuotaMonitor(hass, client)
            client.quota_monitor.start()
            await hass.config_entries.async_forward_entry_setups(entry, ["switch"])
            await start_entry_ha_channel(hass,entry,client,state)
        if client.physical and not client.simulation:
            from .capture_controller import CaptureController
            # Fixed local-only path in the *existing* HA configuration bind,
            # no new Docker permissions or browser-controlled path.
            client.dj_capture=CaptureController(client,"/config/.lightcadence-capture-ipc/dj.sock")
        client.workspace_ready = True
        return True
    finally:
        if not client.workspace_ready:
            # Failed or cancelled setup must not leave a routable client,
            # reserve a workspace, or leak the Guard diagnostic listener.
            if clients.get(entry.entry_id) is client:
                clients.pop(entry.entry_id)
            monitor = getattr(client, "quota_monitor", None)
            if monitor is not None:
                await monitor.stop()
            await stop_entry_ha_channel(client)


async def start_entry_ha_channel(hass,entry,client,state):
    """Optional explicit HA extension; a refused connection leaves LAN usable."""
    from .ha_channel import enrolled_dimmer_bindings,HAChannelConnection
    client.ha_channel=None
    client.ha_channel_status="not_required"
    report=state.get("ha_channel")
    if not isinstance(report,dict) or report.get("configured") is not True:
        return
    token=entry.options.get(CONF_HA_CHANNEL_TOKEN)
    if not token:
        client.ha_channel_status="not_configured"
        return
    client.ha_channel_status="unavailable"
    if report.get("retired") is True or report.get("connected") is True:
        return
    try:
        bindings=enrolled_dimmer_bindings(hass,state)
        connection=HAChannelConnection(hass,client.base,entry.data[CONF_TOKEN],token,bindings)
        client.ha_channel=connection
        await connection.start()
    except (ValueError,ClientError,OSError,asyncio.TimeoutError):
        await stop_entry_ha_channel(client)
        return
    client.ha_channel_status="connected"


async def stop_entry_ha_channel(client):
    connection=getattr(client,"ha_channel",None)
    if connection is not None:
        await connection.close()
        client.ha_channel=None


async def async_unload_entry(hass, entry):
    clients = hass.data.get(DOMAIN, {})
    client = clients.get(entry.entry_id)
    was_ready = client.workspace_ready if client is not None else False
    if client is not None:
        controller=getattr(client,"dj_capture",None)
        if controller is not None:
            await controller.unload()
        client.workspace_ready = False
    unloaded = False
    try:
        if entry.data.get(CONF_PHYSICAL, False):
            if not await hass.config_entries.async_unload_platforms(entry, ["switch"]):
                return False
        unloaded = True
    finally:
        if not unloaded and client is not None:
            client.workspace_ready = was_ready
            if controller is not None:
                controller.restore_admission_after_failed_unload()
    if client is not None and clients.get(entry.entry_id) is client:
        clients.pop(entry.entry_id)
    if client is not None and getattr(client, "quota_monitor", None) is not None:
        await client.quota_monitor.stop()
    if client is not None:
        await stop_entry_ha_channel(client)
    # Native LAN sessions remain server-owned; an active HA channel loss
    # retains the original engine recovery journal, never a blind restore.
    return True


async def _bridge(hass, connection, msg, mutate=False, physical=False, simulation=False):
    client = active_clients(hass).get(msg["entry_id"])
    if client is None:
        connection.send_error(msg["id"], "not_found", "LightCadence entry is not loaded")
        return
    try:
        if mutate:
            payload = msg["payload"]
            # Only the dedicated native-scene endpoint may derive this operation.
            if payload.get("op") == "library_import":
                raise ValueError("use native scene import")
            if client.physical is not physical or client.simulation is not simulation:
                raise EngineError("incompatible_engine")
            if not simulation:
                payload=validate_floor_identity_review(hass,payload)
                validate_preview_selection(hass, payload)
            if physical:
                payload=validate_dj_member_bindings(hass,payload)
                manual = payload.get("op") in ("manual_set", "manual_off", "manual_on", "manual_brightness")
                if manual or payload.get("op") in ("recover", "maintenance_hold"):
                    entity = visible_light_bindings(hass).get(payload.get("device_id"))
                    if not entity:
                        raise ValueError("invalid manual selection")
                    if manual and ("expected_entity_id" in payload or "require_unleased" in payload):
                        if payload.get("expected_entity_id") != entity or payload.get("require_unleased") is not True:
                            raise ValueError("manual selection changed")
                        # HA entity names stay on this side of the engine boundary.
                        payload = {k: v for k, v in payload.items() if k != "expected_entity_id"}
                result = await client.physical_command(payload)
            elif simulation:
                # The isolated engine validates synthetic identities and revision/instance fences.
                result = await client.simulation_command(payload)
            else:
                result = await client.preview(payload)
        else:
            result = await client.state()
            if getattr(client,"quota_monitor",None) is not None:
                result={**result,"quota_monitor":client.quota_monitor.snapshot(result["instance_id"])}
    except ValueError:
        connection.send_error(msg["id"], "invalid_selection", "Select registered, enabled lights")
        return
    except EngineError as exc:
        connection.send_error(msg["id"], exc.code,
                              exc.diagnostic if exc.code == "admission_refused" and exc.diagnostic
                              else "LightCadence engine request failed")
    else:
        connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({"type":"lightcadence/browser_audio",vol.Required("entry_id"):str,
                                  vol.Required("payload"):dict})
@websocket_api.async_response
async def ws_browser_audio(hass, connection, msg):
    client = active_clients(hass).get(msg["entry_id"])
    if client is None or client.simulation:
        connection.send_error(msg["id"], "audio_unavailable", "Primary audio workspace unavailable")
        return
    try:
        result = await client.browser_audio_command(connection, msg["payload"])
    except ValueError:
        connection.send_error(msg["id"], "audio_unavailable", "Local audio source unavailable")
    except EngineError as exc:
        # Only a completed, classified frame request can authorize a
        # subsequent fresh current-time PCM block. The same local connection,
        # engine and source must still own a live lease. Never forward raw
        # exception details or authorize reopen/replay after ambiguity.
        payload=msg["payload"]
        code="audio_unavailable"
        if payload.get("op")=="frame":
            transient=("audio_frame_timeout","audio_transport_unconfirmed",
                       "audio_ack_unconfirmed","audio_frame_rate_limited")
            fatal=("audio_source_missing","stale_instance","audio_authorization_rejected",
                   "audio_sequence_rejected","audio_frame_rejected")
            lease=client.audio_lease_remaining(connection,payload.get("instance_id"),payload.get("source_id"))
            if exc.code in fatal:
                code=exc.code
            elif exc.code in transient and lease is not None and lease>.25:
                code=exc.code
        connection.send_error(msg["id"],code,"Local audio source unavailable")
    else:
        connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({"type":"lightcadence/dj_capture",vol.Required("entry_id"):str,
                                  vol.Required("payload"):dict})
@websocket_api.async_response
async def ws_dj_capture(hass, connection, msg):
    client=active_clients(hass).get(msg["entry_id"])
    controller=getattr(client,"dj_capture",None)
    if controller is None or client.simulation or not client.physical:
        connection.send_error(msg["id"],"audio_unavailable","DJ capture unavailable")
        return
    try:
        result=await controller.request(msg["payload"])
    except (ValueError,EngineError):
        connection.send_error(msg["id"],"audio_unavailable","DJ capture request refused")
    else:
        connection.send_result(msg["id"],result)


@websocket_api.require_admin
@websocket_api.websocket_command({"type":"lightcadence/audio_meter",vol.Required("entry_id"):str})
@websocket_api.async_response
async def ws_audio_meter(hass,connection,msg):
    client=active_clients(hass).get(msg["entry_id"])
    if client is None or client.simulation:
        connection.send_error(msg["id"],"audio_unavailable","Primary audio workspace unavailable")
        return
    try:
        result=await client.audio_meter()
    except EngineError as exc:
        connection.send_error(msg["id"],exc.code,"Audio meter unavailable")
    else:
        connection.send_result(msg["id"],result)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "lightcadence/state", vol.Required("entry_id"): str})
@websocket_api.async_response
async def ws_state(hass, connection, msg):
    await _bridge(hass, connection, msg)


@websocket_api.require_admin
@websocket_api.websocket_command({"type":"lightcadence/quota_maintenance",vol.Required("entry_id"):str})
@websocket_api.async_response
async def ws_quota_maintenance(hass, connection, msg):
    from .quota_maintenance import async_review
    client = active_clients(hass).get(msg["entry_id"])
    if client is None or not client.physical:
        connection.send_error(msg["id"],"incompatible_engine","Physical engine required")
        return
    try:
        report = await async_review(hass,client)
    except (EngineError,ValueError,KeyError,AttributeError,TypeError):
        connection.send_error(msg["id"],"maintenance_review_unavailable","Quota maintenance evidence unavailable")
    else:
        connection.send_result(msg["id"],report)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "lightcadence/preview", vol.Required("entry_id"): str,
                                  vol.Required("payload"): dict})
@websocket_api.async_response
async def ws_preview(hass, connection, msg):
    await _bridge(hass, connection, msg, mutate=True)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "lightcadence/physical", vol.Required("entry_id"): str,
                                  vol.Required("payload"): dict})
@websocket_api.async_response
async def ws_physical(hass, connection, msg):
    await _bridge(hass, connection, msg, mutate=True, physical=True)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "lightcadence/simulation", vol.Required("entry_id"): str,
                                  vol.Required("payload"): dict})
@websocket_api.async_response
async def ws_simulation(hass, connection, msg):
    await _bridge(hass, connection, msg, mutate=True, simulation=True)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "lightcadence/ha_scenes",vol.Optional("entry_id"):str})
@websocket_api.async_response
async def ws_ha_scenes(hass, connection, msg):
    clients = active_clients(hass)
    primary=[c for eid,c in clients.items() if not c.simulation and ("entry_id" not in msg or msg["entry_id"]==eid)]
    if len(primary)!=1:
        connection.send_error(msg["id"],"incompatible_engine","Native scenes require the primary workspace")
        return
    connection.send_result(msg["id"], scene_catalog(hass))


async def _ha_scene(hass, connection, msg, save=False, project=False, compare=False):
    client = active_clients(hass).get(msg["entry_id"])
    if client is None:
        connection.send_error(msg["id"], "not_found", "LightCadence entry is not loaded")
        return
    try:
        if client.simulation:
            raise EngineError("incompatible_engine")
        state = await client.state()
        if not client.workspace_ready:
            raise EngineError("workspace_unavailable")
        enrolled = set(state["enrolled_devices"]) if client.physical else None
        related = {alias for floor in state.get("library", {}).get("floorplans", [])
                   for feature in floor["features"] for alias in feature.get("related_device_ids", [])}
        inspected = inspect_scene(hass, msg["scene_id"], enrolled, related)
        if save or project or compare:
            if inspected["fingerprint"] != msg["fingerprint"]:
                raise EngineError("stale_revision")
            if state["instance_id"] != msg["instance_id"]:
                raise EngineError("stale_instance")
            if compare:
                if not client.physical or inspected["projection_problems"]:
                    raise ValueError("explicit comparison requires supported scene")
                rows = inspected["projection_targets"]
                if msg["on_only"] is True:
                    rows = [row for row in rows if row["raw"] != {"state":"off"}]
                elif not any(row["raw"] == {"state":"off"} for row in rows):
                    raise ValueError("including-OFF operation requires an explicit off target")
                if not rows:
                    raise ValueError("no comparison targets")
                payload = {"op":"calibration_scene_start","instance_id":msg["instance_id"],
                           "revision":msg["revision"],"request_id":msg["request_id"],
                           "devices":[row["device_id"] for row in rows],
                           "targets":{row["device_id"]:row["raw"] for row in rows}}
                result = await client.physical_command(payload)
            elif project:
                if not client.physical or not inspected["projection_targets"]:
                    raise ValueError("no enrolled scene projection targets")
                rows = inspected["projection_targets"]
                payload = {"op":"calibration_scene_project","instance_id":msg["instance_id"],
                           "revision":msg["revision"],"devices":[row["device_id"] for row in rows],
                           "targets":{row["device_id"]:row["raw"] for row in rows}}
                response = await client.physical_command(payload)
                projection = response["scene_projection"]
                result = {**projection,"fingerprint":inspected["fingerprint"],
                          "complete":projection["complete"] and not inspected["projection_problems"],
                          "problems":inspected["projection_problems"]}
            else:
                payload = import_payload(inspected, msg["revision"], msg["instance_id"], msg["name"])
                result = await (client.physical_command(payload) if client.physical else client.preview(payload))
        else:
            result = inspected
    except ValueError:
        connection.send_error(msg["id"], "invalid_selection", "Native scene unavailable or unsupported")
    except EngineError as exc:
        connection.send_error(msg["id"], exc.code, "LightCadence scene import failed")
    else:
        connection.send_result(msg["id"], result)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "lightcadence/ha_scene_inspect", vol.Required("entry_id"): str,
                                  vol.Required("scene_id"): str})
@websocket_api.async_response
async def ws_ha_scene_inspect(hass, connection, msg):
    await _ha_scene(hass, connection, msg)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "lightcadence/ha_scene_import", vol.Required("entry_id"): str,
                                  vol.Required("scene_id"): str, vol.Required("fingerprint"): str,
                                  vol.Required("instance_id"): str, vol.Required("revision"): int,
                                  vol.Required("name"): str})
@websocket_api.async_response
async def ws_ha_scene_import(hass, connection, msg):
    await _ha_scene(hass, connection, msg, save=True)


@websocket_api.require_admin
@websocket_api.websocket_command({"type":"lightcadence/ha_scene_project",vol.Required("entry_id"):str,
                                  vol.Required("scene_id"):str,vol.Required("fingerprint"):str,
                                  vol.Required("instance_id"):str,vol.Required("revision"):int})
@websocket_api.async_response
async def ws_ha_scene_project(hass, connection, msg):
    await _ha_scene(hass, connection, msg, project=True)


@websocket_api.require_admin
@websocket_api.websocket_command({"type":"lightcadence/ha_scene_compare",vol.Required("entry_id"):str,
                                  vol.Required("scene_id"):str,vol.Required("fingerprint"):str,
                                  vol.Required("instance_id"):str,vol.Required("revision"):int,
                                  vol.Required("request_id"):str,vol.Required("on_only"):bool})
@websocket_api.async_response
async def ws_ha_scene_compare(hass, connection, msg):
    await _ha_scene(hass, connection, msg, compare=True)


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "lightcadence/catalog",
                                  vol.Optional("workspace"):vol.In(("primary","simulation"))})
@websocket_api.async_response
async def ws_catalog(hass, connection, msg):
    # Registry identities survive HA entity_id renames. They are preview
    # targets, not proof of a distinct physical lamp or transport capability.
    clients = active_clients(hass)
    scope=msg.get("workspace")
    if scope is not None:
        clients={eid:c for eid,c in clients.items() if c.simulation==(scope=="simulation")}
    elif len(clients)>1:
        # Legacy unscoped clients retain the primary workspace. New HA panels
        # always request one explicit scope; never fall back on disconnection.
        clients={eid:c for eid,c in clients.items() if not c.simulation}
    if len(clients)!=1:
        connection.send_error(msg["id"],"not_found","Requested LightCadence workspace unavailable")
        return
    if (client:=next(iter(clients.values()))).simulation:
        try:
            state=await client.state()
        except EngineError as exc:
            connection.send_error(msg["id"],exc.code,"LightCadence engine request failed")
            return
        connection.send_result(msg["id"],{"schema_version":1,"entries":sorted(clients),
            "lights":state["simulation_lights"],"spatial_lights":state["simulation_spatial_lights"],
            "physical_output_enabled":False,"simulation_only":True,"native_simulation":True,"private_reference":True})
        return
    physical = client.physical
    enrollment = None
    if physical:
        try:
            state = await client.state()
        except EngineError as exc:
            connection.send_error(msg["id"], exc.code, "LightCadence engine request failed")
            return
        # All HA projections share one synchronous snapshot after the await.
        lights,spatial_lights,enrollment=physical_catalog(hass,state)
    else:
        lights=spatial_lights=light_catalog(hass)
    connection.send_result(msg["id"], {
        "schema_version": 1,
        "entries": sorted(clients),
        "lights": lights,
        "physical_output_enabled": physical,
        **({"enrollment": enrollment, "spatial_lights": spatial_lights} if enrollment is not None else {}),
    })


@websocket_api.require_admin
@websocket_api.websocket_command({"type":"lightcadence/prepare_ha_batch",
                                  vol.Required("entry_id"):str,
                                  vol.Required("instance_id"):str,
                                  vol.Required("devices"):[{"id":str,"binding_sha256":str}]})
@websocket_api.async_response
async def ws_prepare_ha_batch(hass,connection,msg):
    client=active_clients(hass).get(msg["entry_id"])
    if client is None or not client.physical or client.simulation:
        connection.send_error(msg["id"],"invalid_request","Physical workspace unavailable")
        return
    try:
        state=await client.state()
        if (state.get("instance_id")!=msg["instance_id"] or
                active_clients(hass).get(msg["entry_id"]) is not client):
            raise ValueError("workspace changed")
        document=prepare_dimmer_batch(hass,state,msg["devices"])
    except (ValueError,EngineError):
        connection.send_error(msg["id"],"invalid_request","Selection or workspace changed; refresh and review")
        return
    connection.send_result(msg["id"],{"instance_id":state["instance_id"],"document":document,
        "activated":False,"device_io":False,"hardware_qualified":False})
