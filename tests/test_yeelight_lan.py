"""Actual original LAN state port and candidate composition, loopback peers only."""
import asyncio
import json
import unittest

from engine.lightcadence_engine.enrollment import ChromaProfile
from engine.lightcadence_engine.yeelight_lan import (
    LanBinding, LanStateError, YeelightLanStatePort, compose_lan_candidate,
    _decode, YeelightTcpOutput, NativeCommandBudget, NativeQuotaError, LocalQuotaDeferred,
)


class Discovery(asyncio.DatagramProtocol):
    def __init__(self, fixture):
        self.fixture = fixture

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        f = self.fixture
        f.probes.append(data)
        headers = ["HTTP/1.1 200 OK", f"id: {f.lan_id}", f"model: {f.model}",
                   "fw_ver: 1", f"Location: yeelight://127.0.0.1:{f.tcp_port}",
                   "support: get_prop set_scene set_power set_ct_abx"]
        if f.duplicate:
            headers.append("ID: 0xdead")
        reply = ("\r\n".join(headers) + "\r\n\r\n").encode()
        if f.foreign_reply:
            f.foreign.sendto(reply, addr)
        if not f.foreign_only:
            (f.alternate if f.alternate_reply else self.transport).sendto(reply, addr)


class LanTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.lan_id = "0x1234"
        self.model = "synthetic"
        self.hue = "214"
        self.saturation = "73"
        self.wrong_hsv_readback = False
        self.duplicate = False
        self.alternate_reply = False
        self.foreign_reply = False
        self.foreign_only = False
        self.probes = []
        self.commands = []
        self.properties = ["on", "60", "16711680", "1", "0", "0"]
        self.wrong_id = False
        self.reject = False
        self.native_quota = False
        self.apply = True
        self.drop_write_ack = False
        self.connections = 0
        self.handlers = set()
        self.tcp = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.tcp_port = self.tcp.sockets[0].getsockname()[1]
        loop = asyncio.get_running_loop()
        self.discovery, _ = await loop.create_datagram_endpoint(
            lambda: Discovery(self), local_addr=("127.0.0.1", 0))
        self.alternate, _ = await loop.create_datagram_endpoint(
            asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0))
        self.foreign, _ = await loop.create_datagram_endpoint(
            asyncio.DatagramProtocol, local_addr=("127.0.0.2", 0))
        self.chroma, _ = await loop.create_datagram_endpoint(
            lambda: ChromaPeer(self), local_addr=("127.0.0.1", 0))
        self.chroma_messages = []
        self.profile = ChromaProfile("test", "ha-test", "synthetic", "1",
                                     "127.0.0.1", .02,
                                     self.chroma.get_extra_info("sockname")[1])
        self.binding = LanBinding(self.profile, "0x1234", self.tcp_port,
                                  self.discovery.get_extra_info("sockname")[1])
        self.port = YeelightLanStatePort([self.binding], timeout=.5)

    async def asyncTearDown(self):
        self.discovery.close()
        self.alternate.close()
        self.foreign.close()
        self.chroma.close()
        self.tcp.close()
        await self.tcp.wait_closed()
        if self.handlers:
            await asyncio.gather(*tuple(self.handlers), return_exceptions=True)

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.handlers.add(task)
        self.connections += 1
        try:
            while line := await reader.readline():
                obj = json.loads(line)
                method = obj["method"]
                self.commands.append((method, obj["params"]))
                # Deliberately interleave unsolicited props with the actual response.
                writer.write(b'{"method":"props","params":{"power":"off"}}\r\n')
                rid = obj["id"] + int(self.wrong_id)
                if self.native_quota:
                    response = {"id": rid, "error": {"code": -1, "message": "client quota exceeded"}}
                elif method == "get_prop":
                    values = self.properties.copy()
                    dual=["power","bright","rgb","ct","color_mode","flowing","music_on"]
                    if obj["params"] in (dual,dual+["hue","sat"]):
                        power, bright, color, mode, flowing, music = values
                        values = [power, bright, color if mode == "1" else "",
                                  color if mode == "2" else "", mode, flowing, music]
                        if obj["params"][-2:]==["hue","sat"]:
                            values += [self.hue,self.saturation] if mode=="3" else ["",""]
                    response = {"id": rid, "result": values}
                elif self.reject:
                    response = {"id": rid, "error": {"code": -1}}
                else:
                    if self.apply:
                        if method == "set_scene":
                            if obj["params"][0]=="hsv":
                                _,hue,sat,bright=obj["params"]
                                self.hue=str((hue+1)%360 if self.wrong_hsv_readback else hue)
                                self.saturation=str(sat)
                                self.properties[:4]=["on",str(bright),"","3"]
                            else:
                                kind, color, bright = obj["params"]
                                self.properties[:4] = ["on", str(bright), str(color), "2" if kind == "ct" else "1"]
                        elif method == "set_power":
                            self.properties[0] = obj["params"][0]
                    response = {"id": rid, "result": ["ok"]}
                    if self.drop_write_ack:
                        # Simulate lost ACK after physical state mutation.
                        await writer.drain()
                        continue
                writer.write(json.dumps(response).encode() + b"\r\n")
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            self.handlers.discard(task)

    def tcp_binding(self):
        p = ChromaProfile("tcp-test", "tcp-ha-test", "synthetic", "1", "127.0.0.1",
                          1.0, self.tcp_port, "yeelight_tcp")
        return LanBinding(p, self.lan_id, self.tcp_port,
                          self.discovery.get_extra_info("sockname")[1])

    def ct_binding(self):
        p = ChromaProfile("white", "ha-white", "synthetic", "1", "127.0.0.1",
                          1., self.tcp_port, "yeelight_tcp", 4000, 2700, 6500)
        return LanBinding(p, self.lan_id, self.tcp_port,
                          self.discovery.get_extra_info("sockname")[1])

    def dual_binding(self):
        p = ChromaProfile("dual", "ha-dual", "synthetic", "1", "127.0.0.1",
                          1., self.tcp_port, "yeelight_tcp", None, 2700, 6500)
        return LanBinding(p, self.lan_id, self.tcp_port,
                          self.discovery.get_extra_info("sockname")[1])

    def color4_binding(self):
        from dataclasses import replace
        self.model="color4"
        return replace(self.binding,profile=replace(self.profile,model="color4",
                                                   ct_min_kelvin=1700,ct_max_kelvin=6500))

    async def test_native_lost_ack_verified_by_readback_in_same_stop(self):
        runtime=compose_lan_candidate([self.binding],enabled=True,timeout=.5)
        try:
            body={"op":"start","request_id":"lostack","zone_id":"zone",
                  "devices":["test"],"effect":{"kind":"static","color":[0,1,0]}}
            start=(await runtime.command(body))["sessions"][0]
            self.properties[2]="255"
            self.drop_write_ack=True
            before=len(self.commands)
            end=await runtime.command({"op":"stop","session_id":start["id"],"revision":start["revision"]})
            self.assertEqual(end["sessions"][0]["phase"],"stopped")
            self.assertEqual(self.properties[2],"16711680")
            writes=[m for m,_ in self.commands[before:] if m!="get_prop"]
            self.assertEqual(writes,["set_scene"])
        finally:await runtime.close()

    async def test_color4_hsv_original_exact_mode_and_power_restore(self):
        from tempfile import TemporaryDirectory
        from engine.lightcadence_engine.recovery import RecoveryJournal
        from engine.lightcadence_engine.yeelight_lan import _decode_hsv,_state_parameters
        binding=self.color4_binding()
        for power,hue,sat in (("on",214,73),("off",359,0)):
            self.properties=[power,"60","","3","0","0"]
            self.hue,self.saturation=str(hue),str(sat)
            with TemporaryDirectory() as directory:
                journal=RecoveryJournal(directory,{"test":"synthetic-bound-color4"})
                runtime=compose_lan_candidate([binding],enabled=True,timeout=.5,journal=journal)
                try:
                    original=_decode_hsv(power,60,hue,sat)
                    before=len(self.commands)
                    check=await runtime.command({"op":"admission_review","devices":["test"]})
                    self.assertEqual(check["admission_review"]["devices"],[
                        {"device_id":"test","phase":"state_read","reason":"snapshot_readable",
                         "power":power=="on","mode":"hsv"}])
                    self.assertEqual(len(self.commands),before+1)
                    self.assertEqual(self.commands[-1][1][-2:],["hue","sat"])
                    start=await runtime.command({"op":"start","request_id":"hsv",
                         "zone_id":"zone","devices":["test"],
                         "effect":{"kind":"static","color":[1,1,1],"brightness":.6}})
                    await runtime.physical.output.drain()
                    self.assertEqual(journal.records["test"]["original"]["native_hsv"],original.native_hsv)
                    self.assertEqual(RecoveryJournal.read_records(journal.path)["test"]["original"]["native_hsv"],original.native_hsv)
                    # Simulate the output changing the lamp's native mode.
                    self.properties=["on","60","16777215","1","0","0"]
                    sid=start["sessions"][0]
                    before=len(self.commands)
                    stopped=await runtime.command({"op":"stop","session_id":sid["id"],"revision":sid["revision"]})
                    self.assertEqual(stopped["sessions"][0]["phase"],"stopped")
                    commands=self.commands[before:]
                    expected=[("set_scene",["hsv",hue,sat,60])]
                    if power=="off":
                        expected.append(("set_power",["off","sudden",0]))
                    self.assertEqual([x for x in commands if x[0]!="get_prop"],expected)
                    self.assertLessEqual(len(commands),5)
                    self.assertEqual((self.properties[0],self.properties[3],self.hue,self.saturation),
                                     (power,"3",str(hue),str(sat)))
                    self.assertEqual(journal.records,{})
                    self.assertEqual(_state_parameters(original,binding.profile),["hsv",hue,sat,60])
                finally:
                    await runtime.close()

    async def test_color4_hsv_wrong_native_hue_does_not_confirm_white_restore(self):
        binding=self.color4_binding()
        self.properties=["on","60","","3","0","0"]
        self.hue,self.saturation="359","0"
        runtime=compose_lan_candidate([binding],enabled=True,timeout=.5)
        try:
            result=await runtime.command({"op":"start","request_id":"hsv","zone_id":"zone",
                         "devices":["test"],"effect":{"kind":"static","color":[1,1,1],"brightness":.6}})
            await runtime.physical.output.drain()
            self.properties=["on","60","16777215","1","0","0"]
            self.wrong_hsv_readback=True
            sid=result["sessions"][0]
            pending=await runtime.command({"op":"stop","session_id":sid["id"],"revision":sid["revision"]})
            self.assertEqual(pending["sessions"][0]["phase"],"stopping")
            self.assertEqual(runtime.manager.owner("test"),sid["id"])
            self.assertEqual(self.hue,"0")
            self.wrong_hsv_readback=False
            # The device now reports a DIFFERENT native state than it did
            # before the write; even explicitly retrying may not overwrite it.
            checked=await runtime.command({"op":"stop","session_id":sid["id"],"revision":pending["sessions"][0]["revision"]})
            self.assertEqual(checked["sessions"][0]["phase"],"stopping")
            self.assertEqual(self.hue,"0")
            # An independently restored state can now be checked without write.
            self.hue="359"
            stopped=await runtime.command({"op":"stop","session_id":sid["id"],"revision":checked["sessions"][0]["revision"]})
            self.assertEqual(stopped["sessions"][0]["phase"],"stopped")
        finally:
            await runtime.close()

    async def test_color4_invalid_hsv_and_external_mode_never_acquire(self):
        binding=self.color4_binding()
        runtime=compose_lan_candidate([binding],enabled=True,timeout=.5)
        try:
            for h,sat,flow,music,reason in (
                ("360","73","0","0","native_hsv_invalid"),
                ("214","101","0","0","native_hsv_invalid"),
                ("","73","0","0","native_hsv_invalid"),
                ("214","73","1","0","external_flow_active"),
                ("214","73","0","1","external_music_active")):
                self.properties=["off","60","","3",flow,music]
                self.hue,self.saturation=h,sat
                before=len(self.commands)
                with self.assertRaises(LanStateError) as caught:
                    await runtime.command({"op":"start","request_id":"bad","zone_id":"zone",
                         "devices":["test"],"effect":{"kind":"static","color":[1,0,0]}})
                self.assertEqual(caught.exception.admission_details.failures,
                    ({"device_id":"test","phase":"state_read","reason":reason},))
                self.assertEqual(len(self.commands),before+1)
                self.assertEqual(runtime.manager.snapshots(),())
                self.assertEqual(self.chroma_messages,[])
        finally:
            await runtime.close()

    async def test_dual_mode_rgb_show_restores_native_ct_and_off(self):
        from engine.lightcadence_engine.sessions import DeviceState
        from engine.lightcadence_engine.effects import LightTarget
        for power in ("on", "off"):
            self.properties = [power, "60", "3000", "2", "0", "0"]
            runtime = compose_lan_candidate([self.dual_binding()], enabled=True, timeout=.5)
            try:
                start = await runtime.command({"op": "start", "request_id": "dual", "zone_id": "zone",
                    "devices": ["dual"], "effect": {"kind": "static", "color": [0,0,1], "brightness": .8}})
                await runtime.physical.output.drain()
                self.assertEqual(self.properties[:4], ["on", "80", "255", "1"])
                session = start["sessions"][0]
                end = await runtime.command({"op": "stop", "session_id": session["id"],
                                             "revision": session["revision"]})
                self.assertEqual(end["sessions"][0]["phase"], "stopped")
                self.assertEqual(self.properties[:4], [power, "60", "3000", "2"])
                self.assertIsNone(runtime.manager.owner("dual"))
                self.assertEqual(await runtime.physical.manual_set("dual",
                    DeviceState(True, LightTarget(0,1,0,.5))), "confirmed")
                self.assertEqual(self.properties[:4], ["on", "50", "65280", "1"])
                self.assertEqual(await runtime.physical.manual_set("dual",
                    DeviceState(True, LightTarget(1,1,1,.4), 3500)), "confirmed")
                self.assertEqual(self.properties[:4], ["on", "40", "3500", "2"])
                # Ordinary panel controls use these exact API operations,
                # not an RGB-only synthetic browser response. Verify a
                # native CT -> RGB -> off -> on -> CT sequence on the same
                # enrolled dual-mode TCP profile and native loopback peer.
                common={"device_id":"dual"} # HTTP boundary verifies and removes instance_id
                for request,op,attrs,expected in (
                    ("ui-rgb","manual_set",{"state":{"power":True,"rgb":[0,0,255],"brightness_pct":40}},["on","40","255","1"]),
                    ("ui-off","manual_off",{},["off","40","255","1"]),
                    ("ui-on","manual_on",{},["on","40","255","1"]),
                    ("ui-white","manual_set",{"state":{"power":True,"kelvin":2700,"brightness_pct":35}},["on","35","2700","2"]),
                    ("ui-dim-white","manual_brightness",{"brightness_pct":27},["on","27","2700","2"])):
                    payload={**common,"request_id":request,"op":op,**attrs}
                    result=await runtime.command(payload)
                    self.assertEqual(result["manual_result"],"confirmed")
                    self.assertEqual(self.properties[:4],expected)
                    before=len(self.commands)
                    self.assertEqual((await runtime.command(payload))["manual_result"],"confirmed")
                    self.assertEqual(len(self.commands),before)
                self.assertIsNone(runtime.manager.owner("dual"))
            finally:
                await runtime.close()

    async def test_mode_diagnostics_do_not_write_or_acquire(self):
        runtime = compose_lan_candidate([self.dual_binding()], enabled=True, timeout=.5)
        command = {"op":"start","request_id":"mode","zone_id":"zone",
                   "devices":["dual"],"effect":{"kind":"static","color":[0,0,1]}}
        cases = [
            ("3","0","0","native_hsv_unsupported"),
            ("1","1","0","external_flow_active"),
            ("2","0","1","external_music_active"),
            ("3","1","1","external_flow_and_music_active"),
            ("1","","0","invalid_native_mode_flags"),
            ("unexpected","0","0","unknown_native_color_mode"),
        ]
        try:
            for mode,flow,music,reason in cases:
                self.properties = ["off","60","3000",mode,flow,music]
                before = len(self.commands)
                with self.assertRaises(LanStateError) as caught:
                    await runtime.command(command)
                self.assertEqual(caught.exception.admission_details.failures,
                    ({"device_id":"dual","phase":"state_read","reason":reason},))
                self.assertEqual(len(self.commands),before+1)
                self.assertEqual(self.commands[-1][0],"get_prop")
                self.assertEqual(runtime.manager.snapshots(),())
                self.assertIsNone(runtime.manager.owner("dual"))
                self.assertEqual(self.chroma_messages,[])
        finally:
            await runtime.close()

    async def test_dual_mode_invalid_state_and_unconfirmed_restore(self):
        runtime = compose_lan_candidate([self.dual_binding()], enabled=True, timeout=.5)
        command = {"op": "start", "request_id": "dual", "zone_id": "zone",
                   "devices": ["dual"], "effect": {"kind": "static", "color": [0,0,1]}}
        try:
            for color, mode, flowing in [("2000", "2", "0"), ("", "2", "0"),
                                         ("120", "3", "0"), ("3000", "2", "1")]:
                self.properties = ["on", "60", color, mode, flowing, "0"]
                with self.assertRaises(LanStateError):
                    await runtime.command(command)
                self.assertEqual(runtime.manager.snapshots(), ())
            self.assertTrue(all(m == "get_prop" for m, _ in self.commands))
            self.properties = ["on", "60", "3000", "2", "0", "0"]
            start = await runtime.command(command)
            await runtime.physical.output.drain()
            s = start["sessions"][0]
            self.apply = False
            stop = {"op": "stop", "session_id": s["id"], "revision": s["revision"]}
            pending = await runtime.command(stop)
            self.assertEqual(pending["sessions"][0]["phase"], "stopping")
            self.assertEqual(runtime.manager.owner("dual"), s["id"])
            self.apply = True
            checked = await runtime.command({**stop, "revision": pending["sessions"][0]["revision"]})
            self.assertEqual(checked["sessions"][0]["phase"],"stopping")
            done = await runtime.command({**stop, "revision": checked["sessions"][0]["revision"],
                    "retry_devices":["dual"],"confirm_restore_retry":True})
            self.assertEqual(done["sessions"][0]["phase"], "stopped")
            self.assertEqual(self.properties[:4], ["on", "60", "3000", "2"])
        finally:
            await runtime.close()

    async def test_explicit_kelvin_frame_uses_native_tcp_and_range(self):
        from types import SimpleNamespace
        from engine.lightcadence_engine.effects import KelvinTarget
        binding = self.dual_binding()
        authority = YeelightLanStatePort([binding], timeout=.5)
        adapter = YeelightTcpOutput(binding.profile, authority, lambda: 0.)
        try:
            await adapter.acquire()
            with self.assertRaises(LanStateError):
                await adapter.send_frame(SimpleNamespace(device_id="dual", target=KelvinTarget(1,1,1,.5,2000)))
            await adapter.send_frame(SimpleNamespace(device_id="dual", target=KelvinTarget(1,1,1,.5,3500)))
            self.assertEqual(self.properties[:4], ["on","50","3500","2"])
            self.assertIn(("set_scene", ["ct",3500,50]), self.commands)
        finally: adapter.close()

    async def test_white_output_and_exact_ct_restore(self):
        self.properties = ["on", "60", "3000", "2", "0", "0"]
        runtime = compose_lan_candidate([self.ct_binding()], enabled=True, timeout=.5)
        try:
            result = await runtime.command({"op": "start", "request_id": "white", "zone_id": "zone",
                "devices": ["white"], "effect": {"kind": "static", "color": [1,1,1], "brightness": .8}})
            await runtime.physical.output.drain()
            self.assertEqual(self.properties[:4], ["on", "80", "4000", "2"])
            self.assertEqual(self.chroma_messages, [])
            self.assertIn(("set_scene", ["ct", 4000, 80]), self.commands)
            session = result["sessions"][0]
            end = await runtime.command({"op": "stop", "session_id": session["id"],
                                         "revision": session["revision"]})
            self.assertEqual(end["sessions"][0]["phase"], "stopped")
            self.assertEqual(self.properties[:4], ["on", "60", "3000", "2"])
            self.assertIsNone(runtime.manager.owner("white"))
        finally:
            await runtime.close()

    async def test_ct_admission_and_manual_validation_before_detach(self):
        from engine.lightcadence_engine.sessions import SessionError, DeviceState
        from engine.lightcadence_engine.effects import LightTarget
        runtime = compose_lan_candidate([self.ct_binding()], enabled=True, timeout=.5)
        command = {"op": "start", "request_id": "white", "zone_id": "zone",
                   "devices": ["white"], "effect": {"kind": "static", "color": [1,1,1]}}
        try:
            self.properties = ["on", "60", "2000", "2", "0", "0"]
            with self.assertRaises(LanStateError):
                await runtime.command(command)
            self.assertEqual(runtime.manager.snapshots(), ())
            self.properties[2] = "3000"
            result = await runtime.command(command)
            await runtime.physical.output.drain()
            owner = result["sessions"][0]["id"]
            before = len(self.commands)
            for invalid in (DeviceState(True, LightTarget(1,0,0,.5)),
                            DeviceState(True, LightTarget(1,1,1,.5), 2000)):
                with self.assertRaises(SessionError):
                    await runtime.physical.manual_set("white", invalid)
            self.assertEqual(runtime.manager.owner("white"), owner)
            self.assertEqual(len(self.commands), before)
            self.assertEqual(await runtime.physical.manual_set("white",
                DeviceState(True, LightTarget(1,1,1,.5), 3500)), "confirmed")
            self.assertIsNone(runtime.manager.owner("white"))
            self.assertEqual(self.properties[:4], ["on", "50", "3500", "2"])
            self.assertEqual(await runtime.physical.manual_off("white"), "confirmed")
            self.assertEqual(self.properties[:4], ["off", "50", "3500", "2"])
        finally:
            await runtime.close()

    async def test_ct_recovery_journal_and_legacy_rgb(self):
        import tempfile
        from engine.lightcadence_engine.recovery import RecoveryJournal
        from engine.lightcadence_engine.sessions import DeviceState, StopPolicy
        from engine.lightcadence_engine.effects import LightTarget
        with tempfile.TemporaryDirectory() as directory:
            keys = {"white": "ct", "rgb": "rgb"}
            states = {"white": DeviceState(True, LightTarget(1,1,1,.6), 3000),
                      "rgb": _decode("off", 40, 255)}
            journal = RecoveryJournal(directory, keys)
            journal.add(states, StopPolicy.RESTORE)
            journal.close()
            journal = RecoveryJournal(directory, keys)
            try:
                snapshot = {r["device_id"]: r for r in journal.snapshot()}
                self.assertEqual(snapshot["white"]["original"]["kelvin"], 3000)
                self.assertNotIn("kelvin", snapshot["rgb"]["original"])
                for device, state in states.items():
                    self.assertEqual(journal.prepare_recovery(device, snapshot[device]["record_id"]), state)
            finally:
                journal.close()

    async def test_mixed_tuya_and_real_loopback_yeelight(self):
        from test_tuya_lan import binding, SdkPeer
        from engine.lightcadence_engine.tuya_lan import compose_mixed_candidate
        peer = SdkPeer()
        original = dict(peer.dps)
        runtime = compose_mixed_candidate([self.tcp_binding()], [binding()],
                                          enabled=True, timeout=.5, factory=peer)
        try:
            state = await runtime.command({"op": "start", "request_id": "mixed", "zone_id": "mixed",
                "devices": ["tcp-test", "tuya"], "effect": {"kind": "static", "color": [0,1,0]}})
            await runtime.physical.output.drain()
            self.assertEqual(self.properties[2], "65280")
            self.assertEqual(peer.dps["24"][:8], "007803e8")
            session = state["sessions"][0]
            # A manually detached Tuya device stays independent at mixed stop.
            self.assertEqual(await runtime.physical.manual_off("tuya"), "confirmed")
            self.assertIsNone(runtime.manager.owner("tuya"))
            current = runtime.manager.snapshot(session["id"])
            result = await runtime.command({"op": "stop", "session_id": session["id"], "revision": current.revision})
            self.assertEqual(result["sessions"][0]["phase"], "stopped")
            self.assertEqual(self.properties[2], "16711680")
            self.assertFalse(peer.dps["20"])
            self.assertNotEqual(peer.dps, original)
            before=(len(self.commands),len(self.probes),self.connections)
            result=await runtime.command({"op":"manual_set","device_id":"tcp-test",
                "request_id":"mixed-manual","state":{"power":True,"rgb":[0,0,255],"brightness_pct":40}})
            self.assertEqual(result["manual_result"],"confirmed")
            self.assertEqual([m for m,_ in self.commands[before[0]:]],["get_prop","set_scene","get_prop"])
            self.assertEqual((len(self.probes)-before[1],self.connections-before[2]),(2,2))
            self.assertFalse(peer.dps["20"])
        finally:
            await runtime.close()

    async def test_normal_tcp_original_runtime_restore_and_no_udp(self):
        runtime = compose_lan_candidate([self.tcp_binding()], enabled=True, timeout=.5)
        try:
            result = await runtime.command({"op": "start", "request_id": "tcp", "zone_id": "zone",
                "devices": ["tcp-test"], "effect": {"kind": "static", "color": [0,0,1], "brightness": .8}})
            await runtime.physical.output.drain()
            self.assertEqual(self.properties[2], "255")
            self.assertEqual(self.chroma_messages, [])
            self.assertEqual(runtime.state()["device_transports"]["tcp-test"]["kind"], "yeelight_tcp")
            self.assertEqual(self.connections, 2)  # snapshot and persistent output
            session = result["sessions"][0]
            end = await runtime.command({"op": "stop", "session_id": session["id"],
                                         "revision": session["revision"]})
            self.assertEqual(end["sessions"][0]["phase"], "stopped")
            self.assertEqual(self.properties[2], "16711680")
            self.assertIsNone(runtime.manager.owner("tcp-test"))
        finally:
            await runtime.close()

    async def test_tcp_failure_does_not_reconnect_or_replay(self):
        binding = self.tcp_binding()
        authority = YeelightLanStatePort([binding], timeout=.5)
        adapter = YeelightTcpOutput(binding.profile, authority, lambda: 0.)
        from types import SimpleNamespace
        from engine.lightcadence_engine.effects import LightTarget
        frame = SimpleNamespace(device_id="tcp-test", target=LightTarget(0,0,1,.8))
        try:
            await adapter.acquire()
            self.reject = True
            with self.assertRaises(LanStateError):
                await adapter.send_frame(frame)
            self.reject = False
            with self.assertRaises(LanStateError):
                await adapter.send_frame(frame)
            self.assertEqual(self.connections, 1)
            self.assertEqual([m for m, _ in self.commands], ["set_scene"])
        finally:
            adapter.close()

    async def test_maintenance_hold_original_http_and_zero_device_traffic(self):
        import tempfile
        from aiohttp import ClientSession
        from aiohttp.test_utils import TestServer
        from engine.lightcadence_engine.recovery import RecoveryJournal
        from engine.lightcadence_engine.server import create_app
        token="synthetic_only_"+"x"*32
        with tempfile.TemporaryDirectory() as directory:
            journal=RecoveryJournal(directory,{"test":"binding"})
            runtime=compose_lan_candidate([self.binding],enabled=True,timeout=.5,journal=journal)
            async with TestServer(create_app(token,runtime)) as server, ClientSession() as client:
                async def post(payload,authorized=True):
                    async with client.post(server.make_url("/v1/physical"),
                        json={"instance_id":runtime.instance_id,**payload},
                        headers={"Authorization":"Bearer "+token} if authorized else {}) as response:
                        return response.status,await response.json()
                hold={"op":"maintenance_hold","device_id":"test"}
                self.assertEqual((await post(hold,False))[0],401)
                self.assertEqual((await post({**hold,"instance_id":"old"}))[0],409)
                self.assertEqual((await post({**hold,"device_id":"foreign"}))[0],400)
                code,state=await post(hold)
                self.assertEqual(code,200)
                self.assertEqual(state["maintenance_supported_devices"],["test"])
                record=state["maintenance_holds"][0]["record_id"]
                self.assertEqual((await post(hold))[0],409)
                for body in ({"op":"start","request_id":"blocked","zone_id":"z","devices":["test"],"effect":{"kind":"rainbow"}},
                             {"op":"manual_off","request_id":"off","device_id":"test"}):
                    code,error=await post(body)
                    self.assertEqual((code,error["error"]),(409,"device_conflict"))
                _,review=await post({"op":"quota_maintenance_review","samples":{}})
                self.assertIn("maintenance_reserved",review["quota_maintenance_review"]["devices"]["test"]["maintenance_blockers"])
                self.assertFalse(review["quota_maintenance_review"]["automatic_restart_enabled"])
                cancel={"op":"maintenance_cancel_unused","device_id":"test","record_id":record,"no_restart_attempted":True}
                self.assertEqual((await post({**cancel,"record_id":"wrong"}))[0],400)
                self.assertEqual((await post({**cancel,"no_restart_attempted":False}))[0],400)
                code,state=await post(cancel)
                self.assertEqual(code,200)
                self.assertEqual(state["maintenance_holds"],[])
                self.assertEqual((await post(cancel))[0],400)
                self.assertEqual((self.commands,self.probes,self.chroma_messages,self.connections),([],[],[],0))

    async def test_quota_maintenance_review_is_bound_read_only_and_lease_aware(self):
        from dataclasses import replace
        p = replace(self.profile, model="color4", firmware="2.1.7_0039")
        runtime = compose_lan_candidate([replace(self.binding, profile=p)], enabled=True, timeout=.5)
        now = 2_000_000_000
        runtime.wall_clock = lambda: now
        sample = {"ha_registry_id":p.ha_registry_id, "model":p.model,
                  "firmware":p.firmware, "uptime_seconds":45*86400, "observed_at":now}
        async def review(samples):
            result = await runtime.command({"op":"quota_maintenance_review", "samples":samples})
            self.assertFalse(result["quota_maintenance_review"]["automatic_restart_enabled"])
            return result["quota_maintenance_review"]["devices"]["test"]
        try:
            self.assertEqual((await review({}))["uptime_status"], "unknown")
            row = await review({"test":sample})
            self.assertEqual(row["uptime_status"], "reported_maintenance_due")
            matched = await review({"test":{**sample,"miio_did":0x1234}})
            self.assertEqual(matched["sample_source"],"provider_did_matched_reported")
            self.assertEqual(matched["uptime_status"],"reported_maintenance_due")
            self.assertFalse(matched["device_verified"])
            mismatch = await review({"test":{**sample,"miio_did":0x4321}})
            self.assertEqual(mismatch["sample_source"],"provider_did_mismatch")
            self.assertEqual(mismatch["uptime_status"],"unknown")
            result = await runtime.command({"op":"quota_maintenance_review","samples":{}})
            self.assertEqual(result["schema_version"],1)
            self.assertEqual(result["output_mode"],"physical_candidate")
            self.assertFalse(row["device_verified"])
            self.assertFalse(row["reboot_authorized"])
            self.assertFalse(row["firmware_lockup_confirmed"])
            runtime.physical._reserved.add("test")
            row = await review({"test":sample})
            self.assertIn("local_show_or_operation_active", row["maintenance_blockers"])
            runtime.physical._reserved.clear()
            row = await review({"test":{**sample,"observed_at":now-901}})
            self.assertEqual(row["uptime_status"], "stale")
            for bad in ({"foreign":sample}, {"test":{**sample,"model":"other"}},
                        {"test":{**sample,"uptime_seconds":True}},
                        {"test":{**sample,"observed_at":now+1}}):
                with self.assertRaises(ValueError):
                    await review(bad)
            self.assertEqual((self.commands,self.probes,self.chroma_messages,self.connections), ([],[],[],0))
            self.assertEqual(runtime.manager.snapshots(), ())
        finally:
            await runtime.close()

    async def test_native_quota_blocks_new_admission_but_preserves_restore_path(self):
        binding = self.tcp_binding()
        now = [0.]
        authority = YeelightLanStatePort([binding], timeout=.5, clock=lambda: now[0])
        adapter = YeelightTcpOutput(binding.profile, authority, lambda: now[0])
        from types import SimpleNamespace
        from engine.lightcadence_engine.effects import LightTarget
        frame = SimpleNamespace(device_id="tcp-test", target=LightTarget(0,0,1,.8))
        try:
            await adapter.acquire()
            self.native_quota = True
            with self.assertRaises(NativeQuotaError):
                await adapter.send_frame(frame)
            self.assertIsNone(adapter.connection)
            budget = authority.budget_snapshot(binding.profile)
            self.assertEqual(budget["native_quota_rejections"], 1)
            self.assertEqual(budget["attempts"], 1)
            self.assertEqual(budget["admission_hold_seconds"], 60.)
            for operation in ("start", "off_start", "manual"):
                with self.assertRaises(NativeQuotaError):
                    authority.check_capacity(binding.profile, operation)
            self.assertEqual(self.connections, 1)
            self.assertEqual(len(self.commands), 1)
            self.native_quota = False
            # Explicit restore transactions remain possible during the hold.
            self.assertTrue(await authority.write(binding.profile, _decode("on", 60, 255)))
            self.assertEqual((await authority.read(binding.profile)).state, _decode("on",60,255))
            self.assertEqual(authority.budget_snapshot(binding.profile)["admission_rejected"], 3)
            now[0] = 59.9
            with self.assertRaises(NativeQuotaError):
                authority.check_capacity(binding.profile,"start")
            now[0] = 60.
            authority.check_capacity(binding.profile,"start")
            self.assertEqual(authority.budget_snapshot(binding.profile)["native_quota_rejections"], 1)
        finally:
            adapter.close()

    async def test_native_quota_read_is_correlated_and_prevents_chroma_acquire(self):
        runtime = compose_lan_candidate([self.binding], enabled=True, timeout=.5)
        command = {"op":"start","request_id":"quota","zone_id":"zone",
                   "devices":["test"],"effect":{"kind":"rainbow"}}
        try:
            self.native_quota = self.wrong_id = True
            with self.assertRaises(LanStateError) as err:
                await runtime.command(command)
            self.assertNotIsInstance(err.exception, NativeQuotaError)
            self.assertEqual(runtime.state()["communication_budgets"]["test"]["native_quota_rejections"],0)
            self.wrong_id = False
            with self.assertRaises(NativeQuotaError) as rejection:
                await runtime.command(command)
            self.assertEqual(rejection.exception.admission_details.failures, (
                {"device_id": "test", "phase": "state_read", "reason": "native_quota_rejected"},))
            before = len(self.commands)
            self.native_quota = False
            with self.assertRaises(NativeQuotaError) as hold:
                await runtime.command(command)
            self.assertEqual(hold.exception.admission_details.failures, (
                {"device_id": "test", "phase": "capacity", "reason": "native_quota_held"},))
            self.assertEqual(len(self.commands),before)
            self.assertEqual(runtime.manager.snapshots(),())
            self.assertEqual(self.chroma_messages,[])
        finally:
            await runtime.close()

    async def test_tcp_quota_and_identical_target_coalescing(self):
        binding = self.tcp_binding()
        authority = YeelightLanStatePort([binding], timeout=.5)
        now = [0.]
        adapter = YeelightTcpOutput(binding.profile, authority, lambda: now[0])
        from types import SimpleNamespace
        from engine.lightcadence_engine.effects import LightTarget
        a = SimpleNamespace(device_id="tcp-test", target=LightTarget(1,0,0,.5))
        b = SimpleNamespace(device_id="tcp-test", target=LightTarget(0,0,1,.5))
        try:
            await adapter.acquire()
            for index in range(60):
                now[0] = index * .9
                frame = a if index % 2 == 0 else b
                self.assertIs(await adapter.send_frame(frame), True)
                self.assertIs(await adapter.send_frame(frame), False)
            self.assertEqual(len(self.commands), 60)
            now[0] = 59.
            with self.assertRaises(LocalQuotaDeferred) as caught:
                await adapter.send_frame(a)
            self.assertEqual(caught.exception.not_before,60.)
            self.assertEqual(len(self.commands), 60)
            now[0] = 60.
            await adapter.send_frame(a)
            self.assertEqual(len(self.commands), 61)
        finally:
            adapter.close()

    async def test_readback_recovery_newest_frame_only(self):
        from engine.lightcadence_engine.effects import Effect, EffectKind, LightTarget
        from engine.lightcadence_engine.sessions import SessionManager, DeviceState, StopPolicy
        from engine.lightcadence_engine.output import OutputCoordinator, DeviceOutput
        for apply, external, quota in ((True,False,False),(False,False,False),
                                     (True,True,False),(False,False,True)):
            with self.subTest(apply=apply,external=external,quota=quota):
                binding=self.tcp_binding()
                now=[0.]
                authority=YeelightLanStatePort([binding],timeout=.35,clock=lambda:now[0])
                adapter=YeelightTcpOutput(binding.profile,authority,lambda:now[0])
                d=binding.profile.device_id
                manager=SessionManager(lambda:now[0])
                output=OutputCoordinator(manager,{d:DeviceOutput(adapter,1.,prepare=adapter.maintain,
                    release=adapter.close,terminal=adapter.terminal_failure)},lambda:now[0])
                session=manager.start("test","zone",{d:DeviceState(True,LightTarget(1,0,0,.5))},
                    Effect(EffectKind.RAINBOW),StopPolicy.HOLD)
                async def tick(t):
                    now[0]=t
                    manager.render(session.id,t)
                    output.pump()
                    await output.drain()
                try:
                    self.apply=True
                    await adapter.acquire()
                    await tick(1.)
                    confirmed=self.properties.copy()
                    self.drop_write_ack=not quota
                    self.native_quota=quota
                    self.apply=apply
                    await tick(2.)
                    self.assertTrue(output.metrics()[d]["terminal_fenced"])
                    self.assertTrue(output.metrics()[d]["recovery_pending"])
                    failed=self.commands[-1]
                    self.drop_write_ack=False
                    self.native_quota=False
                    self.apply=True
                    if external:
                        self.properties[:4]=["off","11","255","1"]
                    elif not apply:
                        self.properties=confirmed
                    due=62. if quota else 17.
                    count=len(self.commands)
                    await tick(due-.1)
                    self.assertEqual(len(self.commands),count)
                    await tick(due)
                    self.assertEqual(self.commands[-1][0],"get_prop")
                    self.assertEqual(len(self.commands),count+1)
                    self.assertEqual(output.metrics()[d]["recovery_successes"],0 if external else 1)
                    self.assertEqual(output.metrics()[d]["terminal_fenced"],external)
                    await tick(due+1.123)
                    if external:
                        self.assertEqual(len(self.commands),count+1)
                        self.assertEqual(output.metrics()[d]["last_error_category"],"external_state_changed")
                    else:
                        self.assertEqual(len(self.commands),count+2)
                        self.assertNotEqual(self.commands[-1],failed)
                        self.assertEqual(output.status[d].outcome,"submitted_unverified")
                        self.assertEqual(output.metrics()[d]["recovery_attempts"],1)
                    await output.stop(session.id,session.revision)
                    self.assertIsNone(adapter.connection)
                    self.assertFalse(output.metrics()[d]["recovery_pending"])
                finally:
                    self.drop_write_ack=self.native_quota=False
                    self.apply=True
                    adapter.close()

    async def test_recovery_never_replays_same_target_and_external_restore_is_readonly(self):
        from engine.lightcadence_engine.enrollment import ProfiledChroma
        from engine.lightcadence_engine.effects import LightTarget
        from engine.lightcadence_engine.sessions import DeviceState, StopIntent
        from types import SimpleNamespace
        binding=self.tcp_binding()
        authority=YeelightLanStatePort([binding],timeout=.35,clock=lambda:0.)
        adapter=YeelightTcpOutput(binding.profile,authority,lambda:0.)
        wrapper=ProfiledChroma(binding.profile,authority,lambda:0.,lambda p,c:adapter)
        original=await wrapper.observe()
        a=SimpleNamespace(device_id=binding.profile.device_id,target=LightTarget(1,0,0,.4))
        b=SimpleNamespace(device_id=a.device_id,target=LightTarget(0,0,1,.4))
        try:
            await wrapper.acquire(original)
            await adapter.send_frame(a)
            self.apply=False
            self.drop_write_ack=True
            with self.assertRaises(TimeoutError):
                await adapter.send_frame(b)
            self.drop_write_ack=False
            self.apply=True
            self.assertTrue(await wrapper.recover(lambda:True))
            before=len(self.commands)
            self.assertFalse(await adapter.send_frame(a))
            self.assertFalse(await adapter.send_frame(b))
            self.assertEqual(len(self.commands),before)
            c=SimpleNamespace(device_id=a.device_id,target=LightTarget(0,1,0,.4))
            self.assertTrue(await adapter.send_frame(c))
            self.drop_write_ack=True
            with self.assertRaises(TimeoutError):
                await adapter.send_frame(b)
            self.drop_write_ack=False
            self.properties[:4]=["off","11","255","1"]
            with self.assertRaises(LanStateError):
                await wrapper.recover(lambda:True)
            before=len(self.commands)
            intent=StopIntent("test",1,a.device_id,original)
            self.assertFalse(await wrapper.apply_stop(intent))
            self.assertTrue(all(command[0]=="get_prop" for command in self.commands[before:]))
            self.assertFalse(await wrapper.retry_stop(intent))
        finally:
            self.drop_write_ack=False
            self.apply=True
            wrapper.release()

    async def test_recovery_permanent_on_uncorrelated_or_no_prior_ack(self):
        from engine.lightcadence_engine.effects import LightTarget
        from types import SimpleNamespace
        binding=self.tcp_binding()
        adapter=YeelightTcpOutput(binding.profile,YeelightLanStatePort([binding],timeout=.35),lambda:0.)
        frame=SimpleNamespace(device_id=binding.profile.device_id,target=LightTarget(1,0,0,.4))
        try:
            await adapter.acquire()
            self.drop_write_ack=True
            with self.assertRaises(TimeoutError):
                await adapter.send_frame(frame)
            self.assertIsNone(adapter.recovery_deadline())
            self.drop_write_ack=False
            await adapter.acquire()
            await adapter.send_frame(frame)
            self.wrong_id=True
            with self.assertRaises(LanStateError):
                await adapter.send_frame(SimpleNamespace(device_id=frame.device_id,target=LightTarget(0,0,1,.4)))
            self.assertIsNone(adapter.recovery_deadline())
        finally:
            self.drop_write_ack=self.wrong_id=False
            adapter.close()

    async def test_rolling_capacity_defers_coordinator_without_replay_or_reconnect(self):
        from dataclasses import replace
        from types import SimpleNamespace
        from engine.lightcadence_engine.effects import Effect, EffectKind, LightTarget
        from engine.lightcadence_engine.sessions import SessionManager, DeviceState, StopPolicy, Phase
        from engine.lightcadence_engine.output import OutputCoordinator, DeviceOutput
        for reserve,count in ((80,59),(0,60)):
            with self.subTest(reserve=reserve):
                binding=replace(self.tcp_binding(),external_reserve_per_minute=reserve)
                now=[0.]
                authority=YeelightLanStatePort([binding],timeout=.5,clock=lambda:now[0])
                adapter=YeelightTcpOutput(binding.profile,authority,lambda:now[0])
                device=binding.profile.device_id
                colors=[(1,0,0),(0,0,1)]
                before=len(self.commands)
                try:
                    await adapter.acquire()
                    connection=adapter.connection
                    for i in range(count):
                        self.assertTrue(await adapter.send_frame(SimpleNamespace(
                            device_id=device,target=LightTarget(*colors[i%2],.5))))
                    self.assertEqual(len(self.commands)-before,count)
                    manager=SessionManager(lambda:now[0])
                    output=OutputCoordinator(manager,{device:DeviceOutput(
                        adapter,1.,prepare=adapter.maintain,release=adapter.close,
                        terminal=adapter.terminal_failure)},lambda:now[0])
                    session=manager.start("test","zone",{device:DeviceState(True,LightTarget(1,0,0,.5))},
                        Effect(EffectKind.STATIC,color=colors[count%2],brightness=.5),StopPolicy.HOLD)
                    def tick(at):
                        now[0]=at
                        manager.render(session.id,at)
                        output.pump()
                    tick(1.)
                    await output.drain()
                    self.assertEqual(output.status[device].outcome,"capacity_deferred")
                    self.assertEqual(output.metrics()[device]["local_capacity_wait_seconds"],59.)
                    for i in range(2,60):
                        tick(float(i))
                        await output.drain()
                    self.assertEqual(len(self.commands)-before,count)
                    self.assertEqual(output.metrics()[device]["capacity_deferred"],1)
                    self.assertEqual(output.metrics()[device]["errors"],0)
                    self.assertEqual(output.metrics()[device]["in_flight"],0)
                    self.assertIs(adapter.connection,connection)
                    # Latest new frame, not the rejected frame from second 1.
                    tick(60.)
                    latest=manager.peek_latest(device).sequence
                    await output.drain()
                    self.assertEqual(len(self.commands)-before,count+1)
                    self.assertEqual(output.status[device].sequence,latest)
                    self.assertEqual(output.status[device].outcome,"submitted_unverified")
                    self.assertEqual(output.metrics()[device]["local_capacity_wait_seconds"],0.)
                    self.assertIs(adapter.connection,connection)
                    self.assertEqual((await output.stop(session.id,session.revision)).phase,Phase.STOPPED)
                    self.assertIsNone(adapter.connection)
                finally:
                    adapter.close()

    async def test_shared_budget_counts_reads_frames_and_reserves_whole_transactions(self):
        from dataclasses import replace
        from types import SimpleNamespace
        from engine.lightcadence_engine.effects import LightTarget
        binding=replace(self.tcp_binding(),external_reserve_per_minute=80)
        now=[0.]
        authority=YeelightLanStatePort([binding],timeout=.5,clock=lambda:now[0])
        adapter=YeelightTcpOutput(binding.profile,authority,lambda:now[0])
        frames=[SimpleNamespace(device_id="tcp-test",target=LightTarget(1,0,0,.5)),
                SimpleNamespace(device_id="tcp-test",target=LightTarget(0,0,1,.5))]
        try:
            await adapter.acquire()
            for i in range(59):
                self.assertTrue(await adapter.send_frame(frames[i%2]))
                self.assertFalse(await adapter.send_frame(frames[i%2]))
            with self.assertRaisesRegex(LocalQuotaDeferred,"aggregate") as caught:
                await adapter.send_frame(frames[1])
            self.assertEqual(caught.exception.not_before,60.)
            self.assertFalse(adapter.connection.writer.is_closing())
            self.assertEqual(len(self.commands),59)
            for _ in range(3): await authority.read(binding.profile)
            before=(len(self.commands),len(self.probes),self.connections)
            # Only two slots remain; a possible three-command OFF restore
            # must fail before discovery or the first state command.
            with self.assertRaisesRegex(LanStateError,"aggregate"):
                await authority.write(binding.profile,_decode("off",80,255))
            self.assertEqual((len(self.commands),len(self.probes),self.connections),before)
            for _ in range(2): await authority.read(binding.profile)
            with self.assertRaises(LanStateError): await authority.read(binding.profile)
            budget=authority.budget_snapshot(binding.profile)
            self.assertEqual(budget["attempts"],64)
            self.assertEqual(budget["remaining"],0)
            self.assertEqual(budget["reserved"],0)
            self.assertFalse(budget["external_traffic_observed"])
            now[0]=60.
            await adapter.send_frame(frames[1])
            self.assertEqual(authority.budget_snapshot(binding.profile)["attempts"],1)
            self.reject=True
            with self.assertRaises(LanStateError): await adapter.send_frame(frames[0])
            self.assertEqual(authority.budget_snapshot(binding.profile)["attempts"],2)
            self.assertIsNone(adapter.connection)
        finally: adapter.close()

    async def test_directed_identity_and_fresh_rgb(self):
        original = await self.port.read(self.profile)
        self.assertEqual(original.state, _decode("on", 60, 0xff0000))
        self.assertEqual(original.ha_registry_id, "ha-test")
        self.properties[2] = "255"
        self.assertEqual((await self.port.read(self.profile)).state,
                         _decode("on", 60, 255))
        self.assertEqual(self.connections, 2)
        self.assertEqual(len(self.probes), 2)
        self.assertTrue(self.probes[0].startswith(b"M-SEARCH * HTTP/1.1"))

    async def test_directed_reply_from_distinct_port_with_foreign_packet(self):
        self.alternate_reply = True
        self.foreign_reply = True
        self.assertNotEqual(self.alternate.get_extra_info("sockname")[1],
                            self.binding.discovery_port)
        original = await self.port.read(self.profile)
        self.assertEqual(original.state, _decode("on", 60, 0xff0000))
        self.assertEqual(self.connections, 1)
        self.assertEqual(len(self.probes), 1)
        self.assertEqual([m for m, _ in self.commands], ["get_prop"])

    async def test_foreign_only_reply_never_opens_tcp_or_sends_write(self):
        self.foreign_reply = self.foreign_only = True
        with self.assertRaises(LanStateError):
            await self.port.write(self.profile, _decode("on", 80, 255))
        self.assertEqual(self.connections, 0)
        self.assertEqual(self.commands, [])
        self.assertEqual(len(self.probes), 1)
        self.assertEqual(self.port.budget_snapshot(self.profile)["reserved"], 0)

    async def test_alternate_port_wrong_identity_still_fails_closed(self):
        self.alternate_reply = True
        self.lan_id = "0x9999"
        with self.assertRaises(LanStateError):
            await self.port.read(self.profile)
        self.assertEqual(self.connections, 0)
        self.assertEqual(self.commands, [])

    async def test_wrong_identity_or_duplicate_header_never_opens_tcp(self):
        self.lan_id = "0x9999"
        with self.assertRaises(LanStateError):
            await self.port.read(self.profile)
        self.lan_id = "0x1234"
        self.duplicate = True
        with self.assertRaises(LanStateError):
            await self.port.write(self.profile, _decode("on", 80, 255))
        self.assertEqual(self.connections, 0)

    async def test_unsupported_modes_and_uncorrelated_reply(self):
        for index, value in [(3, "2"), (4, "1"), (5, "1")]:
            old = self.properties[index]
            self.properties[index] = value
            with self.assertRaises(LanStateError):
                await self.port.read(self.profile)
            self.properties[index] = old
        self.wrong_id = True
        with self.assertRaises(LanStateError):
            await self.port.read(self.profile)
        self.assertTrue(all(m == "get_prop" for m, _ in self.commands))

    async def test_checked_absolute_native_manual_path_and_no_replay(self):
        # Native TCP and Color4 Chroma use the same validated LAN state port.
        # All peers are loopback fixtures, never an actual lamp.
        for color4 in (False, True):
            with self.subTest(color4=color4):
                binding = self.color4_binding() if color4 else self.dual_binding()
                device = binding.profile.device_id
                self.properties = ["off", "60", "", "3", "0", "0"] if color4 else ["off", "60", "3000", "2", "0", "0"]
                runtime = compose_lan_candidate([binding], enabled=True, timeout=.5)
                try:
                    def counts():
                        return len(self.commands), len(self.probes), self.connections
                    def trace(before, expected, transactions):
                        self.assertEqual([m for m,_ in self.commands[before[0]:]], expected)
                        self.assertEqual((len(self.probes)-before[1], self.connections-before[2]),
                                         (transactions, transactions))
                    async def set_target(request, target):
                        return await runtime.command({"op":"manual_set", "device_id":device,
                            "request_id":request,"state":{"power":True, **target}})
                    rgb = {"rgb":[0,0,255],"brightness_pct":40}
                    white = {"kelvin":3500,"brightness_pct":35}
                    for rid,target,expected in (("rgb",rgb,["on","40","255","1"]),
                                                ("ct",white,["on","35","3500","2"])):
                        before=counts()
                        self.assertEqual((await set_target(rid,target))["manual_result"],"confirmed")
                        trace(before,["get_prop","set_scene","get_prop"],2)
                        self.assertEqual(self.properties[:4],expected)
                        before=counts()
                        self.assertEqual((await set_target(rid,target))["manual_result"],"confirmed")
                        self.assertEqual(counts(),before)
                    before=counts()
                    self.assertEqual((await set_target("identical",white))["manual_result"],"confirmed")
                    trace(before,["get_prop","get_prop"],2)
                    # An ACK alone must not confirm an unapplied native change.
                    self.apply=False
                    before=counts()
                    self.assertEqual((await set_target("not-applied",rgb))["manual_result"],"unconfirmed")
                    trace(before,["get_prop","set_scene","get_prop"],2)
                    before=counts()
                    self.assertEqual((await set_target("not-applied",rgb))["manual_result"],"unconfirmed")
                    self.assertEqual(counts(),before)
                    self.apply=True
                    # An external native writer is not disturbed.
                    self.properties[4]="1"
                    before=counts()
                    with self.assertRaises(LanStateError):
                        await set_target("flow-active",rgb)
                    trace(before,["get_prop"],1)
                    self.properties[4]="0"
                    before=counts()
                    self.assertEqual((await set_target("flow-active",rgb))["manual_result"],"unconfirmed")
                    self.assertEqual(counts(),before)
                    # A different discovery identity cannot open a TCP socket.
                    self.lan_id="0xdead"
                    before=counts()
                    with self.assertRaises(LanStateError):
                        await set_target("wrong-id",rgb)
                    self.assertEqual((len(self.commands)-before[0],len(self.probes)-before[1],
                                      self.connections-before[2]),(0,1,0))
                    self.lan_id="0x1234"
                    # Relative controls retain the original independent state
                    # capture; native white and power are not replaced with RGB.
                    before=counts()
                    result=await runtime.command({"op":"manual_brightness","device_id":device,
                                                  "request_id":"dim","brightness_pct":27})
                    self.assertEqual(result["manual_result"],"confirmed")
                    trace(before,["get_prop","get_prop","set_scene","get_prop"],3)
                    self.assertEqual(self.properties[:4],["on","27","3500","2"])
                    self.assertIsNone(runtime.manager.owner(device))
                    self.assertFalse(runtime.physical._reserved)
                    self.assertEqual(self.chroma_messages,[])
                finally:
                    self.apply=True
                    self.lan_id="0x1234"
                    await runtime.close()

    async def test_write_ack_is_not_readback_and_no_retry(self):
        target = _decode("on", 80, 255)
        self.apply = False
        self.assertTrue(await self.port.write(self.profile, target))
        self.assertNotEqual((await self.port.read(self.profile)).state, target)
        self.reject = True
        with self.assertRaises(LanStateError):
            await self.port.write(self.profile, target)
        self.assertEqual(sum(m == "set_scene" for m, _ in self.commands), 2)

    async def test_scene_off_only_uses_power_command_and_restores(self):
        runtime=compose_lan_candidate([self.binding],enabled=True,timeout=.5)
        try:
            original=self.properties.copy()
            start={"op":"calibration_scene_start","revision":0,"request_id":"off","devices":["test"],"targets":{"test":{"state":"off"}}}
            result=await runtime.command(start)
            session=result["sessions"][0]
            await runtime.physical.output.drain()
            self.assertEqual(self.properties,["off",*original[1:]])
            self.assertEqual([x for x in self.commands if x[0]!="get_prop"],[("set_power",["off","sudden",0])])
            self.assertEqual(self.chroma_messages,[])
            switched=await runtime.command({"op":"calibration_scene_switch","session_id":session["id"],"revision":session["revision"],"variant":"B"})
            await runtime.physical.output.drain()
            self.assertEqual([x for x in self.commands if x[0]!="get_prop"],[("set_power",["off","sudden",0])])
            stopped=await runtime.command({"op":"stop","session_id":session["id"],"revision":switched["sessions"][0]["revision"]})
            self.assertEqual(stopped["sessions"][0]["phase"],"stopped")
            self.assertEqual(self.properties,original)
        finally: await runtime.close()

    async def test_off_never_flashes_already_off_lamp(self):
        self.properties[0] = "off"
        target = _decode("off", 80, 255)
        self.assertFalse(await self.port.write(self.profile, target))
        self.assertTrue(all(m == "get_prop" for m, _ in self.commands))
        self.properties[0] = "on"
        self.assertTrue(await self.port.write(self.profile, target))
        self.assertEqual((await self.port.read(self.profile)).state, target)
        self.assertEqual([m for m, _ in self.commands if m != "get_prop"],
                         ["set_scene", "set_power"])

    async def test_excluded_ct_never_energizes_for_off_restore(self):
        from engine.lightcadence_engine.sessions import DeviceState
        from engine.lightcadence_engine.effects import LightTarget
        profile = ChromaProfile("dual", "ha-dual", "synthetic", "1",
                                "127.0.0.1", 1., self.tcp_port,
                                "yeelight_tcp", None, 2700, 6500)
        binding = LanBinding(profile, "0x1234", self.tcp_port,
                             self.discovery.get_extra_info("sockname")[1])
        runtime = compose_lan_candidate([binding], enabled=True, timeout=.5)
        try:
            value = {"name":"Synthetic exclusion","selector":{"model":"synthetic",
                     "firmware":"1","transport":"yeelight_tcp"},"points":[],"brightness":[],
                     "minimum":0,"excluded_ct":[{"kelvin_min":3100,"kelvin_max":3100,
                                                  "brightness_min":25,"brightness_max":25}]}
            await runtime.command(dict(op="library_save",kind="calibrations",id=None,
                                       revision=0,value=value))
            port = runtime.physical._adapters["dual"].state_port
            target = DeviceState(False, LightTarget(1,1,1,.25),3100)
            self.assertFalse(await port.write(profile,target))
            self.assertTrue(all(m == "get_prop" for m, _ in self.commands))
            # Pure power-off is still possible if the unsafe state is already
            # present; no set_scene is allowed to reproduce that state.
            self.properties[:4] = ["on","25","3100","2"]
            self.assertTrue(await port.write(profile,target))
            self.assertEqual([m for m,_ in self.commands if m != "get_prop"],["set_power"])
        finally:
            await runtime.close()

    async def test_explicit_composition_and_duplicate_identity(self):
        with self.assertRaises(ValueError):
            compose_lan_candidate([self.binding])
        with self.assertRaises(ValueError):
            YeelightLanStatePort([self.binding, self.binding])
        candidate = compose_lan_candidate([self.binding], enabled=True)
        self.assertEqual(self.connections, 0)
        self.assertEqual(self.probes, [])
        await candidate.close()

    async def test_already_matching_restore_consumes_one_native_read(self):
        runtime=compose_lan_candidate([self.binding],enabled=True,timeout=.5)
        try:
            start=await runtime.command({"op":"start","request_id":"same","zone_id":"zone",
                                         "devices":["test"],"effect":{"kind":"rainbow"}})
            await runtime.physical.output.drain()
            session=start["sessions"][0]
            # Synthetic Chroma peer never changes the native state; the
            # independent original LAN read must suffice, not a second TCP
            # transaction and a redundant third state read.
            before=(len(self.commands),len(self.probes),self.connections)
            stopped=await runtime.command({"op":"stop","session_id":session["id"],"revision":session["revision"]})
            self.assertEqual(stopped["sessions"][0]["phase"],"stopped")
            self.assertEqual([m for m,_ in self.commands[before[0]:]],["get_prop"])
            self.assertEqual((len(self.probes)-before[1],self.connections-before[2]),(1,1))
            self.assertIsNone(runtime.manager.owner("test"))
        finally:
            await runtime.close()

    async def test_original_physical_start_restore_and_identity_failure(self):
        runtime = compose_lan_candidate([self.binding], enabled=True, timeout=.5)
        command = {"op": "start", "request_id": "one", "zone_id": "zone",
                   "devices": ["test"], "effect": {"kind": "rainbow"}}
        try:
            self.lan_id = "0x9999"
            with self.assertRaises(LanStateError):
                await runtime.command(command)
            self.assertEqual(runtime.manager.snapshots(), ())
            self.assertEqual(self.chroma_messages, [])
            self.lan_id = "0x1234"
            start = await runtime.command(command)
            session = start["sessions"][0]
            self.assertTrue(any(m["method"] == "udp_sess_new" for m in self.chroma_messages))
            self.properties[2] = "255"
            stop = {"op": "stop", "session_id": session["id"],
                    "revision": session["revision"]}
            self.apply = False
            pending = await runtime.command(stop)
            self.assertEqual(pending["sessions"][0]["phase"], "stopping")
            self.assertEqual(runtime.manager.owner("test"), session["id"])
            self.apply = True
            checked = await runtime.command({**stop, "revision": pending["sessions"][0]["revision"]})
            self.assertEqual(checked["sessions"][0]["phase"],"stopping")
            end = await runtime.command({**stop, "revision": checked["sessions"][0]["revision"],
                   "retry_devices":["test"],"confirm_restore_retry":True})
            self.assertEqual(end["sessions"][0]["phase"], "stopped")
            self.assertEqual(self.properties[2], "16711680")
            self.assertIsNone(runtime.manager.owner("test"))
        finally:
            await runtime.close()


