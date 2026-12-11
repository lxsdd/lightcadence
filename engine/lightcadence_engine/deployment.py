"""Strict owner-local physical candidate configuration; construction does no I/O."""
import json
import hashlib
import os
import stat
import tempfile
from pathlib import Path

from .chroma import _unique_pairs
from .enrollment import ChromaProfile
from .ha_reported import HAReportedDimmer
from .ha_channel import HAChannel
from .runtime import PreviewRuntime, fields
from .recovery import RecoveryJournal
from .library import ProjectLibrary
from .yeelight_lan import LanBinding, compose_lan_candidate
from .tuya_lan import TuyaBinding, compose_mixed_candidate
from .simulation import read_private_reference, mark_volume, runtime_for


REFERENCE_KEYS = ("LIGHTCADENCE_REFERENCE_FILE", "LIGHTCADENCE_REFERENCE_MEMBER", "LIGHTCADENCE_REFERENCE_SHA256")
HA_EXTENSION_KEYS=("LIGHTCADENCE_HA_PROFILE_FILE","LIGHTCADENCE_HA_CHANNEL_TOKEN_FILE")


def simulation_reference(env, *, check_only):
    if any(env.get(k) is not None for k in ("LIGHTCADENCE_DEVICE_FILE","LIGHTCADENCE_JOURNAL_DIR")):
        raise ValueError("simulation rejects physical configuration")
    try:
        path, member, digest=(env[k] for k in REFERENCE_KEYS)
        if not member or not isinstance(digest,str) or len(digest)!=64:
            raise ValueError("explicit reference digest required")
        directory=check_directory(env["LIGHTCADENCE_LIBRARY_DIR"],"library.lock")
        reference=read_private_reference(readable_file(path),member,digest)
        mark_volume(directory,reference,check_only=check_only)
        return directory,reference
    except (OSError,ValueError,TypeError,KeyError,OverflowError,RuntimeError,RecursionError):
        raise ValueError("invalid isolated local simulation reference or library") from None


def reject_simulation_library(env):
    if any(k in env for k in REFERENCE_KEYS):
        raise ValueError("reference settings require simulation mode")
    if (directory:=env.get("LIGHTCADENCE_LIBRARY_DIR")) is not None:
        marker=Path(directory)/"SYNTHETIC-WORKBENCH"
        if marker.exists() or marker.is_symlink():
            raise ValueError("simulation library cannot be used for native output or preview")


def configured_runtime(env):
    validate_ha_extension_mode(env)
    if env.get("LIGHTCADENCE_MODE")=="simulation":
        directory,reference=simulation_reference(env,check_only=False)
        return runtime_for(directory,reference,native=True)
    reject_simulation_library(env)
    runtime = _configured_runtime(env)
    directory = env.get("LIGHTCADENCE_LIBRARY_DIR")
    if directory is not None:
        try:
            runtime.library = ProjectLibrary(directory)
        except BaseException:
            journal = getattr(getattr(runtime, "physical", None), "journal", None)
            if journal is not None:
                journal.close()
            raise ValueError("invalid owner-local library directory") from None
    return runtime


def _configured_runtime(env):
    mode = env.get("LIGHTCADENCE_MODE", "preview")
    path = env.get("LIGHTCADENCE_DEVICE_FILE")
    journal_dir = env.get("LIGHTCADENCE_JOURNAL_DIR")
    if mode == "preview" and path is None and journal_dir is None:
        return PreviewRuntime()
    if mode != "physical_candidate" or not path or not journal_dir:
        raise ValueError("invalid deployment mode or missing explicit device file")
    try:
        bindings, tuya, keys = read_bindings(path)
        profiles,keys=read_ha_extension(env,keys)
        channel=HAChannel() if profiles else None
        journal = RecoveryJournal(journal_dir, keys)
        try:
            runtime=compose_candidate(bindings,tuya,journal,ha_profiles=profiles,ha_authority=channel)
            if channel is not None:
                runtime.ha_channel=channel
            return runtime
        except BaseException:
            journal.close()
            raise
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        # Do not leak local endpoints or device identifiers through startup errors.
        raise ValueError("invalid owner-local physical candidate configuration") from None


def read_bindings(path):
    """Parse exactly the same owner-local profile contract for startup and dry checks."""
    return parse_bindings(json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs))


