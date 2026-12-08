"""Original sealed Compose configuration regression; synthetic paths, no service start."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def verify_composition(bundle):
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
            assert v["bind"]["create_host_path"] is False
        for key in simulation:
            # Missing simulation-specific settings cannot fall back to primary settings.
            missing = dict(env)
            del missing[key]
            result = subprocess.run(command, env=missing, capture_output=True)
            assert result.returncode != 0, key
        assert not list(root.iterdir()), "config unexpectedly created a bind source"
        print("SEALED_SIMULATION_COMPOSE_ISOLATION=PASS")


if __name__ == "__main__":
    verify_composition(sys.argv[1])
