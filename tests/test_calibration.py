"""Original common renderer, library and physical compare tests, no hardware."""
import tempfile
import unittest
from engine.lightcadence_engine.calibration import Correction
from engine.lightcadence_engine.effects import LightTarget, KelvinTarget, linear_channel, Effect, EffectKind, decode_effect, encode_preset
from engine.lightcadence_engine.library import ProjectLibrary
from engine.lightcadence_engine.runtime import PhysicalRuntime, PreviewRuntime
from engine.lightcadence_engine.enrollment import ChromaProfile, Observation
from engine.lightcadence_engine.sessions import DeviceState, Conflict, StaleRevision

BIND={"model":"synthetic","firmware":"test","transport":"chroma_v2"}
VALUE={"name":"Warm correction","selector":BIND,"points":[{"goal":[255,100,0],"command":[220,120,10]}],
       "brightness":[{"goal":.5,"command":.4}],"minimum":.08}
ORIGINAL=DeviceState(True,LightTarget(.4,.2,.1,.3))
CHANGED=DeviceState(True,LightTarget(.1,.6,.2,.7))
class Authority:
    def __init__(self): self.states={};self.writes=[]
    def simulate_changed_output(self,*devices):
        # The recording transport does not change the independent state
        # port. Explicitly model a changed lamp for restore-write tests.
        for device in devices:
            self.states[device]=CHANGED
    async def read(self,p):
        return Observation(p.device_id,p.ha_registry_id,p.model,p.firmware,"rgb",self.states.get(p.device_id,ORIGINAL))
    async def write(self,p,s): self.writes.append((p.device_id,s)); self.states[p.device_id]=s; return True
class Adapter:
    def __init__(self,p): self.frames=[];self.closed=False
    async def acquire(self): self.closed=False
    async def maintain(self): pass
    async def send_frame(self,frame): self.frames.append(frame)
    def close(self): self.closed=True
