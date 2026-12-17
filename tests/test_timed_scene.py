"""Absolute-time admission through the original scene/lease/render path; synthetic only."""
import asyncio
from copy import deepcopy
from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from aiohttp.test_utils import TestClient, TestServer

from engine.lightcadence_engine.effects import LightTarget, decode_effect
from engine.lightcadence_engine.enrollment import ChromaProfile
from engine.lightcadence_engine.library import ProjectLibrary
from engine.lightcadence_engine.runtime import PreviewRuntime, PhysicalRuntime
from engine.lightcadence_engine.server import create_app
from engine.lightcadence_engine.sessions import Phase
from engine.lightcadence_engine.simulation import SyntheticAuthority, SyntheticTransport


# Generic synthetic clock/colour fixture, not an owner's composition or limits.
STAMP = "2030-01-02T03:00:00+00:00"
EPOCH = datetime.fromisoformat(STAMP).timestamp()
TOKEN = "synthetic_" + "x" * 32
PRE = (0., 0., 1.)
GOLD = (1., .5, .1)
POST = (0., 1., 0.)


def clip(start, duration, color):
    return {"start": start, "duration": duration, "fade_in": 0, "fade_out": 0, "keyframes": [],
            "layer": {"effect": {"kind": "static", "period_seconds": 4, "brightness": .5,
                                  "color": list(color), "width": .25}, "opacity": 1, "blend": "over"}}


def template(devices, loop=False):
    return {"kind": "timeline", "period_seconds": 4, "brightness": 1, "color": [1, 1, 1],
            "width": .25, "loop": loop, **({} if loop else {"auto_end": True}),
            "markers": [{"name": "Synthetic gold begins", "time": 300},
                        {"name": "Synthetic gold ends", "time": 360}],
            "tracks": [{"name": "Synthetic participant", "devices": [d],
                        "clips": [clip(0, 300, PRE), clip(300, 60, GOLD), clip(360, 540, POST)]}
                       for d in devices]}


class Clock:
    def __init__(self):
        self.mono = 1000.
        self.wall = EPOCH + 1.

    def monotonic(self):
        return self.mono

    def absolute(self):
        return self.wall

    def at(self, elapsed):
        self.mono = 999. + elapsed


def library(runtime, root, devices=("a", "b")):
    runtime.library.close()
    runtime.library = ProjectLibrary(root)
    if runtime.library.data["revision"] == 0:
        runtime.library.command({"op": "library_save", "revision": 0, "kind": "zones", "id": None,
                                 "value": {"name": "Synthetic zone", "devices": list(devices)}})
        zone = runtime.library.snapshot()["zones"][0]["id"]
        runtime.library.command({"op": "library_save", "revision": 1, "kind": "scenes", "id": None,
                                 "value": {"name": "Synthetic timed scene", "zone_id": zone,
                                           "effect": template(devices), "stop_policy": "restore"}})
    scene = runtime.library.snapshot()["scenes"][0]
    return {"op": "scene_start", "request_id": "timed", "scene_id": scene["id"],
            "library_revision": runtime.library.data["revision"], "devices": list(devices),
            "start_at": STAMP, "latest_start_seconds": 2., "occurrence_id": "synthetic-occurrence"}


class TimedSceneTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_renderer_complete_gold_interval_and_loop(self):
        # The renderer used by all native sessions, not a reconstruction.
        for n in range(1, 6):
            devices = [f"synthetic-{i}" for i in range(n)]
            one_shot = decode_effect(template(devices))
            loop = decode_effect(template(devices, loop=True))
            for device in devices:
                def actual(e, t):
                    return e.render(t, 0., device_id=device)
                gold = LightTarget(*GOLD, .5)
                for k in range(240):
                    self.assertEqual(actual(one_shot, 300 + k / 4), gold)
                self.assertEqual(actual(one_shot, 299.999), LightTarget(*PRE, .5))
                self.assertEqual(actual(one_shot, 360), LightTarget(*POST, .5))
                self.assertEqual(actual(one_shot, 900), LightTarget(0, 0, 0, 0))
                self.assertEqual(actual(loop, 900), actual(loop, 0))
                self.assertEqual(actual(loop, 1200), gold)
                self.assertEqual(actual(loop, 1260), actual(loop, 360))

    async def test_absolute_admission_lateness_clock_jump_replay_and_restart(self):
        with tempfile.TemporaryDirectory() as root:
            clock = Clock()
            rt = PreviewRuntime(clock.monotonic, wall_clock=clock.absolute)
            try:
                body = library(rt, root)
                for extra in ({"start_at": "2030-01-02T03:00:00"},
                              {"latest_start_seconds": True}, {"latest_start_seconds": 900.},
                              {"occurrence_id": ""}, {"start_at": "2030-01-02T03:00:02Z"},
                              {"start_at": "2030-01-02T02:59:50Z"}):
                    with self.assertRaises(ValueError):
                        rt.command({**body, **extra})
                partial = dict(body)
                partial.pop("occurrence_id")
                with self.assertRaises(ValueError):
                    rt.command(partial)
                self.assertEqual(rt.manager.snapshots(), ())
                self.assertEqual(list(Path(root).glob("timed-occurrence-*")), [])
                result = rt.command(body)
                session = result["sessions"][0]
                sid = session["id"]
                self.assertEqual(session["timeline"]["playhead"], 1.)
                self.assertTrue(session["timeline"]["clock_locked"])
                self.assertEqual(session["scene_origin"]["timing"]["admission_delay_seconds"], 1.)
                self.assertEqual(rt.command(body)["sessions"][0]["id"], sid)
                with self.assertRaises(ValueError):
                    rt.command({**body, "request_id": "duplicate", "start_at": "2030-01-02T04:00:00+01:00"})
                for action, extra in (("pause", {}), ("seek", {"position": 301.}), ("resume", {})):
                    with self.assertRaises(ValueError):
                        rt.command({"op": "timeline_control", "session_id": sid, "revision": session["revision"],
                                    "action": action, **extra})
                clock.wall += 3600.
                for elapsed in (299.999, 300., 359.999, 360.):
                    clock.at(elapsed)
                    rt.tick()
                    state = rt.state()
                    self.assertAlmostEqual(state["sessions"][0]["timeline"]["playhead"], elapsed)
                    target = state["targets"]["a"]["target"]
                    expected = PRE if elapsed < 300 else GOLD if elapsed < 360 else POST
                    self.assertEqual((target["red"], target["green"], target["blue"]), expected)
                clock.at(900.)
                rt.tick()
                self.assertEqual(rt.manager.snapshot(sid).phase, Phase.STOPPED)
                self.assertEqual(rt.state()["targets"], {})
            finally:
                await rt.close()
            # Simulate reboot while wall time is still in the admission window:
            # consumed occurrence remains blocked even with a new request ID.
            clock = Clock()
            other = PreviewRuntime(clock.monotonic, wall_clock=clock.absolute)
            try:
                replay = library(other, root)
                self.assertEqual(other.manager.snapshots(), ())
                with self.assertRaises(ValueError):
                    other.command({**replay, "request_id": "new-instance"})
                self.assertEqual(other.manager.snapshots(), ())
                self.assertEqual(len(list(Path(root).glob("timed-occurrence-*"))), 1)
            finally:
                await other.close()

    async def test_http_fences_new_occurrence_and_disconnected_client(self):
        with tempfile.TemporaryDirectory() as root:
            clock = Clock()
            rt = PreviewRuntime(clock.monotonic, wall_clock=clock.absolute)
            body = {**library(rt, root), "instance_id": rt.instance_id}
            headers = {"Authorization": "Bearer " + TOKEN}
            async with TestServer(create_app(TOKEN, rt)) as server:
                async with TestClient(server) as client:
                    async with client.post("/v1/preview", json=body) as res:
                        self.assertEqual(res.status, 401)
                    async with client.post("/v1/preview", headers=headers,
                                           json={**body, "instance_id": "old"}) as res:
                        self.assertEqual(res.status, 409)
                    async with client.post("/v1/preview", headers=headers, json=body) as res:
                        self.assertEqual(res.status, 200)
                        sid = (await res.json())["sessions"][0]["id"]
                    # No browser command needed during the 60-second cue.
                    clock.at(330.)
                    rt.tick()
                    async with client.get("/v1/state", headers=headers) as res:
                        state = await res.json()
                        self.assertEqual(state["sessions"][0]["id"], sid)
                        self.assertEqual(state["sessions"][0]["timeline"]["playhead"], 330.)
                    async with client.post("/v1/preview", headers=headers,
                                           json={**body, "request_id": "duplicate"}) as res:
                        # Current wall time is unchanged but monotonic time has
                        # advanced; the durable receipt remains authoritative.
                        self.assertEqual(res.status, 400)


