"""Shared synthetic-only authority, transport and local reference adapter."""
from dataclasses import replace
from hashlib import sha256
import io
import json
from pathlib import Path
from time import monotonic, time
from zipfile import ZipFile

from .effects import LightTarget, KelvinTarget
from .enrollment import ChromaProfile, Observation
from .library import ProjectLibrary
from .handoff_review import load_source, review, SECTIONS, ARCHIVE_LIMIT
from .scene_drafts import prepare_scene_draft
from .chroma import _unique_pairs
from .runtime import PhysicalRuntime
from .sessions import DeviceState

IDS = ("sim-reference", "sim-rgb", "sim-tuya")


class SyntheticAuthority:
    def __init__(self, ids=IDS):
        self.states = {d: DeviceState(True, LightTarget(1, 1, 1, .5)) for d in ids}

    async def read(self, profile):
        state = self.states[profile.device_id]
        return Observation(profile.device_id, profile.ha_registry_id, profile.model,
                           profile.firmware, "ct" if state.kelvin is not None else "rgb", state)

    async def write(self, profile, state):
        self.states[profile.device_id] = state
        return True

    async def power_off(self, profile, original):
        self.states[profile.device_id] = replace(original, power=False)
        return True

    async def power_on(self, profile, original):
        self.states[profile.device_id] = replace(original, power=True)
        return True


class SyntheticTransport:
    def __init__(self, profile, authority):
        self.profile, self.authority = profile, authority
        self.acquired = False

    async def acquire(self, *, expected_original=None):
        # The synthetic Tuya profile uses the same acquisition contract,
        # without requiring hardware-native HSV or an actual connection.
        if self.profile.transport=="tuya_v35":
            if expected_original is None or self.authority.states[self.profile.device_id]!=expected_original:
                raise OSError("Tuya snapshot changed during transport acquisition")
        self.acquired = True

    async def maintain(self):
        if not self.acquired:
            raise ValueError("synthetic lease not acquired")

    async def send_frame(self, frame):
        if not self.acquired or frame.device_id != self.profile.device_id:
            raise ValueError("synthetic lease mismatch")
        t = frame.target
        if isinstance(t, KelvinTarget) and t.brightness >= .01:
            state = DeviceState(True, LightTarget(1, 1, 1, t.brightness), t.kelvin)
        elif isinstance(t, KelvinTarget):
            state = replace(self.authority.states[frame.device_id], power=False)
        else:
            state = DeviceState(t.brightness > 0 and max(t.red,t.green,t.blue)>0, t)
        self.authority.states[frame.device_id] = state
        return True

    def close(self):
        self.acquired = False


def runtime_for(directory, reference=None, *, native=False):
    profiles = [
        ChromaProfile(IDS[0], IDS[0], "synthetic-reference", "simulation-v1", "127.0.0.1", 1., 19001,
                      transport="yeelight_tcp", ct_min_kelvin=2700, ct_max_kelvin=6500),
        ChromaProfile(IDS[1], IDS[1], "synthetic-rgb", "simulation-v1", "127.0.0.1", .04, 19002),
        ChromaProfile(IDS[2], IDS[2], "synthetic-tuya", "simulation-v1", "127.0.0.1", .05, 19003,
                      transport="tuya_v35"),
    ]
    if reference is not None:
        # Simulation capabilities, deliberately independent of real device models.
        profiles = [ChromaProfile(row['id'],row['id'],'synthetic-dual-rgb-ct','simulation-v1',
                    '127.0.0.1',1.,19000+i,transport='yeelight_tcp',ct_min_kelvin=1700,ct_max_kelvin=6500)
                    for i,row in enumerate(reference['primary'])]
    authority = SyntheticAuthority([p.device_id for p in profiles])
    lib = ProjectLibrary(directory)
    try:
        if native:
            if reference is None:
                raise ValueError("native simulation requires explicit reference")
            runtime = SimulationRuntime(profiles, authority, reference)
        else:
            runtime = PhysicalRuntime(profiles, authority, enabled=True,
                                      transport_factory=lambda p, c: SyntheticTransport(p, authority))
        runtime.library.close()
        runtime.library = lib
        return runtime
    except BaseException:
        lib.close()
        raise


def lights_for(runtime, reference=None):
    if reference is not None:
        return [{**r,'transport':runtime.device_transports[r['id']]} for r in reference['primary']]
    names = ("SIM Reference", "SIM RGB", "SIM Tuya")
    return [dict(id=d, entity_id="light."+d.replace("-", "_"), name=name, area_id=None,
                 available=True, transport=runtime.device_transports[d]) for d,name in zip(IDS,names)]


