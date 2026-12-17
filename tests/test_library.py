"""Original library operations, persistence and authenticated runtime routing."""
import tempfile
import unittest
from pathlib import Path

from aiohttp import ClientSession
from aiohttp.test_utils import TestServer

from engine.lightcadence_engine.library import ProjectLibrary
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.server import create_app
from engine.lightcadence_engine.sessions import StaleRevision


def cmd(revision, kind, value, id=None, op="library_save"):
    return dict(op=op, revision=revision, kind=kind, id=id, value=value)


ZONE = {"name": "Synthetic zone", "devices": ["b", "a"]}
EFFECT = {"kind": "scanner", "period_seconds": 2., "brightness": .7, "color": [1., 0., 0.], "width": .25}


class LibraryTests(unittest.IsolatedAsyncioTestCase):
    def test_roundtrip_order_revision_and_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectLibrary(directory)
            store.command(cmd(0, "zones", ZONE))
            zone = store.snapshot()["zones"][0]
            scene = {"name": "Test scene", "zone_id": zone["id"], "effect": EFFECT, "stop_policy": "restore"}
            store.command(cmd(1, "scenes", scene))
            with self.assertRaises(StaleRevision):
                store.command(cmd(1, "zones", ZONE))
            with self.assertRaises(ValueError):
                store.command(cmd(2, "zones", None, zone["id"], "library_delete"))
            with self.assertRaises(OSError):
                ProjectLibrary(directory)
            snapshot = store.snapshot()
            store.close()
            other = ProjectLibrary(directory)
            try:
                self.assertEqual(other.snapshot(), snapshot)
                self.assertEqual(other.snapshot()["zones"][0]["devices"], ["b", "a"])
                other.command(cmd(2, "zones", {**ZONE, "name": "Renamed"}, zone["id"]))
                self.assertEqual(other.snapshot()["zones"][0]["revision"], 2)
                self.assertEqual(other.snapshot()["zones"][0]["id"], zone["id"])
            finally:
                other.close()

    def test_invalid_input_no_commit(self):
        store = ProjectLibrary()
        for bad in ({**ZONE, "devices": ["a", "a"]}, {**ZONE, "devices": []}, {**ZONE, "extra": True}):
            with self.assertRaises(ValueError):
                store.command(cmd(0, "zones", bad))
        self.assertEqual(store.snapshot()["revision"], 0)
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "library-v1.json").write_text('{"schema_version":2}', encoding="utf-8")
            with self.assertRaises(ValueError):
                ProjectLibrary(directory)

    async def test_http_instance_auth_and_original_preview(self):
        runtime = PreviewRuntime()
        token = "x" * 40
        async with TestServer(create_app(token, runtime)) as server, ClientSession() as client:
            url = server.make_url("/v1/preview")
            body = {**cmd(0, "zones", ZONE), "instance_id": runtime.instance_id}
            async with client.post(url, json=body) as res:
                self.assertEqual(res.status, 401)
            headers = {"Authorization": "Bearer " + token}
            async with client.post(url, headers=headers, json={**body, "instance_id": "old"}) as res:
                self.assertEqual(res.status, 409)
            async with client.post(url, headers=headers, json=body) as res:
                self.assertEqual(res.status, 200)
                snapshot = await res.json()
            self.assertEqual(snapshot["sessions"], [])
            self.assertEqual(snapshot["library"]["zones"][0]["devices"], ["b", "a"])
            async with client.post(url, headers=headers, json=body) as res:
                self.assertEqual(res.status, 409)
            self.assertEqual(runtime.manager.snapshots(), ())


