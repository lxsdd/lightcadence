"""Original persisted geometry, effect rendering and rejection regressions."""
import json
from pathlib import Path
import tempfile
import unittest

from engine.lightcadence_engine.library import ProjectLibrary
from engine.lightcadence_engine.runtime import PreviewRuntime
from engine.lightcadence_engine.sessions import StaleRevision


def command(rev, kind, value, id=None, op="library_save"):
    return dict(op=op, revision=rev, kind=kind, value=value, id=id)


def feature(id, kind, points, device=None, zone=None):
    return dict(id=id, kind=kind, name=id, points=points, device_id=device, zone_id=zone)


def plan(zone):
    return dict(name="Synthetic floor", width=10, height=10, features=[
        feature("room", "room", [[0,0],[10,0],[10,10],[0,10]]),
        feature("a", "lamp", [[0,0]], "a"),
        feature("b", "lamp", [[10,5]], "b"),
        feature("strip", "strip", [[0,0],[5,0],[10,0]], "c"),
        feature("path", "effect_path", [[0,0],[10,0],[10,10]], zone=zone),
    ])


class SpatialTests(unittest.TestCase):
    def test_projection_into_original_renderer(self):
        runtime = PreviewRuntime(clock=lambda: 10.)
        lib = runtime.library
        lib.command(command(0, "zones", dict(name="Zone", devices=["b","a","c"])))
        zone = lib.snapshot()["zones"][0]["id"]
        lib.command(command(1, "floorplans", plan(zone)))
        positions = lib.snapshot()["spatial_paths"][0]["positions"]
        self.assertEqual(positions, {"a":0., "b":.75, "c":.25})
        state = runtime.command(dict(op="start", request_id="test", zone_id="Zone",
            devices=["b","a","c"], effect={"kind":"scanner","width":.5}, positions=positions))
        self.assertEqual(state["targets"]["a"]["target"]["brightness"], 1.)
        self.assertEqual(state["targets"]["b"]["target"]["brightness"], 0.)
        self.assertEqual(state["targets"]["c"]["target"]["brightness"], .5)
        floor = lib.snapshot()["floorplans"][0]["id"]
        lib.command(command(2,"floorplans",None,floor,"library_delete"))
        self.assertEqual(len(runtime.manager.snapshots()),1)

    def test_incomplete_and_invalid_geometry(self):
        lib = ProjectLibrary()
        lib.command(command(0,"zones",dict(name="Zone",devices=["a","missing"])))
        zone = lib.snapshot()["zones"][0]["id"]
        data = plan(zone)
        lib.command(command(1,"floorplans",data))
        result = lib.snapshot()["spatial_paths"][0]
        self.assertIsNone(result["positions"])
        self.assertEqual(result["missing"],["missing"])
        for bad in ([[-1,0]], [[True,0]], [[float("nan"),0]], [[1,1],[2,2]]):
            value = plan(zone)
            value["features"][1]["points"] = bad
            with self.assertRaises(ValueError):
                lib.command(command(2,"floorplans",value))
        with self.assertRaises(ValueError):
            lib.command(command(2,"zones",None,zone,"library_delete"))
        with self.assertRaises(StaleRevision):
            lib.command(command(1,"floorplans",data))
        self.assertEqual(lib.snapshot()["revision"],2)

    def test_old_document_migration_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory,"library-v1.json").write_text(json.dumps(
                dict(schema_version=1,revision=0,zones=[],scenes=[])),encoding="utf-8")
            lib = ProjectLibrary(directory)
            self.assertEqual(lib.snapshot()["floorplans"],[])
            lib.command(command(0,"zones",dict(name="Zone",devices=["a","b","c"])))
            zone = lib.snapshot()["zones"][0]["id"]
            lib.command(command(1,"floorplans",plan(zone)))
            snapshot = lib.snapshot()
            lib.close()
            reopened = ProjectLibrary(directory)
            try:
                self.assertEqual(reopened.snapshot(),snapshot)
            finally:
                reopened.close()

    def test_import_atomic_scale_aliases_and_zones(self):
        import uuid
        from copy import deepcopy
        with tempfile.TemporaryDirectory() as directory:
            lib = ProjectLibrary(directory)
            zone = str(uuid.uuid4())
            value = plan(zone)
            value["features"][1]["related_device_ids"] = ["related"]
            value["source_scale"] = {"view_box": [10, 20, 100, 100], "meters_per_unit": .1, "measured": False}
            value["new_zones"] = [{"id": zone, "name": "Imported zone", "devices": ["a", "b", "c"]}]
            for mutation in ("alias", "scale", "zone"):
                bad = deepcopy(value)
                if mutation == "alias":
                    bad["features"][1]["related_device_ids"] = ["b"]
                elif mutation == "scale":
                    bad["source_scale"]["measured"] = True
                else:
                    bad["new_zones"][0]["devices"] = ["related"]
                with self.assertRaises(ValueError):
                    lib.command(command(0, "floorplans", bad))
                self.assertEqual(lib.snapshot()["revision"], 0)
                self.assertEqual(lib.snapshot()["zones"], [])
            lib.command(command(0, "floorplans", value))
            snapshot = lib.snapshot()
            self.assertEqual(snapshot["revision"], 1)
            self.assertEqual(snapshot["zones"][0]["devices"], ["a", "b", "c"])
            self.assertEqual(snapshot["floorplans"][0]["features"][1]["related_device_ids"], ["related"])
            self.assertNotIn("new_zones", snapshot["floorplans"][0])
            self.assertEqual(snapshot["spatial_paths"][0]["positions"], {"a":0., "b":.75, "c":.25})
            with self.assertRaises(StaleRevision):
                lib.command(command(0, "floorplans", value))
            lib.close()
            reopened = ProjectLibrary(directory)
            try:
                self.assertEqual(reopened.snapshot(), snapshot)
            finally:
                reopened.close()

    def test_related_entities_are_not_independent_show_leases(self):
        runtime = PreviewRuntime(clock=lambda: 0.)
        runtime.command(command(0, "zones", {"name": "Old zone", "devices": ["related"]}))
        zone = runtime.library.snapshot()["zones"][0]["id"]
        runtime.command(command(1, "scenes", {"name": "Old scene", "zone_id": zone,
            "effect": {"kind":"static", "period_seconds":4., "brightness":.5, "color":[1,0,0], "width":.25},
            "stop_policy":"restore"}))
        floor = {"name":"Group", "width":10, "height":8, "features":[
            {**feature("primary", "lamp", [[1,1]], "a"), "related_device_ids":["related"]}]}
        start = dict(op="start", request_id="independent", zone_id="Zone", devices=["related"], effect={"kind":"static"})
        begun = runtime.command(start)["sessions"][0]
        with self.assertRaises(ValueError):
            runtime.command(command(2, "floorplans", floor))
        runtime.command(dict(op="stop", session_id=begun["id"], revision=begun["revision"]))
        runtime.command(command(2, "floorplans", floor))
        before = runtime.library.snapshot()
        for devices in (["related"], ["a", "related"]):
            with self.assertRaises(ValueError):
                runtime.command({**start,"request_id":"bad-"+str(devices), "devices":devices})
        with self.assertRaises(ValueError):
            runtime.command(dict(op="scene_start", request_id="old-scene", scene_id=before["scenes"][0]["id"],
                library_revision=3, devices=["related"]))
        with self.assertRaises(ValueError):
            runtime.command(command(3, "floorplans", {"name":"Conflicting", "width":1, "height":1,
                "features":[feature("alias","lamp",[[0,0]],"related")]}))
        with self.assertRaises(ValueError):
            runtime.command(command(3, "zones", {"name":"Invalid","devices":["related"]}))
        self.assertEqual(runtime.library.snapshot(), before)
        running = runtime.command({**start,"request_id":"primary","devices":["a"]})["sessions"][-1]
        self.assertEqual(running["phase"],"running")
        with self.assertRaises(ValueError):
            runtime.command(command(3,"floorplans",None,before["floorplans"][0]["id"],"library_delete"))
        self.assertIsNone(runtime.manager.owner("related"))
