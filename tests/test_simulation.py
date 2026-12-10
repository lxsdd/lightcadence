"""Native simulation exercises the original runtime without lamp sockets."""
import asyncio
from copy import deepcopy
from dataclasses import replace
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
    async def test_synthetic_tuya_acquisition_uses_snapshot_contract_without_hardware(self):
        from engine.lightcadence_engine.simulation import runtime_for
        from engine.lightcadence_engine.sessions import Phase
        from engine.lightcadence_engine.effects import LightTarget
        from engine.lightcadence_engine.sessions import DeviceState
        with tempfile.TemporaryDirectory() as root:
            with patch("socket.socket",side_effect=AssertionError("unexpected physical socket")):
                rt=runtime_for(root)
                try:
                    adapter=rt.physical._adapters["sim-tuya"]
                    original=await adapter.observe()
                    transport=adapter.transport
                    changed=DeviceState(True,LightTarget(.1,.2,.3,.4))
                    transport.authority.states["sim-tuya"]=changed
                    with self.assertRaisesRegex(OSError,"snapshot changed"):
                        await adapter.acquire(original)
                    self.assertFalse(transport.acquired)
                    self.assertEqual(await adapter.observe(),changed)
                    state=await rt.command({"op":"start","request_id":"sim-tuya-exact","zone_id":"study","devices":["sim-tuya"],"effect":{"kind":"static","color":[1.,0.,0.],"brightness":.5}})
                    await rt.physical.output.drain()
                    session=state["sessions"][0]
                    self.assertTrue(transport.acquired)
                    self.assertNotEqual(await adapter.observe(),changed)
                    await rt.command({"op":"stop","session_id":session["id"],"revision":session["revision"]})
                    self.assertEqual(rt.manager.snapshot(session["id"]).phase,Phase.STOPPED)
                    self.assertEqual(await adapter.observe(),changed)
                    self.assertFalse(transport.acquired)
                finally:
                    await rt.close()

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



class FullTimelineSimulationTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_104_clip_timed_playback_manual_off_end_and_replay_fence(self):
        from engine.lightcadence_engine.calibration import Correction
        from engine.lightcadence_engine.effects import LightTarget, decode_effect
        from engine.lightcadence_engine.enrollment import ChromaProfile
        from engine.lightcadence_engine.library import ProjectLibrary
        from engine.lightcadence_engine.sessions import DeviceState, Phase, ordered_positions
        from engine.lightcadence_engine.simulation import SimulationRuntime, SyntheticAuthority
        from test_timed_scene import Clock, EPOCH, STAMP, clip

        # Same public synthetic 4 x 26 structure as the original browser
        # persistence test, expanded to a 15-member synthetic mask matrix.
        # This is not a private composition, real-time or hardware benchmark.
        for n in (2, 15):
            with self.subTest(devices=n), tempfile.TemporaryDirectory() as root:
                ids=[f"sim-synthetic-{i}" for i in range(n)]
                primary=[dict(id=d,entity_id=f"light.synthetic_{i}",name=d,
                              area_id=None,available=True) for i,d in enumerate(ids)]
                ref={"primary":primary,"aliases":[dict(id="sim-alias",entity_id="light.alias",
                     name="Alias",area_id=None,available=True)]}
                profiles=[ChromaProfile(d,d,"synthetic","fixture","127.0.0.1",.04,19201+i,
                                        ct_min_kelvin=2700,ct_max_kelvin=6500)
                          for i,d in enumerate(ids)]
                authority=SyntheticAuthority(ids)
                authority.states.update({d:DeviceState(i%2==0,LightTarget(1,1,1,.4),3200)
                                         if i%2 else DeviceState(True,LightTarget(.2,.3,.4,.6))
                                         for i,d in enumerate(ids)})
                original=deepcopy(authority.states)
                calibrated=ids[0]
                manual=ids[-1]
                calibration={"name":"Synthetic brightness adjustment",
                             "selector":{"model":"synthetic","firmware":"fixture",
                                         "transport":"chroma_v2","device_id":calibrated},
                             "points":[],"brightness":[{"goal":.5,"command":.4}],"minimum":0.}
                correction=Correction.decode(calibration)
                tracks=[]
                for i in range(4):
                    clips=[]
                    for j in range(26):
                        duration=150 if j==25 else 30
                        c=clip(j*30,duration,(1,.5,.1))
                        c["layer"]["blend"]="max" if j==25 else "over"
                        c["keyframes"]=[{"time":0,"value":.25,"curve":"linear"},
                                        {"time":duration,"value":.5,"curve":"smooth"}]
                        clips.append(c)
                    tracks.append({"name":f"Synthetic track {i}","devices":ids[i%2::2],"clips":clips})
                effect={"kind":"timeline","period_seconds":4,"brightness":1,
                        "color":[1,1,1],"width":.25,"loop":False,"auto_end":True,
                        "markers":[{"name":"Synthetic cue begins","time":300},
                                   {"name":"Synthetic cue ends","time":360}],"tracks":tracks}
                decoded=decode_effect(effect,template=True)
                self.assertEqual(sum(len(t.clips) for t in decoded.tracks),104)
                self.assertEqual(decoded.duration,900.)
                clock=Clock()
                clock.wall=EPOCH
                clock.at(0)
                def runtime(c):
                    rt=SimulationRuntime(profiles,authority,ref,clock=c.monotonic,wall_clock=c.absolute)
                    rt.library.close()
                    rt.library=ProjectLibrary(root)
                    return rt

                with patch("socket.socket",side_effect=AssertionError("unexpected physical socket")):
                    rt=runtime(clock)
                    try:
                        async def save(kind,value):
                            return await rt.command({"op":"library_save","revision":rt.library.data["revision"],
                                                     "kind":kind,"id":None,"value":value})
                        await save("calibrations",calibration)
                        await save("zones",{"name":"Synthetic zone","devices":ids})
                        zone=rt.library.data["zones"][0]["id"]
                        await save("scenes",{"name":"Synthetic 104-clip show","zone_id":zone,
                                             "effect":effect,"stop_policy":"restore"})
                        saved=rt.library.snapshot()
                        body={"op":"scene_start","request_id":"full-timeline","scene_id":saved["scenes"][0]["id"],
                              "library_revision":saved["revision"],"devices":ids,"start_at":STAMP,
                              "latest_start_seconds":2.,"occurrence_id":"full-synthetic-occurrence"}
                        # Native simulation review must not acquire a lease or
                        # alter the initial state, including OFF and CT originals.
                        for elapsed in (0.,299.999,300.,359.999,360.,750.,899.,900.):
                            review=(await rt.command({"op":"effect_template_review","revision":saved["revision"],
                                  "devices":ids,"effect":effect,"sample_elapsed":elapsed}))["effect_template_review"]
                            self.assertTrue(review["valid"])
                            self.assertEqual(review["duration_seconds"],900.)
                            self.assertFalse(review["hardware_qualified"])
                            self.assertEqual(review["sample"]["targets"][calibrated]["corrected"]["brightness"],
                                             correction.apply(decoded.render(elapsed,0.,device_id=calibrated)).brightness)
                        self.assertEqual(authority.states,original)
                        self.assertEqual(rt.manager.snapshots(),())
                        self.assertEqual(rt.library.snapshot(),saved)
                        with self.assertRaises(ValueError):
                            await rt.command({**body,"devices":[*ids,"sim-alias"]})
                        state=await rt.command(body)
                        sid=state["sessions"][0]["id"]
                        self.assertEqual(state["output_mode"],"simulation")
                        self.assertFalse(state["physical_output_enabled"])
                        self.assertTrue(state["sessions"][0]["timeline"]["clock_locked"])
                        self.assertEqual(state["sessions"][0]["timeline"]["playhead"],0.)
                        positions=ordered_positions(ids)
                        await rt.physical.output.drain()
                        manual_state=None
                        # Every authored second is exercised, not just cue
                        # samples. Fake monotonic clock advances without sleeps.
                        # Independently check the two-layer opacity arithmetic
                        # for every frame and original renderer color parity.
                        for elapsed in range(900):
                            if elapsed:
                                clock.at(elapsed)
                                if elapsed==301:
                                    clock.wall+=3600.
                                rt.tick()
                                await rt.physical.output.drain()
                            start=min(elapsed//30,25)*30
                            duration=150 if start==750 else 30
                            alpha=.5*(.25+.25*(elapsed-start)/duration)
                            peak=alpha if start==750 else 1-(1-alpha)**2
                            for d in ids:
                                if manual_state is not None and d==manual:
                                    self.assertEqual(authority.states[d],manual_state)
                                    continue
                                nominal=decoded.render(float(elapsed),positions[d],device_id=d)
                                self.assertAlmostEqual(nominal.brightness,peak,places=12)
                                self.assertAlmostEqual(nominal.green,.5,places=12)
                                self.assertAlmostEqual(nominal.blue,.1,places=12)
                                expected=correction.apply(nominal) if d==calibrated else nominal
                                self.assertEqual(authority.states[d],DeviceState(True,expected))
                            if elapsed in (0,299,300,359,360,750,899):
                                self.assertEqual(rt.manager.timeline_state(sid)["playhead"],float(elapsed))
                            if elapsed==300:
                                result=await rt.command({"op":"manual_off","request_id":"off",
                                                         "device_id":manual})
                                self.assertEqual(result["manual_result"],"confirmed")
                                await rt.physical.output.drain()
                                manual_state=authority.states[manual]
                                self.assertFalse(manual_state.power)
                                self.assertIsNone(rt.manager.owner(manual))
                        counts={d:m["submitted"] for d,m in rt.physical.output.metrics().items()}
                        self.assertEqual(counts[manual],301)
                        self.assertTrue(all(counts[d]==900 for d in ids if d!=manual))
                        clock.at(900)
                        rt.tick()
                        await asyncio.gather(*tuple(rt._ending.values()))
                        self.assertEqual(rt.manager.snapshot(sid).phase,Phase.STOPPED)
                        self.assertEqual(authority.states,{**original,manual:manual_state})
                        self.assertTrue(all(rt.manager.owner(d) is None for d in ids))
                        self.assertTrue(all(not a.transport.acquired for a in rt.physical._adapters.values()))
                        clock.at(901)
                        rt.tick()
                        await rt.physical.output.drain()
                        self.assertEqual({d:m["submitted"] for d,m in rt.physical.output.metrics().items()},counts)
                        self.assertEqual(rt.library.snapshot(),saved)
                        self.assertEqual(len(list(Path(root).glob("timed-occurrence-*"))),1)
                    finally:
                        await rt.close()
                    # Consumed occurrence stays blocked after restarting in
                    # the original time window; no new session or output.
                    restarted_clock=Clock()
                    restarted_clock.wall=EPOCH
                    restarted_clock.at(0)
                    restarted=runtime(restarted_clock)
                    try:
                        before=deepcopy(authority.states)
                        self.assertEqual(restarted.library.snapshot(),saved)
                        with self.assertRaises(ValueError):
                            await restarted.command({**body,"request_id":"replay-after-restart"})
                        self.assertEqual(restarted.manager.snapshots(),())
                        self.assertEqual(authority.states,before)
                        self.assertTrue(all(m["submitted"]==0 for m in restarted.physical.output.metrics().values()))
                    finally:
                        await restarted.close()