def parse_bindings(raw):
    """One validation path for startup, preflight and inactive preparation."""
    fields(raw, ("schema_version", "owner_hardware_test", "devices"))
    if type(raw["schema_version"]) is not int or raw["schema_version"] != 1 or raw["owner_hardware_test"] is not True:
        raise ValueError
    if not isinstance(raw["devices"], list) or not raw["devices"]:
        raise ValueError
    bindings = []
    tuya = []
    for item in raw["devices"]:
        fields(item, ("ha_registry_id", "model", "firmware", "host", "interval", "lan_id"),
               ("chroma_port", "tcp_port", "discovery_port", "transport", "white_kelvin", "ct_min_kelvin", "ct_max_kelvin", "tuya", "external_reserve_per_minute"))
        # One stable registry identity in the engine and HA, not an IP or entity_id.
        transport = item.get("transport", "chroma_v2")
        if transport == "tuya_v35":
            if set(item) & {"chroma_port", "discovery_port", "white_kelvin", "ct_min_kelvin", "ct_max_kelvin", "external_reserve_per_minute"}:
                raise ValueError("Tuya profile must not configure Yeelight endpoints or CT")
            settings = fields(item.get("tuya"), ("local_key", "power_dp", "mode_dp", "colour_dp"))
            p = ChromaProfile(item["ha_registry_id"], item["ha_registry_id"], item["model"],
                              item["firmware"], item["host"], item["interval"],
                              item.get("tcp_port", 6668), transport)
            tuya.append(TuyaBinding(p, item["lan_id"], settings["local_key"],
                                    settings["power_dp"], settings["mode_dp"], settings["colour_dp"]))
            continue
        if "tuya" in item:
            raise ValueError("Tuya settings require explicit Tuya profile")
        if transport == "yeelight_tcp" and "chroma_port" in item:
            raise ValueError("TCP profile must not configure a Chroma endpoint")
        port = item.get("tcp_port", 55443) if transport == "yeelight_tcp" else item.get("chroma_port", 55444)
        p = ChromaProfile(item["ha_registry_id"], item["ha_registry_id"], item["model"],
                          item["firmware"], item["host"], item["interval"], port, transport,
                          item.get("white_kelvin"), item.get("ct_min_kelvin"), item.get("ct_max_kelvin"))
        bindings.append(LanBinding(p, item["lan_id"], item.get("tcp_port", 55443),
                                   item.get("discovery_port", 1982), item.get("external_reserve_per_minute",0)))
    # Stable device/registry, model, firmware and protocol identity, not IP.
    keys = {b.profile.device_id: hashlib.sha256(json.dumps(
        [b.profile.ha_registry_id, b.profile.model, b.profile.firmware, b.lan_id.lower()],
        separators=(",", ":")).encode()).hexdigest() for b in bindings}
    for b in tuya:
        if b.profile.device_id in keys:
            raise ValueError("duplicate stable binding")
        keys[b.profile.device_id] = hashlib.sha256(json.dumps(
            [b.profile.ha_registry_id, b.profile.model, b.profile.firmware, "tuya_v35", b.lan_id,
             b.power_dp, b.mode_dp, b.colour_dp], separators=(",", ":")).encode()).hexdigest()
    return bindings, tuya, keys


def compose_candidate(bindings, tuya, journal=None, *, ha_profiles=(), ha_authority=None):
    options={"enabled":True,"journal":journal,"ha_profiles":ha_profiles,"ha_authority":ha_authority}
    if tuya:
        return compose_mixed_candidate(bindings, tuya, **options)
    return compose_lan_candidate(bindings, **options)


def validate_ha_extension_mode(env):
    present=[key in env for key in HA_EXTENSION_KEYS]
    if any(present) and (not all(present) or env.get("LIGHTCADENCE_MODE")!="physical_candidate"):
        raise ValueError("HA extension requires explicit physical mode and paired local files")


def read_ha_extension(env,native_keys):
    """Same no-I/O parser for startup and preflight; preserves native recovery keys."""
    validate_ha_extension_mode(env)
    if HA_EXTENSION_KEYS[0] not in env:
        return (),native_keys
    path,token_path=(Path(env[key]) for key in HA_EXTENSION_KEYS)
    if not path.is_absolute() or not token_path.is_absolute():
        raise ValueError("absolute local HA extension files required")
    if os.path.samefile(readable_file(path),readable_file(token_path)):
        raise ValueError("separate local HA files required")
    raw=json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=_unique_pairs)
    fields(raw,("schema_version","owner_hardware_test","devices"))
    if (type(raw["schema_version"]) is not int or raw["schema_version"]!=1
            or raw["owner_hardware_test"] is not True
            or not isinstance(raw["devices"],list) or not raw["devices"]):
        raise ValueError("explicit nonempty HA extension required")
    profiles=[]
    keys=dict(native_keys)
    for row in raw["devices"]:
        fields(row,("ha_registry_id","transport","binding_sha256","interval"))
        if row["transport"]!="ha_reported_dimmer" or row["binding_sha256"] is None:
            raise ValueError("explicit HA dimmer binding required")
        p=HAReportedDimmer(row["ha_registry_id"],row["ha_registry_id"],row["interval"],row["binding_sha256"])
        if p.device_id in keys:
            raise ValueError("duplicate native or HA registry identity")
        keys[p.device_id]=hashlib.sha256(json.dumps([1,p.device_id,p.transport,p.binding_sha256],
            separators=(",",":"),ensure_ascii=True).encode("ascii")).hexdigest()
        profiles.append(p)
    return tuple(profiles),keys


