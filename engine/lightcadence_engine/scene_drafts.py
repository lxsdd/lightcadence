"""Inactive owner-local scene matrices. No effect admission or device writes."""
from copy import deepcopy
from dataclasses import asdict
from .effects import PowerOffTarget, decode_effect, encode_preset
from re import fullmatch

from .calibration import scene_raw_target

DRAFT_FIELDS = ("name", "source_schema", "devices", "scenes")
DEVICE_FIELDS = ("key", "entity_id", "related_entity_ids", "source_registry_id", "binding")
SCENE_FIELDS = ("key", "name", "original", "targets")
SOURCE_SCHEMAS = ("lightcadence-handoff.v1", "loft-lightcadence-handoff.v1")
AUTHORED_SCHEMA = "lightcadence-authored-scene.v1"


def exact(value, keys):
    if not isinstance(value,dict) or set(value)!=set(keys):
        raise ValueError("invalid scene draft fields")


def string(value):
    if not isinstance(value,str) or not value.strip():
        raise ValueError("nonempty scene draft identity or label required")
    return value


def entity(value):
    if not isinstance(value,str) or not fullmatch(r"light\.[a-z0-9_]+",value):
        raise ValueError("explicit light entity reference required")
    return value


def unique(values):
    if len(set(values))!=len(values):
        raise ValueError("duplicate scene draft identity")


def raw_state(value):
    """Preserve absence separately from power-off and explicit color intent."""
    if value is None:
        return None
    if value=={"state":"off"}:
        return {"state":"off"}
    if not isinstance(value,dict) or value.get("state")!="on":
        raise ValueError("explicit on, off or unchanged target required")
    mode=value.get("color_mode")
    if mode not in ("rgb","hs","color_temp"):
        raise ValueError("unsupported explicit scene color mode")
    attr,raw={"rgb":("rgb_color","rgb"),"hs":("hs_color","hs"),
              "color_temp":("color_temp_kelvin","kelvin")}[mode]
    exact(value,("state","color_mode","brightness",attr))
    level=value["brightness"]
    if type(level) is not int or not 1<=level<=255:
        raise ValueError("positive native brightness required")
    target={raw:deepcopy(value[attr]),"brightness":level/255}
    nominal=scene_raw_target(target)
    if max(nominal.red,nominal.green,nominal.blue)==0:
        raise ValueError("black is not an explicit OFF target")
    return target


def decode_scene_draft(value):
    exact(value,DRAFT_FIELDS)
    string(value["name"])
    authored=value["source_schema"]==AUTHORED_SCHEMA
    if not authored and value["source_schema"] not in SOURCE_SCHEMAS:
        raise ValueError("unsupported handoff schema")
    devices,scenes=value["devices"],value["scenes"]
    if not isinstance(devices,list) or not devices or not isinstance(scenes,list) or not scenes:
        raise ValueError("nonempty scene matrix required")
    keys,entities,related,bindings,bound_entities=[],[],[],[],[]
    for row in devices:
        exact(row,DEVICE_FIELDS)
        keys.append(string(row["key"]))
        entities.append(entity(row["entity_id"]))
        aliases=row["related_entity_ids"]
        if not isinstance(aliases,list):
            raise ValueError("related entity list required")
        related.extend(entity(e) for e in aliases)
        if row["source_registry_id"] is not None:
            string(row["source_registry_id"])
        if authored and (row["source_registry_id"] is None or aliases):
            raise ValueError("authored scenes require stable primary source identities")
        binding=row["binding"]
        if binding is not None:
            exact(binding,("id","entity_id"))
            bindings.append(string(binding["id"]))
            bound_entities.append(entity(binding["entity_id"]))
            if row["source_registry_id"] is not None and binding["id"]!=row["source_registry_id"]:
                raise ValueError("source registry identity mismatch")
    unique(keys)
    if authored:
        unique([row["source_registry_id"] for row in devices])
    unique(entities+related)
    unique(bindings)
    unique(bound_entities)
    if set(bound_entities)&set(related):
        raise ValueError("related source light cannot be a primary binding")
    scene_keys=[]
    for scene in scenes:
        exact(scene,SCENE_FIELDS)
        scene_keys.append(string(scene["key"]))
        string(scene["name"])
        for column in ("original","targets"):
            values=scene[column]
            if not isinstance(values,dict) or set(values)!=set(keys):
                raise ValueError("complete explicit scene matrix required")
            for target in values.values():
                raw_state(target)
                if authored and column=="original" and target is not None:
                    raise ValueError("authored scenes have no imported original evidence")
    if authored and len(scenes)!=1:
        raise ValueError("one authored scene per draft")
    unique(scene_keys)
    return value


def source_identity(value):
    """Original cells and source identities cannot be rewritten by an edit."""
    return (value["source_schema"],[{k:r[k] for k in DEVICE_FIELDS if k!="binding"} for r in value["devices"]],
            [(s["key"],s["original"]) for s in value["scenes"]])


