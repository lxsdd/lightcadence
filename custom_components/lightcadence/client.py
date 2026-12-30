"""Loopback-only engine client. Credentials remain on the HA backend."""
import asyncio
import base64
import binascii
import json
import re
from time import monotonic
from uuid import UUID

from aiohttp import ClientError, ClientTimeout

from .const import DOMAIN


def active_clients(hass):
    """Externally routable workspaces; platform setup can use the internal registry."""
    return {eid: client for eid, client in hass.data.get(DOMAIN, {}).items()
            if client.workspace_ready}


# Only stable diagnostic codes cross the HA bridge; never raw device errors.
_ADMISSION_PHASES = frozenset(("capacity", "state_read", "transport_acquire"))
_ADMISSION_REASONS = frozenset((
    "local_budget_exhausted", "native_quota_rejected", "native_quota_held",
    "invalid_state", "tuya_state_unavailable", "tuya_transport_unavailable", "tuya_snapshot_changed",
    "identity_or_capability_mismatch", "unsupported_or_external_mode",
    "invalid_native_mode_flags", "external_flow_and_music_active",
    "external_flow_active", "external_music_active", "native_hsv_unsupported",
    "native_hsv_invalid", "unknown_native_color_mode", "native_color_mode_not_enrolled",
    "incomplete_state", "lan_request_rejected_or_uncorrelated",
    "lan_transaction_unavailable", "chroma_response_unavailable",
    "chroma_peer_rejected", "chroma_invalid_response", "acquisition_expired",
    "io_unavailable",
))


def admission_message(body, payload):
    """Scoped, identifier-free diagnostics for initial or new membership admission."""
    if not isinstance(payload, dict) or not (payload.get("op") in ("start", "scene_start", "calibration_start")
            or payload.get("op")=="dj_members" and payload.get("action")=="add"):
        return None
    devices = payload.get("devices")
    if (not isinstance(devices, list) or not devices
            or not all(isinstance(d, str) for d in devices)
            or len(set(devices)) != len(devices)):
        return None
    rows = body.get("admission_failures") if isinstance(body, dict) and body.get("error") == "transport_unavailable" else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= len(devices):
        return None
    positions = {d: i for i, d in enumerate(devices)}
    seen = set()
    safe = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"device_id", "phase", "reason"}:
            return None
        device, phase, reason = row["device_id"], row["phase"], row["reason"]
        if (not all(isinstance(v, str) for v in (device, phase, reason))
                or device not in positions or device in seen
                or phase not in _ADMISSION_PHASES or reason not in _ADMISSION_REASONS):
            return None
        seen.add(device)
        safe.append({"participant": positions[device], "phase": phase, "reason": reason})
    return json.dumps({"admission_failures": safe}, separators=(",", ":"))


class EngineError(Exception):
    def __init__(self, code, *, diagnostic=None):
        self.code = code
        self.diagnostic = diagnostic
        super().__init__(code)