def examples():
    # Entirely invented geometry and goals. No household reference data.
    entities = ["light."+d.replace("-", "_") for d in IDS]
    devices = [dict(local_key=f"d{i+1}", primary_entity_id=e, related_entity_ids=[], ha_registry_id=None)
               for i,e in enumerate(entities)]
    goals = [dict(state="on", color_mode="color_temp", color_temp_kelvin=3200, brightness=128),
             dict(state="on", color_mode="rgb", rgb_color=[255,176,112], brightness=128),
             dict(state="on", color_mode="hs", hs_color=[210,60], brightness=153)]
    scene = dict(id="synthetic-scene", name="Synthetic colour study", entities=dict(zip(entities,goals)))
    handoff = dict(schema="lightcadence-handoff.v1", status="LOCAL_PRIVATE_REVIEW_ONLY_NOT_LIBRARY_IMPORT",
                   devices=devices, native_scenes=[scene],
                   scene_matrix=[dict(local_key=d["local_key"], primary_entity_id=e,
                                      null_means="not a scene participant", targets={scene["id"]:g})
                                 for d,e,g in zip(devices,entities,goals)])
    positions = dict(schema="spatial-position-review.v1",
                     coordinate_system=dict(viewBox=[0,0,100,80],units="schematic_svg_units",measured=False),
                     furniture=[], devices=[dict(number=i+1,name=f"SIM position {i+1}",zone="Synthetic studio",
                                                entity_id=e,x=20+i*30,y=40,confirmed=True)
                                            for i,e in enumerate(entities)])
    return {"floor.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80"><rect width="100" height="80"/></svg>',
            "positions.json":positions, "mapping.json":[dict(index=1,kind="room",name="Synthetic room")],
            "scenes.json":handoff}


def selection_fence(payload, lights, spatial=None):
    actual = {r["id"]:r["entity_id"] for r in lights}
    spatial_actual = {r['id']:r['entity_id'] for r in (spatial if spatial is not None else lights)}
    value = payload.get("value")
    if payload.get("op") == "library_save" and payload.get("kind") == "floorplans":
        if not isinstance(value,dict):
            raise ValueError("invalid floor")
        ids = [d for f in value["features"] if f.get("device_id") for d in [f["device_id"],*f.get("related_device_ids",[])]]
        if len(set(ids))!=len(ids) or not set(ids)<=spatial_actual.keys():
            raise ValueError("unknown synthetic light")
        review = payload.pop("identity_review", None)
        if payload.get("id") is None and "source_scale" in value and review is None:
            raise ValueError("identity review required")
        if review is not None and (not isinstance(review,list) or len(review)!=len(ids) or
                any(not isinstance(r,dict) or set(r)!={"id","entity_id"} or spatial_actual.get(r["id"])!=r["entity_id"] for r in review)
                or {r["id"] for r in review}!=set(ids)):
            raise ValueError("invalid synthetic identity review")
    if "identity_review" in payload:
        raise ValueError("unexpected identity review")
    if payload.get("op")=="scene_draft_create":
        bindings=payload.get("bindings")
        if (not isinstance(bindings,list) or not bindings or
                not all(isinstance(b,dict) and set(b)=={"id","entity_id"} and isinstance(b["id"],str)
                        and isinstance(b["entity_id"],str) and actual.get(b["id"])==b["entity_id"] for b in bindings)
                or len({b["id"] for b in bindings})!=len(bindings)):
            raise ValueError("invalid synthetic authored scene identities")
    if payload.get("op") in ("scene_draft_review","scene_draft_ab_start") or (payload.get("op") == "library_save" and payload.get("kind") == "scene_drafts"):
        if not isinstance(value,dict):
            raise ValueError("invalid draft")
        bindings=[r["binding"] for r in value["devices"] if r["binding"] is not None]
        if any(set(b)!={"id","entity_id"} or actual.get(b["id"])!=b["entity_id"] for b in bindings):
            raise ValueError("unknown synthetic registry binding")
    devices = payload.get("devices")
    if devices is not None and (not isinstance(devices,list) or any(d not in actual for d in devices)):
        raise ValueError("unknown synthetic selection")
    if payload.get("op")=="library_save" and payload.get("kind")=="zones" and (
            not isinstance(value,dict) or any(d not in actual for d in value["devices"])):
        raise ValueError("unknown synthetic zone selection")