def prepare_scene_draft(document, title):
    """Read-only adapter for an evidence handoff, never automatic activation.

    Only the declared device identities, native scenes and cross-check matrix
    become an editable inactive draft. No invented measurements or identity
    binding. Original evidence and unrelated sections stay in the source.
    """
    # Already prepared owner-local matrices reuse the exact inactive decoder.
    # Do not accept pre-bound identities or authored scenes as import evidence.
    if isinstance(document,dict) and set(document)==set(DRAFT_FIELDS):
        value=deepcopy(document)
        decode_scene_draft(value)
        if value["source_schema"] not in SOURCE_SCHEMAS or any(r["binding"] is not None for r in value["devices"]):
            raise ValueError("unbound imported scene evidence required")
        value["name"]=string(title)
        return value
    exact(document,("schema","status","devices","native_scenes","scene_matrix"))
    if (document["schema"] not in SOURCE_SCHEMAS or
            document["status"]!="LOCAL_PRIVATE_REVIEW_ONLY_NOT_LIBRARY_IMPORT"):
        raise ValueError("explicit review-only handoff required")
    if not all(isinstance(document[k],list) and document[k]
               for k in ("devices","native_scenes","scene_matrix")):
        raise ValueError("incomplete handoff matrix")
    devices=[]
    for source in document["devices"]:
        if not isinstance(source,dict) or not {"local_key","primary_entity_id","related_entity_ids","ha_registry_id"}<=source.keys():
            raise ValueError("incomplete source identity")
        devices.append({"key":string(source["local_key"]),"entity_id":entity(source["primary_entity_id"]),
                        "related_entity_ids":deepcopy(source["related_entity_ids"]),
                        "source_registry_id":source["ha_registry_id"],"binding":None})
    by_key={r["key"]:r for r in devices}
    unique([r["key"] for r in devices])
    native={}
    for source in document["native_scenes"]:
        if not isinstance(source,dict) or not {"id","name","entities"}<=source.keys():
            raise ValueError("incomplete native scene")
        key=string(source["id"])
        if key in native or not isinstance(source["entities"],dict):
            raise ValueError("duplicate or invalid native scene")
        string(source["name"])
        if not set(source["entities"])<={r["entity_id"] for r in devices}:
            raise ValueError("native scene contains unaccounted entity")
        for value in source["entities"].values():
            if value is None:
                raise ValueError("native scene must omit unchanged targets")
            raw_state(value)
        native[key]=source
    rows={}
    for source in document["scene_matrix"]:
        if not isinstance(source,dict) or not {"local_key","primary_entity_id","targets","null_means"}<=source.keys():
            raise ValueError("incomplete scene matrix row")
        key=string(source["local_key"])
        if (key in rows or key not in by_key or source["primary_entity_id"]!=by_key[key]["entity_id"]
                or not isinstance(source["targets"],dict) or set(source["targets"])!=set(native)):
            raise ValueError("scene matrix identity or coverage mismatch")
        string(source["null_means"])
        for scene_key,target in source["targets"].items():
            raw_state(target)
            if target!=native[scene_key]["entities"].get(source["primary_entity_id"]):
                raise ValueError("scene matrix disagrees with native source")
        rows[key]=source["targets"]
    if set(rows)!=set(by_key):
        raise ValueError("missing scene matrix device")
    scenes=[]
    for key,source in native.items():
        targets={r["key"]:deepcopy(rows[r["key"]][key]) for r in devices}
        scenes.append({"key":key,"name":source["name"],"original":targets,"targets":deepcopy(targets)})
    return decode_scene_draft({"name":string(title),"source_schema":document["schema"],
                               "devices":devices,"scenes":scenes})


def create_authored_draft(bindings,title):
    """Prepare a new inactive scene from explicit stable HA identity selections.

    No captured or imported original; all goals start unchanged.
    The HA bridge validates the identity pairs against its current registry.
    """
    title=string(title).strip()
    if not isinstance(bindings,list) or not bindings:
        raise ValueError("select at least one primary light")
    devices=[]
    for i,binding in enumerate(bindings):
        exact(binding,("id","entity_id"))
        stable=string(binding["id"])
        current=entity(binding["entity_id"])
        devices.append({"key":f"light-{i+1}","entity_id":current,
                        "related_entity_ids":[],"source_registry_id":stable,
                        "binding":{"id":stable,"entity_id":current}})
    cells={r["key"]:None for r in devices}
    return decode_scene_draft({"name":title,"source_schema":AUTHORED_SCHEMA,
        "devices":devices,"scenes":[{"key":"scene","name":title,"original":cells,
                                   "targets":deepcopy(cells)}]})


def mixed_scene_preset(draft, scene_key):
    """Compile nominal intent only; unchanged rows are stored but never leased."""
    decode_scene_draft(draft)
    scene=next((s for s in draft["scenes"] if s["key"]==scene_key),None)
    if scene is None:
        raise ValueError("unknown draft scene")
    targets={}
    devices=[]
    for row in draft["devices"]:
        binding=row["binding"]
        if binding is None:
            raise ValueError("explicit registry binding required for fixed scene")
        raw=raw_state(scene["targets"][row["key"]])
        target=None if raw is None else PowerOffTarget() if raw=={"state":"off"} else scene_raw_target(raw)
        targets[binding["id"]]=None if target is None else asdict(target)
        if target is not None:
            devices.append(binding["id"])
    effect=decode_effect({"kind":"mixed_static","period_seconds":4.,"brightness":1.,
                          "color":[1.,0.,0.],"width":.25,"mixed_targets":targets},template=True)
    effect.validate_targets(devices)
    return scene["name"],devices,encode_preset(effect)