class EngineClient:
    def __init__(self, session, port, token, physical=False, *, simulation=False):
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("invalid port")
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,}", token):
            raise ValueError("invalid local token")
        if type(physical) is not bool or type(simulation) is not bool or (physical and simulation):
            raise ValueError("invalid exclusive engine mode")
        self.workspace_ready = False
        self.physical = physical
        self.simulation = simulation
        self.session = session
        self.base = f"http://127.0.0.1:{port}/v1"
        self._token = token
        self.browser_audio = None
        self.browser_audio_busy = False
        self.audio_meter_busy = False
        self.audio_meter_cache = None

    async def _request(self, method, path, payload=None):
        # Native manual operations and new room admission may need multiple
        # bounded device transactions (snapshot and acquisition respectively).
        # Allow bridge overhead while keeping normal state/audio budgets.
        extended = (self.physical and method == "POST" and path == "/physical"
                  and isinstance(payload, dict) and (payload.get("op") in
                  ("manual_set", "manual_on", "manual_off", "manual_brightness")
                  or payload.get("op")=="dj_members" and payload.get("action")=="add"))
        try:
            async with self.session.request(
                method, self.base + path,
                headers={"Authorization": "Bearer " + self._token},
                json=payload, allow_redirects=False, timeout=ClientTimeout(total=10 if extended else 5),
            ) as response:
                if response.status == 401:
                    raise EngineError("unauthorized")
                if response.status == 409:
                    body = await response.json()
                    code = body.get("error")
                    raise EngineError(code if code in ("device_conflict", "stale_revision", "stale_instance") else "conflict")
                if response.status == 503 and self.physical and path == "/physical":
                    try:
                        diagnostic = admission_message(await response.json(), payload)
                    except (ClientError, ValueError):
                        diagnostic = None
                    if diagnostic is not None:
                        raise EngineError("admission_refused", diagnostic=diagnostic)
                    # Generic 503 is not evidence that the start was rejected.
                    raise EngineError("engine_error")
                if response.status != 200:
                    raise EngineError("invalid_request" if response.status == 400 else "engine_error")
                body = await response.json()
                mode = "simulation" if self.simulation else "physical_candidate" if self.physical else "preview"
                if (not isinstance(body, dict) or body.get("schema_version") != 1
                        or body.get("output_mode") != mode
                        or body.get("physical_output_enabled") is not self.physical
                        or (body.get("simulation_only") is True) != self.simulation
                        or ((self.physical or self.simulation) and (body.get("hardware_qualified") is not False
                            or not isinstance(body.get("enrolled_devices"), list)
                            or not all(isinstance(d, str) for d in body["enrolled_devices"])) )):
                    raise EngineError("incompatible_engine")
                if self.simulation:
                    self._validate_simulation_catalog(body)
                return body
        except (ClientError, asyncio.TimeoutError, ValueError):
            raise EngineError("cannot_connect") from None

    @staticmethod
    def _validate_simulation_catalog(body):
        primary, spatial = body.get("simulation_lights"), body.get("simulation_spatial_lights")
        def valid(rows):
            return (isinstance(rows,list) and all(isinstance(r,dict) and isinstance(r.get("id"),str)
                    and r["id"].startswith("sim-") and isinstance(r.get("entity_id"),str)
                    and r["entity_id"].startswith("light.") and isinstance(r.get("name"),str)
                    and type(r.get("available")) is bool for r in rows)
                    and len({r["id"] for r in rows})==len(rows)
                    and len({r["entity_id"] for r in rows})==len(rows))
        if (body.get("private_reference") is not True or not valid(primary) or not valid(spatial)
                or not primary or set(body["enrolled_devices"])!={r["id"] for r in primary}
                or any(r not in spatial for r in primary)):
            raise EngineError("incompatible_engine")

    async def _audio_request(self, path, *, payload=None, data=None, params=None):
        frame = path.startswith("/audio/frame/")
        try:
            headers = {"Authorization": "Bearer " + self._token}
            if data is not None:
                headers["Content-Type"] = "application/octet-stream"
            async with self.session.request("POST", self.base + path, headers=headers,
                    json=payload, data=data, params=params, allow_redirects=False,
                    timeout=ClientTimeout(total=2)) as response:
                if response.status != 200:
                    status=response.status
                    if status==409:
                        raise EngineError("stale_instance")
                    if status in (401,403):
                        raise EngineError("audio_authorization_rejected")
                    if frame and status in (408,429,500,502,503,504):
                        raise EngineError("audio_transport_unconfirmed")
                    if status==400:
                        # Only stable, exact reason codes are admitted; no
                        # arbitrary response bodies enter user diagnostics.
                        try:body=await response.json()
                        except (ClientError,ValueError):body=None
                        code=body.get("reason") if isinstance(body,dict) else None
                        if code=="source_missing":
                            raise EngineError("audio_source_missing")
                        if frame and code=="rate_limited":
                            raise EngineError("audio_frame_rate_limited")
                        if frame and code=="sequence_rejected":
                            raise EngineError("audio_sequence_rejected")
                    raise EngineError("audio_frame_rejected" if frame else "audio_unavailable")
                result = await response.json()
                if not isinstance(result, dict):
                    raise EngineError("audio_ack_unconfirmed" if frame else "audio_unavailable")
                return result
        except asyncio.TimeoutError:
            raise EngineError("audio_frame_timeout" if frame else "audio_unavailable") from None
        except (ClientError, ValueError):
            # A request without a usable ACK might have reached the engine.
            # Only the capture controller may advance to a new fresh frame.
            raise EngineError("audio_ack_unconfirmed" if frame else "audio_unavailable") from None

    def audio_lease_remaining(self,owner,instance,sid):
        """Read-only check of the exact existing controller-owned lease."""
        active=self.browser_audio
        if (not self.workspace_ready or self.simulation or active is None
                or active[0] is not owner or active[1]!=instance or active[2]!=sid):
            return None
        return max(0.,5.-(monotonic()-active[3]))

    async def audio_meter(self):
        """Bounded lightweight read, independent of capture admission/control.
        Reuse at most 90ms of same-workspace telemetry across admin panels;
        no queued calls, and no retry of an unread or refused observation.
        """
        if self.simulation or not self.workspace_ready:
            raise EngineError("audio_unavailable")
        now=monotonic()
        if self.audio_meter_cache is not None and 0<=now-self.audio_meter_cache[0]<.09:
            return self.audio_meter_cache[1]
        if self.audio_meter_busy:
            raise EngineError("audio_meter_busy")
        self.audio_meter_busy=True
        try:
            headers={"Authorization":"Bearer "+self._token}
            async with self.session.request("GET",self.base+"/audio/meter",headers=headers,
                    allow_redirects=False,timeout=ClientTimeout(total=1)) as response:
                if response.status!=200:raise EngineError("audio_unavailable")
                result=await response.json()
                if (not isinstance(result,dict) or result.get("schema_version")!=1
                        or not isinstance(result.get("instance_id"),str)
                        or not isinstance(result.get("audio_sources"),list)):
                    raise EngineError("audio_unavailable")
            # Do not let a slow response masquerade as a newly measured sample.
            self.audio_meter_cache=(now,result)
            return result
        except (ClientError,asyncio.TimeoutError,ValueError):
            raise EngineError("audio_unavailable") from None
        finally:
            self.audio_meter_busy=False

    async def browser_audio_command(self, owner, body):
        """One explicit connection-owned stream. No token, filename or raw PCM retained."""
        if self.simulation or not self.workspace_ready or self.browser_audio_busy:
            raise EngineError("audio_unavailable")
        if not isinstance(body, dict):
            raise ValueError("invalid audio command")
        op = body.get("op")
        instance = body.get("instance_id")
        if not isinstance(instance, str) or not 1 <= len(instance) <= 128:
            raise ValueError("invalid instance")
        if self.browser_audio is not None and monotonic() - self.browser_audio[3] >= 5:
            self.browser_audio = None
        active = self.browser_audio
        if op == "open":
            # Explicit, connection-owned line input shares the exact same
            # existing admin-only bridge and exclusive source slot as a file.
            if active is not None or not (set(body) == {"op", "instance_id"} or
                    (set(body) == {"op", "instance_id", "kind"} and body["kind"] == "line_input")):
                raise ValueError("browser source already active or invalid open")
        else:
            if active is None or active[0] is not owner or active[1] != instance or active[2] != body.get("source_id"):
                raise ValueError("unknown browser source ownership")
            if op == "frame":
                if set(body) != {"op", "instance_id", "source_id", "sequence", "pcm"}:
                    raise ValueError("invalid frame fields")
                seq, encoded = body["sequence"], body["pcm"]
                if type(seq) is not int or not 0 <= seq <= 2**53-1 or not isinstance(encoded, str) or len(encoded) != 5464:
                    raise ValueError("invalid frame")
                try:
                    pcm = base64.b64decode(encoded, validate=True)
                except (ValueError, binascii.Error):
                    raise ValueError("invalid frame") from None
                if len(pcm) != 4096:
                    raise ValueError("invalid frame length")
            elif op != "close" or set(body) != {"op", "instance_id", "source_id"}:
                raise ValueError("invalid audio command")
        self.browser_audio_busy = True
        try:
            if op == "open":
                line = body.get("kind") == "line_input"
                result = await self._audio_request("/audio/source", payload={"op":"open", "instance_id":instance,
                    "name":"Line-In (DJ-Audio)" if line else "Lokale Musikdatei",
                    "kind":"ha_line_input" if line else "browser_file", "clock_mapping":"arrival_only"})
                sid = result.get("source_id")
                if not isinstance(sid,str) or str(UUID(sid)) != sid or result.get("sample_rate") != 48000 or result.get("frame_samples") != 2048 or result.get("format") != "s16le_mono":
                    raise EngineError("audio_unavailable")
                self.browser_audio = (owner, instance, sid, monotonic())
                return {"source_id":sid}
            if op == "close":
                try:
                    result = await self._audio_request("/audio/source", payload={"op":"close","instance_id":instance,"source_id":active[2]})
                except EngineError as exc:
                    if exc.code!="audio_source_missing":
                        raise
                    # Exact authenticated engine instance, exact local owner
                    # and requested source; absence is a positive closed-state
                    # reply, never a permission to reopen or use a new source.
                    result={"closed":True}
                if result.get("closed") is not True:
                    raise EngineError("audio_unavailable")
                self.browser_audio = None
                return {"closed":True}
            result = await self._audio_request("/audio/frame/"+active[2],data=pcm,
                params={"instance_id":instance,"sequence":str(seq)})
            if result.get("accepted") is not True:
                raise EngineError("audio_ack_unconfirmed")
            self.browser_audio = (owner, instance, active[2], monotonic())
            return {"accepted":True}
        finally:
            self.browser_audio_busy = False

    async def state(self):
        return await self._request("GET", "/state")

    async def preview(self, payload):
        if self.physical or self.simulation:
            raise EngineError("incompatible_engine")
        return await self._request("POST", "/preview", payload)

    async def physical_command(self, payload):
        if not self.physical:
            raise EngineError("incompatible_engine")
        return await self._request("POST", "/physical", payload)

    async def simulation_command(self, payload):
        if not self.simulation or self.physical:
            raise EngineError("incompatible_engine")
        return await self._request("POST", "/simulation", payload)