def readable_file(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("ordinary local file required")
    return path


def check_directory(value, lock_name):
    directory = Path(value)
    if directory.is_symlink() or not directory.is_dir() or not os.access(directory, os.R_OK | os.W_OK | os.X_OK):
        raise ValueError("existing accessible persistence directory required")
    lock = directory / lock_name
    if lock.exists() or lock.is_symlink():
        readable_file(lock)
        if not os.access(lock, os.R_OK | os.W_OK):
            raise ValueError("inaccessible persistence lock file")
    return directory


def check_tuya_extension(baseline_path, bindings, tuya, keys):
    """Check a proposed additive Tuya enrollment against an explicit baseline.

    Compare the parsed original binding objects, not just recovery digests:
    those intentionally omit credentials, endpoints and cadence. No network
    requests or writes; the result contains counts only.
    """
    return compare_tuya_extension(read_bindings(readable_file(baseline_path)), (bindings, tuya, keys))


def compare_tuya_extension(baseline, candidate):
    report=compare_native_extension(baseline,candidate,tuya_only=True)
    return {"unchanged_devices":report["unchanged_devices"],"added_tuya_devices":report["added_by_transport"]["tuya_v35"],
            "candidate_devices":report["candidate_devices"],"hardware_qualified":False}


def compare_native_extension(baseline,candidate, *, tuya_only=False):
    old_y, old_t, old_keys = baseline
    bindings, tuya, keys = candidate
    compose_candidate(old_y, old_t)
    compose_candidate(bindings, tuya)
    old = {b.profile.device_id: b for b in (*old_y, *old_t)}
    new = {b.profile.device_id: b for b in (*bindings, *tuya)}
    if not old.keys() <= new.keys():
        raise ValueError("existing enrollment missing from candidate")
    if any(old[d] != new[d] or old_keys[d] != keys[d] for d in old):
        raise ValueError("existing enrollment changed in candidate")
    additions = new.keys() - old.keys()
    if not additions or (tuya_only and any(not isinstance(new[d], TuyaBinding) for d in additions)):
        raise ValueError("explicit additive enrollment required")
    counts={}
    for identity in additions:
        kind=new[identity].profile.transport
        counts[kind]=counts.get(kind,0)+1
    return {"unchanged_devices":len(old),"added_by_transport":counts,
            "candidate_devices":len(new),"hardware_qualified":False}


def prepare_tuya_extension(baseline_path, profile_path, candidate_path):
    """Legacy single-profile or batch Tuya preparation."""
    return prepare_native_extension(baseline_path,profile_path,candidate_path,tuya_only=True)


def prepare_native_extension(baseline_path,profile_path,candidate_path, *, tuya_only=False):
    """Prepare all explicit native profiles in one inactive, no-overwrite transaction."""
    baseline_path, profile_path, candidate_path = map(Path,(baseline_path,profile_path,candidate_path))
    if not all(p.is_absolute() for p in (baseline_path,profile_path,candidate_path)):
        raise ValueError("absolute local paths required")
    if candidate_path.exists() or candidate_path.is_symlink():
        raise ValueError("candidate destination must be new")
    directory=candidate_path.parent
    if (directory.is_symlink() or not directory.is_dir()
            or stat.S_IMODE(directory.stat().st_mode)&0o022):
        raise ValueError("protected existing candidate directory required")
    original=json.loads(readable_file(baseline_path).read_text(encoding="utf-8"),object_pairs_hook=_unique_pairs)
    items=json.loads(readable_file(profile_path).read_text(encoding="utf-8"),object_pairs_hook=_unique_pairs)
    baseline=parse_bindings(original)
    if tuya_only and isinstance(items,dict):
        items=[items]
    allowed=("tuya_v35",) if tuya_only else ("tuya_v35","yeelight_tcp","chroma_v2")
    if (not isinstance(items,list) or not items or
            not all(isinstance(item,dict) and item.get("transport") in allowed for item in items)):
        raise ValueError("explicit supported native profiles required")
    candidate={**original,"devices":[*original["devices"],*items]}
    parsed=parse_bindings(candidate)
    result=(compare_tuya_extension(baseline,parsed) if tuya_only else
            compare_native_extension(baseline,parsed))
    # A same-directory private temporary file, followed by a no-overwrite
    # atomic link. No partially written candidate can be opened by startup.
    encoded=(json.dumps(candidate,ensure_ascii=True,allow_nan=False,indent=2)+"\n").encode("utf-8")
    fd,temp=tempfile.mkstemp(prefix=".lightcadence-candidate-",dir=directory)
    try:
        with os.fdopen(fd,"wb") as stream:
            os.fchmod(stream.fileno(),0o600)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp,candidate_path,follow_symlinks=False)
        dirfd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        os.unlink(temp)
    return {**result,"candidate_prepared":True,"activated":False,"device_io":False}


