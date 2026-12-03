"""Read-only local qualification of private handoff evidence.

No extraction, network, library persistence or activation. Only aggregate
results and integrity digests are printed, never household identifiers.
"""
import argparse
from collections import Counter
from hashlib import sha256
import io
import json
from math import isfinite
from pathlib import Path, PurePosixPath
from re import fullmatch
import stat
from zipfile import ZipFile, BadZipFile

from .chroma import _unique_pairs
from .scene_drafts import prepare_scene_draft

SOURCE_LIMIT=4*1024*1024  # same size class as the local engine request boundary
ARCHIVE_LIMIT=64*1024*1024  # bounded decompression for this offline audit only
SECTIONS=("schema","status","devices","native_scenes","scene_matrix")


def array(doc,key):
    value=doc.get(key)
    if not isinstance(value,list) or not all(isinstance(row,dict) for row in value):
        raise ValueError("invalid handoff evidence collection")
    return value


def text_key(value):
    if not isinstance(value,str) or not value.strip():
        raise ValueError("invalid handoff evidence identity")
    return value


def member_name(value):
    if (not isinstance(value,str) or not value or "\\" in value or ":" in value or
            value.startswith("/") or any(part in ("",".","..") for part in value.rstrip("/").split("/"))):
        raise ValueError("unsafe archive member")
    return value


def load_source(path,member=None,expected_sha256=None):
    path=Path(path)
    if not path.is_file() or path.stat().st_size>ARCHIVE_LIMIT:
        raise ValueError("missing or oversized local source")
    with path.open("rb") as stream:
        contents=stream.read(ARCHIVE_LIMIT+1)
    if len(contents)>ARCHIVE_LIMIT:
        raise ValueError("oversized local source")
    digest=sha256(contents).hexdigest()
    if expected_sha256 is not None and (not fullmatch("[0-9a-f]{64}",expected_sha256) or digest!=expected_sha256):
        raise ValueError("source SHA-256 mismatch")
    names=None
    if member is not None:
        member_name(member)
        with ZipFile(io.BytesIO(contents)) as archive:
            entries=archive.infolist()
            names=[member_name(entry.filename) for entry in entries]
            if (len({name.rstrip("/").casefold() for name in names})!=len(names) or
                    sum(entry.file_size for entry in entries)>ARCHIVE_LIMIT or
                    any(entry.flag_bits&1 or stat.S_ISLNK(entry.external_attr>>16) for entry in entries)):
                raise ValueError("unsafe or excessive archive")
            if member not in names or archive.getinfo(member).is_dir() or archive.getinfo(member).file_size>SOURCE_LIMIT:
                raise ValueError("explicit source member unavailable")
            if archive.testzip() is not None:
                raise ValueError("archive CRC mismatch")
            raw=archive.read(member)
    else:
        raw=contents
    if len(raw)>SOURCE_LIMIT:
        raise ValueError("source JSON exceeds audit boundary")
    document=json.loads(raw.decode("utf-8-sig"),object_pairs_hook=_unique_pairs)
    if not isinstance(document,dict):
        raise ValueError("handoff document required")
    return document,{"source_sha256":sha256(raw).hexdigest(),"input_sha256":digest,
                     "expected_sha256_verified":expected_sha256 is not None,
                     "archive_crc_verified":names is not None},names


def review(document,archive_names=None,member=None):
    draft=prepare_scene_draft({key:document.get(key) for key in SECTIONS},"Private review")
    devices=draft["devices"]
    identities={row["entity_id"] for row in devices}
    targets=[target for scene in draft["scenes"] for target in scene["original"].values()]
    modes=Counter("unchanged" if t is None else "off" if t["state"]=="off" else t["color_mode"] for t in targets)
    zones=array(document,"zones")
    zone_names=set()
    for zone in zones:
        title=text_key(zone.get("name")).casefold()
        members=zone.get("primary_entity_ids")
        if (title in zone_names or not isinstance(members,list) or not members or
                not all(isinstance(e,str) and e in identities for e in members) or len(set(members))!=len(members)):
            raise ValueError("unknown or duplicate zone membership")
        zone_names.add(title)
    originals=array(document,"originals")
    comparisons=array(document,"original_comparison")
    action_counts={}
    for original in originals:
        name=text_key(original.get("name"))
        if name in action_counts or not isinstance(original.get("actions"),list):
            raise ValueError("duplicate or incomplete original evidence")
        action_counts[name]=len(original["actions"])
    compared=Counter(text_key(row.get("original")) for row in comparisons)
    if set(compared)-set(action_counts) or any(compared[name]!=count for name,count in action_counts.items()):
        raise ValueError("original action comparison coverage mismatch")
    cases=array(document,"validation_cases")
    ids=[text_key(row.get("id")) for row in cases]
    if len(set(ids))!=len(ids):
        raise ValueError("duplicate validation case")
    categories=Counter(text_key(row.get("category")) for row in cases)
    statuses=Counter(text_key(row.get("execution_status")) for row in cases)
    geometry=document.get("geometry")
    if not isinstance(geometry,dict) or not isinstance(geometry.get("coordinate_system"),dict):
        raise ValueError("missing geometry evidence")
    scale=geometry.get("meters_per_unit")
    measured=geometry["coordinate_system"].get("measured")
    if (type(measured) is not bool or
            scale is not None and (type(scale) not in (int,float) or not isfinite(scale) or scale<=0)):
        raise ValueError("invalid geometry scale evidence")
    companions=None
    if archive_names is not None:
        root=PurePosixPath(member).parent
        companions={}
        for key in ("positions_file","svg_file","mapping_file"):
            path=member_name(geometry.get(key))
            companions[key]=str(root/path) in archive_names
        if not all(companions.values()):
            raise ValueError("missing referenced geometry companion")
    return {"matrix_crosscheck":"PASS","devices":len(devices),"zones":len(zones),
            "scenes":len(draft["scenes"]),"cells":len(targets),"target_modes":dict(modes),
            "source_registry_id_missing":sum(row["source_registry_id"] is None for row in devices),
            "resolved_bindings":0,"originals":len(originals),"original_actions":sum(action_counts.values()),
            "original_comparison_rows":len(comparisons),"original_coverage":"structural_only",
            "validation_cases":len(cases),"validation_categories":dict(categories),"source_case_statuses":dict(statuses),
            "validation_cases_executed":False,"geometry_scale_supplied":scale is not None,"geometry_measured":measured,
            "geometry_companions_present":companions,"geometry_browser_import_executed":False,
            "calibration_or_safety_limits_activated":False,"hardware_qualified":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("--member",help="exact JSON member for a ZIP input; never extracted")
    parser.add_argument("--sha256",help="optional independently obtained lowercase SHA-256 of input")
    args=parser.parse_args()
    try:
        document,integrity,names=load_source(args.source,args.member,args.sha256)
        report=review(document,names,args.member)
    except (OSError,ValueError,TypeError,KeyError,OverflowError,RuntimeError,RecursionError,BadZipFile):
        print(json.dumps({"result":"BLOCKED","reason":"Invalid, incomplete or unverified handoff input"}))
        return 2
    print(json.dumps({"result":"REVIEW_ONLY",**integrity,**report},sort_keys=True,allow_nan=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