def read_private_reference(path, member, expected_sha):
    """Read an owner-local archive; no extraction, network or real enrollment."""
    document, integrity, names = load_source(path, member, expected_sha)
    report = review(document, names, member)
    matrix = {key:document[key] for key in SECTIONS}
    draft = prepare_scene_draft(matrix,"Private reference")
    # Real stable registry IDs must never be treated as simulator enrollment.
    if any(row["source_registry_id"] is not None for row in draft["devices"]):
        raise ValueError("private reference requires unresolved registry identities")
    raw = Path(path).read_bytes()
    if len(raw)>ARCHIVE_LIMIT or sha256(raw).hexdigest()!=integrity["input_sha256"]:
        raise ValueError("reference changed during review")
    from pathlib import PurePosixPath
    root=PurePosixPath(member).parent
    with ZipFile(io.BytesIO(raw)) as archive:
        manifest=str(root/"SHA256SUMS.txt")
        if manifest not in names:
            raise ValueError("private reference manifest missing")
        hashes={}
        for line in archive.read(manifest).decode("utf-8-sig").splitlines():
            if not line.strip(): continue
            digest,name=line.split(maxsplit=1)
            name=name.removeprefix("*").removeprefix("./")
            full=str(root/name)
            if full in hashes or full not in names or sha256(archive.read(full)).hexdigest()!=digest.lower():
                raise ValueError("reference manifest mismatch")
            hashes[full]=digest
        geo=document["geometry"]
        companions={k:str(root/geo[k]) for k in ("positions_file","svg_file","mapping_file")}
        if not {member,*companions.values()}<=hashes.keys():
            raise ValueError("reference manifest incomplete")
        positions=json.loads(archive.read(companions["positions_file"]),object_pairs_hook=_unique_pairs)
        mapping=json.loads(archive.read(companions["mapping_file"]),object_pairs_hook=_unique_pairs)
        svg=archive.read(companions["svg_file"]).decode("utf-8-sig")
    source={r["entity_id"]:r for r in draft["devices"]}
    rows=positions["devices"]
    if len(rows)!=len(source) or {r["entity_id"] for r in rows}!=source.keys():
        raise ValueError("reference position identity mismatch")
    primary=[]; aliases=[]
    for row in rows:
        entity=row["entity_id"]
        related=source[entity]["related_entity_ids"]
        if row.get("related_entity_ids",[])!=related:
            raise ValueError("reference related identity mismatch")
        if "registry_id" in row or "related_registry_ids" in row:
            raise ValueError("real registry identity cannot be used for simulation")
        def light(e,name):
            return dict(id="sim-"+sha256(e.encode()).hexdigest(),entity_id=e,
                        name=name,area_id=None,available=True)
        primary.append(light(entity,"SIM · "+row["name"]))
        aliases.extend(light(e,"SIM alias · "+e) for e in related)
    return {"digest":integrity["input_sha256"],"primary":primary,"aliases":aliases,
            "examples":{"floor.svg":svg,"positions.json":positions,"mapping.json":mapping,
                        "scenes.json":matrix},"report":report}


def mark_volume(directory, reference=None, *, check_only=False):
    directory=Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("dedicated simulation directory required")
    marker=directory/"SYNTHETIC-WORKBENCH"
    expected="synthetic-only-v1\n" if reference is None else "private-reference-v1:"+reference["digest"]+"\n"
    if marker.is_symlink():
        raise ValueError("invalid marker")
    if not marker.exists():
        if any(directory.iterdir()):
            raise ValueError("refusing nonempty unmarked library")
        if check_only:
            return
        with marker.open("x",encoding="ascii") as f: f.write(expected)
    if marker.read_text(encoding="ascii")!=expected:
        raise ValueError("workbench library belongs to another reference")



class SimulationRuntime(PhysicalRuntime):
    """Native HA simulation: same renderer and calibration, never real output."""
    def __init__(self, profiles, authority, reference, *, clock=monotonic, wall_clock=time):
        super().__init__(profiles, authority, enabled=True, clock=clock, wall_clock=wall_clock,
                         transport_factory=lambda p, c: SyntheticTransport(p, authority))
        self.reference = reference

    def state(self):
        state=super().state()
        state["audio_meter"]=False
        lights=lights_for(self,self.reference)
        state.update(output_mode="simulation", physical_output_enabled=False,
                     simulation_only=True, private_reference=True,
                     simulation_lights=lights,
                     simulation_spatial_lights=lights+self.reference["aliases"])
        return state

    async def command(self, body):
        if not isinstance(body,dict) or body.get("op") in ("library_import", "recover", "quota_maintenance_review",
                                                        "maintenance_hold", "maintenance_cancel_unused"):
            raise ValueError("operation unavailable in simulation")
        body=dict(body)
        lights=lights_for(self,self.reference)
        selection_fence(body,lights,lights+self.reference["aliases"])
        return await super().command(body)
