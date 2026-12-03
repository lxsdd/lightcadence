"""Synthetic-only tests for the owner-local reference boundary."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
from workbench import read_private_reference, mark_volume, runtime_for, selection_fence, lights_for
from test_library import SceneDraftLibraryTests

class ReferenceWorkbenchTests(unittest.IsolatedAsyncioTestCase):
    def archive(self, root, mutate=None):
        d=SceneDraftLibraryTests().source(29,24)
        d["devices"][0]["related_entity_ids"]=["light.synthetic_alias"]
        d.update(zones=[{"name":"zone","primary_entity_ids":[r["primary_entity_id"] for r in d["devices"]]}],
                 originals=[{"name":"Original","actions":[{}]}],original_comparison=[{"original":"Original"}],
                 validation_cases=[{"id":"case","category":"geometry","execution_status":"prepared_not_run_in_product"}],
                 geometry={"coordinate_system":{"measured":False},"meters_per_unit":None,"positions_file":"positions.json","svg_file":"floor.svg","mapping_file":"mapping.json"})
        positions={"devices":[{"entity_id":r["primary_entity_id"],"name":r["local_key"],"related_entity_ids":r["related_entity_ids"]} for r in d["devices"]]}
        if mutate: mutate(d,positions)
        items={"source.json":json.dumps(d).encode(),"positions.json":json.dumps(positions).encode(),"floor.svg":b"<svg/>","mapping.json":b"[]"}
        path=Path(root)/"private.zip"
        with ZipFile(path,"w") as archive:
            for name,data in items.items(): archive.writestr(name,data)
            archive.writestr("SHA256SUMS.txt","\n".join(hashlib.sha256(data).hexdigest()+"  ./"+name for name,data in items.items()))
        return path,hashlib.sha256(path.read_bytes()).hexdigest()

    async def test_real_runtime_private_reference_identity_and_isolation(self):
        with tempfile.TemporaryDirectory() as root:
            path,digest=self.archive(root)
            ref=read_private_reference(path,"source.json",digest)
            self.assertEqual(ref["report"]["cells"],29*24)
            self.assertEqual(len(ref["primary"]),29)
            self.assertEqual(len(ref["aliases"]),1)
            self.assertTrue(all(r["id"].startswith("sim-") for r in ref["primary"]))
            store=Path(root)/"library";store.mkdir();mark_volume(store,ref)
            with self.assertRaises(ValueError): mark_volume(store)
            runtime=runtime_for(store,ref)
            try:
                lights=lights_for(runtime,ref)
                self.assertEqual(len(runtime.enrolled_devices),29)
                self.assertTrue(all(r["transport"]["kind"]=="yeelight_tcp" for r in lights))
                self.assertEqual(runtime.manager.snapshots(),())
                with self.assertRaises(ValueError):
                    selection_fence({"op":"start","devices":[ref["aliases"][0]["id"]]},lights,lights+ref["aliases"])
                with self.assertRaises(ValueError):
                    read_private_reference(path,"source.json","0"*64)
            finally: await runtime.close()
            mark_volume(store,ref)
            with self.assertRaises(ValueError): mark_volume(store,{**ref,"digest":"0"*64})

    async def test_source_contradictions_fail_closed(self):
        for mutate in (lambda d,p:p["devices"].pop(),lambda d,p:p["devices"][0].update(related_entity_ids=[]),
                       lambda d,p:d["devices"][0].update(ha_registry_id="real-registry-reference")):
            with tempfile.TemporaryDirectory() as root:
                path,digest=self.archive(root,mutate)
                with self.assertRaises(ValueError): read_private_reference(path,"source.json",digest)