class ChromaPeer(asyncio.DatagramProtocol):
    def __init__(self, fixture):
        self.fixture = fixture

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        msg = json.loads(data)
        self.fixture.chroma_messages.append(msg)
        if msg["method"] == "udp_sess_new":
            reply = {"id": msg["id"], "method": "udp_sess_token",
                     "params": {"token": "a" * 32}}
            self.transport.sendto(json.dumps(reply).encode(), addr)


class RollingBudgetTests(unittest.TestCase):
    def test_simulated_ten_minutes_continuous_pressure_and_control_headroom(self):
        now=[0.]
        budget=NativeCommandBudget(80,lambda:now[0])
        submissions=0
        denials=0
        for tick in range(600*60):
            now[0]=tick/60
            if tick%(60*60)==0:
                with budget.reserve(5) as consume:
                    for _ in range(5): consume()
            try:
                with budget.reserve(1,continuous=True) as consume:
                    consume()
                    submissions+=1
            except LanStateError:
                denials+=1
            self.assertLessEqual(len(budget.attempts)+budget.reserved,64)
        self.assertGreater(submissions,0)
        self.assertGreater(denials,0)
        self.assertEqual(budget.reserved,0)
        self.assertEqual(budget.rejected,denials)

    def test_capacity_deadline_only_uses_committed_attempts(self):
        now=[0.]
        budget=NativeCommandBudget(80,lambda:now[0])
        with budget.reserve(58) as consume:
            for _ in range(58):
                consume()
        with budget.reserve(1):
            with self.assertRaises(LanStateError) as caught:
                budget.require(1,continuous=True)
            self.assertNotIsInstance(caught.exception,LocalQuotaDeferred)
        budget.require(1,continuous=True)
        with budget.reserve(1,continuous=True) as consume:
            consume()
        with self.assertRaises(LocalQuotaDeferred) as caught:
            budget.require(1,continuous=True)
        self.assertEqual(caught.exception.not_before,60.)
        now[0]=60.
        budget.require(1,continuous=True)

    def test_reservation_releases_only_unused_capacity(self):
        budget=NativeCommandBudget(139,lambda:0.)
        with self.assertRaises(RuntimeError):
            with budget.reserve(5) as consume:
                consume()
                with self.assertRaises(LanStateError):
                    with budget.reserve(1): pass
                raise RuntimeError("synthetic uncertain write")
        self.assertEqual(budget.snapshot()["attempts"],1)
        self.assertEqual(budget.snapshot()["reserved"],0)
        self.assertEqual(budget.snapshot()["remaining"],4)