class CalibrationTests(unittest.IsolatedAsyncioTestCase):
    def test_profile_exact_anchor_and_dark(self):
        c=Correction.decode(VALUE)
        t=LightTarget(*(linear_channel(v) for v in [255,100,0]),.5)
        self.assertEqual(c.apply(t),LightTarget(*(linear_channel(v) for v in [220,120,10]),.4))
        self.assertEqual(c.apply(LightTarget(0,0,0,.5)),LightTarget(0,0,0,.5))
        self.assertEqual(c.apply(LightTarget(1,1,1,0)),LightTarget(1,1,1,0))
        self.assertEqual(c.apply(LightTarget(1,1,1,.001)).brightness,.08)
        for bad in ({**VALUE,"points":VALUE["points"]*2},{**VALUE,"brightness":[{"goal":.5,"command":.6},{"goal":.8,"command":.4}]},{**VALUE,"minimum":float("nan")}):
            with self.assertRaises(ValueError): Correction.decode(bad)
    def test_white_anchors_interpolate_and_fail_closed(self):
        target = KelvinTarget(1,1,1,.5,3500)
        native = Correction.decode({**VALUE, "white_points":[{"goal":3000,"command":3100},{"goal":4000,"command":4300}]})
        self.assertEqual(native.white_target(target,True), KelvinTarget(1,1,1,.4,3700))
        rgb = Correction.decode({**VALUE, "white_points":[{"goal":3000,"command":[255,100,0]},{"goal":4000,"command":[255,200,100]}]})
        out = rgb.white_target(target,False)
        self.assertAlmostEqual(out.green,(linear_channel(100)+linear_channel(200))/2)
        self.assertEqual(out.brightness,.4)
        for invalid in (KelvinTarget(1,1,1,.5,2500),KelvinTarget(1,1,1,.5,4500)):
            with self.assertRaises(ValueError): rgb.white_target(invalid,False)
        with self.assertRaises(ValueError): rgb.white_target(target,True)
        with self.assertRaises(ValueError): Correction.decode(VALUE).white_target(target,False)
        for anchors in ([{"goal":3000,"command":4000},{"goal":4000,"command":3000}],
                        [{"goal":3000,"command":3000},{"goal":4000,"command":[255,255,255]}],
                        [{"goal":3000,"command":[0,0,0]}]):
            with self.assertRaises(ValueError): Correction.decode({**VALUE,"white_points":anchors})
        with tempfile.TemporaryDirectory() as directory:
            lib=ProjectLibrary(directory)
            lib.command(dict(op="library_save",kind="calibrations",id=None,revision=0,
                             value={**VALUE,"white_points":[{"goal":3000,"command":[255,100,0]}]}))
            saved=lib.snapshot();lib.close()
            lib=ProjectLibrary(directory)
            self.assertEqual(lib.snapshot(),saved);lib.close()

    async def test_individual_model_copy_persistence_and_cumulative_safety(self):
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("calibration library must not read hardware")
            async def write(self,p,s): raise AssertionError("calibration library must not write hardware")
        from copy import deepcopy
        binding={"model":"synthetic","firmware":"test","transport":"yeelight_tcp"}
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",1,port,
                               "yeelight_tcp",None,2700,6500) for d,port in (("a",10001),("b",10002))]
        model={**VALUE,"selector":binding,"white_points":[{"goal":3000,"command":3100},{"goal":4000,"command":4200}],
               "excluded_ct":[{"kelvin_min":3400,"kelvin_max":3600,"brightness_min":10,"brightness_max":20}]}
        with tempfile.TemporaryDirectory() as root:
            def create():
                rt=PhysicalRuntime(profiles,NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
                rt.library.close()
                rt.library=ProjectLibrary(root)
                return rt
            runtime=create()
            try:
                await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=model))
                original=deepcopy(runtime.library.snapshot()["calibrations"][0])
                individual={k:deepcopy(v) for k,v in model.items() if k!="excluded_ct"}
                individual["name"]="Individual synthetic copy"
                individual["selector"]={**binding,"device_id":"b"}
                individual["points"]=[{"goal":[255,100,0],"command":[230,115,12]}]
                await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=1,value=individual))
                self.assertEqual(next(r for r in runtime.library.snapshot()["calibrations"] if r["id"]==original["id"]),original)
                with self.assertRaises(ValueError):
                    await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=2,value=individual))
                self.assertEqual(runtime.library.snapshot()["revision"],2)
                self.assertEqual(runtime.manager.snapshots(),())
            finally: await runtime.close()
            runtime=create()
            try:
                self.assertEqual(next(r for r in runtime.library.snapshot()["calibrations"] if r["id"]==original["id"]),original)
                targets={d:{"rgb":[255,100,0],"brightness":.5} for d in ("a","b")}
                projected=(await runtime.command(dict(op="calibration_project",revision=2,devices=["a","b"],targets=targets)))["calibration_projection"]["targets"]
                self.assertEqual(projected["a"]["ha"]["rgb_color"],[220,120,10])
                self.assertEqual(projected["b"]["ha"]["rgb_color"],[230,115,12])
                self.assertEqual(projected["a"]["ha"]["brightness"],projected["b"]["ha"]["brightness"])
                self.assertFalse(runtime.output_allowed("a",KelvinTarget(1,1,1,.15,3500)))
                self.assertFalse(runtime.output_allowed("b",KelvinTarget(1,1,1,.15,3500)))
                self.assertTrue(runtime.output_allowed("b",KelvinTarget(1,1,1,.5,3500)))
                self.assertEqual(runtime.manager.snapshots(),())
            finally: await runtime.close()

    async def test_mixed_white_reference_and_rgb_projection(self):
        auth=Authority()
        profiles=[ChromaProfile("a","a","white","test","127.0.0.1",1,10001,"yeelight_tcp",None,2700,6500),
                  ChromaProfile("b","b","synthetic","test","127.0.0.1",0,10002)]
        runtime=PhysicalRuntime(profiles,auth,enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            value={**VALUE,"white_points":[{"goal":3000,"command":[255,100,0]},{"goal":4000,"command":[255,200,100]}]}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=value))
            project=dict(op="calibration_project",revision=1,devices=["a","b"],
                         targets={d:{"kelvin":3000,"brightness":.5} for d in ("a","b")})
            projected=(await runtime.command(project))["calibration_projection"]["targets"]
            self.assertEqual(projected["a"]["ha"],{"state":"on","color_temp_kelvin":3000,"brightness":128})
            self.assertEqual(projected["b"]["ha"],{"state":"on","rgb_color":[255,100,0],"brightness":102})
            self.assertFalse(auth.states)
            self.assertEqual(runtime.manager.snapshots(),())
            start=dict(op="calibration_start",request_id="white",devices=["a","b"],reference="a",
                       targets={"a":{"kelvin":3000,"brightness":.5},"b":{"rgb":[255,100,0],"brightness":.4}})
            for bad in ({"kelvin":3000,"brightness":.5},{"rgb":[255,100,0],"brightness":.4,"kelvin":3000}):
                with self.assertRaises(ValueError):
                    await runtime.command({**start,"targets":{**start["targets"],"b":bad}})
            self.assertEqual(runtime.manager.snapshots(),())
            state=await runtime.command(start); session=state["sessions"][0]
            await runtime.physical.output.drain()
            self.assertEqual(runtime.physical._adapters["a"].transport.frames[-1].target,KelvinTarget(1,1,1,.5,3000))
            self.assertEqual(session["comparison"]["targets"]["a"]["kelvin"],3000)
            with self.assertRaises(ValueError):
                await runtime.command(dict(op="calibration_adjust",session_id=session["id"],revision=session["revision"],
                    targets={**start["targets"],"a":{"kelvin":2000,"brightness":.5}}))
            self.assertEqual(runtime.manager.snapshot(session["id"]).revision,session["revision"])
            auth.simulate_changed_output("a","b")
            await runtime.command(dict(op="stop",session_id=session["id"],revision=session["revision"]))
            self.assertEqual(auth.states,{"a":ORIGINAL,"b":ORIGINAL})
            self.assertCountEqual(auth.writes,[("a",ORIGINAL),("b",ORIGINAL)])
        finally: await runtime.close()

    def test_library_revision_and_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            lib=ProjectLibrary(d)
            cmd=dict(op="library_save",kind="calibrations",id=None,revision=0,value=VALUE)
            lib.command(cmd)
            with self.assertRaises(ValueError): lib.command({**cmd,"revision":1})
            with self.assertRaises(StaleRevision): lib.command(cmd)
            saved=lib.snapshot();lib.close()
            lib=ProjectLibrary(d)
            self.assertEqual(lib.snapshot(),saved);lib.close()
    async def test_original_physical_comparison_and_common_correction(self):
        auth=Authority()
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,port) for d,port in (("a",10001),("b",10002))]
        runtime=PhysicalRuntime(profiles,auth,enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            cmd=dict(op="library_save",kind="calibrations",id=None,revision=0,value=VALUE)
            await runtime.command(cmd)
            proposal=dict(op="calibration_project",revision=1,devices=["a","b"],
                targets={d:{"rgb":[255,100,0],"brightness":.5} for d in ("a","b")})
            result=await runtime.command(proposal)
            self.assertEqual(result["calibration_projection"]["targets"]["a"]["ha"],
                {"state":"on","rgb_color":[220,120,10],"brightness":102})
            self.assertEqual(auth.states,{})
            self.assertEqual(runtime.manager.snapshots(),())
            with self.assertRaises(StaleRevision): await runtime.command({**proposal,"revision":0})
            start=dict(op="calibration_start",request_id="compare",devices=["a","b"],reference="a",
                targets={"a":{"rgb":[255,100,0],"brightness":.5},"b":{"rgb":[220,120,10],"brightness":.4}})
            state=await runtime.command(start);s=state["sessions"][0]
            await runtime.physical.output.drain()
            self.assertEqual(runtime.physical._adapters["a"].transport.frames[-1].target,
                             LightTarget(*(linear_channel(v) for v in [255,100,0]),.5))
            with self.assertRaises(Conflict):
                await runtime.command(dict(op="start",request_id="other",zone_id="other",devices=["a"],effect={"kind":"static"}))
            adjust=dict(op="calibration_adjust",session_id=s["id"],revision=s["revision"],targets=start["targets"])
            new=await runtime.command(adjust)
            with self.assertRaises(StaleRevision): await runtime.command(adjust)
            auth.simulate_changed_output("a","b")
            await runtime.command(dict(op="stop",session_id=s["id"],revision=new["sessions"][0]["revision"]))
            self.assertEqual(auth.states,{"a":ORIGINAL,"b":ORIGINAL})
            self.assertCountEqual(auth.writes,[("a",ORIGINAL),("b",ORIGINAL)])
            normal=await runtime.command(dict(op="start",request_id="normal",zone_id="normal",devices=["a"],effect={"kind":"static","color":[linear_channel(v) for v in [255,100,0]],"brightness":.5}))
            self.assertEqual(normal["targets"]["a"]["target"]["brightness"],.4)
            with self.assertRaises(ValueError): await runtime.command({**cmd,"revision":1})
        finally: await runtime.close()


WHITE={"kind":"white","period_seconds":4,"brightness":.5,"color":[1,1,1],"width":.25,"kelvin":3500}
RGB={"kind":"static","period_seconds":4,"brightness":1,"color":[1,0,0],"width":.25}

def clip(effect,start=0,duration=2,fade_in=0):
    return {"start":start,"duration":duration,"fade_in":fade_in,"fade_out":0,
            "layer":{"effect":effect,"opacity":1,"blend":"over"},"keyframes":[]}

def timeline(*clips):
    return {**RGB,"kind":"timeline","tracks":[{"name":"White and colour","clips":list(clips)}],"loop":False}

class WhiteSceneTests(unittest.IsolatedAsyncioTestCase):
    def test_white_roundtrip_timeline_and_overlap(self):
        spec=decode_effect(WHITE,template=True)
        self.assertEqual(encode_preset(spec),WHITE)
        self.assertEqual(spec.render(0,0),KelvinTarget(1,1,1,.5,3500))
        for bad in ({**WHITE,"kelvin":None},{**WHITE,"kelvin":True},{**WHITE,"color":[1,0,0]},
                    {**RGB,"kelvin":3500}, {**WHITE,"kelvin":6600}):
            with self.assertRaises(ValueError): decode_effect(bad)
        composition=timeline(clip(WHITE,fade_in=1),clip(RGB,start=2))
        spec=decode_effect(composition,template=True)
        self.assertEqual(encode_preset(spec),composition)
        spec.validate_targets(["a"])
        self.assertEqual(spec.render(.5,0,device_id="a"),KelvinTarget(1,1,1,.25,3500))
        self.assertEqual(spec.render(2,0,device_id="a"),LightTarget(1,0,0,1))
        with self.assertRaises(ValueError):
            decode_effect(timeline(clip(WHITE),clip(RGB,start=1))).validate_targets(["a"])
        layered={**RGB,"kind":"layered","layers":[{"effect":WHITE,"opacity":.5,"blend":"over","devices":["a"]},
                                                  {"effect":RGB,"opacity":1,"blend":"over","devices":["b"]}]}
        spec=decode_effect(layered)
        spec.validate_targets(["a","b"])
        self.assertEqual(spec.render(0,0,device_id="a"),KelvinTarget(1,1,1,.25,3500))
        self.assertEqual(spec.render(0,0,device_id="b"),LightTarget(1,0,0,1))
        with self.assertRaises(ValueError):
            decode_effect({**layered,"layers":[{**layered["layers"][0],"blend":"add"},layered["layers"][1]]}).validate_targets(["a","b"])

    async def test_saved_white_preview_and_physical_preflight(self):
        preview=PreviewRuntime(lambda:0.)
        try:
            preview.command(dict(op="library_save",kind="zones",id=None,revision=0,value={"name":"White zone","devices":["a","b"]}))
            zone=preview.library.snapshot()["zones"][0]
            preview.command(dict(op="library_save",kind="scenes",id=None,revision=1,value={"name":"White scene","zone_id":zone["id"],"effect":WHITE,"stop_policy":"restore"}))
            scene=preview.library.snapshot()["scenes"][0]
            state=preview.command(dict(op="scene_start",request_id="scene",scene_id=scene["id"],library_revision=2,devices=["a","b"]))
            self.assertEqual(state["targets"]["a"]["target"]["kelvin"],3500)
        finally: await preview.close()

        class CountingAuthority(Authority):
            def __init__(self):
                super().__init__()
                self.reads=0
            async def read(self,p):
                self.reads+=1
                return await super().read(p)
        auth=CountingAuthority()
        clock=[0.]
        profiles=[ChromaProfile("a","a","white","test","127.0.0.1",1,10001,"yeelight_tcp",None,2700,6500),
                  ChromaProfile("b","b","synthetic","test","127.0.0.1",0,10002)]
        runtime=PhysicalRuntime(profiles,auth,enabled=True,clock=lambda:clock[0],transport_factory=lambda p,c:Adapter(p))
        try:
            start=dict(op="start",request_id="timeline",zone_id="white",devices=["a","b"],effect=timeline(clip(WHITE,fade_in=1)))
            with self.assertRaises(ValueError): await runtime.command(start)
            self.assertEqual(auth.reads,0)
            self.assertEqual(runtime.manager.snapshots(),())
            value={**VALUE,"white_points":[{"goal":3000,"command":[255,100,0]},{"goal":4000,"command":[255,200,100]}]}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=value))
            with self.assertRaises(ValueError):
                await runtime.command({**start,"effect":timeline(clip(WHITE),clip({**WHITE,"kelvin":4500},start=3))})
            self.assertEqual(auth.reads,0)
            state=await runtime.command(start)
            self.assertEqual(state["targets"]["a"]["target"]["brightness"],0.)
            self.assertEqual(state["targets"]["a"]["target"]["kelvin"],3500)
            clock[0]=.5
            runtime.tick()
            await runtime.physical.output.drain()
            self.assertEqual(runtime.state()["targets"]["a"]["target"]["kelvin"],3500)
            self.assertEqual(runtime.state()["targets"]["a"]["target"]["brightness"],.25)
            self.assertNotIn("kelvin",runtime.state()["targets"]["b"]["target"])
            self.assertAlmostEqual(runtime.state()["targets"]["b"]["target"]["green"],(linear_channel(100)+linear_channel(200))/2)
            session=state["sessions"][0]
            auth.simulate_changed_output("a","b")
            await runtime.command(dict(op="stop",session_id=session["id"],revision=session["revision"]))
            self.assertEqual(auth.states,{"a":ORIGINAL,"b":ORIGINAL})
            self.assertCountEqual(auth.writes,[("a",ORIGINAL),("b",ORIGINAL)])
        finally: await runtime.close()

    async def test_live_native_white_updates_keep_lease_and_restore(self):
        auth=Authority()
        profiles=[ChromaProfile("a","a","white","test","127.0.0.1",1,10001,"yeelight_tcp",None,2700,6500),
                  ChromaProfile("b","b","white","test","127.0.0.1",1,10002,"yeelight_tcp",None,3000,5000)]
        runtime=PhysicalRuntime(profiles,auth,enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            state=await runtime.command(dict(op="start",request_id="white",zone_id="white",devices=["a","b"],effect=WHITE,stop_policy="restore"))
            s=state["sessions"][0]
            cmd=dict(op="live_static",session_id=s["id"],revision=s["revision"],color=[1,1,1],brightness=.6,kelvin=4500)
            for bad in ({**cmd,"kelvin":5200},{**cmd,"kelvin":True},{**cmd,"color":[1,0,0]}, {k:v for k,v in cmd.items() if k!="kelvin"}):
                with self.assertRaises((ValueError,RuntimeError)): await runtime.command(bad)
                self.assertEqual(runtime.manager.snapshot(s["id"]).revision,s["revision"])
            result=await runtime.command(cmd)
            current=result["sessions"][0]
            self.assertEqual(current["revision"],s["revision"]+1)
            self.assertEqual(current["generation"],s["generation"]+1)
            for d in ("a","b"):
                self.assertEqual(runtime.manager.owner(d),s["id"])
                self.assertEqual(result["targets"][d]["target"]["kelvin"],4500)
                self.assertEqual(result["targets"][d]["target"]["brightness"],.6)
            with self.assertRaises(StaleRevision): await runtime.command(cmd)
            unchanged=await runtime.command({**cmd,"revision":current["revision"]})
            self.assertEqual(unchanged["sessions"][0]["revision"],current["revision"])
            self.assertEqual(auth.writes,[])
            auth.simulate_changed_output("a","b")
            await runtime.command(dict(op="stop",session_id=s["id"],revision=current["revision"]))
            self.assertEqual(auth.states,{"a":ORIGINAL,"b":ORIGINAL})
            self.assertCountEqual(auth.writes,[("a",ORIGINAL),("b",ORIGINAL)])
        finally: await runtime.close()

    async def test_related_light_commands_reject_before_any_hardware_read(self):
        class NoIO(Authority):
            async def read(self,p):
                raise AssertionError("unexpected state read")
            async def write(self,p,s):
                raise AssertionError("unexpected state write")
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,port) for d,port in (("a",10001),("b",10002))]
        runtime=PhysicalRuntime(profiles,NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            await runtime.command(dict(op="library_save",revision=0,kind="floorplans",id=None,value={
                "name":"Group","width":10,"height":10,"features":[{"id":"a","name":"Primary","kind":"lamp",
                    "points":[[1,1]],"device_id":"a","zone_id":None,"related_device_ids":["b"]}]}))
            raw={"rgb":[255,0,0],"brightness":.5}
            for body in (
                dict(op="start",request_id="bad",zone_id="test",devices=["b"],effect={"kind":"static"}),
                dict(op="manual_off",request_id="manual",device_id="b"),
                dict(op="calibration_start",request_id="compare",reference="a",devices=["a","b"],targets={"a":raw,"b":raw}),
                dict(op="calibration_project",revision=1,devices=["b"],targets={"b":raw})):
                with self.assertRaisesRegex(ValueError,"related light"):
                    await runtime.command(body)
            self.assertEqual(runtime.manager.snapshots(),())
        finally: await runtime.close()


class ComparisonTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_pair_keeps_original_identity_and_restores_only_owned_lamp(self):
        for detached in ("a", "b"):
            with self.subTest(detached=detached):
                auth=Authority()
                profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,port)
                          for d,port in (("a",10001),("b",10002))]
                runtime=PhysicalRuntime(profiles,auth,enabled=True,transport_factory=lambda p,c:Adapter(p))
                try:
                    raw={"rgb":[255,100,0],"brightness":.5}
                    first=(await runtime.command(dict(op="calibration_start",request_id="pair",
                        devices=["a","b"],reference="a",targets={"a":raw,"b":raw})))["sessions"][0]
                    await runtime.physical.output.drain()
                    auth.simulate_changed_output("a","b")
                    result=await runtime.command(dict(op="manual_off",request_id="takeover",device_id=detached))
                    self.assertEqual(result["manual_result"],"confirmed")
                    remaining="b" if detached=="a" else "a"
                    current=next(s for s in result["sessions"] if s["id"]==first["id"])
                    self.assertEqual(current["phase"],"running")
                    self.assertEqual(tuple(current["devices"]),(remaining,))
                    self.assertEqual(tuple(current["detached"]),(detached,))
                    self.assertEqual(current["comparison"]["reference"],"a")
                    self.assertEqual(set(current["comparison"]["targets"]),{remaining})
                    self.assertIsNone(runtime.manager.owner(detached))
                    manual=auth.states[detached]
                    self.assertFalse(manual.power)
                    with self.assertRaises(ValueError):
                        await runtime.command(dict(op="calibration_adjust",session_id=first["id"],
                            revision=current["revision"],targets={"a":raw,"b":raw}))
                    auth.writes.clear()
                    result=await runtime.command(dict(op="stop",session_id=first["id"],revision=current["revision"]))
                    stopped=next(s for s in result["sessions"] if s["id"]==first["id"])
                    self.assertEqual(stopped["phase"],"stopped")
                    self.assertEqual(auth.states[detached],manual)
                    self.assertEqual(auth.states[remaining],ORIGINAL)
                    self.assertEqual(auth.writes,[(remaining,ORIGINAL)])
                finally:
                    await runtime.close()

    async def test_comparison_generation_status_never_claims_optical_confirmation(self):
        class SwitchableAdapter(Adapter):
            def __init__(self,p):
                super().__init__(p)
                self.fail = False
            async def send_frame(self, frame):
                if self.fail:
                    raise OSError("synthetic disconnected transport")
                await super().send_frame(frame)
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,port)
                  for d,port in (("a",10001),("b",10002))]
        runtime=PhysicalRuntime(profiles,Authority(),enabled=True,
                                transport_factory=lambda p,c:SwitchableAdapter(p))
        try:
            raw={"rgb":[255,100,0],"brightness":.5}
            start=dict(op="calibration_start",request_id="compare",devices=["a","b"],
                       reference="a",targets={"a":raw,"b":raw})
            state=await runtime.command(start)
            session=state["sessions"][0]
            self.assertEqual(state["transport_status"],{})
            await runtime.physical.output.drain()
            self.assertEqual({v["outcome"] for v in runtime.state()["transport_status"].values()},
                             {"submitted_unverified"})
            runtime.physical._adapters["b"].transport.fail=True
            adjust=dict(op="calibration_adjust",session_id=session["id"],revision=session["revision"],
                        targets={"a":raw,"b":{"rgb":[220,120,10],"brightness":.4}})
            state=await runtime.command(adjust)
            self.assertEqual(state["transport_status"],{})
            await runtime.physical.output.drain()
            status=runtime.state()["transport_status"]
            self.assertEqual(status["a"]["outcome"],"submitted_unverified")
            self.assertEqual(status["b"]["outcome"],"transport_error")
            self.assertEqual(status["b"]["generation"],state["sessions"][0]["generation"])
            self.assertFalse(runtime.state()["hardware_qualified"])
        finally:
            await runtime.close()


