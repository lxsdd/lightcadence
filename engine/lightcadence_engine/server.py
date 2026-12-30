"""Authenticated loopback-only engine API, version 1."""
import argparse
import asyncio
import hmac
import json
import os
from pathlib import Path
import re

from aiohttp import web

from .runtime import PhysicalRuntime, PreviewRuntime, fields
from .audio import FRAME_BYTES, FRAME_SAMPLES, SAMPLE_RATE, AudioFrameError, AudioSourceMissing
from .deployment import configured_runtime, check_local_configuration, readable_file, prepare_tuya_extension, prepare_native_extension, validate_ha_extension_mode
from .sessions import Conflict, StaleRevision
from .enrollment import AdmissionFailureDetails
from .simulation import SimulationRuntime

RUNTIME = web.AppKey("runtime", PreviewRuntime)


def valid_token(token):
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{32,}", token) is not None


def error(code, status, **extra):
    return web.json_response({"error": code, **extra}, status=status)


def create_app(token, runtime=None, *, maintenance_authority_token=None, maintenance_clock=None,
               ha_channel=None, ha_channel_token=None):
    if not valid_token(token):
        raise ValueError("configure a local random token of at least 32 URL-safe characters")
    runtime = runtime if runtime is not None else PreviewRuntime()
    if not isinstance(runtime, PreviewRuntime):
        raise ValueError("invalid runtime")
    simulated = isinstance(runtime, SimulationRuntime)
    physical = isinstance(runtime, PhysicalRuntime) and not simulated
    candidate = physical or simulated
    if maintenance_authority_token is not None or maintenance_clock is not None:
        if (not physical or not valid_token(maintenance_authority_token)
                or maintenance_authority_token == token or not callable(maintenance_clock)):
            raise ValueError("explicit separate physical maintenance authority required")
    if ha_channel is not None or ha_channel_token is not None:
        if (not physical or ha_channel is None or not valid_token(ha_channel_token)
                or ha_channel_token==token or ha_channel_token==maintenance_authority_token):
            raise ValueError("explicit separate physical HA channel authority required")
    expected = ("Bearer " + token).encode("ascii")

    @web.middleware
    async def security(request, handler):
        # No CORS or public listener. Reject browser-origin requests even with a token.
        if "Origin" in request.headers:
            return error("forbidden_origin", 403)
        if not hmac.compare_digest(request.headers.get("Authorization", "").encode("utf-8"), expected):
            return error("unauthorized", 401)
        response = await handler(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    app = web.Application(middlewares=[security], client_max_size=4 * 1024 * 1024)
    app[RUNTIME] = runtime

    async def lifecycle(_app):
        task = asyncio.create_task(runtime.run())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            finally:
                await runtime.close()

    async def state(_request):
        return web.json_response(runtime.state())

    async def audio_meter(_request):
        # A small authenticated read-only observation. No device I/O, full
        # library/session snapshot, synthetic beats, PCM or source control.
        if simulated:
            return error("audio_unavailable",403)
        hub=runtime.audio
        rows=[]
        for source in hub.snapshot():
            signal=hub.signal(source["id"],hub.clock())
            row={k:source.get(k) for k in ("id","name","status","sequence","age_seconds",
                "rms","bands","response_bands","meter_peak_bands","meter_peak_rms",
                "meter_peak_response_bands","bpm","beat_count")}
            row["observed_pulse"]=signal.beat_pulse if source["status"]=="live" else 0.
            rows.append(row)
        return web.json_response({"schema_version":1,"instance_id":runtime.instance_id,
                                  "audio_sources":rows})

    async def command(request):
        if request.content_type != "application/json":
            return error("invalid_content_type", 415)
        try:
            payload = await request.json()
            if candidate or (isinstance(payload, dict) and payload.get("op") in ("library_save", "library_delete", "library_import", "timeline_control", "mix_control", "dj_spectrum_control", "dj_beat_color", "dj_intensity", "scene_start", "scene_draft_prepare", "scene_draft_create", "scene_draft_review", "scene_draft_publish", "effect_template_review")):
                if not isinstance(payload, dict) or payload.get("instance_id") != runtime.instance_id:
                    return error("stale_instance", 409)
                payload = {k: v for k, v in payload.items() if k != "instance_id"}
            result = await runtime.command(payload) if candidate else runtime.command(payload)
        except Conflict as exc:
            return error("device_conflict", 409, owners=exc.owners)
        except StaleRevision:
            return error("stale_revision", 409)
        except OSError as exc:
            details = getattr(exc, "admission_details", None)
            if isinstance(details, AdmissionFailureDetails):
                return error("transport_unavailable", 503, admission_failures=details.failures)
            return error("transport_unavailable", 503)
        except (ValueError, TypeError, OverflowError, KeyError, AttributeError):
            return error("invalid_request", 400)
        return web.json_response(result)

    async def audio_source(request):
        if request.content_type != "application/json":
            return error("invalid_content_type", 415)
        try:
            body = await request.json()
            if not isinstance(body, dict) or body.get("instance_id") != runtime.instance_id:
                return error("stale_instance", 409)
            if body.get("op") == "open":
                fields(body, ("op", "instance_id", "name"), ("kind", "clock_mapping"))
                source = runtime.audio.open(body["name"], body.get("kind", "stdin"), body.get("clock_mapping", "arrival_only"))
                return web.json_response({"source_id": source, "sample_rate": SAMPLE_RATE,
                                          "frame_samples": FRAME_SAMPLES, "format": "s16le_mono"})
            if body.get("op") == "close":
                fields(body, ("op", "instance_id", "source_id"))
                runtime.audio.close(body["source_id"])
                return web.json_response({"closed": True})
            raise ValueError
        except AudioSourceMissing:
            return error("invalid_request", 400,reason="source_missing")
        except (ValueError, TypeError, OverflowError):
            return error("invalid_request", 400)

    async def audio_frame(request):
        if request.content_type != "application/octet-stream":
            return error("invalid_content_type", 415)
        if request.query.get("instance_id") != runtime.instance_id:
            return error("stale_instance", 409)
        try:
            if request.content_length != FRAME_BYTES:
                raise ValueError
            sequence = int(request.query["sequence"])
            stamp = request.query.get("read_time")
            runtime.audio.push(request.match_info["source"], sequence, await request.read(),
                               None if stamp is None else float(stamp))
        except AudioFrameError as exc:
            return error("invalid_audio_frame",400,reason=exc.reason)
        except (ValueError, TypeError, OverflowError, KeyError):
            return error("invalid_audio_frame", 400)
        return web.json_response({"accepted": True})

    app.router.add_post("/v1/audio/source", audio_source)
    app.router.add_post("/v1/audio/frame/{source}", audio_frame)
    app.cleanup_ctx.append(lifecycle)
    app.router.add_get("/v1/state", state)
    app.router.add_get("/v1/audio/meter",audio_meter)
    if maintenance_authority_token is not None:
        from .maintenance_bridge import register_authority
        register_authority(app,runtime,maintenance_authority_token,maintenance_clock)
    if ha_channel is not None:
        from .ha_channel import register_ha_channel
        register_ha_channel(app,runtime,ha_channel,ha_channel_token)
    # Separate route is registered only by explicit physical composition.
    # No mode switch at runtime.
    app.router.add_post("/v1/simulation" if simulated else "/v1/physical" if physical else "/v1/preview", command)
    return app


def local_credentials(env):
    token = readable_file(env["LIGHTCADENCE_TOKEN_FILE"]).read_text(encoding="ascii").strip()
    if not valid_token(token):
        raise ValueError("configure a local random token of at least 32 URL-safe characters")
    port = int(env.get("LIGHTCADENCE_PORT", "17842"))
    if not 1 <= port <= 65535:
        raise ValueError("invalid local port")
    return token, port


def configured_ha_token(env,main_token):
    validate_ha_extension_mode(env)
    path=env.get("LIGHTCADENCE_HA_CHANNEL_TOKEN_FILE")
    if path is None:
        return None
    token=readable_file(path).read_text(encoding="ascii").strip()
    if not valid_token(token) or token==main_token:
        raise ValueError("invalid distinct local HA channel token")
    return token


def create_configured_app(env):
    token,port=local_credentials(env)
    channel_token=configured_ha_token(env,token)
    runtime=configured_runtime(env)
    channel=getattr(runtime,"ha_channel",None)
    return create_app(token,runtime,ha_channel=channel,ha_channel_token=channel_token),port


def check_configuration(env, *, baseline_device_file=None, native_extension=False):
    token,_=local_credentials(env)
    configured_ha_token(env,token)
    return check_local_configuration(env, baseline_device_file=baseline_device_file,
                                     native_extension=native_extension)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions=parser.add_mutually_exclusive_group()
    actions.add_argument("--check-config", action="store_true", help="Read-only local configuration check; no engine or device startup")
    actions.add_argument("--prepare-tuya-extension",action="store_true",help="Prepare a separate inactive file from one explicit owner-local Tuya profile")
    actions.add_argument("--prepare-device-extension",action="store_true",help="Prepare a private batch of supported native profiles")
    parser.add_argument("--native-extension",action="store_true",help="Compare all supported native additions in --check-config")
    parser.add_argument("--device-profiles-file",help="Explicit private JSON array for --prepare-device-extension")
    parser.add_argument("--baseline-device-file", help="Explicit original device file for additive preparation or preflight")
    parser.add_argument("--tuya-profile-file",help="With --prepare-tuya-extension: one explicitly provided private Tuya profile")
    parser.add_argument("--candidate-device-file",help="With --prepare-tuya-extension: new private destination, never overwritten")
    args = parser.parse_args()
    if args.native_extension and (not args.check_config or args.baseline_device_file is None):
        parser.error("--native-extension requires --check-config and baseline")
    if args.prepare_tuya_extension or args.prepare_device_extension:
        profile=args.tuya_profile_file if args.prepare_tuya_extension else args.device_profiles_file
        other=args.device_profiles_file if args.prepare_tuya_extension else args.tuya_profile_file
        if other is not None or not all((args.baseline_device_file,profile,args.candidate_device_file)):
            parser.error("preparation requires baseline, matching profile input and new candidate file")
        prepare=prepare_tuya_extension if args.prepare_tuya_extension else prepare_native_extension
        try:
            result=prepare(args.baseline_device_file,profile,args.candidate_device_file)
        except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError):
            print(json.dumps({"candidate_prepared":False,"activated":False,"hardware_qualified":False}))
            raise SystemExit(1) from None
        print(json.dumps(result,sort_keys=True))
        return
    if any(v is not None for v in (args.tuya_profile_file,args.device_profiles_file,args.candidate_device_file)):
        parser.error("profile and candidate paths require explicit preparation")
    if args.baseline_device_file is not None and not args.check_config:
        parser.error("--baseline-device-file requires --check-config or --prepare-tuya-extension")
    if args.check_config:
        try:
            result = check_configuration(os.environ, baseline_device_file=args.baseline_device_file,
                                         native_extension=args.native_extension)
        except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
            print(json.dumps({"configuration_valid": False, "hardware_qualified": False}))
            raise SystemExit(1) from None
        print(json.dumps({"configuration_valid": True, **result}, sort_keys=True))
        return
    app,port=create_configured_app(os.environ)
    web.run_app(app, host="127.0.0.1", port=port, access_log=None, print=None)


if __name__ == "__main__":
    main()