class TimedPhysicalTests(unittest.IsolatedAsyncioTestCase):
    async def test_unsaved_timeline_samples_share_renderer_without_io(self):
        class NoIO(SyntheticAuthority):
            async def read(self, profile):
                raise AssertionError("sample must not read hardware")
            async def write(self, profile, state):
                raise AssertionError("sample must not write hardware")
        clock = Clock()
        authority = NoIO(("a","b"))
        rt = self.runtime(clock,authority)
        preview = PreviewRuntime(clock.monotonic)
        try:
            original = deepcopy(authority.states)
            body = {"op":"effect_template_review","revision":0,"devices":["a","b"],
                    "effect":template(("a","b"))}
            for elapsed,color in ((299.999,PRE),(300.,GOLD),(359.999,GOLD),(360.,POST),(900.,(0.,0.,0.))):
                request = {**body,"sample_elapsed":elapsed}
                physical = (await rt.command(request))["effect_template_review"]
                virtual = preview.command(request)["effect_template_review"]
                self.assertTrue(physical["valid"] and virtual["valid"])
                self.assertEqual(physical["sample"]["elapsed"],elapsed)
                self.assertFalse(physical["sample"]["hardware_qualified"])
                for device in body["devices"]:
                    row=physical["sample"]["targets"][device]
                    self.assertEqual(row["nominal"],virtual["sample"]["targets"][device]["nominal"])
                    self.assertEqual(tuple(row["nominal"][k] for k in ("red","green","blue")),color)
                    self.assertEqual(row["corrected"],row["nominal"])
            for bad in (-1,901,True,"300",float("inf")):
                self.assertFalse((await rt.command({**body,"sample_elapsed":bad}))["effect_template_review"]["valid"])
            self.assertNotIn("sample",(await rt.command(body))["effect_template_review"])
            self.assertEqual(authority.states,original)
            self.assertEqual(rt.manager.snapshots(),())
            self.assertEqual(preview.manager.snapshots(),())
            self.assertEqual(rt.library.data["revision"],0)
            self.assertFalse(rt.physical._reserved)
        finally:
            await rt.close()
            await preview.close()

    def runtime(self, clock, authority):
        profiles = [ChromaProfile(d, d, "synthetic", "fixture", "127.0.0.1", .04, 19201+i)
                    for i, d in enumerate(authority.states)]
        return PhysicalRuntime(profiles, authority, enabled=True, clock=clock.monotonic,
                               wall_clock=clock.absolute,
                               transport_factory=lambda p, c: SyntheticTransport(p, authority))

    async def test_original_output_manual_takeover_natural_end_and_restore(self):
        with tempfile.TemporaryDirectory() as root:
            clock = Clock()
            authority = SyntheticAuthority(("a", "b"))
            original = deepcopy(authority.states)
            rt = self.runtime(clock, authority)
            try:
                body = library(rt, root)
                state = await rt.command(body)
                sid = state["sessions"][0]["id"]
                await rt.physical.output.drain()
                clock.at(300.)
                rt.tick()
                await rt.physical.output.drain()
                self.assertEqual(authority.states["a"].target, LightTarget(*GOLD, .5))
                self.assertEqual(authority.states["b"].target, LightTarget(*GOLD, .5))
                manual = {"op": "manual_set", "request_id": "manual", "device_id": "a",
                          "state": {"power": True, "target": {"red": .2, "green": .3, "blue": .4, "brightness": .8}}}
                self.assertEqual((await rt.command(manual))["manual_result"], "confirmed")
                owned_manual = authority.states["a"]
                self.assertIsNone(rt.manager.owner("a"))
                self.assertEqual(rt.manager.owner("b"), sid)
                for elapsed in (330., 359.999, 360., 899.):
                    clock.at(elapsed)
                    rt.tick()
                    await rt.physical.output.drain()
                    self.assertEqual(authority.states["a"], owned_manual)
                clock.at(900.)
                rt.tick()
                await asyncio.gather(*tuple(rt._ending.values()))
                self.assertEqual(rt.manager.snapshot(sid).phase, Phase.STOPPED)
                self.assertEqual(authority.states["a"], owned_manual)
                self.assertEqual(authority.states["b"], original["b"])
                self.assertIsNone(rt.manager.owner("b"))
            finally:
                await rt.close()

    async def test_slow_admission_misses_window_without_frame_or_lease(self):
        with tempfile.TemporaryDirectory() as root:
            clock = Clock()
            class SlowAuthority(SyntheticAuthority):
                async def read(self, profile):
                    clock.mono = 1002.
                    return await super().read(profile)
            authority = SlowAuthority(("a", "b"))
            original = deepcopy(authority.states)
            rt = self.runtime(clock, authority)
            try:
                body = library(rt, root)
                with self.assertRaises(ValueError):
                    await rt.command(body)
                self.assertEqual(rt.manager.snapshots(), ())
                self.assertEqual(authority.states, original)
                self.assertTrue(all(not a.transport.acquired for a in rt.physical._adapters.values()))
                self.assertEqual(len(list(Path(root).glob("timed-occurrence-*"))), 1)
                clock.mono = 1000.
                with self.assertRaises(ValueError):
                    await rt.command({**body, "request_id": "retry"})
            finally:
                await rt.close()
