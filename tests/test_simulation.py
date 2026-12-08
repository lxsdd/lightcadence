"""Native simulation exercises the original runtime without lamp sockets."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from aiohttp.test_utils import TestClient, TestServer
from engine.lightcadence_engine.deployment import configured_runtime, check_local_configuration
from engine.lightcadence_engine.server import create_app
import test_library


class NativeSimulationTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_reference_mode(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root)
            directory=root/"library";directory.mkdir()
            source=test_library.SceneDraftLibraryTests().source(3,2)
            source.update(zones=[{"name":"zone","primary_entity_ids":[r["primary_entity_id"] for r in source["devices"]]}],
                originals=[{"name":"Original","actions":[{}]}],original_comparison=[{"original":"Original"}],
                validation_cases=[{"id":"case","category":"geometry","execution_status":"prepared_not_run_in_product"}],
                geometry={"coordinate_system":{"measured":False},"meters_per_unit":None,"positions_file":"positions.json","svg_file":"floor.svg","mapping_file":"mapping.json"})
            positions={"devices":[{"entity_id":r["primary_entity_id"],"name":r["local_key"],"related_entity_ids":[]} for r in source["devices"]]}
            items={"source.json":json.dumps(source).encode(),"positions.json":json.dumps(positions).encode(),"floor.svg":b"<svg/>","mapping.json":b"[]"}
            archive=root/"reference.zip"
            with ZipFile(archive,"w") as z:
                for name,data in items.items(): z.writestr(name,data)
                z.writestr("SHA256SUMS.txt","\n".join(hashlib.sha256(data).hexdigest()+"  ./"+name for name,data in items.items()))
            env={"LIGHTCADENCE_MODE":"simulation","LIGHTCADENCE_LIBRARY_DIR":str(directory),
                 "LIGHTCADENCE_REFERENCE_FILE":str(archive),"LIGHTCADENCE_REFERENCE_MEMBER":"source.json",
                 "LIGHTCADENCE_REFERENCE_SHA256":hashlib.sha256(archive.read_bytes()).hexdigest()}
            with patch("socket.socket",side_effect=AssertionError("unexpected socket")):
                report=check_local_configuration(env)
                self.assertEqual(report["devices"],3)
                self.assertEqual(list(directory.iterdir()),[])
                for bad in ({**env,"LIGHTCADENCE_DEVICE_FILE":"forbidden"},
                            {**env,"LIGHTCADENCE_REFERENCE_SHA256":"0"*64},
                            {**env,"LIGHTCADENCE_MODE":"physical_candidate"}):
                    with self.assertRaises(ValueError): configured_runtime(bad)
                runtime=configured_runtime(env)
            state=runtime.state()
            self.assertEqual(state["output_mode"],"simulation")
            self.assertFalse(state["physical_output_enabled"])
            self.assertTrue(state["simulation_only"])
            self.assertTrue(all(d.startswith("sim-") for d in state["enrolled_devices"]))
            with self.assertRaises(ValueError): configured_runtime({"LIGHTCADENCE_LIBRARY_DIR":str(directory)})
            token="synthetic_"+ "a"*32
            with self.assertRaises(ValueError):
                create_app(token,runtime,maintenance_authority_token="separate_"+"b"*32,maintenance_clock=lambda:0.)
            async with TestClient(TestServer(create_app(token,runtime))) as client:
                headers={"Authorization":"Bearer "+token}
                async with client.get("/v1/state",headers=headers) as res:
                    self.assertEqual(res.status,200)
                    self.assertEqual((await res.json())["output_mode"],"simulation")
                payload={"op":"start","request_id":"simulated","zone_id":"study","devices":[state["enrolled_devices"][0]],
                         "effect":{"kind":"rainbow"},"instance_id":runtime.instance_id}
                for op in ("quota_maintenance_review","maintenance_hold","maintenance_cancel_unused"):
                    async with client.post("/v1/simulation",headers=headers,json={"op":op,"instance_id":runtime.instance_id}) as res:
                        self.assertEqual(res.status,400)
                for path in ("/v1/physical","/v1/preview"):
                    async with client.post(path,headers=headers,json=payload) as res: self.assertEqual(res.status,404)
                for bad in ({**payload,"instance_id":"old"},{**payload,"devices":["real-registry-id"]}):
                    async with client.post("/v1/simulation",headers=headers,json=bad) as res: self.assertIn(res.status,(400,409))
                async with client.post("/v1/simulation",headers=headers,json=payload) as res:
                    self.assertEqual(res.status,200)
                    session=(await res.json())["sessions"][0]
                async with client.post("/v1/simulation",headers=headers,json={"op":"stop","session_id":session["id"],"revision":session["revision"],"instance_id":runtime.instance_id}) as res:
                    self.assertEqual(res.status,200)
                    self.assertEqual((await res.json())["sessions"][0]["phase"],"stopped")
            with patch("socket.socket",side_effect=AssertionError("unexpected socket")):
                restored=configured_runtime(env)
                self.assertEqual(restored.manager.snapshots(),())
                await restored.close()