class SceneDraftLibraryTests(unittest.IsolatedAsyncioTestCase):
    def source(self,n=3,m=2):
        devices=[{"local_key":f"d{i}","primary_entity_id":f"light.synthetic_{i}",
                  "related_entity_ids":[],"ha_registry_id":None} for i in range(n)]
        modes=[None,{"state":"off"},{"state":"on","color_mode":"hs","hs_color":[120,50],"brightness":100},
               {"state":"on","color_mode":"color_temp","color_temp_kelvin":3200,"brightness":128},
               {"state":"on","color_mode":"rgb","rgb_color":[200,100,10],"brightness":250}]
        scenes=[{"id":f"s{j}","name":f"Scene {j}","entities":{
                 d["primary_entity_id"]:modes[(i+j)%len(modes)] for i,d in enumerate(devices) if modes[(i+j)%len(modes)] is not None}}
                 for j in range(m)]
        matrix=[{"local_key":d["local_key"],"primary_entity_id":d["primary_entity_id"],
                 "null_means":"not a scene participant","targets":{s["id"]:s["entities"].get(d["primary_entity_id"]) for s in scenes}}
                 for d in devices]
        return dict(schema="lightcadence-handoff.v1",status="LOCAL_PRIVATE_REVIEW_ONLY_NOT_LIBRARY_IMPORT",
                    devices=devices,native_scenes=scenes,scene_matrix=matrix)

    def test_scaled_matrix_roundtrip_and_negative_original_evidence(self):
        from copy import deepcopy
        from engine.lightcadence_engine.scene_drafts import prepare_scene_draft
        source=self.source(29,24)
        draft=prepare_scene_draft(source,"Synthetic matrix")
        self.assertEqual(sum(len(s["targets"]) for s in draft["scenes"]),29*24)
        self.assertTrue(all(d["binding"] is None for d in draft["devices"]))
        for change in ("missing","changed","unknown","duplicate"):
            bad=deepcopy(source)
            if change=="missing": del bad["scene_matrix"][0]["targets"]["s0"]
            elif change=="changed": bad["scene_matrix"][0]["targets"]["s0"]={"state":"off"}
            elif change=="unknown": bad["native_scenes"][0]["entities"]["light.unknown"]={"state":"off"}
            else: bad["scene_matrix"].append(bad["scene_matrix"][0])
            with self.assertRaises(ValueError): prepare_scene_draft(bad,"bad")
        with tempfile.TemporaryDirectory() as directory:
            store=ProjectLibrary(directory)
            store.command(cmd(0,"scene_drafts",draft))
            row=store.snapshot()["scene_drafts"][0]
            key=row["id"]
            edit=deepcopy(draft)
            edit["scenes"][0]["targets"]["d0"]={"state":"off"}
            store.command(cmd(1,"scene_drafts",edit,key))
            original=store.snapshot()["scene_drafts"][0]["scenes"][0]["original"]["d0"]
            self.assertIsNone(original)
            bad=deepcopy(edit);bad["scenes"][0]["original"]["d0"]={"state":"off"}
            with self.assertRaisesRegex(ValueError,"immutable"): store.command(cmd(2,"scene_drafts",bad,key))
            with self.assertRaises(StaleRevision): store.command(cmd(1,"scene_drafts",edit,key))
            expected=store.snapshot();store.close()
            store=ProjectLibrary(directory)
            self.assertEqual(store.snapshot(),expected)
            self.assertEqual(store.snapshot()["scenes"],[])
            store.close()

    def test_private_handoff_audit_reads_zip_without_extraction_or_source_mutation(self):
        from hashlib import sha256
        import json
        from zipfile import ZipFile
        from engine.lightcadence_engine.handoff_review import load_source,review
        source=self.source()
        source.update(zones=[{"name":"zone","primary_entity_ids":[d["primary_entity_id"] for d in source["devices"]]}],
                      originals=[{"name":"Original","actions":[{},{}]}],original_comparison=[{"original":"Original"},{"original":"Original"}],
                      validation_cases=[{"id":"case","category":"geometry","execution_status":"prepared_not_run_in_product"}],
                      geometry={"coordinate_system":{"measured":False},"meters_per_unit":None,"positions_file":"positions.json","svg_file":"floor.svg","mapping_file":"mapping.json"})
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"private.zip"
            with ZipFile(path,"w") as archive:
                archive.writestr("review/source.json",json.dumps(source))
                for name in ("positions.json","floor.svg","mapping.json"): archive.writestr("review/"+name,"synthetic")
            original=path.read_bytes()
            document,integrity,names=load_source(path,"review/source.json",sha256(original).hexdigest())
            report=review(document,names,"review/source.json")
            self.assertTrue(integrity["archive_crc_verified"] and integrity["expected_sha256_verified"])
            self.assertEqual(report["cells"],6)
            self.assertEqual(report["original_actions"],2)
            self.assertFalse(report["validation_cases_executed"] or report["geometry_browser_import_executed"] or report["hardware_qualified"])
            self.assertFalse(report["geometry_scale_supplied"])
            self.assertEqual(path.read_bytes(),original)
            self.assertEqual(list(Path(root).iterdir()),[path])
            with self.assertRaises(ValueError): load_source(path,"review/source.json","0"*64)
            with self.assertRaises(ValueError): review(document,["review/source.json"],"review/source.json")
            source["original_comparison"].pop()
            with self.assertRaises(ValueError): review(source)
            with ZipFile(path,"a") as archive: archive.writestr("../unsafe","synthetic")
            with self.assertRaises(ValueError): load_source(path,"review/source.json")


    def test_exact_original_action_aliases_and_fail_closed(self):
        from copy import deepcopy
        from engine.lightcadence_engine.handoff_review import original_coverage
        def actions(*values):
            return [{"original_device_name":d,"original_action":a} for d,a in values]
        def compared(name,*values):
            return [{"original":name,"device":d,"action":a} for d,a in values]
        originals=[{"name":"Capture A","actions":actions(("one","on"),("two","off"),("one","on"))},
                   {"name":"Capture B","actions":actions(("one","off"),("two","on"),("one","off"))}]
        rows=compared("Alias B",("two","on"),("one","off"),("one","off"))+compared(
            "Alias A",("one","on"),("one","on"),("two","off"))
        self.assertEqual(original_coverage(originals,rows),(6,"exact_action_multiset",2))
        same=deepcopy(rows)
        for row in same:
            row["original"]=row["original"].replace("Alias","Capture")
        self.assertEqual(original_coverage(originals,same),(6,"exact_action_multiset",0))
        for change in ("changed","duplicate","missing","partial","contradiction","ambiguous"):
            bad=deepcopy(rows);expected=deepcopy(originals)
            if change=="changed": bad[0]["action"]="unknown"
            elif change=="duplicate": bad[0]=deepcopy(bad[1])
            elif change=="missing": bad.pop()
            elif change=="partial": del bad[0]["action"]
            elif change=="contradiction": bad[0]["original"]="Capture A"
            else:
                expected[1]["actions"]=deepcopy(expected[0]["actions"])
                bad=compared("Alias B",("one","on"),("two","off"),("one","on"))+bad[3:]
            with self.subTest(change=change),self.assertRaises(ValueError):
                original_coverage(expected,bad)
        with self.assertRaises(ValueError):
            original_coverage([{"name":"Capture","actions":[{}]}],[{"original":"Alias"}])

    async def test_preview_http_prepare_and_review_is_inactive(self):
        runtime=PreviewRuntime()
        source=self.source()
        headers={"Authorization":"Bearer "+"x"*40}
        async with TestServer(create_app("x"*40,runtime)) as server,ClientSession() as client:
            url=server.make_url("/v1/preview")
            body=dict(op="scene_draft_prepare",instance_id=runtime.instance_id,revision=0,document=source,name="Draft")
            async with client.post(url,headers=headers,json={**body,"instance_id":"old"}) as response:
                self.assertEqual(response.status,409)
            async with client.post(url,headers=headers,json=body) as response:
                self.assertEqual(response.status,200)
                draft=(await response.json())["prepared_scene_draft"]
            self.assertEqual(runtime.library.data["revision"],0)
            draft["devices"][2]["binding"]={"id":"stable","entity_id":"light.synthetic_2"}
            review=dict(op="scene_draft_review",instance_id=runtime.instance_id,revision=0,value=draft,scene_key="s0")
            async with client.post(url,headers=headers,json=review) as response:
                self.assertEqual(response.status,200)
                result=(await response.json())["scene_draft_review"]
            self.assertEqual([r["status"] for r in result["targets"].values()],["unchanged","unresolved","preview_only"])
            self.assertEqual([r["ab_status"] for r in result["targets"].values()],["unchanged","unresolved","nominal_only"])
            self.assertFalse(result["complete"] or result["comparison_ready"])
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(runtime.library.data["scene_drafts"],[])

    async def test_unsaved_template_review_http_is_fenced_and_inactive(self):
        runtime=PreviewRuntime()
        headers={"Authorization":"Bearer "+"x"*40}
        async with TestServer(create_app("x"*40,runtime)) as server,ClientSession() as client:
            url=server.make_url("/v1/preview")
            body=dict(op="effect_template_review",instance_id=runtime.instance_id,revision=0,devices=["a"],effect=EFFECT)
            for changed in ({**body,"instance_id":"old"},{**body,"revision":1}):
                async with client.post(url,headers=headers,json=changed) as response:
                    self.assertEqual(response.status,409)
            async with client.post(url,headers=headers,json=body) as response:
                self.assertEqual(response.status,200)
                report=(await response.json())["effect_template_review"]
                self.assertTrue(report["valid"])
                self.assertIsNone(report["compatibility"])
                self.assertFalse(report["hardware_qualified"])
            async with client.post(url,headers=headers,json={**body,"effect":{**EFFECT,"period_seconds":0}}) as response:
                self.assertEqual(response.status,200)
                self.assertFalse((await response.json())["effect_template_review"]["valid"])
            self.assertEqual(runtime.library.data["revision"],0)
            self.assertEqual(runtime.manager.snapshots(),())