class NativeCtExclusionTests(unittest.IsolatedAsyncioTestCase):
    def test_strict_native_range_and_persistence(self):
        value={**VALUE,"selector":{**BIND,"transport":"yeelight_tcp"},
               "excluded_ct":[{"kelvin_min":3000,"kelvin_max":3200,"brightness_min":20,"brightness_max":30}]}
        c=Correction.decode(value)
        for k, level in ((3000,20),(3200,30),(3100,25)):
            self.assertTrue(c.blocks_ct((k,level)))
        for k, level in ((2999,20),(3201,30),(3100,19),(3100,31),(3100,0)):
            self.assertFalse(c.blocks_ct((k,level)))
        for bad in ({**value,"selector":BIND},
                    {**value,"excluded_ct":value["excluded_ct"]*2},
                    {**value,"excluded_ct":[{**value["excluded_ct"][0],"brightness_min":True}]},
                    {**value,"excluded_ct":[{**value["excluded_ct"][0],"kelvin_max":2999}]}):
            with self.assertRaises(ValueError): Correction.decode(bad)
        with tempfile.TemporaryDirectory() as path:
            lib=ProjectLibrary(path)
            lib.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=value))
            saved=lib.snapshot();lib.close()
            lib=ProjectLibrary(path)
            self.assertEqual(lib.snapshot(),saved);lib.close()

    async def test_native_output_guard_model_union_and_raw_comparison(self):
        binding={**BIND,"transport":"yeelight_tcp"}
        value={**VALUE,"selector":binding,"points":[],"brightness":[], "minimum":0,
               "excluded_ct":[{"kelvin_min":3000,"kelvin_max":3200,"brightness_min":20,"brightness_max":30}]}
        class CtAuthority(Authority):
            async def read(self,p):
                return Observation(p.device_id,p.ha_registry_id,p.model,p.firmware,"ct",
                                   self.states.get(p.device_id,DeviceState(True,LightTarget(1,1,1,.5),4000)))
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",1,port,"yeelight_tcp",None,2700,6500)
                  for d,port in (("a",10001),("b",10002))]
        clock=[0.]
        runtime=PhysicalRuntime(profiles,CtAuthority(),enabled=True,clock=lambda:clock[0],
                                transport_factory=lambda p,c:Adapter(p))
        try:
            save=dict(op="library_save",kind="calibrations",id=None,revision=0,value=value)
            with self.assertRaisesRegex(ValueError,"capability"):
                await runtime.command({**save,"value":{**value,"excluded_ct":[{**value["excluded_ct"][0],"kelvin_min":2000}]}})
            await runtime.command(save)
            await runtime.command({**save,"revision":1,"value":{**value,"selector":{**binding,"device_id":"a"},"excluded_ct":[]}})
            raw={"kelvin":3100,"brightness":.25}
            for body in (dict(op="calibration_project",revision=2,devices=["a"],targets={"a":raw}),
                         dict(op="calibration_start",request_id="unsafe",reference="a",devices=["a","b"],targets={"a":raw,"b":raw})):
                with self.assertRaisesRegex(ValueError,"excluded"):
                    await runtime.command(body)
            self.assertEqual(runtime.manager.snapshots(),())
            unsafe=dict(op="start",request_id="show",zone_id="show",devices=["a"],
                        effect={**WHITE,"kelvin":3100,"brightness":.25})
            with self.assertRaisesRegex(ValueError,"effect compatibility blocked"):
                await runtime.command(unsafe)
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(runtime.physical._adapters["a"].transport.frames,[])
            # Deliberately disable admission only in this synthetic regression:
            # the original per-frame safety guard must still independently work.
            runtime.physical.effect_preflight=None
            state=await runtime.command(unsafe)
            runtime.physical.effect_preflight=runtime.require_effect_compatibility
            await runtime.physical.output.drain()
            self.assertEqual(runtime.physical._adapters["a"].transport.frames,[])
            self.assertEqual(runtime.state()["transport_status"]["a"]["outcome"],"safety_blocked")
            self.assertEqual(runtime.state()["transport_metrics"]["a"]["safety_blocked"],1)
            self.assertEqual(runtime.manager.owner("a"),state["sessions"][0]["id"])
            self.assertTrue(runtime.output_allowed("a",KelvinTarget(1,1,1,.31,3100)))
            self.assertTrue(runtime.output_allowed("a",KelvinTarget(1,1,1,0,3100)))
            # No ownership change for a known-unsafe manual state.
            with self.assertRaisesRegex(ValueError,"excluded"):
                await runtime.physical.manual_set("a",DeviceState(True,LightTarget(1,1,1,.25),3100))
            self.assertEqual(runtime.manager.owner("a"),state["sessions"][0]["id"])
            end=await runtime.command(dict(op="stop",session_id=state["sessions"][0]["id"],revision=state["sessions"][0]["revision"]))
            self.assertEqual(end["sessions"][0]["phase"],"stopped")
            safe={"kelvin":3300,"brightness":.25}
            compared=await runtime.command(dict(op="calibration_start",request_id="safe-compare",reference="a",devices=["a","b"],targets={"a":safe,"b":safe}))
            active=next(s for s in compared["sessions"] if s["phase"]=="running")
            model=runtime.library.data["calibrations"][0]
            changed={**value,"excluded_ct":[{**value["excluded_ct"][0],"kelvin_max":3400}]}
            edit={**save,"id":model["id"],"revision":2,"value":changed}
            with self.assertRaisesRegex(ValueError,"stop comparisons"):
                await runtime.command(edit)
            with self.assertRaisesRegex(ValueError,"stop comparisons"):
                await runtime.command(dict(op="library_delete",kind="calibrations",id=model["id"],revision=2,value=None))
            self.assertEqual(runtime.library.data["revision"],2)
            await runtime.command(dict(op="stop",session_id=active["id"],revision=active["revision"]))
            await runtime.command(edit)
            self.assertEqual(runtime.library.data["revision"],3)
            self.assertFalse(runtime.output_allowed("a",KelvinTarget(1,1,1,.25,3300)))
        finally: await runtime.close()


