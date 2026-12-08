"""Original sealed Compose regression; synthetic paths and optional inert mount probe."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def verify_composition(bundle, *, probe_image=None):
    bundle = Path(bundle).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="lc-compose-contract-") as tmp:
        root = Path(tmp)
        simulation = {
            "LIGHTCADENCE_SIM_TOKEN_PATH": str(root / "sim-token"),
            "LIGHTCADENCE_SIM_REFERENCE_PATH": str(root / "reference.zip"),
            "LIGHTCADENCE_SIM_LIBRARY_PATH": str(root / "sim-library"),
            "LIGHTCADENCE_SIM_REFERENCE_MEMBER": "source.json",
            "LIGHTCADENCE_SIM_REFERENCE_SHA256": "a" * 64,
        }
        primary = {
            "LIGHTCADENCE_TOKEN_PATH": str(root / "primary-token"),
            "LIGHTCADENCE_LIBRARY_PATH": str(root / "primary-library"),
            "LIGHTCADENCE_DEVICE_PATH": str(root / "primary-devices"),
            "LIGHTCADENCE_JOURNAL_PATH": str(root / "primary-journal"),
        }
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("LIGHTCADENCE_", "COMPOSE_"))}
        env.update(simulation, **primary)
        command = ["docker", "compose", "--env-file", "/dev/null", "-f",
                   str(bundle / "compose.simulation.yaml"), "config", "--format", "json"]
        doc = json.loads(subprocess.check_output(command, env=env, text=True))
        assert doc["name"] == "lightcadence-simulation"
        assert set(doc["services"]) == {"lightcadence-simulation"}
        service = doc["services"]["lightcadence-simulation"]
        assert service["network_mode"] == "host"
        assert service["user"] == "10001:10001"
        assert service["read_only"] is True and service["cap_drop"] == ["ALL"]
        assert "no-new-privileges:true" in service["security_opt"]
        assert not service.get("privileged", False) and not service.get("ports")
        assert service["environment"] == {
            "LIGHTCADENCE_MODE": "simulation",
            "LIGHTCADENCE_PORT": "17844",
            "LIGHTCADENCE_TOKEN_FILE": "/run/secrets/simulation_token",
            "LIGHTCADENCE_REFERENCE_FILE": "/run/secrets/reference.zip",
            "LIGHTCADENCE_REFERENCE_MEMBER": "source.json",
            "LIGHTCADENCE_REFERENCE_SHA256": "a" * 64,
            "LIGHTCADENCE_LIBRARY_DIR": "/var/lib/lightcadence/simulation",
        }
        mounts = {v["target"]: v for v in service["volumes"]}
        expected = {
            "/run/secrets/simulation_token": ("LIGHTCADENCE_SIM_TOKEN_PATH", True),
            "/run/secrets/reference.zip": ("LIGHTCADENCE_SIM_REFERENCE_PATH", True),
            "/var/lib/lightcadence/simulation": ("LIGHTCADENCE_SIM_LIBRARY_PATH", False),
        }
        assert len(service["volumes"]) == len(expected) and mounts.keys() == expected.keys()
        for target, (key, readonly) in expected.items():
            v = mounts[target]
            assert v["type"] == "bind" and v["source"] == simulation[key]
            assert v.get("read_only", False) is readonly
            # Compose JSON serialization can omit false-valued Go fields.
            assert v.get("bind", {}).get("create_host_path", False) is False
        for key in simulation:
            # Missing simulation-specific settings cannot fall back to primary settings.
            missing = dict(env)
            del missing[key]
            result = subprocess.run(command, env=missing, capture_output=True)
            assert result.returncode != 0, key
        assert not list(root.iterdir()), "config unexpectedly created a bind source"
        # Explicit source setting remains mandatory even when normalized JSON
        # omits it. The actual engine-level mount probe below tests semantics.
        assert (bundle / "compose.simulation.yaml").read_text().count("create_host_path: false") == len(expected)
        print("SEALED_SIMULATION_COMPOSE_ISOLATION=PASS", flush=True)
        if probe_image is not None:
            probe_mounts(bundle, root, env, expected, probe_image)


def probe_mounts(bundle, root, env, expected, image):
    # CI-only synthetic fixtures. No engine process, port, device, HA or
    # network: override the image/build policy and network mode, retaining
    # every original mount setting. No pull or build is permitted.
    for target, (key, readonly) in expected.items():
        path = Path(env[key])
        if readonly:
            path.write_bytes(b"synthetic mount probe")
        else:
            path.mkdir()
    # Do not use "run --no-build": that option is supported by other
    # Compose subcommands, not by the runner's compose run implementation.
    # Reset the build section explicitly and verify the effective model.
    subprocess.run(["docker", "image", "inspect", image], check=True,
                   stdout=subprocess.DEVNULL, timeout=30)
    override = root / "probe.yaml"
    override.write_text(
        "services:\n  lightcadence-simulation:\n"
        "    build: !reset null\n"
        "    image: " + json.dumps(image) + "\n"
        "    pull_policy: never\n"
        "    network_mode: none\n", encoding="utf-8")
    base = ["docker", "compose", "--env-file", "/dev/null",
            "--project-name", "lc-bind-probe-" + str(os.getpid()),
            "-f", str(bundle / "compose.simulation.yaml"), "-f", str(override)]
    model = json.loads(subprocess.check_output(
        [*base, "config", "--format", "json"], env=env, text=True, timeout=30))
    assert set(model["services"]) == {"lightcadence-simulation"}
    service = model["services"]["lightcadence-simulation"]
    assert not service.get("build") and service["image"] == image
    assert service["pull_policy"] == "never" and service["network_mode"] == "none"
    mounts = {v["target"]: v for v in service["volumes"]}
    assert len(service["volumes"]) == len(expected) and mounts.keys() == expected.keys()
    for target, (key, readonly) in expected.items():
        v = mounts[target]
        assert v["type"] == "bind" and v["source"] == env[key]
        assert v.get("read_only", False) is readonly
        assert v.get("bind", {}).get("create_host_path", False) is False
    run = [*base, "run", "--rm", "--no-deps", "--entrypoint",
           "/bin/true", "lightcadence-simulation"]
    try:
        # Positive control rules out false PASS from an unavailable image,
        # invalid Compose options or a broken Docker engine.
        subprocess.run(run, env=env, check=True, timeout=60)
        for target, (key, _) in expected.items():
            missing = root / ("missing-" + key.lower())
            result = subprocess.run(run, env={**env, key: str(missing)},
                                    capture_output=True, text=True, timeout=60)
            assert result.returncode != 0, "missing bind unexpectedly admitted"
            assert not missing.exists(), "Docker created missing bind source"
            # Require the actual missing-source rejection, not any failure.
            detail = result.stdout + result.stderr
            assert str(missing) in detail and ("does not exist" in detail or
                                               "no such file or directory" in detail.lower()), detail
        print("SEALED_SIMULATION_MISSING_BIND_REJECTION=PASS", flush=True)
    finally:
        subprocess.run([*base, "down", "--remove-orphans"], env=env,
                       check=True, timeout=60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle")
    parser.add_argument("--probe-image", help="CI only: existing local synthetic test image")
    args = parser.parse_args()
    verify_composition(args.bundle, probe_image=args.probe_image)