class AuthoredSceneTests(unittest.IsolatedAsyncioTestCase):
    async def test_blank_scene_http_roundtrip_and_explicit_power_intent(self):
        from aiohttp import ClientSession
        from aiohttp.test_utils import TestServer
        from engine.lightcadence_engine.server import create_app
        from engine.lightcadence_engine.scene_drafts import decode_scene_draft
        from engine.lightcadence_engine.runtime import PreviewRuntime
        from copy import deepcopy
        runtime=PreviewRuntime()
        headers={"Authorization":"Bearer "+"x"*40}
        bindings=[{"id":x,"entity_id":"light."+x} for x in ("a","b","c")]
        async with TestServer(create_app("x"*40,runtime)) as server,ClientSession() as client:
            url=server.make_url("/v1/preview")
            body=dict(op="scene_draft_create",instance_id=runtime.instance_id,revision=0,name="New scene",bindings=bindings)
            async with client.post(url,headers=headers,json={**body,"instance_id":"old"}) as response:
                self.assertEqual(response.status,409)
            async with client.post(url,headers=headers,json={**body,"bindings":[bindings[0],bindings[0]]}) as response:
                self.assertEqual(response.status,400)
            async with client.post(url,headers=headers,json=body) as response:
                self.assertEqual(response.status,200)
                draft=(await response.json())["prepared_scene_draft"]
            self.assertEqual(runtime.library.data["revision"],0)
            s=draft["scenes"][0]
            self.assertEqual(s["original"],s["targets"])
            self.assertTrue(all(v is None for v in s["original"].values()))
            review=dict(op="scene_draft_review",instance_id=runtime.instance_id,revision=0,value=draft,scene_key=s["key"])
            async with client.post(url,headers=headers,json=review) as response:
                empty=(await response.json())["scene_draft_review"]
            self.assertIsNone(empty["nominal_entities"])
            s["targets"]["light-1"]={"state":"off"}
            s["targets"]["light-2"]={"state":"on","color_mode":"color_temp","color_temp_kelvin":3200,"brightness":128}
            async with client.post(url,headers=headers,json=review) as response:
                self.assertEqual(response.status,200)
                report=(await response.json())["scene_draft_review"]
            self.assertEqual(report["nominal_entities"],{"light.a":{"state":"off"},"light.b":s["targets"]["light-2"]})
            self.assertIsNone(report["native_entities"])
            self.assertFalse(report["comparison_ready"])
            bad=deepcopy(draft);bad["scenes"][0]["original"]["light-1"]={"state":"off"}
            with self.assertRaises(ValueError): decode_scene_draft(bad)
            bad=deepcopy(draft);bad["devices"][0]["binding"]={"id":"other","entity_id":"light.a"}
            with self.assertRaises(ValueError): decode_scene_draft(bad)
            save=dict(op="library_save",instance_id=runtime.instance_id,revision=0,kind="scene_drafts",id=None,value=draft)
            async with client.post(url,headers=headers,json=save) as response:
                self.assertEqual(response.status,200)
                saved=(await response.json())["library"]["scene_drafts"][0]
            self.assertEqual(saved["scenes"][0],s)
            self.assertEqual(runtime.manager.snapshots(),())