class CalibrationDraftTests(unittest.IsolatedAsyncioTestCase):
    async def test_inactive_checkpoint_migration_persistence_and_cas(self):
        import json
        from pathlib import Path
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("draft may not read lamp")
            async def write(self,p,s): raise AssertionError("draft may not write lamp")
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,port)
                  for d,port in (("a",10001),("b",10002))]
        runtime=PhysicalRuntime(profiles,NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        with tempfile.TemporaryDirectory() as path:
            try:
                legacy={"schema_version":1,"revision":0,"zones":[],"scenes":[],"floorplans":[],"calibrations":[]}
                Path(path,"library-v1.json").write_text(json.dumps(legacy))
                runtime.library.close()
                runtime.library=ProjectLibrary(path)
                self.assertEqual(runtime.library.snapshot()["calibration_drafts"],[])
                profile={**VALUE,"selector":{**BIND,"device_id":"b"}}
                raw={"rgb":[255,100,0],"brightness":.5}
                value=dict(name=profile["name"],reference="a",device="b",reference_binding=BIND,
                           profile=profile,targets={"a":raw,"b":raw},source=None)
                body=dict(op="library_save",kind="calibration_drafts",id=None,revision=0,value=value)
                state=await runtime.command(body)
                draft=state["library"]["calibration_drafts"][0]
                self.assertEqual(state["library"]["calibrations"],[])
                self.assertEqual(runtime.manager.snapshots(),())
                self.assertIsNone(runtime.correction("b"))
                with self.assertRaises(StaleRevision): await runtime.command(body)
                for bad in ({**value,"reference_binding":{**BIND,"firmware":"wrong"}},
                            {**value,"device":"a"}, {**value,"source":{"id":"not-uuid","revision":1}}):
                    with self.assertRaises(ValueError):
                        await runtime.command({**body,"revision":1,"value":bad})
                with self.assertRaises(ValueError): await runtime.command({**body,"revision":1})
                await runtime.command({**body,"id":draft["id"],"revision":1})
                snapshot=runtime.library.snapshot();runtime.library.close()
                runtime.library=ProjectLibrary(path)
                self.assertEqual(runtime.library.snapshot(),snapshot)
                self.assertIsNone(runtime.correction("b"))
                # Explicit activation is independent of the stored draft.
                await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=2,value=profile))
                self.assertIsNotNone(runtime.correction("b"))
                active=runtime.library.data["calibrations"][0]
                bad={**value,"source":{"id":active["id"],"revision":active["revision"]},
                     "profile":{**profile,"selector":BIND}}
                with self.assertRaisesRegex(ValueError,"source selector"):
                    await runtime.command({**body,"id":draft["id"],"revision":3,"value":bad})
                await runtime.command(dict(op="library_delete",kind="calibration_drafts",id=draft["id"],revision=3,value=None))
                self.assertEqual(runtime.library.snapshot()["calibration_drafts"],[])
                self.assertIsNotNone(runtime.correction("b"))
            finally: await runtime.close()


class FullSceneProjectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_scene_report_is_read_only_and_blocks_unresolved_white(self):
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("scene proposal may not read lamp")
            async def write(self,p,s): raise AssertionError("scene proposal may not write lamp")
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,port)
                  for d,port in (("a",10001),("b",10002),("c",10003))]
        runtime=PhysicalRuntime(profiles,NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            profile={**VALUE,"selector":{**BIND,"device_id":"a"}}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=profile))
            body=dict(op="calibration_scene_project",revision=1,devices=["a","b","c"],
                      targets={"a":{"rgb":[255,100,0],"brightness":.5},
                               "b":{"kelvin":3000,"brightness":.5},"c":{"state":"off"}})
            report=(await runtime.command(body))["scene_projection"]
            self.assertFalse(report["complete"])
            self.assertEqual(report["targets"]["a"]["ha"]["rgb_color"],[220,120,10])
            self.assertEqual(report["targets"]["a"]["profile"]["scope"],"device")
            self.assertEqual(report["targets"]["b"]["status"],"blocked")
            self.assertEqual(report["targets"]["c"]["ha"],{"state":"off"})
            self.assertEqual(runtime.manager.snapshots(),())
            with self.assertRaises(StaleRevision): await runtime.command({**body,"revision":0})
            with self.assertRaises(ValueError): await runtime.command({**body,"targets":{**body["targets"],"c":{"state":"off","brightness":.2}}})
            white={**VALUE,"selector":{**BIND,"device_id":"b"},
                   "white_points":[{"goal":3000,"command":[255,100,0]}]}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=1,value=white))
            report=(await runtime.command({**body,"revision":2}))["scene_projection"]
            self.assertTrue(report["complete"])
            self.assertEqual(report["targets"]["b"]["ha"]["rgb_color"],[255,100,0])
            self.assertEqual(runtime.manager.snapshots(),())
        finally: await runtime.close()


class CalibrationCoverageTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_binding_coverage_and_no_probe(self):
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("coverage may not read lamp")
            async def write(self,p,s): raise AssertionError("coverage may not write lamp")
        profiles=[ChromaProfile(d,d,"synthetic",fw,"127.0.0.1",0,port)
                  for d,fw,port in (("a","test",10001),("b","test",10002),("c","other",10003))]
        runtime=PhysicalRuntime(profiles,NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            self.assertEqual(runtime.state()["calibration_coverage"]["devices"]["a"]["profile"],None)
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=VALUE))
            individual={**VALUE,"selector":{**BIND,"device_id":"a"},"points":[]}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=1,value=individual))
            cover=runtime.state()["calibration_coverage"]
            self.assertEqual(cover["revision"],2)
            self.assertEqual(cover["devices"]["a"]["profile"]["scope"],"device")
            self.assertEqual(cover["devices"]["a"]["rgb_anchors"],0)
            self.assertEqual(len(cover["devices"]["a"]["missing_rgb_goals"]),6)
            self.assertEqual(cover["devices"]["a"]["missing_brightness_pct"],[25,75])
            self.assertEqual(cover["devices"]["b"]["profile"]["scope"],"model")
            self.assertIsNone(cover["devices"]["c"]["profile"])
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(cover["unmatched_profiles"],[])
        finally: await runtime.close()


