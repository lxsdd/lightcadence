"""Read-only host-side coexistence check for the sealed simulation composition.

Run before any separately authorized simulation deployment. No Docker or HA
access, no network, no creation of paths, no token or private path output.
This checks explicitly supplied primary bindings, not a discovery of live mounts.
"""
import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat


def local_path(env, key, *, directory=False):
    value = env[key]
    p = Path(value)
    if not value or not p.is_absolute() or ".." in p.parts or p == Path("/"):
        raise ValueError("absolute ordinary bind source required")
    # Reject symlinks in every component; resolving them first would lose
    # evidence of an alias. Docker and the checker must see the same path.
    for part in (*reversed(p.parents), p):
        mode = part.lstat().st_mode
        if stat.S_ISLNK(mode):
            raise ValueError("symlinked bind source")
    mode = p.stat().st_mode
    if not (stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)):
        raise ValueError("incorrect bind source type")
    return p


def identities(p):
    return {(s.st_dev, s.st_ino) for part in (*p.parents, p)
            for s in (part.stat(),)}


def identity(p):
    s = p.stat()
    return s.st_dev, s.st_ino


def overlaps(a, b):
    # Compare endpoint inode against all ancestors on the other path.
    # This catches hard-linked files and many bind-mount aliases too,
    # including a separately mounted protected directory.
    return identity(a) in identities(b) or identity(b) in identities(a)


def read_token(path):
    with path.open("rb") as stream:
        raw = stream.read(4097)
    if len(raw) > 4096 or not re.fullmatch(rb"[A-Za-z0-9_-]{32,}", raw.strip()):
        raise ValueError("invalid local token")
    return raw.strip()


def check_paths(env, primary_mode):
    if primary_mode not in ("preview", "physical_candidate"):
        raise ValueError("explicit primary mode required")
    primary = [
        local_path(env, "LIGHTCADENCE_TOKEN_PATH"),
        local_path(env, "LIGHTCADENCE_LIBRARY_PATH", directory=True),
    ]
    physical_keys = ("LIGHTCADENCE_DEVICE_PATH", "LIGHTCADENCE_JOURNAL_PATH")
    if primary_mode == "physical_candidate":
        primary += [local_path(env, physical_keys[0]),
                    local_path(env, physical_keys[1], directory=True)]
    elif any(key in env for key in physical_keys):
        raise ValueError("primary mode contradicts supplied physical paths")
    sim = [
        local_path(env, "LIGHTCADENCE_SIM_TOKEN_PATH"),
        local_path(env, "LIGHTCADENCE_SIM_REFERENCE_PATH"),
        local_path(env, "LIGHTCADENCE_SIM_LIBRARY_PATH", directory=True),
    ]
    for i, path in enumerate(sim):
        if any(overlaps(path, other) for other in (*primary, *sim[:i])):
            raise ValueError("simulation bind sources overlap")
    if hmac.compare_digest(read_token(primary[0]), read_token(sim[0])):
        raise ValueError("simulation token must differ from primary")
    digest = env["LIGHTCADENCE_SIM_REFERENCE_SHA256"]
    member = env["LIGHTCADENCE_SIM_REFERENCE_MEMBER"]
    if not re.fullmatch(r"[a-f0-9]{64}", digest) or not member.strip():
        raise ValueError("explicit reference digest and member required")
    with sim[1].open("rb") as stream:
        if not hmac.compare_digest(hashlib.file_digest(stream, "sha256").hexdigest(), digest):
            raise ValueError("reference digest mismatch")
    marker = sim[2] / "SYNTHETIC-WORKBENCH"
    if marker.is_symlink():
        raise ValueError("invalid simulation library marker")
    if marker.exists():
        if not marker.is_file() or marker.stat().st_size != len("private-reference-v1:" + digest + "\n"):
            raise ValueError("invalid simulation library marker")
        if marker.read_text(encoding="ascii") != "private-reference-v1:" + digest + "\n":
            raise ValueError("simulation library belongs to another reference")
    elif any(sim[2].iterdir()):
        raise ValueError("nonempty unmarked simulation library")
    return {"paths_separate": True, "token_distinct": True,
            "reference_digest_verified": True, "simulation_library_compatible": True,
            "primary_mode": primary_mode, "hardware_qualified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--primary-mode", required=True, choices=("preview", "physical_candidate"))
    args = parser.parse_args()
    try:
        report = check_paths(os.environ, args.primary_mode)
    except (OSError, ValueError, KeyError, TypeError):
        print(json.dumps({"paths_separate": False, "hardware_qualified": False}))
        raise SystemExit(1) from None
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