def check_local_configuration(env, *, baseline_device_file=None, native_extension=False):
    """Read-only advisory check; no locks, runtime startup, journal creation or I/O to lamps."""
    validate_ha_extension_mode(env)
    mode = env.get("LIGHTCADENCE_MODE", "preview")
    path = env.get("LIGHTCADENCE_DEVICE_FILE")
    journal_dir = env.get("LIGHTCADENCE_JOURNAL_DIR")
    library_dir = env.get("LIGHTCADENCE_LIBRARY_DIR")
    if native_extension and baseline_device_file is None:
        raise ValueError("native extension requires baseline")
    if baseline_device_file is not None and mode != "physical_candidate":
        raise ValueError("Tuya extension comparison requires physical candidate mode")
    if mode=="simulation":
        directory,reference=simulation_reference(env,check_only=True)
        ProjectLibrary.read_document(directory/"library-v1.json")
        return {"mode":mode,"persistent_library":True,"devices":len(reference["primary"]),
                "native_kelvin_devices":len(reference["primary"]),"recovery_records":0,
                "unmatched_recovery_records":0,"hardware_qualified":False,"simulation_only":True}
    reject_simulation_library(env)
    if mode not in ("preview", "physical_candidate"):
        raise ValueError("invalid mode")
    library = None
    if library_dir is not None:
        library = check_directory(library_dir, "library.lock")
        ProjectLibrary.read_document(library / "library-v1.json")
    result = {"mode": mode, "persistent_library": library is not None,
              "devices": 0, "native_kelvin_devices": 0, "recovery_records": 0,
              "unmatched_recovery_records": 0, "hardware_qualified": False}
    if mode == "preview":
        if path is not None or journal_dir is not None:
            raise ValueError("preview must not contain physical configuration")
        return result
    if not path or not journal_dir:
        raise ValueError("explicit device file and journal required")
    bindings, tuya, keys = read_bindings(readable_file(path))
    # The original production constructors perform cross-profile uniqueness and
    # endpoint validation. With no journal they allocate only in-memory state.
    compose_candidate(bindings, tuya)
    if baseline_device_file is not None:
        if native_extension:
            result["device_extension"]=compare_native_extension(
                read_bindings(readable_file(baseline_device_file)),(bindings,tuya,keys))
        else:
            result["tuya_extension"] = check_tuya_extension(baseline_device_file, bindings, tuya, keys)
    profiles,keys=read_ha_extension(env,keys)
    if profiles:
        result["ha_reported_devices"]=len(profiles)
    journal = check_directory(journal_dir, "recovery.lock")
    if library is not None and os.path.samefile(journal, library):
        raise ValueError("journal and library must be separate directories")
    records, maintenance, history = RecoveryJournal.read_document(journal / "recovery-v1.json")
    if history:
        result.update(maintenance_history_records=len(history), unmatched_maintenance_history=sum(keys.get(device)!=row["binding"] for device,row in history.items()))
    if maintenance:
        result.update(maintenance_reservations=len(maintenance),
                      unmatched_maintenance_reservations=sum(keys.get(device)!=row["binding"] for device,row in maintenance.items()))
    result.update(devices=len(keys), native_kelvin_devices=sum(
        b.profile.transport == "yeelight_tcp" and b.profile.ct_min_kelvin is not None for b in bindings),
        recovery_records=len(records), unmatched_recovery_records=sum(
            keys.get(device) != record["binding"] for device, record in records.items()))
    return result