class SceneComparisonTests(unittest.IsolatedAsyncioTestCase):
    async def test_original_and_corrected_share_lease_and_restore(self):
        authority=Authority()
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,port)
                  for d,port in (("a",10001),("b",10002),("c",10003))]
        runtime=PhysicalRuntime(profiles,authority,enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            profile={**VALUE,"selector":{**BIND,"device_id":"a"}}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=profile))
            raw={"rgb":[255,100,0],"brightness":.5}
            start=dict(op="calibration_scene_start",revision=1,request_id="ab",devices=["a","b"],targets={"a":raw,"b":raw})
            with self.assertRaises(ValueError):
                await runtime.command({**start,"targets":{"a":raw,"b":{"kelvin":3000,"brightness":.5}}})
            self.assertEqual(runtime.manager.snapshots(),())
            first=(await runtime.command(start))["sessions"][0]
            self.assertEqual(first["comparison"]["variant"],"A")
            self.assertEqual(first["comparison"]["targets"]["a"]["brightness"],.5)
            self.assertIsNone(runtime.manager.owner("c"))
            self.assertEqual((await runtime.command(start))["sessions"][0]["id"],first["id"])
            switch=dict(op="calibration_scene_switch",session_id=first["id"],revision=first["revision"],variant="B")
            second=(await runtime.command(switch))["sessions"][0]
            self.assertEqual(second["comparison"]["variant"],"B")
            self.assertEqual(second["comparison"]["targets"]["a"]["brightness"],.4)
            self.assertEqual(second["comparison"]["targets"]["b"]["brightness"],.5)
            self.assertGreater(second["generation"],first["generation"])
            with self.assertRaises(StaleRevision): await runtime.command(switch)
            with self.assertRaises(ValueError):
                await runtime.command(dict(op="calibration_adjust",session_id=first["id"],revision=second["revision"],targets=start["targets"]))
            with self.assertRaises(ValueError):
                await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=1,value=VALUE))
            detached=(await runtime.command(dict(op="detach",session_id=first["id"],revision=second["revision"],device_id="b")))["sessions"][0]
            self.assertIsNone(runtime.manager.owner("b"))
            restored=(await runtime.command(dict(op="calibration_scene_switch",session_id=first["id"],revision=detached["revision"],variant="A")))["sessions"][0]
            self.assertEqual(set(restored["comparison"]["targets"]),{"a"})
            self.assertIsNone(runtime.manager.owner("b"))
            authority.simulate_changed_output("a","b")
            stopped=(await runtime.command(dict(op="stop",session_id=first["id"],revision=restored["revision"])))["sessions"][0]
            self.assertEqual(stopped["phase"],"stopped")
            self.assertEqual(authority.states,{"a":ORIGINAL,"b":CHANGED})
            self.assertEqual(authority.writes,[("a",ORIGINAL)])
        finally: await runtime.close()


class ExplicitOffComparisonTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_lease_preserves_off_hidden_state(self):
        from dataclasses import replace
        class PowerAuthority(Authority):
            def __init__(self):
                super().__init__()
                self.off_calls=[]
            async def power_off(self,p,original):
                self.off_calls.append(p.device_id)
                if self.states.get(p.device_id,ORIGINAL)!=original: return False
                self.states[p.device_id]=replace(original,power=False)
                return True
        authority=PowerAuthority()
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,port)
                  for d,port in (("a",10001),("b",10002))]
        runtime=PhysicalRuntime(profiles,authority,enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            start=dict(op="calibration_scene_start",revision=0,request_id="mixed",devices=["a","b"],
                       targets={"a":{"rgb":[255,100,0],"brightness":.5},"b":{"state":"off"}})
            first=(await runtime.command(start))["sessions"][0]
            await runtime.physical.output.drain()
            self.assertEqual(authority.off_calls,["b"])
            self.assertEqual(authority.states["b"],replace(ORIGINAL,power=False))
            self.assertEqual(runtime.physical._adapters["b"].transport.frames,[])
            self.assertEqual(first["comparison"]["targets"]["b"]["power_off"],True)
            second=(await runtime.command(dict(op="calibration_scene_switch",session_id=first["id"],revision=first["revision"],variant="B")))["sessions"][0]
            await runtime.physical.output.drain()
            self.assertEqual(authority.off_calls,["b"])
            await runtime.command(dict(op="stop",session_id=first["id"],revision=second["revision"]))
            self.assertEqual(authority.states["b"],ORIGINAL)
        finally: await runtime.close()


class SavedSceneReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_content_fingerprint_covers_model_and_individual_profiles_before_io(self):
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("unexpected device read")
            async def write(self,p,s): raise AssertionError("unexpected device write")
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,port)
                  for d,port in (("a",10001),("b",10002),("c",10003))]
        rt=PhysicalRuntime(profiles,NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            def save(kind,value,id=None):
                rt.library.command(dict(op="library_save",kind=kind,id=id,
                    revision=rt.library.data["revision"],value=value))
                return rt.library.snapshot()[kind][-1]
            zone=save("zones",{"name":"zone","devices":["a","b"]})
            value={"name":"sample","zone_id":zone["id"],"stop_policy":"restore",
                   "effect":{"kind":"static","period_seconds":4,"color":[1,0,0],"brightness":.5,"width":.25}}
            scene=save("scenes",value)
            model=save("calibrations",VALUE)
            save("calibrations",{**VALUE,"name":"individual","selector":{**BIND,"device_id":"a"}})
            async def report():
                return (await rt.command(dict(op="scene_review",scene_id=scene["id"],
                    library_revision=rt.library.data["revision"],devices=["a","b"],elapsed=0.)))["saved_scene_review"]
            initial=(await report())["content_fingerprint"]
            save("calibrations",{**VALUE,"name":"unrelated","selector":{**BIND,"device_id":"c"}})
            self.assertEqual((await report())["content_fingerprint"],initial)
            save("calibrations",{**VALUE,"minimum":.09},model["id"])
            self.assertNotEqual((await report())["content_fingerprint"],initial)
            body=dict(op="scene_start",request_id="stale",scene_id=scene["id"],devices=["a","b"],
                      library_revision=rt.library.data["revision"],expected_content_fingerprint=initial)
            with self.assertRaises(StaleRevision):
                await rt.command(body)
            for invalid in ("not-a-hash",True):
                with self.assertRaises(ValueError):
                    await rt.command({**body,"expected_content_fingerprint":invalid})
            self.assertEqual(rt.scene_launches.requests,{})
            self.assertEqual(rt.manager.snapshots(),())
            self.assertFalse(rt.physical._reserved)
        finally: await rt.close()

    async def test_saved_path_sample_reuses_renderer_no_admission_and_stale_fence(self):
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("review must not read hardware")
            async def write(self,p,s): raise AssertionError("review must not write hardware")
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,port)
                  for d,port in (("a",10001),("b",10002))]
        runtime=PhysicalRuntime(profiles,NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            def save(kind,value):
                runtime.library.command(dict(op="library_save",kind=kind,id=None,
                    revision=runtime.library.data["revision"],value=value))
                return runtime.library.snapshot()[kind][-1]
            zone=save("zones",{"name":"zone","devices":["a","b"]})
            scene=save("scenes",{"name":"sample","zone_id":zone["id"],"stop_policy":"restore",
                     "effect":{"kind":"scanner","period_seconds":4,"color":[1,0,0],"brightness":.5,"width":.25}})
            def feature(id,kind,points,device=None,zone_id=None):
                return dict(id=id,kind=kind,name=id,points=points,device_id=device,zone_id=zone_id)
            floor=save("floorplans",{"name":"floor","width":10,"height":5,"features":[
                feature("a","lamp",[[0,0]],"a"),feature("b","lamp",[[1,0]],"b"),
                feature("path","effect_path",[[0,0],[10,0]],zone_id=zone["id"])]})
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=3,value=VALUE))
            body=dict(op="scene_review",scene_id=scene["id"],library_revision=4,devices=["a","b"],
                      floorplan_id=floor["id"],path_id="path",elapsed=0.)
            report=(await runtime.command(body))["saved_scene_review"]
            self.assertEqual(report["targets"]["b"]["position"],.1)
            nominal=decode_effect(scene["effect"]).render(0.,.1,None,"b")
            from dataclasses import asdict
            self.assertEqual(report["targets"]["b"]["nominal"],asdict(nominal))
            self.assertEqual(report["targets"]["b"]["corrected"],asdict(runtime.calibrate("b",nominal,allow_dim=True)))
            self.assertEqual(report["targets"]["b"]["profile"]["scope"],"model")
            self.assertTrue(report["sample_clear"])
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(runtime.scene_launches.requests,{})
            with self.assertRaises(StaleRevision): await runtime.command({**body,"library_revision":3})
            with self.assertRaises(StaleRevision): await runtime.command({**body,"devices":["b","a"]})
            with self.assertRaises(ValueError): await runtime.command({**body,"path_id":"missing"})
            with self.assertRaises(ValueError): await runtime.command({**body,"elapsed":float("nan")})
            white=save("scenes",{"name":"unresolved","zone_id":zone["id"],"stop_policy":"restore",
                     "effect":{"kind":"white","period_seconds":4,"color":[1,1,1],"brightness":.5,"width":.25,"kelvin":3000}})
            blocked=(await runtime.command({**body,"scene_id":white["id"],"library_revision":5}))["saved_scene_review"]
            self.assertFalse(blocked["sample_clear"])
            self.assertEqual(blocked["targets"]["a"]["status"],"blocked")
            self.assertEqual(runtime.manager.snapshots(),())
        finally: await runtime.close()


class WholeEffectCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_short_clip_and_all_live_gains_checked_without_samples_or_io(self):
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("admission must reject before I/O")
            async def write(self,p,s): raise AssertionError("no write")
        profile=ChromaProfile("a","a","synthetic","test","127.0.0.1",1,10001,"yeelight_tcp",None,2700,6500)
        runtime=PhysicalRuntime([profile],NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            binding={**BIND,"transport":"yeelight_tcp"}
            value={**VALUE,"selector":binding,"points":[],"brightness":[{"goal":.5,"command":.4}],"minimum":0,
                "white_points":[{"goal":3000,"command":3100},{"goal":4000,"command":4300}],
                "excluded_ct":[{"kelvin_min":3700,"kelvin_max":3700,"brightness_min":20,"brightness_max":30}]}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=value))
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=1,
                value={**value,"selector":{**binding,"device_id":"a"},"excluded_ct":[]}))
            clip={"start":9000.,"duration":.001,"layer":{"effect":{**WHITE,"brightness":1.},"opacity":.9,"blend":"over"},
                  "fade_in":.0005,"fade_out":.0005,"keyframes":[{"time":0.,"value":.8,"curve":"smooth"},{"time":.001,"value":.2,"curve":"hold"}]}
            effect={"kind":"timeline","period_seconds":4,"color":[1,0,0],"width":.25,"brightness":1.,
                    "tracks":[{"name":"short","clips":[clip]}],"loop":True}
            decoded=decode_effect(effect)
            self.assertEqual(decoded.render(0.,0.,None,"a").brightness,0)
            report=runtime.effect_compatibility(decoded,["a"])
            self.assertFalse(report["clear"])
            self.assertTrue(report["covers_all_elapsed"])
            self.assertFalse(report["hardware_qualified"])
            span=report["devices"]["a"]["ranges"][0]
            self.assertEqual(span["native_kelvin"],3700)
            self.assertEqual(span["excluded_pct"],list(range(20,31)))
            self.assertEqual(span["start"],9000.)
            with self.assertRaisesRegex(ValueError,"effect compatibility blocked"):
                await runtime.command(dict(op="start",request_id="short",zone_id="zone",devices=["a"],effect=effect))
            self.assertEqual(runtime.manager.snapshots(),())
            # Exact native range disjoint from recorded exclusion.
            safe=decode_effect({**WHITE,"kelvin":3000})
            self.assertTrue(runtime.effect_compatibility(safe,["a"])["clear"])
            # Positive floor skips the recorded unsafe interval for every live gain.
            row=runtime.library.data["calibrations"][1]
            await runtime.command(dict(op="library_save",kind="calibrations",id=row["id"],revision=2,
                value={**value,"selector":row["selector"],"excluded_ct":[],"minimum":.4}))
            self.assertTrue(runtime.effect_compatibility(decoded,["a"])["clear"])
            self.assertEqual(runtime.effect_compatibility(decoded,["missing"])["devices"]["missing"]["status"],"incompatible")
        finally: await runtime.close()

    async def test_fixed_white_rgb_audio_bound_and_zero(self):
        profile=ChromaProfile("a","a","synthetic","test","127.0.0.1",1,10001,"yeelight_tcp",3500,3500,3500)
        runtime=PhysicalRuntime([profile],Authority(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            value={**VALUE,"selector":{**BIND,"transport":"yeelight_tcp"},"points":[],"brightness":[],"minimum":0,
                "excluded_ct":[{"kelvin_min":3500,"kelvin_max":3500,"brightness_min":10,"brightness_max":20}]}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=value))
            audio=decode_effect({"kind":"audio_spectrum","audio_source":"synthetic","brightness":.8})
            self.assertFalse(runtime.effect_compatibility(audio,["a"])["clear"])
            self.assertTrue(runtime.effect_compatibility(decode_effect({"kind":"pulse","brightness":0}),["a"])["clear"])
        finally: await runtime.close()


class ExplicitHsSceneTests(unittest.IsolatedAsyncioTestCase):
    def test_hs_normalization_and_strict_bounds(self):
        from engine.lightcadence_engine.calibration import scene_raw_target
        for hue,sat,rgb8 in ((0,100,[255,0,0]),(360,100,[255,0,0]),(120,100,[0,255,0]),
                             (240,100,[0,0,255]),(210,0,[255,255,255]),(60,50,[255,255,128])):
            self.assertEqual(scene_raw_target({"hs":[hue,sat],"brightness":.4}),
                LightTarget(*(linear_channel(c) for c in rgb8),.4))
        for bad in ([True,20],[-1,20],[361,20],[0,-1],[0,101],[float("nan"),50],
                    [0,float("inf")],[0],["90",50]):
            with self.assertRaises(ValueError):
                scene_raw_target({"hs":bad,"brightness":.4})
        with self.assertRaises(ValueError):
            scene_raw_target({"hs":[0,100],"rgb":[255,0,0],"brightness":.4})

    async def test_native_scene_hs_uses_existing_correction_and_comparison(self):
        from engine.lightcadence_engine.calibration import scene_raw_target
        profile=ChromaProfile("a","a","synthetic","test","127.0.0.1",0,10001)
        authority=Authority()
        runtime=PhysicalRuntime([profile],authority,enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            raw={"hs":[120,100],"brightness":.5}
            correction={**VALUE,"points":[{"goal":[0,255,0],"command":[10,220,20]}]}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=correction))
            body=dict(op="calibration_scene_project",revision=1,devices=["a"],targets={"a":raw})
            review=(await runtime.command(body))["scene_projection"]
            self.assertTrue(review["complete"])
            self.assertEqual(review["targets"]["a"]["ha"]["rgb_color"],[10,220,20])
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(authority.states,{})
            state=await runtime.command({**body,"op":"calibration_scene_start","request_id":"hs"})
            session=state["sessions"][0]
            self.assertEqual(runtime.manager.comparison_state(session["id"])["targets"]["a"],scene_raw_target(raw))
            await runtime.physical.output.drain()
            authority.simulate_changed_output("a")
            await runtime.command(dict(op="stop",session_id=session["id"],revision=session["revision"]))
            self.assertEqual(authority.states["a"],ORIGINAL)
            self.assertEqual(authority.writes,[("a",ORIGINAL)])
        finally: await runtime.close()


class PhysicalSceneDraftReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_mapped_and_unmapped_rows_use_original_native_projection(self):
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("draft review must not read hardware")
            async def write(self,p,s): raise AssertionError("draft review must not write hardware")
        from copy import deepcopy
        p=ChromaProfile("a","a","synthetic","test","127.0.0.1",0,10001)
        runtime=PhysicalRuntime([p],NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            targets={"one":{"state":"on","color_mode":"hs","hs_color":[120,100],"brightness":128},
                     "two":{"state":"off"},"three":None}
            value={"name":"Draft","source_schema":"lightcadence-handoff.v1",
                   "devices":[{"key":k,"entity_id":"light."+k,"related_entity_ids":[],"source_registry_id":None,
                               "binding":{"id":"a","entity_id":"light.one"} if k=="one" else None} for k in targets],
                   "scenes":[{"key":"s","name":"Scene","original":deepcopy(targets),"targets":targets}]}
            body=dict(op="scene_draft_review",revision=0,value=value,scene_key="s")
            review=(await runtime.command(body))["scene_draft_review"]
            self.assertEqual(review["targets"]["one"]["status"],"projected")
            self.assertEqual(review["targets"]["two"]["status"],"unresolved")
            self.assertEqual(review["targets"]["three"]["status"],"unchanged")
            self.assertFalse(review["complete"] or review["comparison_ready"])
            self.assertEqual([review["targets"][k]["ab_status"] for k in targets],["ready","unresolved","unchanged"])
            self.assertEqual(review["targets"]["one"]["ha"]["rgb_color"],[0,255,0])
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(runtime.library.data["scene_drafts"],[])
            value["scenes"][0]["targets"]["two"]=None
            review=(await runtime.command(body))["scene_draft_review"]
            self.assertTrue(review["complete"])
            self.assertFalse(review["comparison_ready"])
            self.assertIn("unchanged",review["targets"]["two"]["ab_reason"])
            value["scenes"][0]["original"]["two"]=None
            review=(await runtime.command(body))["scene_draft_review"]
            self.assertTrue(review["comparison_ready"])
            # Original raw Kelvin cannot be replayed as a native Chroma target,
            # although the edited RGB proposal itself remains valid.
            value["scenes"][0]["original"]["one"]={"state":"on","color_mode":"color_temp","color_temp_kelvin":3000,"brightness":128}
            review=(await runtime.command(body))["scene_draft_review"]
            self.assertTrue(review["complete"])
            self.assertFalse(review["comparison_ready"])
            self.assertTrue(review["targets"]["one"]["ab_reason"].startswith("A:"))
            # OFF is distinct from unchanged and needs the real power-only path.
            value["scenes"][0]["original"]["one"]={"state":"off"}
            review=(await runtime.command(body))["scene_draft_review"]
            self.assertFalse(review["comparison_ready"])
            self.assertIn("power-only",review["targets"]["one"]["ab_reason"])
            value["scenes"][0]["original"]["one"]={"state":"on","color_mode":"hs","hs_color":[120,100],"brightness":128}
            value["scenes"][0]["targets"]["one"]={"state":"on","color_mode":"color_temp","color_temp_kelvin":3000,"brightness":128}
            review=(await runtime.command(body))["scene_draft_review"]
            self.assertFalse(review["complete"] or review["comparison_ready"])
            self.assertTrue(review["targets"]["one"]["ab_reason"].startswith("B:"))
            # The edited nominal Kelvin can be projected through a recorded RGB
            # anchor; do not require the RGB-only lamp to accept raw Kelvin B.
            correction={**VALUE,"white_points":[{"goal":3000,"command":[255,160,50]}]}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=correction))
            review=(await runtime.command({**body,"revision":1}))["scene_draft_review"]
            self.assertTrue(review["complete"] and review["comparison_ready"])
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(runtime.library.data["scene_drafts"],[])
        finally: await runtime.close()

class UnsavedEffectReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_late_short_white_clip_and_revision_fence_without_io(self):
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("template review must not read hardware")
            async def write(self,p,s): raise AssertionError("template review must not write hardware")
        from copy import deepcopy
        p=ChromaProfile("a","a","synthetic","test","127.0.0.1",1.,10001,
                        transport="yeelight_tcp",ct_min_kelvin=2700,ct_max_kelvin=6500)
        runtime=PhysicalRuntime([p],NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            leaf=dict(kind="white",period_seconds=4,brightness=.8,color=[1,1,1],width=.25,kelvin=3200)
            clip=dict(start=99.,duration=.01,fade_in=0.,fade_out=0.,
                      layer=dict(effect=leaf,opacity=1.,blend="over"),keyframes=[])
            effect=dict(kind="timeline",period_seconds=4,brightness=1.,color=[1,1,1],width=.25,
                        tracks=[dict(name="Synthetic",devices=["a"],clips=[clip])],loop=False)
            body=dict(op="effect_template_review",revision=0,devices=["a"],effect=effect)
            review=(await runtime.command(body))["effect_template_review"]
            self.assertTrue(review["valid"] and review["compatibility"]["clear"])
            self.assertAlmostEqual(review["duration_seconds"],99.01)
            self.assertTrue(review["compatibility"]["covers_all_elapsed"])
            profile=dict(name="Synthetic exclusion",selector={**runtime.device_bindings["a"],"device_id":"a"},
                         points=[],brightness=[],minimum=0.,excluded_ct=[
                         dict(kelvin_min=3200,kelvin_max=3200,brightness_min=50,brightness_max=60)])
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=profile))
            with self.assertRaises(StaleRevision): await runtime.command(body)
            blocked=(await runtime.command({**body,"revision":1}))["effect_template_review"]
            self.assertTrue(blocked["valid"])
            self.assertFalse(blocked["compatibility"]["clear"])
            self.assertEqual(blocked["compatibility"]["devices"]["a"]["ranges"][0]["start"],99.)
            overlap=deepcopy(effect)
            overlap["tracks"][0]["clips"].append(deepcopy(clip))
            invalid=(await runtime.command({**body,"revision":1,"effect":overlap}))["effect_template_review"]
            self.assertFalse(invalid["valid"])
            self.assertIn("exclusive",invalid["reason"])
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(runtime.library.data["scenes"],[])
            self.assertFalse(runtime.physical._reserved)
        finally: await runtime.close()


class DraftABAdmissionTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_review_gate_edited_goal_and_restore(self):
        from copy import deepcopy
        class CountAuthority(Authority):
            def __init__(self):
                super().__init__()
                self.reads=0
            async def read(self,p):
                self.reads+=1
                return await super().read(p)
        authority=CountAuthority()
        p=ChromaProfile("a","a","synthetic","test","127.0.0.1",0,10001)
        runtime=PhysicalRuntime([p],authority,enabled=True,transport_factory=lambda p,c:Adapter(p))
        original={"state":"on","color_mode":"rgb","rgb_color":[255,0,0],"brightness":128}
        edited={"state":"on","color_mode":"rgb","rgb_color":[255,100,0],"brightness":128}
        value={"name":"Draft","source_schema":"lightcadence-handoff.v1",
               "devices":[{"key":"one","entity_id":"light.one","related_entity_ids":[],"source_registry_id":None,
                           "binding":{"id":"a","entity_id":"light.one"}}],
               "scenes":[{"key":"s","name":"Scene","original":{"one":original},"targets":{"one":edited}}]}
        try:
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=VALUE))
            review_body=dict(op="scene_draft_review",revision=1,value=value,scene_key="s")
            review=(await runtime.command(review_body))["scene_draft_review"]
            self.assertTrue(review["comparison_ready"])
            start={**review_body,"op":"scene_draft_ab_start","request_id":"draft-ab",
                   "fingerprint":review["fingerprint"],"include_off":False}
            bad=deepcopy(value);bad["scenes"][0]["targets"]["one"]["brightness"]=129
            with self.assertRaises(StaleRevision):
                await runtime.command({**start,"value":bad})
            with self.assertRaises(StaleRevision):
                await runtime.command({**start,"revision":0})
            with self.assertRaises(ValueError):
                await runtime.command({**start,"include_off":True})
            self.assertEqual(authority.reads,0)
            self.assertEqual(runtime.manager.snapshots(),())
            state=await runtime.command(start)
            session=state["sessions"][0]
            self.assertEqual(session["comparison"]["variant"],"A")
            from engine.lightcadence_engine.scene_drafts import raw_state
            from engine.lightcadence_engine.calibration import scene_raw_target
            from dataclasses import asdict
            self.assertEqual(session["comparison"]["targets"]["a"],asdict(scene_raw_target(raw_state(original))))
            reads=authority.reads
            replay=await runtime.command(start)
            self.assertEqual(replay["sessions"][0]["id"],session["id"])
            self.assertEqual(authority.reads,reads)
            switched=await runtime.command(dict(op="calibration_scene_switch",session_id=session["id"],revision=session["revision"],variant="B"))
            s=switched["sessions"][0]
            self.assertEqual(s["comparison"]["variant"],"B")
            self.assertEqual(s["comparison"]["targets"]["a"],asdict(runtime.calibrate("a",scene_raw_target(raw_state(edited)))))
            stopped=await runtime.command(dict(op="stop",session_id=s["id"],revision=s["revision"]))
            self.assertEqual(stopped["sessions"][0]["phase"],"stopped")
            self.assertEqual(authority.states.get("a",ORIGINAL),ORIGINAL)
            self.assertEqual(runtime.library.data["scene_drafts"],[])
        finally:
            await runtime.close()

    async def test_different_power_sides_never_admitted(self):
        class PowerAuthority(Authority):
            async def read(self,p):
                raise AssertionError("invalid comparison must not read")
            async def power_off(self,p,original):
                raise AssertionError("invalid comparison must not write")
        p=ChromaProfile("a","a","synthetic","test","127.0.0.1",0,10001)
        runtime=PhysicalRuntime([p],PowerAuthority(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        value={"name":"Draft","source_schema":"lightcadence-handoff.v1",
               "devices":[{"key":"one","entity_id":"light.one","related_entity_ids":[],"source_registry_id":None,
                           "binding":{"id":"a","entity_id":"light.one"}}],
               "scenes":[{"key":"s","name":"Scene","original":{"one":{"state":"off"}},
                          "targets":{"one":{"state":"on","color_mode":"rgb","rgb_color":[255,0,0],"brightness":128}}}]}
        try:
            body=dict(op="scene_draft_review",revision=0,value=value,scene_key="s")
            report=(await runtime.command(body))["scene_draft_review"]
            self.assertFalse(report["comparison_ready"])
            self.assertIn("ON and OFF",report["targets"]["one"]["ab_reason"])
            with self.assertRaises(ValueError):
                await runtime.command({**body,"op":"scene_draft_ab_start","fingerprint":report["fingerprint"],"request_id":"bad","include_off":True})
            self.assertEqual(runtime.manager.snapshots(),())
        finally:
            await runtime.close()


class AuthoredNativeProposalTests(unittest.IsolatedAsyncioTestCase):
    async def test_calibrated_export_is_complete_and_inactive(self):
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("proposal read hardware")
            async def write(self,p,s): raise AssertionError("proposal wrote hardware")
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",0,10001+i) for i,d in enumerate(("a","b"))]
        runtime=PhysicalRuntime(profiles,NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            draft=(await runtime.command(dict(op="scene_draft_create",revision=0,name="New",bindings=[
                {"id":d,"entity_id":"light."+d} for d in ("a","b","c")])))["prepared_scene_draft"]
            scene=draft["scenes"][0]
            scene["targets"]["light-1"]={"state":"on","color_mode":"rgb","rgb_color":[255,100,0],"brightness":128}
            scene["targets"]["light-2"]={"state":"off"}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=VALUE))
            body=dict(op="scene_draft_review",revision=1,value=draft,scene_key="scene")
            report=(await runtime.command(body))["scene_draft_review"]
            self.assertEqual(report["nominal_entities"]["light.a"]["rgb_color"],[255,100,0])
            self.assertEqual(report["native_entities"]["light.a"],report["targets"]["light-1"]["ha"])
            self.assertNotEqual(report["native_entities"]["light.a"]["rgb_color"],[255,100,0])
            self.assertEqual(report["native_entities"]["light.b"],{"state":"off"})
            self.assertNotIn("light.c",report["native_entities"])
            self.assertFalse(report["comparison_ready"])
            with self.assertRaises(ValueError):
                await runtime.command({**body,"op":"scene_draft_ab_start","fingerprint":report["fingerprint"],"request_id":"blocked","include_off":True})
            scene["targets"]["light-3"]={"state":"off"}
            report=(await runtime.command(body))["scene_draft_review"]
            self.assertIsNone(report["native_entities"])
            self.assertIn("light.c",report["nominal_entities"])
            draft["devices"][2]["binding"]=None
            report=(await runtime.command(body))["scene_draft_review"]
            self.assertIsNone(report["nominal_entities"])
            self.assertIsNone(report["native_entities"])
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(runtime.library.data["scene_drafts"],[])
        finally:
            await runtime.close()


class PublishedMixedSceneTests(unittest.IsolatedAsyncioTestCase):
    async def test_published_fixed_scene_ordinary_lease_off_restore_and_unchanged(self):
        from dataclasses import replace
        from engine.lightcadence_engine.scene_drafts import raw_state
        from engine.lightcadence_engine.calibration import scene_raw_target
        class CountAuthority(Authority):
            def __init__(self):
                super().__init__();self.reads=[];self.off_calls=[]
            async def read(self,p):
                self.reads.append(p.device_id)
                return await super().read(p)
            async def power_off(self,p,original):
                self.off_calls.append(p.device_id)
                self.states[p.device_id]=replace(original,power=False)
                return True
        authority=CountAuthority()
        profiles=[ChromaProfile(d,d,"synthetic","test","127.0.0.1",1 if d=="b" else 0,10001+i,
                  **({"transport":"yeelight_tcp","ct_min_kelvin":1700,"ct_max_kelvin":6500} if d=="b" else {}))
                  for i,d in enumerate(("a","b","c","d"))]
        runtime=PhysicalRuntime(profiles,authority,enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=0,value=VALUE))
            draft=(await runtime.command(dict(op="scene_draft_create",revision=1,name="Fixed",bindings=[
                {"id":d,"entity_id":"light."+d} for d in ("a","b","c","d")])) )["prepared_scene_draft"]
            goals=draft["scenes"][0]["targets"]
            goals["light-1"]={"state":"on","color_mode":"rgb","rgb_color":[255,100,0],"brightness":128}
            goals["light-2"]={"state":"on","color_mode":"color_temp","color_temp_kelvin":3000,"brightness":128}
            goals["light-3"]={"state":"off"}
            await runtime.command(dict(op="library_save",kind="scene_drafts",id=None,revision=1,value=draft))
            saved=runtime.library.data["scene_drafts"][0]
            review_body=dict(op="scene_draft_review",revision=2,value=draft,scene_key="scene")
            review=(await runtime.command(review_body))["scene_draft_review"]
            self.assertTrue(review["publish_ready"],review["publish_reason"])
            pub={**review_body,"op":"scene_draft_publish","draft_id":saved["id"],
                 "draft_revision":saved["revision"],"fingerprint":review["fingerprint"]}
            with self.assertRaises(StaleRevision):
                await runtime.command({**pub,"draft_revision":99})
            out=await runtime.command(pub)
            sid=out["published_scene_id"]
            self.assertEqual(authority.reads,[])
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(runtime.library.data["zones"][0]["devices"],["a","b","c"])
            scene=runtime.library.data["scenes"][0]
            self.assertIsNone(scene["effect"]["mixed_targets"]["d"])
            with self.assertRaises(StaleRevision):
                await runtime.command(pub)
            start=dict(op="scene_start",request_id="fixed-play",scene_id=sid,library_revision=3,devices=["a","b","c"])
            with self.assertRaises(StaleRevision):
                await runtime.command({**start,"devices":["a","b","c","d"]})
            self.assertEqual(authority.reads,[])
            first=(await runtime.command(start))["sessions"][0]
            await runtime.physical.output.drain()
            self.assertEqual(first["scene_origin"]["scene_id"],sid)
            self.assertNotIn("comparison",first)
            self.assertNotIn("mix",first)
            self.assertEqual(authority.off_calls,["c"])
            self.assertNotIn("d",authority.reads)
            self.assertIsNone(runtime.manager.owner("d"))
            self.assertEqual(runtime.physical._adapters["c"].transport.frames,[])
            self.assertEqual(runtime.physical._adapters["a"].transport.frames[-1].target,
                             runtime.calibrate("a",scene_raw_target(raw_state(goals["light-1"])),allow_dim=True))
            self.assertIsInstance(runtime.physical._adapters["b"].transport.frames[-1].target,KelvinTarget)
            again=(await runtime.command(start))["sessions"][0]
            self.assertEqual(again["id"],first["id"])
            await runtime.physical.output.drain()
            self.assertEqual(authority.off_calls,["c"])
            runtime_authority=runtime.manager.snapshot(first["id"])
            await runtime.command(dict(op="stop",session_id=first["id"],revision=runtime_authority.revision))
            self.assertEqual(authority.states["c"],ORIGINAL)
            self.assertNotIn("d",authority.reads)
            self.assertEqual(runtime.manager.snapshots()[0].phase.value,"stopped")
        finally:
            await runtime.close()


    async def test_rgb_only_tuya_white_projection_requires_explicit_anchors(self):
        class NoIO(Authority):
            async def read(self,p): raise AssertionError("inactive review must not read hardware")
            async def write(self,p,s): raise AssertionError("inactive review must not write hardware")
        profile=ChromaProfile("t","t","synthetic_tuya","test","127.0.0.1",1,10001,"tuya_v35")
        runtime=PhysicalRuntime([profile],NoIO(),enabled=True,transport_factory=lambda p,c:Adapter(p))
        try:
            draft=(await runtime.command(dict(op="scene_draft_create",revision=0,name="Tuya white",bindings=[
                {"id":"t","entity_id":"light.t"}])))["prepared_scene_draft"]
            draft["scenes"][0]["targets"]["light-1"]={"state":"on","color_mode":"color_temp","color_temp_kelvin":3000,"brightness":128}
            await runtime.command(dict(op="library_save",kind="scene_drafts",id=None,revision=0,value=draft))
            saved=runtime.library.data["scene_drafts"][0]
            body=dict(op="scene_draft_review",revision=1,value=draft,scene_key="scene")
            blocked=(await runtime.command(body))["scene_draft_review"]
            self.assertFalse(blocked["publish_ready"])
            self.assertIn("white anchors",blocked["publish_reason"])
            pub=dict(op="scene_draft_publish",revision=1,value=draft,scene_key="scene",draft_id=saved["id"],
                     draft_revision=saved["revision"],fingerprint=blocked["fingerprint"])
            with self.assertRaises(ValueError):
                await runtime.command(pub)
            self.assertEqual(runtime.library.data["scenes"],[])
            # Synthetic fixture only: these are not measured device calibration values.
            value={**VALUE,"selector":runtime.device_bindings["t"],"white_points":[
                {"goal":2700,"command":[255,100,10]},{"goal":3500,"command":[255,200,100]}]}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,revision=1,value=value))
            ready=(await runtime.command({**body,"revision":2}))["scene_draft_review"]
            self.assertTrue(ready["publish_ready"],ready["publish_reason"])
            target=ready["targets"]["light-1"]
            self.assertIn("native_hsv",target["native"])
            self.assertNotIn("kelvin",target["corrected"])
            self.assertEqual(target["nominal"]["kelvin"],3000)
            with self.assertRaises(StaleRevision):
                await runtime.command({**pub,"revision":2})
            result=await runtime.command({**pub,"revision":2,"fingerprint":ready["fingerprint"]})
            scene=result["library"]["scenes"][0]
            self.assertEqual(scene["effect"]["mixed_targets"]["t"]["kelvin"],3000)
            self.assertEqual(runtime.manager.snapshots(),())
        finally:
            await runtime.close()



class RenderHistoryScalingTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_preview_and_physical_ticks_ignore_stopped_history(self):
        from unittest.mock import patch
        from engine.lightcadence_engine.sessions import _Session, Phase, StopPolicy
        profile=ChromaProfile("live","live","synthetic","test","127.0.0.1",0,10001)
        original_snapshot=_Session.snapshot
        for physical in (False,True):
            for count in (0,32,128,512):
                runtime=(PhysicalRuntime([profile],Authority(),enabled=True,clock=lambda:100.,
                                         transport_factory=lambda p,c:Adapter(p))
                         if physical else PreviewRuntime(lambda:100.))
                with self.subTest(runtime=type(runtime).__name__,history=count):
                    try:
                        manager=runtime.manager
                        effect=Effect(EffectKind.STATIC)
                        archive=[]
                        for n in range(count):
                            session=manager.start(f"history-{n}","history",{"live":ORIGINAL},
                                                  effect,StopPolicy.HOLD)
                            manager.begin_stop(session.id,session.revision)
                            archive.append(manager.finish_stop(session.id,manager.snapshot(session.id).revision))
                        live=(await runtime.physical.start("live","live",["live"],effect,StopPolicy.HOLD)
                              if physical else manager.start("live","live",{"live":ORIGINAL},effect,StopPolicy.HOLD))
                        visits=[]
                        def counted(session):
                            visits.append((session.id,session.phase))
                            return original_snapshot(session)
                        with patch.object(_Session,"snapshot",new=counted):
                            runtime.tick()
                        if physical:
                            await runtime.physical.output.drain()
                        self.assertEqual(visits,[(live.id,Phase.RUNNING)])
                        self.assertEqual(runtime.targets["live"]["session_id"],live.id)
                        manager.begin_stop(live.id,live.revision)
                        self.assertEqual(manager.running_ids(),())
                        # STOPPING owns the lamp until completed, never renders.
                        self.assertEqual(manager.owner("live"),live.id)
                        visits.clear()
                        with patch.object(_Session,"snapshot",new=counted):
                            runtime.tick()
                        self.assertEqual(visits,[])
                        self.assertEqual(runtime.targets,{})
                        revision=manager.snapshot(live.id).revision
                        stopped=(await runtime.physical.stop(live.id,revision) if physical
                                 else manager.finish_stop(live.id,revision))
                        self.assertEqual(stopped.phase,Phase.STOPPED)
                        self.assertIsNone(manager.owner("live"))
                        if archive:
                            replay=manager.start("history-0","history",{"live":ORIGINAL},
                                                 effect,StopPolicy.HOLD)
                            self.assertEqual(replay,archive[0])
                            self.assertEqual(manager.snapshot(archive[-1].id),archive[-1])
                        self.assertEqual(len(runtime.state()["sessions"]),count+1)
                        print(f"RENDER_HISTORY {type(runtime).__name__} archived={count} live_snapshots=1 idle_snapshots=0")
                    finally:
                        await runtime.close()
