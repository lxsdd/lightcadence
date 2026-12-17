"""Owner-local, read-only rendering audit of inactive timeline candidates.

No engine session, library, transport, network or private identifiers in output.
Uses the original native effect decoder and renderer; sampled nominal targets
are not calibrated commands, hardware admission or an exhaustive time proof.
"""
import argparse
from copy import deepcopy
from math import isfinite
import json
from re import fullmatch
from zipfile import BadZipFile

from .effects import decode_effect, EffectKind, LightTarget
from .handoff_review import load_source, text_key
from .sessions import ordered_positions


def unique_strings(value):
    if (not isinstance(value, list) or not value
            or not all(isinstance(s, str) and s.strip() for s in value)
            or len(set(value)) != len(value)):
        raise ValueError("unique nonempty identities required")
    return value


def positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def source_lights(doc):
    sources = doc.get("device_keys")
    if not isinstance(sources, dict) or not sources:
        raise ValueError("source identities required")
    entities, stable = [], []
    for key, row in sources.items():
        text_key(key)
        if (not isinstance(row, dict) or not isinstance(row.get("entity_id"), str)
                or not fullmatch(r"light\.[a-z0-9_]+", row["entity_id"])
                or "registry_id" not in row):
            raise ValueError("invalid source light")
        entities.append(row["entity_id"])
        if row["registry_id"] is not None:
            stable.append(text_key(row["registry_id"]))
    if len(set(entities)) != len(entities) or len(set(stable)) != len(stable):
        raise ValueError("duplicate source identity")
    return sources


def sample_times(effect, device):
    # Markers are authored beats when a tempo map is present. Use the same
    # native conversion as rendering, not wall-clock or guessed BPM arithmetic.
    authored = {0., effect.authored_duration, *(m.time for m in effect.markers)}
    if effect.tempo_map is not None:
        authored.update(p.beat for p in effect.tempo_map.points
                        if p.beat <= effect.authored_duration)
    for track in effect.tracks:
        if device not in track.devices:
            continue
        for c in track.clips:
            authored.update((c.start, c.start+c.duration,
                             c.start+c.fade_in, c.start+c.duration-c.fade_out))
            authored.update(c.start+k.time for k in c.keyframes)
    points = sorted({effect.seconds(at) for at in authored})
    # Explicitly probe before and after each boundary, within the neighboring
    # interval, as well as a midpoint. Not a fixed-rate frame simulation.
    times = set(points)
    for left, right in zip(points, points[1:]):
        gap = right-left
        delta = min(.001, gap/4)
        times.update((left+delta, left+gap/2, right-delta))
    return sorted(times)


