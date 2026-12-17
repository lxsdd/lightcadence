"""Saved scene launch uses the original engine, authenticated HTTP and leases."""
import unittest
import tempfile

from engine.lightcadence_engine.library import ProjectLibrary

from aiohttp import ClientSession
from aiohttp.test_utils import TestServer

from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.server import create_app
from engine.lightcadence_engine.sessions import StaleRevision

TOKEN = "synthetic_" + "x" * 32
EFFECT = {"kind": "scanner", "period_seconds": 4., "brightness": .8,
          "color": [1., 0., 0.], "width": .25}


def save(runtime, kind, value, object_id=None):
    runtime.command({"op": "library_save", "revision": runtime.library.data["revision"],
                     "kind": kind, "id": object_id, "value": value})
    return runtime.library.snapshot()[kind][-1]


def setup():
    runtime = PreviewRuntime(lambda: 0.)
    zone = save(runtime, "zones", {"name": "Test zone", "devices": ["a", "b"]})
    scene = save(runtime, "scenes", {"name": "Test scene", "zone_id": zone["id"],
                                    "effect": EFFECT, "stop_policy": "restore"})
    return runtime, zone, scene


def launch(runtime, scene, **extra):
    return {"op": "scene_start", "request_id": "launch", "scene_id": scene["id"],
            "library_revision": runtime.library.data["revision"], "devices": ["a", "b"], **extra}


