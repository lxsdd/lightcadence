"""Authenticated original HTTP/renderer/UDP transaction, synthetic state authority."""
import asyncio
import json
import socket
import unittest

from aiohttp import ClientSession
from aiohttp.test_utils import TestServer

from engine.lightcadence_engine.effects import LightTarget, linear_channel
from engine.lightcadence_engine.enrollment import ChromaProfile, Observation
from engine.lightcadence_engine.runtime import PhysicalRuntime
from engine.lightcadence_engine.server import create_app
from engine.lightcadence_engine.sessions import DeviceState

TOKEN = "synthetic_only_" + "x" * 32
ORIGINAL = DeviceState(True, LightTarget(.5, .2, .1, .6))
MANUAL = {"power": True, "target": {"red": 0, "green": 1, "blue": 0, "brightness": .8}}


class StateAuthority:
    def __init__(self):
        self.value = ORIGINAL
        self.writes = []
        self.apply = True
        self.wrong = False

    async def read(self, p):
        return Observation("wrong" if self.wrong else p.device_id,
                           p.ha_registry_id, p.model, p.firmware, "rgb", self.value)

    async def write_checked(self,p,state,validate):
        if validate is not None and validate(await self.read(p)) is not True:
            return False
        return await self.write(p,state)

    async def write(self, p, state):
        self.writes.append(state)
        if self.apply:
            self.value = state
        return True


class PhysicalApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.peer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.peer.bind(("127.0.0.1", 0))
        self.peer.setblocking(False)
        self.addCleanup(self.peer.close)
        self.profile = ChromaProfile("lamp", "ha-id", "synthetic", "test",
                                     "127.0.0.1", .02, self.peer.getsockname()[1])
        self.authority = StateAuthority()
        self.runtime = PhysicalRuntime([self.profile], self.authority, enabled=True)
        self.server = TestServer(create_app(TOKEN, self.runtime))
        await self.server.start_server()
        self.client = ClientSession()
        self.headers = {"Authorization": "Bearer " + TOKEN}

    async def asyncTearDown(self):
        await self.client.close()
        await self.server.close()

    async def request(self, body=None, path="/v1/physical", headers=None):
        if body is not None and path == "/v1/physical":
            body = {"instance_id": self.runtime.instance_id, **body}
        async with self.client.request("GET" if body is None else "POST",
                                       self.server.make_url(path), json=body,
                                       headers=self.headers if headers is None else headers) as response:
            if response.content_type != "application/json":
                return response.status, None
            return response.status, await response.json()

    async def receive(self):
        async with asyncio.timeout(1):
            raw, addr = await asyncio.get_running_loop().sock_recvfrom(self.peer, 4096)
        return json.loads(raw), addr

    def start_body(self, rid="start"):
        return {"op": "start", "request_id": rid, "zone_id": "zone", "devices": ["lamp"],
                "effect": {"kind": "rainbow"}}

    async def start(self):
        request = asyncio.create_task(self.request(self.start_body()))
        msg, addr = await self.receive()
        self.assertEqual(msg["method"], "udp_sess_new")
        self.peer.sendto(json.dumps({"id": msg["id"], "method": "udp_sess_token",
                                    "params": {"token": "a" * 32}}).encode(), addr)
        code, state = await request
        self.assertEqual(code, 200)
        return state

    async def test_audio_source_required_before_native_io_and_session_publication(self):
        from engine.lightcadence_engine.audio import FRAME_BYTES
        now = [0.]
        self.runtime.audio.clock = lambda: now[0]
        sid = self.runtime.audio.open("Synthetic")
        body = {**self.start_body("music"), "effect": {"kind": "audio_spectrum", "audio_source": sid}}
        reads = []
        original_read = self.authority.read
        async def counted(profile):
            reads.append(profile.device_id)
            return await original_read(profile)
        self.authority.read = counted
        self.assertEqual((await self.request(body))[0], 400)
        self.runtime.audio.push(sid, 0, bytes(FRAME_BYTES))
        now[0] = 1.
        self.assertEqual((await self.request(body))[0], 400)
        self.assertEqual(reads, [])
        self.assertEqual(self.authority.writes, [])
        self.assertEqual(self.runtime.manager.snapshots(), ())
        self.runtime.audio.push(sid, 1, bytes(FRAME_BYTES))
        # Lose the source during native transport admission, after capture.
        # The final manager guard must prevent publication and output.
        pending = asyncio.create_task(self.request(body))
        msg, addr = await self.receive()
        self.assertEqual(msg["method"], "udp_sess_new")
        now[0] = 2.
        self.peer.sendto(json.dumps({"id": msg["id"], "method": "udp_sess_token",
                                    "params": {"token": "a" * 32}}).encode(), addr)
        self.assertEqual((await pending)[0], 400)
        self.assertEqual(reads, ["lamp"])
        self.assertEqual(self.authority.writes, [])
        self.assertIsNone(self.runtime.manager.owner("lamp"))
        self.assertFalse(self.runtime.physical._reserved)
        self.assertEqual(self.runtime.manager.snapshots(), ())

    async def test_explicit_rate_trial_http_validation_and_restore(self):
        from dataclasses import replace
        from engine.lightcadence_engine.trial_plan import rate_cases, receipt, request
        profile = replace(self.profile, model="color4", interval=.1)
        runtime = PhysicalRuntime([profile], self.authority, enabled=True)
        case = rate_cases()[2]
        body = request(case, ["lamp"], instance_id=runtime.instance_id, request_id="start")
        async with TestServer(create_app(TOKEN,runtime)) as server:
            async def post(payload):
                async with self.client.post(server.make_url("/v1/physical"),
                        json={"instance_id":runtime.instance_id,**payload},headers=self.headers) as response:
                    return response.status,await response.json()
            for value in (None, True, 26, 15., "20"):
                self.assertEqual((await post({**body,"trial_fps":value}))[0],400)
            self.assertEqual((await post({**body,"stop_policy":"hold"}))[0],400)
            self.assertEqual(runtime.manager.snapshots(),())
            before = runtime.state()
            task = asyncio.create_task(post(body))
            msg, addr = await self.receive()
            self.assertEqual(msg["method"],"udp_sess_new")
            self.peer.sendto(json.dumps({"id":msg["id"],"method":"udp_sess_token",
                "params":{"token":"a"*32}}).encode(),addr)
            code,state = await task
            self.assertEqual(code,200)
            admitted = state
            s = state["sessions"][0]
            self.assertEqual(state["trial_frame_rates"],{s["id"]:20})
            self.assertEqual(runtime.physical.output.devices["lamp"].interval,.05)
            self.assertEqual((await post({**body,"trial_fps":25}))[0],400)
            self.assertEqual((await post(dict(op="timeline_control",session_id=s["id"],
                revision=s["revision"],action="pause")))[0],400)
            self.assertEqual((await post(dict(op="mix_control",session_id=s["id"],
                revision=s["revision"],action="master",value=.5)))[0],400)
            self.authority.value = DeviceState(False, ORIGINAL.target)
            code,state = await post(dict(op="stop",session_id=s["id"],revision=s["revision"]))
            self.assertEqual(code,200)
            self.assertEqual(state["sessions"][0]["phase"],"stopped")
            self.assertEqual(runtime.physical.output.devices["lamp"].interval,.1)
            self.assertEqual(self.authority.value,ORIGINAL)
            result = receipt(case,["lamp"],before,admitted,state,s["id"])
            self.assertTrue(result["restore_confirmed_by_engine"])
            self.assertFalse(result["measurement_complete"])
            self.assertFalse(result["comparison_valid"])
            self.assertIsNone(result["mean_submitted_fps"])
            self.assertEqual(result["stop_reason"],"manual")
            self.assertEqual(result["visual_acceptance"],"pending")
            self.assertEqual(state["sessions"][0]["devices"],[])

    async def test_auto_end_trial_receipt_original_runtime(self):
        from dataclasses import replace
        from engine.lightcadence_engine.trial_plan import rate_cases, receipt, request
        at = [100.]
        profile = replace(self.profile,model="color4",interval=.1)
        runtime = PhysicalRuntime([profile],self.authority,enabled=True,clock=lambda:at[0])
        case = rate_cases()[0]
        body = request(case,["lamp"],instance_id=runtime.instance_id,request_id="auto")
        async with TestServer(create_app(TOKEN,runtime)) as server:
            async def post(payload):
                async with self.client.post(server.make_url("/v1/physical"),
                        json={"instance_id":runtime.instance_id,**payload},headers=self.headers) as response:
                    return response.status,await response.json()
            before = runtime.state()
            task = asyncio.create_task(post(body))
            msg,addr = await self.receive()
            self.assertEqual(msg["method"],"udp_sess_new")
            self.peer.sendto(json.dumps({"id":msg["id"],"method":"udp_sess_token",
                "params":{"token":"a"*32}}).encode(),addr)
            code,admitted = await task
            self.assertEqual(code,200)
            sid = admitted["sessions"][0]["id"]
            msg,_ = await self.receive()
            self.assertEqual(msg["method"],"set_scene")
            await runtime.physical.output.drain()
            self.authority.value = DeviceState(False,ORIGINAL.target)
            at[0] = 124.02
            runtime.tick()
            async with asyncio.timeout(1):
                while runtime.manager.snapshot(sid).phase != "stopped":
                    await asyncio.sleep(.01)
            result = receipt(case,["lamp"],before,admitted,runtime.state(),sid)
            self.assertTrue(result["comparison_valid"])
            self.assertTrue(result["restore_confirmed_by_engine"])
            self.assertAlmostEqual(result["active_seconds"],24.02)
            self.assertAlmostEqual(result["mean_submitted_fps"],1/24.02)
            self.assertEqual(result["stop_reason"],"auto_end")
            self.assertEqual(self.authority.value,ORIGINAL)
            status,state=await post({"op":"trial_review","session_id":sid})
            self.assertEqual(status,200)
            measured=state["trial_result"]
            self.assertTrue(measured["measurement_complete"])
            self.assertFalse(measured["cadence_assessable"])
            self.assertEqual(measured["devices"]["lamp"]["captured"],1)
            self.assertEqual(measured["devices"]["lamp"]["frames"][0]["rgb"],msg["params"][1])
            self.assertEqual(measured["devices"]["lamp"]["frames"][0]["brightness_pct"],msg["params"][2])
            self.assertTrue(measured["devices"]["lamp"]["wire_values_complete"])
            self.assertIsNone(measured["devices"]["lamp"]["max_gap_ms"])
            from tempfile import TemporaryDirectory
            from pathlib import Path
            from engine.lightcadence_engine.library import ProjectLibrary
            with TemporaryDirectory() as directory:
                runtime.library.close()
                runtime.library=ProjectLibrary(directory)
                code,saved=await post({"op":"trial_save","session_id":sid,"rating":"dropout","note":"synthetic","visual_restore":True})
                self.assertEqual(code,200)
                self.assertEqual(saved["trial_result"]["visual"]["rating"],"dropout")
                self.assertFalse((Path(directory)/"library-v1.json").exists())
                runtime.library.close()
                runtime.library=ProjectLibrary(directory)
                code,history=await post({"op":"trial_history"})
                self.assertEqual(code,200)
                self.assertEqual(history["test_history"]["results"][0]["id"],sid)
                code,reopened=await post({"op":"trial_saved_read","session_id":sid})
                self.assertEqual(code,200)
                self.assertEqual(reopened["trial_result"],saved["trial_result"])
                runtime.library.close()
                runtime.library=ProjectLibrary()

    async def test_admission_review_http_is_read_only(self):
        status,body = await self.request({"op":"admission_review","devices":["lamp"]})
        self.assertEqual(status,200)
        self.assertEqual(body["admission_review"],{"devices":[{"device_id":"lamp",
            "phase":"state_read","reason":"snapshot_readable","power":True,"mode":"rgb"}],
            "state_read_only":True,"hardware_qualified":False})
        self.assertEqual((await self.request({"op":"admission_review","devices":["lamp","lamp"]}))[0],400)
        self.assertEqual(self.runtime.manager.snapshots(),())
        self.assertEqual(self.authority.writes,[])
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(.02):
                await self.receive()

    async def test_studio_prepare_is_original_template_and_no_device_io(self):
        from dataclasses import replace
        from engine.lightcadence_engine.trial_plan import studio_cases, request
        profile=replace(self.profile,model="color4",interval=.1)
        runtime=PhysicalRuntime([profile],self.authority,enabled=True)
        async with TestServer(create_app(TOKEN,runtime)) as server:
            for case in studio_cases():
                body={"op":"trial_prepare","instance_id":runtime.instance_id,
                      "template":case.label,"devices":["lamp"],"request_id":"studio"}
                async with self.client.post(server.make_url("/v1/physical"),json=body,headers=self.headers) as res:
                    self.assertEqual(res.status,200)
                    state=await res.json()
                self.assertEqual(state["trial_preparation"]["request"],
                    request(case,["lamp"],instance_id=runtime.instance_id,request_id="studio"))
                self.assertFalse(state["trial_preparation"]["device_io"])
                self.assertEqual(state["sessions"],[])
            for bad in ({"template":"unknown"},{"devices":["lamp","lamp"]},{"devices":["unknown"]}):
                async with self.client.post(server.make_url("/v1/physical"),json={**body,**bad},headers=self.headers) as res:
                    self.assertEqual(res.status,400)
            self.assertEqual(self.authority.writes,[])
            with self.assertRaises(TimeoutError):
                async with asyncio.timeout(.02):
                    await self.receive()

    async def test_default_no_physical_route_and_explicit_opt_in(self):
        with self.assertRaises(ValueError):
            PhysicalRuntime([self.profile], self.authority)
        async with TestServer(create_app(TOKEN)) as preview:
            async with self.client.post(preview.make_url("/v1/physical"),
                                        json=self.start_body(), headers=self.headers) as response:
                self.assertEqual(response.status, 404)
        code, _ = await self.request(self.start_body(), path="/v1/preview")
        self.assertEqual(code, 404)
        self.assertEqual(self.runtime.manager.snapshots(), ())

    async def test_auth_validation_and_identity_fail_before_udp(self):
        for headers, code in [({}, 401), ({**self.headers, "Origin": "https://invalid.test"}, 403)]:
            self.assertEqual((await self.request(self.start_body(), headers=headers))[0], code)
        self.assertEqual((await self.request({**self.start_body(), "devices": ["lamp", "lamp"]}))[0], 400)
        self.assertEqual((await self.request({**self.start_body(), "stop_policy": "invalid"}))[0], 400)
        self.authority.wrong = True
        self.assertEqual((await self.request(self.start_body()))[0], 400)
        self.assertEqual(self.runtime.manager.snapshots(), ())
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(.03):
                await asyncio.get_running_loop().sock_recvfrom(self.peer, 4096)

    async def test_capacity_diagnostic_without_io(self):
        def fail(profile, operation):
            raise OSError("local aggregate TCP command budget exhausted")
        async def unexpected_read(profile):
            self.fail("capacity failure must precede state I/O")
        self.authority.check_capacity = fail
        self.authority.read = unexpected_read
        code, body = await self.request(self.start_body())
        self.assertEqual((code, body), (503, {"error": "transport_unavailable",
            "admission_failures": [{"device_id": "lamp", "phase": "capacity",
                                    "reason": "local_budget_exhausted"}]}))
        self.assertEqual(self.runtime.manager.snapshots(), ())
        self.assertFalse(self.runtime.physical._reserved or self.runtime.physical._pending)
        self.assertEqual(self.authority.writes, [])

    async def test_state_failure_diagnostic_redacts_raw_exception(self):
        calls = []
        async def fail(profile):
            calls.append(profile.device_id)
            raise OSError("synthetic secret diagnostic must not leave the engine")
        self.authority.read = fail
        code, body = await self.request(self.start_body())
        self.assertEqual((code, body), (503, {"error": "transport_unavailable",
            "admission_failures": [{"device_id": "lamp", "phase": "state_read",
                                    "reason": "io_unavailable"}]}))
        self.assertEqual(calls, ["lamp"])
        self.assertEqual(self.runtime.manager.snapshots(), ())
        self.assertFalse(self.runtime.physical._reserved or self.runtime.physical._pending)
        self.assertEqual(self.authority.writes, [])
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(.03):
                await asyncio.get_running_loop().sock_recvfrom(self.peer, 4096)

    async def test_stale_instance_cannot_write_or_start(self):
        for payload in (self.start_body(), {"op": "manual_set", "request_id": "manual", "device_id": "lamp", "state": MANUAL}):
            code, error = await self.request({**payload, "instance_id": "old-engine"})
            self.assertEqual((code, error["error"]), (409, "stale_instance"))
        self.assertEqual(self.runtime.manager.snapshots(), ())
        self.assertEqual(self.authority.writes, [])

    async def test_render_reconnect_conflict_and_confirmed_restore(self):
        state = await self.start()
        self.assertEqual(state["output_mode"], "physical_candidate")
        self.assertFalse(state["hardware_qualified"])
        self.assertEqual(state["enrolled_devices"], ["lamp"])
        self.assertIn("lamp", state["targets"])
        session = state["sessions"][0]
        msg, _ = await self.receive()
        self.assertEqual(msg["method"], "set_scene")
        _, latest = await self.request(path="/v1/state")
        self.assertEqual(latest["transport_status"]["lamp"]["outcome"], "submitted_unverified")
        self.assertEqual(latest["sessions"][0]["id"], session["id"])
        _, replay = await self.request(self.start_body())
        self.assertEqual(len(replay["sessions"]), 1)
        self.assertEqual((await self.request(self.start_body("other")))[0], 409)
        stop = {"op": "stop", "session_id": session["id"], "revision": session["revision"]}
        self.authority.value = DeviceState(False, ORIGINAL.target)
        _, end = await self.request(stop)
        self.assertEqual(end["sessions"][0]["phase"], "stopped")
        self.assertEqual(end["targets"], {})
        self.assertEqual(self.authority.writes, [ORIGINAL])
        self.assertEqual(self.authority.value, ORIGINAL)
        self.assertIsNone(self.runtime.manager.owner("lamp"))

    async def test_unconfirmed_restore_holds_lease_until_retry(self):
        state = await self.start()
        s = state["sessions"][0]
        self.authority.apply = False
        self.authority.value = DeviceState(False, ORIGINAL.target)
        stop = {"op": "stop", "session_id": s["id"], "revision": s["revision"]}
        _, pending = await self.request(stop)
        self.assertEqual(pending["sessions"][0]["phase"], "stopping")
        self.assertEqual(self.runtime.manager.owner("lamp"), s["id"])
        self.assertEqual((await self.request(self.start_body("other")))[0], 409)
        self.assertEqual((await self.request(stop))[0], 409)
        self.authority.apply = True
        _, checked = await self.request({**stop,"revision":pending["sessions"][0]["revision"]})
        self.assertEqual(checked["sessions"][0]["phase"],"stopping")
        _, end = await self.request({**stop, "revision": checked["sessions"][0]["revision"],
                   "retry_devices":["lamp"],"confirm_restore_retry":True})
        self.assertEqual(end["sessions"][0]["phase"], "stopped")

    async def test_manual_handover_idempotent_never_restores(self):
        state = await self.start()
        s = state["sessions"][0]
        command = {"op": "manual_set", "request_id": "manual", "device_id": "lamp", "state": MANUAL}
        _, end = await self.request(command)
        self.assertEqual(end["manual_result"], "confirmed")
        self.assertEqual(end["sessions"][0]["phase"], "stopped")
        self.assertEqual(end["targets"], {})
        _, replay = await self.request(command)
        self.assertEqual(replay["manual_result"], "confirmed")
        self.assertEqual(len(self.authority.writes), 1)
        self.assertEqual((await self.request({**command, "state": {**MANUAL, "power": False}}))[0], 400)
        await self.request({"op": "stop", "session_id": s["id"], "revision": end["sessions"][0]["revision"]})
        self.assertEqual(len(self.authority.writes), 1)
        self.assertFalse(self.runtime.physical._adapters["lamp"].transport.ready)

    async def test_direct_command_never_takes_over_new_session(self):
        session = (await self.start())["sessions"][0]
        body = {"op": "manual_off", "device_id": "lamp", "request_id": "direct",
                "require_unleased": True}
        for invalid in [False, 1, None, "true"]:
            self.assertEqual((await self.request({**body, "require_unleased": invalid}))[0], 400)
        code, result = await self.request(body)
        self.assertEqual(code, 409)
        self.assertEqual(result["error"], "device_conflict")
        self.assertEqual(self.runtime.manager.owner("lamp"), session["id"])
        self.assertEqual(self.authority.writes, [])
        await self.request({"op": "stop", "session_id": session["id"], "revision": session["revision"]})
        self.assertIsNone(self.runtime.manager.owner("lamp"))
        before = list(self.authority.writes)
        self.assertEqual((await self.request(body))[1]["manual_result"], "unconfirmed")
        self.assertEqual(self.authority.writes, before)
        code, result = await self.request({**body, "request_id": "fresh"})
        self.assertEqual((code, result["manual_result"]), (200, "confirmed"))
        self.assertEqual(len(self.authority.writes), len(before) + 1)

    async def test_rejected_second_client_does_not_replace_first_receipt(self):
        entered, release = asyncio.Event(), asyncio.Event()
        write = self.authority.write

        async def hold(profile, state):
            entered.set()
            await release.wait()
            return await write(profile, state)

        self.authority.write = hold
        first = {"op": "manual_brightness", "device_id": "lamp",
                 "request_id": "first", "brightness_pct": 35}
        second = {"op": "manual_off", "device_id": "lamp", "request_id": "second"}
        task = asyncio.create_task(self.request(first))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            self.assertEqual((await self.request(second))[0], 409)
            _, state = await self.request(path="/v1/state")
            self.assertEqual(state["manual_receipts"]["lamp"]["request_id"], "first")
        finally:
            release.set()
            await task  # Simulate the client losing the direct response.
        _, state = await self.request(path="/v1/state")
        row = state["manual_receipts"]["lamp"]
        self.assertEqual((row["request_id"], row["outcome"]), ("first", "confirmed"))
        self.assertEqual(row["observation"]["state"]["target"]["brightness"], .35)
        self.assertEqual((await self.request(second))[1]["manual_result"], "unconfirmed")
        self.assertEqual(len(self.authority.writes), 1)

    async def test_manual_receipts_pending_and_confirmed_read_only(self):
        entered, release = asyncio.Event(), asyncio.Event()
        write = self.authority.write
        async def delayed(profile, state):
            entered.set()
            await release.wait()
            return await write(profile, state)
        self.authority.write = delayed
        command = {"op": "manual_set", "request_id": "late", "device_id": "lamp", "state": MANUAL}
        pending = asyncio.create_task(self.request(command))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            for _ in range(2):
                code, state = await self.request(path="/v1/state")
                self.assertEqual(code, 200)
                self.assertEqual(state["manual_receipts"], {"lamp": {
                    "request_id": "late", "op": "manual_set", "outcome": "pending"}})
                self.assertEqual(self.authority.writes, [])
        finally:
            release.set()
            code, result = await pending
        self.assertEqual(code, 200)
        self.assertEqual(result["manual_result"], "confirmed")
        _, state = await self.request(path="/v1/state")
        self.assertEqual(state["manual_receipts"]["lamp"], {
            "request_id": "late", "op": "manual_set", "outcome": "confirmed"})
        self.assertEqual(len(self.authority.writes), 1)
        self.authority.apply = False
        next_command = {**command, "request_id": "next", "state": {**MANUAL,
            "target": {"red": 1, "green": 0, "blue": 0, "brightness": .5}}}
        _, result = await self.request(next_command)
        self.assertEqual(result["manual_result"], "unconfirmed")
        _, result = await self.request(command)
        self.assertEqual(result["manual_result"], "confirmed")
        self.assertEqual(result["manual_receipts"]["lamp"], {
            "request_id": "next", "op": "manual_set", "outcome": "unconfirmed"})
        self.assertEqual(len(self.authority.writes), 2)

    async def test_manual_unconfirmed_is_not_replayed(self):
        await self.start()
        self.authority.apply = False
        command = {"op": "manual_set", "request_id": "manual", "device_id": "lamp", "state": MANUAL}
        _, first = await self.request(command)
        self.assertEqual(first["manual_result"], "unconfirmed")
        self.authority.apply = True
        _, second = await self.request(command)
        self.assertEqual(second["manual_result"], "unconfirmed")
        self.assertEqual(len(self.authority.writes), 1)

    async def test_manual_recheck_is_fresh_read_without_replay(self):
        self.authority.apply = False
        command = {"op": "manual_set", "request_id": "readback", "device_id": "lamp",
                   "state": MANUAL, "require_unleased": True}
        _, first = await self.request(command)
        self.assertEqual(first["manual_result"], "unconfirmed")
        self.assertEqual(len(self.authority.writes), 1)
        check = {**command, "recheck_only": True}
        code, result = await self.request(check)
        self.assertEqual(code, 200)
        self.assertEqual(result["manual_recheck"]["matches"], False)
        self.assertEqual(result["manual_recheck"]["observation"]["state"]["target"]["brightness"], .6)
        self.authority.value = self.authority.writes[0]
        code, result = await self.request(check)
        self.assertEqual(code, 200)
        self.assertEqual(result["manual_recheck"]["matches"], True)
        self.assertEqual(result["manual_recheck"]["request_id"], "readback")
        self.assertEqual(result["manual_receipts"]["lamp"]["outcome"], "unconfirmed")
        self.assertEqual(len(self.authority.writes), 1)

    async def test_manual_recheck_missing_mismatched_and_superseded_never_writes(self):
        command = {"op": "manual_set", "request_id": "old", "device_id": "lamp",
                   "state": MANUAL, "require_unleased": True}
        check = {**command, "recheck_only": True}
        self.assertNotEqual((await self.request(check))[0], 200)
        self.assertEqual(len(self.authority.writes), 0)
        self.authority.apply = False
        await self.request(command)
        self.assertNotEqual((await self.request({**check, "state": {**MANUAL, "power": False}}))[0], 200)
        self.assertNotEqual((await self.request({**check, "recheck_only": False}))[0], 200)
        self.assertNotEqual((await self.request({k:v for k,v in check.items() if k != "require_unleased"}))[0], 200)
        await self.request({**command, "request_id": "new"})
        self.assertNotEqual((await self.request(check))[0], 200)
        self.assertEqual(len(self.authority.writes), 2)

    async def test_manual_recheck_active_lease_and_bad_identity_never_writes(self):
        command = {"op": "manual_set", "request_id": "old", "device_id": "lamp",
                   "state": MANUAL, "require_unleased": True}
        self.authority.apply = False
        await self.request(command)
        check = {**command, "recheck_only": True}
        self.authority.wrong = True
        self.assertNotEqual((await self.request(check))[0], 200)
        self.assertFalse(self.runtime.physical._reserved)
        self.authority.wrong = False
        session = (await self.start())["sessions"][0]
        self.assertEqual((await self.request(check))[0], 409)
        self.assertEqual(self.runtime.manager.owner("lamp"), session["id"])
        self.assertEqual(len(self.authority.writes), 1)

    async def test_manual_recheck_during_write_is_not_a_second_write(self):
        entered, release = asyncio.Event(), asyncio.Event()
        write = self.authority.write
        async def hold(profile, state):
            entered.set()
            await release.wait()
            return await write(profile, state)
        self.authority.write = hold
        command = {"op": "manual_set", "request_id": "waiting", "device_id": "lamp",
                   "state": MANUAL, "require_unleased": True}
        task = asyncio.create_task(self.request(command))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            self.assertNotEqual((await self.request({**command, "recheck_only": True}))[0], 200)
            self.assertEqual(self.authority.writes, [])
        finally:
            release.set()
            await task
        self.assertEqual(len(self.authority.writes), 1)

    async def test_srgb_manual_state_exact_and_invalid_before_detach(self):
        await self.start()
        command = {"op": "manual_set", "request_id": "rgb", "device_id": "lamp",
                   "state": {"power": True, "rgb": [64, 128, 255], "brightness_pct": 71}}
        for bad in ({"rgb": [True, 128, 255]}, {"rgb": [256, 0, 0]},
                    {"brightness_pct": 0}, {"brightness_pct": 50.5}):
            code, _ = await self.request({**command, "state": {**command["state"], **bad}})
            self.assertEqual(code, 400)
        self.assertIsNotNone(self.runtime.manager.owner("lamp"))
        self.assertEqual(self.authority.writes, [])
        code, result = await self.request(command)
        self.assertEqual(code, 200)
        self.assertEqual(result["manual_result"], "confirmed")
        self.assertEqual(self.authority.writes, [DeviceState(True, LightTarget(
            linear_channel(64), linear_channel(128), 1, .71))])
        await self.request(command)
        self.assertEqual(len(self.authority.writes), 1)

    async def test_manual_off_uses_fresh_target_and_never_replays(self):
        await self.start()
        current = DeviceState(True, LightTarget(.2, .4, .8, .51))
        self.authority.value = current
        command = {"op": "manual_off", "request_id": "off", "device_id": "lamp"}
        code, result = await self.request(command)
        self.assertEqual(code, 200)
        self.assertEqual(result["manual_result"], "confirmed")
        self.assertEqual(self.authority.writes, [DeviceState(False, current.target)])
        self.assertIsNone(self.runtime.manager.owner("lamp"))
        self.assertEqual(result["targets"], {})
        await self.request(command)
        self.assertEqual(len(self.authority.writes), 1)
        self.assertEqual((await self.request({**command, "op": "manual_set", "state": MANUAL}))[0], 400)

    async def test_manual_on_preserves_fresh_target_and_fences_replay(self):
        await self.start()
        current = DeviceState(False, LightTarget(.2, .4, .8, .51))
        self.authority.value = current
        command = {"op": "manual_on", "request_id": "on", "device_id": "lamp"}
        code, result = await self.request(command)
        self.assertEqual(code, 200)
        self.assertEqual(result["manual_result"], "confirmed")
        self.assertEqual(self.authority.writes, [DeviceState(True, current.target)])
        self.assertIsNone(self.runtime.manager.owner("lamp"))
        self.assertEqual(result["targets"], {})
        await self.request(command)
        self.assertEqual(len(self.authority.writes), 1)
        self.assertEqual((await self.request({**command, "op": "manual_off"}))[0], 400)

    async def test_manual_brightness_preserves_fresh_colour_and_fences_replay(self):
        await self.start()
        current=DeviceState(False,LightTarget(.2,.4,.8,.51))
        self.authority.value=current
        payload={"op":"manual_brightness","request_id":"brightness","device_id":"lamp","brightness_pct":37}
        code,result=await self.request(payload)
        self.assertEqual(code,200)
        self.assertEqual(result["manual_result"],"confirmed")
        self.assertEqual(result["manual_observation"],{"device_id":"lamp","state":{"power":True,"target":{"red":.2,"green":.4,"blue":.8,"brightness":.37},"kelvin":None,"native_hsv":None}})
        self.assertEqual(result["manual_receipts"]["lamp"], {"request_id":"brightness","op":"manual_brightness","outcome":"confirmed","observation":result["manual_observation"]})
        self.assertEqual(self.authority.writes,[DeviceState(True,LightTarget(.2,.4,.8,.37))])
        self.assertIsNone(self.runtime.manager.owner("lamp"))
        self.assertEqual((await self.request(payload))[0],200)
        self.assertEqual(len(self.authority.writes),1)
        self.assertEqual((await self.request({**payload,"brightness_pct":38}))[0],400)
        for invalid in (True,0,101,12.5):
            self.assertEqual((await self.request({**payload,"request_id":"invalid","brightness_pct":invalid}))[0],400)
        self.assertEqual(len(self.authority.writes),1)

    async def test_shutdown_closes_local_transport_without_restore_claim(self):
        await self.start()
        await self.server.close()
        self.assertFalse(self.runtime.physical._adapters["lamp"].transport.ready)
        self.assertEqual(self.authority.writes, [])

    async def test_auto_end_unconfirmed_never_retries_until_explicit_stop(self):
        leaf={"kind":"static","period_seconds":4,"brightness":1,"color":[1,0,0],"width":.25}
        raw={**leaf,"kind":"timeline","loop":False,"auto_end":True,"tracks":[
            {"name":"Test","devices":["lamp"],"clips":[{"start":0,"duration":60,
             "fade_in":0,"fade_out":0,"keyframes":[],"layer":{"effect":leaf,"opacity":1,"blend":"over"}}]}]}
        task=asyncio.create_task(self.request({**self.start_body(),"effect":raw}))
        msg,addr=await self.receive()
        self.assertEqual(msg["method"],"udp_sess_new")
        self.peer.sendto(json.dumps({"id":msg["id"],"method":"udp_sess_token","params":{"token":"a"*32}}).encode(),addr)
        code,state=await task
        self.assertEqual(code,200)
        s=state["sessions"][0]
        self.authority.apply=False
        self.authority.value=DeviceState(False,ORIGINAL.target)
        code,state=await self.request(dict(op="timeline_control",session_id=s["id"],revision=s["revision"],action="seek",position=60.))
        self.assertEqual(code,200)
        async with asyncio.timeout(2):
            while self.runtime._ending:
                await asyncio.sleep(.01)
        self.assertEqual(self.authority.writes,[ORIGINAL])
        self.assertEqual(self.runtime.manager.owner("lamp"),s["id"])
        for _ in range(5):
            self.runtime.tick()
            await asyncio.sleep(0)
        self.assertEqual(self.authority.writes,[ORIGINAL])
        self.assertEqual(self.runtime.manager.snapshot(s["id"]).phase,"stopping")
        self.authority.apply=True
        code,state=await self.request(dict(op="stop",session_id=s["id"],revision=self.runtime.manager.snapshot(s["id"]).revision))
        self.assertEqual(code,200)
        self.assertEqual(state["sessions"][0]["phase"],"stopping")
        self.assertEqual(self.authority.writes,[ORIGINAL])
        code,state=await self.request(dict(op="stop",session_id=s["id"],revision=self.runtime.manager.snapshot(s["id"]).revision,
            retry_devices=["lamp"],confirm_restore_retry=True))
        self.assertEqual(code,200)
        self.assertEqual(state["sessions"][0]["phase"],"stopped")
        self.assertEqual(self.authority.writes,[ORIGINAL,ORIGINAL])