class PreparedMatrixImportTests(unittest.IsolatedAsyncioTestCase):
    async def test_prepared_unbound_preserves_original_and_edited_goals(self):
        from copy import deepcopy
        from engine.lightcadence_engine.scene_drafts import prepare_scene_draft
        from engine.lightcadence_engine.runtime import PreviewRuntime
        source=SceneDraftLibraryTests().source(3,2)
        value=prepare_scene_draft(source,"Prepared")
        value["scenes"][0]["targets"]["d0"]={"state":"off"}
        original=deepcopy(value)
        runtime=PreviewRuntime()
        try:
            body=dict(op="scene_draft_prepare",revision=0,document=value,name="Reviewed alternative")
            result=runtime.command(body)["prepared_scene_draft"]
            self.assertEqual(result,{**original,"name":"Reviewed alternative"})
            self.assertEqual(value,original)
            self.assertEqual(runtime.library.data["revision"],0)
            self.assertEqual(runtime.manager.snapshots(),())
            bad=deepcopy(value)
            bad["devices"][0]["binding"]={"id":"untrusted","entity_id":"light.synthetic_0"}
            with self.assertRaises(ValueError): runtime.command({**body,"document":bad})
            bad=deepcopy(value)
            del bad["scenes"][0]["targets"]["d1"]
            with self.assertRaises(ValueError): runtime.command({**body,"document":bad})
        finally:
            await runtime.close()