class SceneLaunchTests(unittest.TestCase):
    def test_persisted_path_reopens_and_never_falls_back_to_order(self):
        with tempfile.TemporaryDirectory() as root:
            rt = PreviewRuntime(lambda: 0.)
            rt.library = ProjectLibrary(root)
            try:
                zone = save(rt, "zones", {"name": "Zone", "devices": ["a", "b"]})
                def feature(id, kind, points, device=None, zone_id=None):
                    return {"id": id, "kind": kind, "name": id, "points": points,
                            "device_id": device, "zone_id": zone_id}
                floor_value = {"name":"Floor","width":10,"height":5,"features":[
                    feature("a","lamp",[[0,0]],"a"), feature("b","lamp",[[1,0]],"b"),
                    feature("path","effect_path",[[0,0],[10,0]],zone_id=zone["id"])]}
                floor = save(rt, "floorplans", floor_value)
                value = {"name":"Scene","zone_id":zone["id"],"effect":EFFECT,"stop_policy":"restore",
                         "spatial_path":{"floorplan_id":floor["id"],"path_id":"path"}}
                scene = save(rt, "scenes", value)
                stored = scene["spatial_path"]
                body = launch(rt, scene)
                resolved = rt.scene_launches.resolve(body, rt.library)
                fingerprint = resolved[-1]["content_fingerprint"]
                self.assertEqual(resolved[-2], {"a":0.,"b":.1})
                self.assertEqual(stored["geometry_fingerprint"], rt.library.snapshot()["spatial_paths"][0]["geometry_fingerprint"])
                rt.library.close()
                rt.library = ProjectLibrary(root)
                self.assertEqual(rt.library.snapshot()["scenes"][0]["spatial_path"], stored)
                save(rt, "zones", {"name":"Unrelated","devices":["c"]})
                body = launch(rt, scene, expected_content_fingerprint=fingerprint)
                self.assertEqual(rt.scene_launches.resolve(body, rt.library)[-1]["content_fingerprint"], fingerprint)
                with self.assertRaises(StaleRevision):
                    rt.command({**body,"floorplan_id":floor["id"],"path_id":"wrong"})
                result = rt.command(body)
                session = result["sessions"][0]
                self.assertEqual(session["scene_origin"]["content_fingerprint"], fingerprint)
                self.assertAlmostEqual(result["targets"]["b"]["target"]["brightness"], .48)
                rt.command({"op":"stop","session_id":session["id"],"revision":session["revision"]})
                # Legacy edit must retain saved path; unrelated revision is harmless.
                save(rt,"scenes",{k:v for k,v in value.items() if k!="spatial_path"},scene["id"])
                self.assertEqual(rt.library.snapshot()["scenes"][0]["spatial_path"],stored)
                changed = {**floor_value,"features":[feature("a","lamp",[[0,0]],"a"),
                    feature("b","lamp",[[2,0]],"b"),feature("path","effect_path",[[0,0],[10,0]],zone_id=zone["id"])]}
                save(rt,"floorplans",changed,floor["id"])
                with self.assertRaises(StaleRevision):
                    rt.command(launch(rt,scene,request_id="changed"))
                self.assertIsNone(rt.manager.owner("b"))
                save(rt,"scenes",value,scene["id"])
                with self.assertRaises(StaleRevision):
                    rt.command(launch(rt,scene,request_id="new-geometry",expected_content_fingerprint=fingerprint))
                rt.library.command({"op":"library_delete","kind":"floorplans","id":floor["id"],
                    "revision":rt.library.data["revision"],"value":None})
                with self.assertRaises(ValueError):
                    rt.command(launch(rt,scene,request_id="missing"))
                self.assertIsNone(rt.manager.owner("a"))
                save(rt,"scenes",{**value,"spatial_path":None},scene["id"])
                self.assertNotIn("spatial_path",rt.library.snapshot()["scenes"][0])
            finally:
                rt.library.close()

    def test_snapshot_and_replay_after_library_edit_and_stop(self):
        runtime, zone, scene = setup()
        body = launch(runtime, scene)
        result = runtime.command(body)
        original = result["sessions"][0]
        self.assertEqual(original["zone_id"], zone["id"])
        self.assertEqual(original["scene_origin"]["scene_id"], scene["id"])
        self.assertEqual(original["scene_origin"]["scene_revision"], 1)
        self.assertEqual(original["effect"]["brightness"], .8)
        save(runtime, "scenes", {"name": "Changed", "zone_id": zone["id"],
                                 "effect": {**EFFECT, "brightness": .2}, "stop_policy": "off"}, scene["id"])
        self.assertEqual(runtime.command(body)["sessions"], [original])
        runtime.command({"op": "detach", "session_id": original["id"],
                         "revision": original["revision"], "device_id": "a"})
        current = runtime.manager.snapshot(original["id"])
        runtime.command({"op": "stop", "session_id": current.id, "revision": current.revision})
        self.assertEqual(runtime.command(body)["sessions"][0]["phase"], "stopped")
        self.assertIsNone(runtime.manager.owner("a"))
        self.assertIsNone(runtime.manager.owner("b"))
        with self.assertRaises(ValueError):
            runtime.command({**body, "scene_id": "different"})

    def test_stale_selection_and_audio_fail_before_admission(self):
        runtime, zone, scene = setup()
        body = launch(runtime, scene)
        with self.assertRaises(StaleRevision):
            runtime.command({**body, "library_revision": 0})
        with self.assertRaises(StaleRevision):
            runtime.command({**body, "devices": ["b", "a"]})
        for extra in ({"path_id": "missing"}, {"floorplan_id": "x", "path_id": "y"},
                      {"audio_source": "unexpected"}, {"effect": EFFECT}):
            with self.assertRaises(ValueError):
                runtime.command({**body, **extra})
        audio = save(runtime, "scenes", {"name": "Audio", "zone_id": zone["id"],
            "effect": {**EFFECT, "kind": "audio_spectrum"}, "stop_policy": "restore"})
        for extra in ({}, {"audio_source": "missing"}):
            with self.assertRaises(ValueError):
                runtime.command(launch(runtime, audio, **extra))
        self.assertEqual(runtime.manager.snapshots(), ())
        from engine.lightcadence_engine.audio import FRAME_BYTES
        source = runtime.audio.open("Synthetic")
        launch_body = launch(runtime, audio, audio_source=source)
        with self.assertRaisesRegex(ValueError, "audio source not live"):
            runtime.command(launch_body)
        self.assertEqual(runtime.manager.snapshots(), ())
        runtime.audio.push(source, 0, bytes(FRAME_BYTES))
        admitted = runtime.command(launch_body)["sessions"][0]
        self.assertEqual(admitted["effect"]["audio_source"], source)
        runtime.audio.close(source)
        self.assertEqual(runtime.command(launch_body)["sessions"][0]["id"], admitted["id"])
        with self.assertRaisesRegex(ValueError, "audio source not live"):
            runtime.command({**launch_body, "request_id": "new"})

    def test_spatial_path_and_other_zone(self):
        runtime, zone, scene = setup()
        def feature(id, kind, points, device=None, zone_id=None):
            return {"id": id, "kind": kind, "name": id, "points": points,
                    "device_id": device, "zone_id": zone_id}
        floor = save(runtime, "floorplans", {"name": "Floor", "width": 10, "height": 5,
            "features": [feature("a", "lamp", [[0,0]], "a"),
                         feature("b", "lamp", [[1,0]], "b"),
                         feature("path", "effect_path", [[0,0],[10,0]], zone_id=zone["id"])]})
        runtime.command({"op": "start", "request_id": "other", "zone_id": "other",
                         "devices": ["c"], "effect": {"kind": "static"}})
        result = runtime.command(launch(runtime, scene, floorplan_id=floor["id"], path_id="path"))
        self.assertEqual(result["sessions"][1]["scene_origin"]["path_id"], "path")
        self.assertAlmostEqual(result["targets"]["b"]["target"]["brightness"], .48)
        self.assertEqual(result["sessions"][0]["phase"], "running")


class SceneLaunchHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def test_auth_instance_and_revision(self):
        runtime, _, scene = setup()
        body = {**launch(runtime, scene), "instance_id": runtime.instance_id}
        headers = {"Authorization": "Bearer " + TOKEN}
        async with TestServer(create_app(TOKEN, runtime)) as server, ClientSession() as client:
            url = server.make_url("/v1/preview")
            async def post(payload, h):
                async with client.post(url, headers=h, json=payload) as response:
                    return response.status, await response.json()
            self.assertEqual((await post(body, {}))[0], 401)
            self.assertEqual((await post({**body, "instance_id": "old"}, headers))[0], 409)
            self.assertEqual((await post({**body, "library_revision": 0}, headers))[0], 409)
            status, result = await post(body, headers)
            self.assertEqual(status, 200)
            self.assertEqual(result["sessions"][0]["scene_origin"]["scene_id"], scene["id"])
            status, replay = await post(body, headers)
            self.assertEqual(status, 200)
            self.assertEqual(replay["sessions"], result["sessions"])


class PublishedMixedScenePersistenceTests(unittest.TestCase):
    def test_persisted_nominal_scene_keeps_unchanged_out_of_preview_lease(self):
        from engine.lightcadence_engine.effects import decode_effect, PowerOffTarget
        with tempfile.TemporaryDirectory() as root:
            runtime=PreviewRuntime(lambda:0.)
            runtime.library=ProjectLibrary(root)
            value=runtime.command(dict(op="scene_draft_create",revision=0,name="Fixed",bindings=[
                {"id":d,"entity_id":"light."+d} for d in ("a","b","c")]))["prepared_scene_draft"]
            value["scenes"][0]["targets"]["light-1"]={"state":"on","color_mode":"rgb","rgb_color":[255,0,0],"brightness":128}
            value["scenes"][0]["targets"]["light-2"]={"state":"off"}
            saved=save(runtime,"scene_drafts",value)
            body=dict(op="scene_draft_review",revision=1,value=value,scene_key="scene")
            review=runtime.command(body)["scene_draft_review"]
            self.assertTrue(review["publish_ready"])
            scene_id=runtime.command({**body,"op":"scene_draft_publish","draft_id":saved["id"],
                                     "draft_revision":saved["revision"],"fingerprint":review["fingerprint"]})["published_scene_id"]
            published=runtime.library.data["scenes"][0]
            self.assertEqual(published["draft_source"],{"draft_id":saved["id"],"draft_revision":1,"scene_key":"scene"})
            self.assertEqual(published["revision"],1)
            zone_id=published["zone_id"]
            review=runtime.command({**body,"revision":2})["scene_draft_review"]
            with self.assertRaisesRegex(ValueError,"already published"):
                runtime.command({**body,"revision":2,"op":"scene_draft_publish","draft_id":saved["id"],"draft_revision":1,"fingerprint":review["fingerprint"]})
            # A second draft cannot replace a scene by name or by guessing its ID.
            other=save(runtime,"scene_drafts",value)
            body={**body,"revision":3}
            review=runtime.command(body)["scene_draft_review"]
            with self.assertRaisesRegex(ValueError,"published source"):
                runtime.command({**body,"op":"scene_draft_publish","draft_id":other["id"],"draft_revision":1,"fingerprint":review["fingerprint"],"replace_scene_id":scene_id})
            value["scenes"][0]["targets"]["light-1"]["brightness"]=192
            runtime.command(dict(op="library_save",revision=3,kind="scene_drafts",id=saved["id"],value=value))
            body={**body,"revision":4}
            review=runtime.command(body)["scene_draft_review"]
            replace={**body,"op":"scene_draft_publish","draft_id":saved["id"],"draft_revision":2,
                     "fingerprint":review["fingerprint"],"replace_scene_id":scene_id}
            self.assertEqual(runtime.command(replace)["published_scene_id"],scene_id)
            self.assertEqual(len(runtime.library.data["scenes"]),1)
            self.assertEqual(len(runtime.library.data["zones"]),1)
            self.assertEqual(runtime.library.data["scenes"][0]["zone_id"],zone_id)
            self.assertEqual(runtime.library.data["scenes"][0]["revision"],2)
            self.assertEqual(runtime.library.data["scenes"][0]["draft_source"]["draft_revision"],2)
            with self.assertRaises(StaleRevision):
                runtime.command(replace)
            runtime.library.close()
            reopened=PreviewRuntime(lambda:0.)
            reopened.library=ProjectLibrary(root)
            try:
                scene=reopened.library.data["scenes"][0]
                self.assertEqual(scene["id"],scene_id)
                spec=decode_effect(scene["effect"],template=True)
                self.assertIsInstance(spec.render(0.,0.,device_id="b"),PowerOffTarget)
                with self.assertRaises(ValueError):
                    spec.render(0.,0.,device_id="c")
                out=reopened.command(dict(op="scene_start",request_id="reopen",scene_id=scene_id,library_revision=5,devices=["a","b"]))
                self.assertEqual(tuple(out["sessions"][0]["devices"]),("a","b"))
                self.assertAlmostEqual(spec.render(0.,0.,device_id="a").brightness,192/255)
                updated=runtime.library.data["scenes"][0]
                self.assertEqual(scene["draft_source"],updated["draft_source"])
                current_review=reopened.command({**body,"revision":5})["scene_draft_review"]
                with self.assertRaisesRegex(ValueError,"stop the saved scene"):
                    reopened.command({**replace,"revision":5,"fingerprint":current_review["fingerprint"]})
                reopened.command({"op":"stop","session_id":out["sessions"][0]["id"],"revision":out["sessions"][0]["revision"]})
                value["scenes"][0]["targets"]["light-2"]=None
                reopened.command(dict(op="library_save",revision=5,kind="scene_drafts",id=saved["id"],value=value))
                review_body={**body,"revision":6,"value":value}
                review=reopened.command(review_body)["scene_draft_review"]
                self.assertEqual(reopened.command({**replace,**review_body,"op":"scene_draft_publish","draft_revision":3,"fingerprint":review["fingerprint"]})["published_scene_id"],scene_id)
                self.assertEqual(len(reopened.library.data["scenes"]),1)
                self.assertEqual(len(reopened.library.data["zones"]),2)
                self.assertEqual(reopened.library.data["zones"][0]["devices"],["a","b"])
                self.assertEqual(reopened.library.data["zones"][1]["devices"],["a"])
                self.assertIsNone(reopened.manager.owner("c"))
            finally:
                reopened.library.close()