def review_candidate(show, sources, reference=None):
    if (not isinstance(show, dict) or not text_key(show.get("id"))
            or not text_key(show.get("name")) or not positive(show.get("duration_s"))
            or type(show.get("loop")) is not bool or show.get("stop_policy") != "restore"
            or show.get("physical_admission") is not False):
        raise ValueError("inactive restore candidate required")
    selected = unique_strings(show.get("devices"))
    if not set(selected) <= sources.keys():
        raise ValueError("unknown source participant")
    raw = deepcopy(show.get("effect"))
    if (not isinstance(raw, dict) or raw.get("kind") != "timeline"
            or raw.get("loop") is not show["loop"] or not isinstance(raw.get("tracks"), list)
            or not raw["tracks"]):
        raise ValueError("explicit timeline required")
    for track in raw["tracks"]:
        if (not isinstance(track, dict) or not set(unique_strings(track.get("devices"))) <= set(selected)
                or not isinstance(track.get("clips"), list) or not track["clips"]):
            raise ValueError("explicit nonempty track masks required")
    if reference is not None:
        # Mirror the simulator's strict identity boundary: no fallback from a
        # supplied stable registry ID to an entity name; aliases never enroll.
        primary = reference["primary"]
        mapping = {}
        for key in selected:
            row = sources[key]
            if row["registry_id"] is not None:
                raise ValueError("real registry identity cannot bind to synthetic reference")
            matches = [r["id"] for r in primary if r["entity_id"] == row["entity_id"]]
            if len(matches) != 1:
                raise ValueError("unresolved or ambiguous synthetic participant")
            mapping[key] = matches[0]
        if len(set(mapping.values())) != len(selected):
            raise ValueError("duplicate synthetic participant")
        selected = [mapping[d] for d in selected]
        for track in raw["tracks"]:
            track["devices"] = [mapping[d] for d in track["devices"]]
    effect = decode_effect(raw, template=True)
    effect.validate_targets(selected)
    if (effect.kind is not EffectKind.TIMELINE or not positive(effect.duration)
            or effect.duration != show["duration_s"] or effect.loop is not show["loop"]
            or effect.audio_source is not None):
        raise ValueError("duration mismatch or unsupported audio-dependent review")
    positions = ordered_positions(selected)
    count, dark, end_dark, maximum = 0, 0, 0, 0.
    for device in selected:
        for at in sample_times(effect, device):
            target = effect.render(at, positions[device], None, device)
            if not isinstance(target, LightTarget):
                raise ValueError("invalid rendered target")
            count += 1
            lit = target.brightness > 0 and max(target.red,target.green,target.blue) > 0
            dark += not lit
            end_dark += at == effect.duration and not lit
            maximum = max(maximum, target.brightness)
    return {"participants":len(selected), "tracks":len(effect.tracks),
            "clips":sum(len(t.clips) for t in effect.tracks),
            "markers":len(effect.markers), "duration_seconds":effect.duration,
            "loop":effect.loop, "auto_end":effect.auto_end, "rendered_device_samples":count,
            "dark_device_samples":dark, "dark_at_end":end_dark,
            "max_sampled_nominal_brightness":maximum}


def review(document, reference=None):
    if (document.get("schema") not in ("loft-light-regie.local-effects-review.v1",
                                       "lightcadence.local-effects-review.v1")
            or document.get("status") != "UNBOUND_REVIEW_ONLY_DO_NOT_SAVE_OR_START"):
        raise ValueError("inactive candidate document required")
    sources = source_lights(document)
    shows = document.get("shows")
    if not isinstance(shows, list) or not shows or not all(isinstance(s, dict) for s in shows):
        raise ValueError("candidate collection required")
    unique_strings([s.get("id") for s in shows])
    rows = []
    for i, show in enumerate(shows, 1):
        try:
            row = review_candidate(show, sources, reference)
        except (ValueError, TypeError, KeyError, OverflowError, ArithmeticError):
            # Report only the ordinal of the failed show, never source text.
            row = {"status":"BLOCKED"}
        else:
            row["status"] = "SAMPLED_NOMINAL_ONLY"
        rows.append({"ordinal":i, **row})
    return {"result":"REVIEW_ONLY" if all(r["status"]=="SAMPLED_NOMINAL_ONLY" for r in rows) else "BLOCKED",
            "identity_scope":"verified_synthetic_reference" if reference is not None else "source_keys_only",
            "variants":rows, "hardware_qualified":False, "calibration_applied":False,
            "clock_binding_checked":False, "sampled_not_continuous":True,
            "sessions_started":0, "library_writes":0, "device_io":0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("--member")
    parser.add_argument("--sha256", required=True, help="independently obtained input SHA-256")
    parser.add_argument("--reference")
    parser.add_argument("--reference-member")
    parser.add_argument("--reference-sha256")
    args = parser.parse_args()
    try:
        doc, integrity, _ = load_source(args.source,args.member,args.sha256)
        reference_args = (args.reference,args.reference_member,args.reference_sha256)
        ref = None
        if any(v is not None for v in reference_args):
            if not all(reference_args):
                raise ValueError("complete reference identity required")
            from .simulation import read_private_reference
            ref = read_private_reference(*reference_args)
        result = {**integrity, **review(doc,ref)}
        if ref is not None:
            result["reference_sha256"] = ref["digest"]
        print(json.dumps(result,sort_keys=True,allow_nan=False))
        return 0 if result["result"]=="REVIEW_ONLY" else 2
    except (OSError,ValueError,TypeError,KeyError,OverflowError,RuntimeError,RecursionError,BadZipFile):
        print(json.dumps({"result":"BLOCKED","reason":"Invalid, incomplete or unverified local timeline input"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
