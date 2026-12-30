"""Production adapter transactions with an injected SDK peer; not hardware."""
import asyncio
import json
from pathlib import Path
from dataclasses import replace
import tempfile
import unittest
from unittest.mock import patch

from engine.lightcadence_engine.deployment import configured_runtime
from engine.lightcadence_engine.effects import LightTarget
from engine.lightcadence_engine.enrollment import ChromaProfile
from engine.lightcadence_engine.recovery import RecoveryJournal
from engine.lightcadence_engine.sessions import DeviceState, StopPolicy
from engine.lightcadence_engine.tuya_lan import (
    TuyaBinding, TuyaError, TuyaStatePort, _factory, compose_mixed_candidate,
    decode_state, project_state,
)


def binding():
    return TuyaBinding(ChromaProfile("tuya", "ha-tuya", "synthetic", "1",
        "127.0.0.2", 0., 6668, "tuya_v35"), "synthetic-only",
        "synthetic1234567", 20, 21, 24)


class SdkPeer:
    def __init__(self):
        self.dps = {"20": True, "21": "colour", "24": "00fa00000320"}
        self.writes = []
        self.connections = []
        self.status_reads=[]
        self.fail = False
        self.apply = True

    def __call__(self, b, timeout):
        device = SdkDevice(self)
        self.connections.append(device)
        return device


class SdkDevice:
    def __init__(self, peer):
        self.peer = peer
        self.closed = False
        self.retry_limit = 1
        self.cmd_retcode = None

    def status(self):
        assert not self.closed
        self.cmd_retcode = 0
        self.peer.status_reads.append(self)
        return {"dps": dict(self.peer.dps)}

    def set_socketRetryLimit(self, n):
        self.retry_limit = n

    def set_multiple_values(self, values, nowait=False):
        assert not self.closed and not nowait and self.retry_limit == 0
        self.peer.writes.append(dict(values))
        if self.peer.apply:
            self.peer.dps.update(values)
        self.cmd_retcode = 1 if self.peer.fail else 0
        return {"Err": "synthetic"} if self.peer.fail else None

    def close(self):
        self.closed = True


def start_body():
    return {"op": "start", "request_id": "start", "zone_id": "zone", "devices": ["tuya"],
            "effect": {"kind": "static", "color": [0, 1, 0], "brightness": .8}}


class TuyaTests(unittest.IsolatedAsyncioTestCase):
    async def test_pinned_real_sdk_constructor_no_socket_or_retry(self):
        import tinytuya
        self.assertEqual(tinytuya.__version__, "1.21.0")
        with patch("socket.socket", side_effect=AssertionError("network forbidden")):
            dev = _factory(binding(), .5)
            try:
                self.assertFalse(dev.auto_ip)
                self.assertEqual(dev.version, 3.5)
                self.assertTrue(dev.socketPersistent)
                self.assertEqual(dev.socketRetryLimit, 1)
                self.assertEqual(dev.sendRetryLimit, 0)
                self.assertFalse(dev.retry)
            finally:
                dev.close()

    async def test_scene_power_only_no_hsv_write_or_retry(self):
        peer=SdkPeer()
        original=dict(peer.dps)
        runtime=compose_mixed_candidate([], [binding()],enabled=True,factory=peer)
        try:
            start=dict(op="calibration_scene_start",revision=0,request_id="off",devices=["tuya"],targets={"tuya":{"state":"off"}})
            session=(await runtime.command(start))["sessions"][0]
            await runtime.physical.output.drain()
            self.assertEqual(peer.writes,[{"20":False}])
            self.assertEqual(peer.dps,{**original,"20":False})
            switched=(await runtime.command(dict(op="calibration_scene_switch",session_id=session["id"],revision=session["revision"],variant="B")))["sessions"][0]
            await runtime.physical.output.drain()
            self.assertEqual(peer.writes,[{"20":False}])
            await runtime.command(dict(op="stop",session_id=session["id"],revision=switched["revision"]))
            self.assertEqual(peer.dps,original)
            peer.apply=False
            session=next(s for s in (await runtime.command({**start,"request_id":"uncertain"}))["sessions"] if s["phase"]=="running")
            await runtime.physical.output.drain()
            before=len(peer.writes)
            runtime.tick();await runtime.physical.output.drain()
            self.assertEqual(len(peer.writes),before)
            self.assertEqual(runtime.state()["transport_status"]["tuya"]["outcome"],"transport_error")
            await runtime.command(dict(op="stop",session_id=session["id"],revision=session["revision"]))
        finally: await runtime.close()

    async def test_exact_native_restore_and_coalescing(self):
        peer = SdkPeer()
        original = dict(peer.dps)
        runtime = compose_mixed_candidate([], [binding()], enabled=True, factory=peer)
        try:
            state = await runtime.command(start_body())
            await runtime.physical.output.drain()
            self.assertEqual(peer.dps["24"], "007803e80320")
            self.assertEqual(len(peer.connections), 2)
            self.assertEqual(len(peer.writes), 1)
            self.assertEqual(peer.status_reads,[peer.connections[0],peer.connections[1],peer.connections[1]])
            session=state["sessions"][0]
            report=runtime.state()["tuya_static_readback"]["tuya"]
            self.assertEqual(report,{"session_id":session["id"],"generation":session["generation"],
                "sequence":report["sequence"],"outcome":"confirmed","expected_hsv":"007803e80320",
                "reported_hsv":"007803e80320","reported_power":True})
            runtime.tick()
            await runtime.physical.output.drain()
            self.assertEqual(len(peer.writes), 1)
            metrics = runtime.state()["transport_metrics"]["tuya"]
            self.assertEqual((metrics["submitted"], metrics["deduplicated"]), (1, 1))
            self.assertEqual(runtime.state()["transport_status"]["tuya"]["outcome"], "deduplicated_unverified")
            self.assertEqual(len(peer.status_reads),3)
            self.assertEqual(runtime.state()["tuya_static_readback"]["tuya"],report)
            session = state["sessions"][0]
            end = await runtime.command({"op": "stop", "session_id": session["id"],
                                         "revision": session["revision"]})
            self.assertEqual(end["sessions"][0]["phase"], "stopped")
            self.assertEqual(peer.dps, original)
            self.assertTrue(all(d.closed for d in peer.connections))
            self.assertIsNone(runtime.manager.owner("tuya"))
            self.assertEqual(runtime.state()["tuya_static_readback"],{})
        finally:
            await runtime.close()

    async def test_live_static_keeps_original_lease_and_restore(self):
        peer=SdkPeer()
        original=dict(peer.dps)
        with tempfile.TemporaryDirectory() as root:
            journal=RecoveryJournal(root,{"tuya":"binding"})
            runtime=compose_mixed_candidate([], [binding()],enabled=True,factory=peer,journal=journal)
            try:
                state=await runtime.command(start_body())
                session=state["sessions"][0]
                await runtime.physical.output.drain()
                record=dict(journal.records["tuya"])
                payload={"op":"live_static","session_id":session["id"],"revision":session["revision"],
                         "color":[0,0,1],"brightness":.3}
                result=await runtime.command(payload)
                await runtime.physical.output.drain()
                row=result["sessions"][0]
                self.assertEqual(row["id"],session["id"])
                self.assertEqual(row["generation"],session["generation"]+1)
                self.assertEqual(row["revision"],session["revision"]+1)
                self.assertEqual(runtime.manager.owner("tuya"),session["id"])
                self.assertEqual(journal.records["tuya"],record)
                self.assertEqual(peer.dps["24"],"00f003e8012c")
                self.assertEqual(len(peer.connections),2)
                self.assertEqual(runtime.state()["tuya_static_readback"]["tuya"]["outcome"],"confirmed")
                with self.assertRaises(ValueError):
                    await runtime.command(payload)
                with self.assertRaises(ValueError):
                    await runtime.command({**payload,"revision":row["revision"],"color":[0,0,0]})
                same=await runtime.command({**payload,"revision":row["revision"]})
                self.assertEqual(same["sessions"][0]["revision"],row["revision"])
                await runtime.physical.output.drain()
                self.assertEqual(len(peer.writes),2)
                await runtime.command({"op":"stop","session_id":row["id"],"revision":row["revision"]})
                self.assertEqual(peer.dps,original)
                self.assertNotIn("tuya",journal.records)
            finally:
                await runtime.close()

    async def test_reference_calibration_readback_and_unchanged_peer_evidence(self):
        a,b=SdkPeer(),SdkPeer()
        original_a,original_b=dict(a.dps),dict(b.dps)
        first=binding()
        second=replace(first,profile=replace(first.profile,device_id="other",ha_registry_id="ha-other",host="127.0.0.3"),lan_id="synthetic-other")
        with tempfile.TemporaryDirectory() as root:
            journal=RecoveryJournal(root,{"tuya":"binding","other":"other-binding"})
            runtime=compose_mixed_candidate([], [first,second],enabled=True,
                factory=lambda profile,timeout:(a if profile.profile.device_id=="tuya" else b)(profile,timeout),journal=journal)
            try:
                targets={"tuya":{"rgb":[255,0,0],"brightness":.5},"other":{"rgb":[255,0,0],"brightness":.5}}
                start=await runtime.command({"op":"calibration_start","request_id":"cal","devices":["tuya","other"],"reference":"other","targets":targets})
                row=start["sessions"][0]
                await runtime.physical.output.drain()
                reports=runtime.state()["tuya_static_readback"]
                self.assertEqual(set(reports),{"tuya","other"})
                self.assertTrue(all(v["outcome"]=="confirmed" for v in reports.values()))
                reads_a,reads_b=len(a.status_reads),len(b.status_reads)
                # Change only the comparison lamp; reference evidence is retained, no fresh read.
                targets["tuya"]={"rgb":[0,0,255],"brightness":.4}
                adjusted=await runtime.command({"op":"calibration_adjust","session_id":row["id"],"revision":row["revision"],"targets":targets})
                row=adjusted["sessions"][0]
                await runtime.physical.output.drain()
                reports=runtime.state()["tuya_static_readback"]
                self.assertEqual(len(a.status_reads),reads_a+1)
                self.assertEqual(len(b.status_reads),reads_b)
                self.assertEqual(reports["other"]["generation"],row["generation"])
                self.assertLess(reports["other"]["readback_generation"],row["generation"])
                self.assertEqual(reports["tuya"]["outcome"],"confirmed")
                # ACK without applied colour must fail the current point; retain recovery.
                a.apply=False
                targets["tuya"]={"rgb":[0,255,0],"brightness":.6}
                adjusted=await runtime.command({"op":"calibration_adjust","session_id":row["id"],"revision":row["revision"],"targets":targets})
                row=adjusted["sessions"][0]
                await runtime.physical.output.drain()
                self.assertEqual(runtime.state()["tuya_static_readback"]["tuya"]["outcome"],"unconfirmed")
                self.assertEqual(runtime.state()["transport_status"]["tuya"]["outcome"],"transport_error")
                self.assertIn("tuya",journal.records)
                writes=len(a.writes)
                runtime.tick();await runtime.physical.output.drain()
                self.assertEqual(len(a.writes),writes)
                a.apply=True
                await runtime.command({"op":"stop","session_id":row["id"],"revision":row["revision"]})
                self.assertEqual(a.dps,original_a);self.assertEqual(b.dps,original_b)
                self.assertFalse(journal.records)
            finally:
                await runtime.close()

    async def test_static_readback_refuses_ack_without_applied_target_and_no_dynamic_polling(self):
        peer=SdkPeer()
        original=dict(peer.dps)
        with tempfile.TemporaryDirectory() as root:
            journal=RecoveryJournal(root,{"tuya":"binding"})
            runtime=compose_mixed_candidate([], [binding()],enabled=True,factory=peer,journal=journal)
            try:
                peer.apply=False
                state=await runtime.command(start_body())
                session=state["sessions"][0]
                await runtime.physical.output.drain()
                report=runtime.state()["tuya_static_readback"]["tuya"]
                self.assertEqual(report["outcome"],"unconfirmed")
                self.assertEqual(report["reported_hsv"],original["24"])
                self.assertNotEqual(report["reported_hsv"],report["expected_hsv"])
                self.assertEqual(runtime.state()["transport_status"]["tuya"]["outcome"],"transport_error")
                self.assertTrue(peer.connections[1].closed)
                self.assertIn("tuya",journal.records)
                for _ in range(3):
                    runtime.tick()
                    await runtime.physical.output.drain()
                self.assertEqual((len(peer.writes),len(peer.connections),len(peer.status_reads)),(1,2,3))
                end=await runtime.command({"op":"stop","session_id":session["id"],"revision":session["revision"]})
                self.assertEqual(end["sessions"][0]["phase"],"stopped")
                self.assertEqual(peer.dps,original)
                self.assertNotIn("tuya",journal.records)
                self.assertEqual(runtime.state()["tuya_static_readback"],{})
                peer.apply=True
                reads=len(peer.status_reads)
                dynamic=await runtime.command({**start_body(),"request_id":"dynamic",
                    "effect":{"kind":"rainbow","brightness":.25,"period_seconds":4}})
                active=next(row for row in dynamic["sessions"] if row["phase"]=="running")
                await runtime.physical.output.drain()
                runtime.tick()
                await runtime.physical.output.drain()
                self.assertEqual(len(peer.status_reads),reads+2)
                self.assertEqual(runtime.state()["tuya_static_readback"],{})
                await runtime.command({"op":"stop","session_id":active["id"],"revision":active["revision"]})
                self.assertEqual(peer.dps,original)
            finally:
                await runtime.close()

    async def test_tuya_changed_snapshot_refuses_before_output_and_preserves_new_state(self):
        # The second already-existing status transaction is the acquisition
        # on the persistent socket. No new status round trip is introduced.
        for change in ({"20":False},{"24":"00fb00000320"},{"24":"00fa00010320"}):
            with self.subTest(change=change),tempfile.TemporaryDirectory() as root:
                class ChangingPeer(SdkPeer):
                    def __call__(self,b,timeout):
                        if len(self.connections)==1:
                            self.dps.update(change)
                        return super().__call__(b,timeout)
                peer=ChangingPeer()
                original=dict(peer.dps)
                current={**original,**change}
                journal=RecoveryJournal(root,{"tuya":"binding"})
                runtime=compose_mixed_candidate([], [binding()],enabled=True,journal=journal,factory=peer)
                try:
                    with self.assertRaises(TuyaError) as caught:
                        await runtime.command(start_body())
                    self.assertEqual(caught.exception.admission_details.failures,
                                     ({"device_id":"tuya","phase":"transport_acquire","reason":"tuya_snapshot_changed"},))
                    self.assertEqual(len(peer.connections),2)
                    self.assertTrue(all(c.closed for c in peer.connections))
                    self.assertEqual(peer.writes,[])
                    self.assertEqual(peer.dps,current)
                    self.assertEqual(runtime.manager.snapshots(),())
                    self.assertIsNone(runtime.manager.owner("tuya"))
                    self.assertFalse(runtime.physical._reserved)
                    self.assertFalse(journal.snapshot())
                    # A separate, explicit attempt after the external state
                    # has settled must capture that newer baseline.
                    state=await runtime.command({**start_body(),"request_id":"explicit-after-check"})
                    await runtime.physical.output.drain()
                    session=state["sessions"][0]
                    self.assertEqual(len(peer.connections),4)
                    self.assertEqual(len(peer.writes),1)
                    result=await runtime.command({"op":"stop","session_id":session["id"],"revision":session["revision"]})
                    self.assertEqual(result["sessions"][0]["phase"],"stopped")
                    self.assertEqual(peer.dps,current)
                    self.assertTrue(all(c.closed for c in peer.connections))
                    self.assertFalse(journal.snapshot())
                finally:
                    await runtime.close()

    async def test_snapshot_refusal_distinguishes_mode_mapping_and_invalid_values(self):
        peer = SdkPeer()
        runtime = compose_mixed_candidate([], [binding()], enabled=True, factory=peer)
        original = dict(peer.dps)
        try:
            for index, (dps, reason) in enumerate((
                    ({**original, "21": "scene"}, "unsupported_or_external_mode"),
                    ({**original, "21": "white"}, "unsupported_or_external_mode"),
                    ({k: v for k, v in original.items() if k != "24"}, "incomplete_state"),
                    ({**original, "20": 1}, "invalid_state"),
                    ({**original, "24": "private-invalid-data"}, "native_hsv_invalid"),
                    ({**original, "24": "ffff00000320"}, "native_hsv_invalid"))):
                peer.dps = dps
                with self.assertRaises(TuyaError) as caught:
                    await runtime.command({**start_body(), "request_id": "refusal-" + str(index)})
                self.assertEqual(caught.exception.admission_details.failures,
                    ({"device_id": "tuya", "phase": "state_read", "reason": reason},))
                self.assertNotIn("private-invalid-data", str(caught.exception))
                self.assertEqual(peer.writes, [])
                self.assertEqual(runtime.manager.snapshots(), ())
                self.assertTrue(all(c.closed for c in peer.connections))
                self.assertFalse(runtime.physical._reserved)
            peer.dps = original
            await runtime.command({**start_body(), "request_id": "valid-after-refusals"})
            await runtime.physical.output.drain()
            self.assertIsNotNone(runtime.manager.owner("tuya"))
        finally:
            await runtime.close()

    async def test_invalid_mode_and_uncertain_output_no_reconnect(self):
        peer = SdkPeer()
        runtime = compose_mixed_candidate([], [binding()], enabled=True, factory=peer)
        try:
            peer.dps["21"] = "scene"
            with self.assertRaises(TuyaError):
                await runtime.command(start_body())
            self.assertEqual(peer.writes, [])
            self.assertEqual(runtime.manager.snapshots(), ())
            peer.dps["21"] = "colour"
            # The first request never acquired a lease, so a different ID is safe.
            peer.fail = True
            await runtime.command({**start_body(), "request_id": "next"})
            await runtime.physical.output.drain()
            writes, connections = len(peer.writes), len(peer.connections)
            for _ in range(3):
                runtime.tick()
                await runtime.physical.output.drain()
            self.assertEqual(len(peer.writes), writes)
            self.assertEqual(len(peer.connections), connections)
            self.assertEqual(writes, 1)
            diagnostics=runtime.state()["transport_metrics"]["tuya"]
            self.assertEqual(diagnostics["last_error_category"],"tuya_write_retcode")
            self.assertEqual(diagnostics["last_error_stage"],"frame")
            self.assertTrue(diagnostics["terminal_fenced"])
            self.assertFalse(diagnostics["recovery_pending"])
            self.assertEqual(diagnostics["recovery_attempts"],0)
            self.assertIsNotNone(runtime.manager.owner("tuya"))
        finally:
            await runtime.close()

    async def test_manual_quantization_and_independent_readback(self):
        peer = SdkPeer()
        runtime = compose_mixed_candidate([], [binding()], enabled=True, factory=peer)
        try:
            await runtime.command(start_body())
            await runtime.physical.output.drain()
            requested = DeviceState(True, LightTarget(.7, .1, .3, .42))
            expected = project_state(requested)
            self.assertEqual(await runtime.physical.manual_set("tuya", requested), "confirmed")
            self.assertEqual(peer.dps["24"], expected.native_hsv)
            self.assertIsNone(runtime.manager.owner("tuya"))
            peer.apply = False
            self.assertEqual(await runtime.physical.manual_set("tuya",
                DeviceState(True, LightTarget(1, 0, 0, .6))), "unconfirmed")
            self.assertEqual(peer.dps["24"], expected.native_hsv)
            peer.apply = True
            self.assertEqual(await runtime.physical.manual_off("tuya"), "confirmed")
            self.assertFalse(peer.dps["20"])
            self.assertEqual(peer.dps["24"], expected.native_hsv)
            result,observed=await runtime.physical.manual_brightness("tuya",38)
            self.assertEqual(result,"confirmed")
            self.assertEqual(observed.native_hsv,expected.native_hsv[:8]+"017c")
            self.assertTrue(peer.dps["20"])
            self.assertEqual(peer.dps["24"],observed.native_hsv)
            self.assertEqual(await runtime.physical.manual_off("tuya"),"confirmed")
            before = len(peer.writes)
            port = runtime.physical._adapters["tuya"].state_port
            self.assertFalse(await port.write(binding().profile,
                decode_state(False, "000003e80100")))
            self.assertEqual(len(peer.writes), before)
        finally:
            await runtime.close()

    async def test_journal_and_strict_owner_file(self):
        b = binding()
        with tempfile.TemporaryDirectory() as directory:
            j = RecoveryJournal(directory, {"tuya": "binding"})
            state = decode_state(False, "016800000000")
            j.add({"tuya": state}, StopPolicy.RESTORE)
            j.close()
            j = RecoveryJournal(directory, {"tuya": "binding"})
            try:
                record = j.snapshot()[0]
                self.assertEqual(record["original"]["native_hsv"], "016800000000")
                self.assertEqual(j.prepare_recovery("tuya", record["record_id"]), state)
                j.remove(["tuya"])
            finally:
                j.close()
            path = Path(directory) / "devices.json"
            env = {"LIGHTCADENCE_MODE": "physical_candidate", "LIGHTCADENCE_DEVICE_FILE": str(path),
                   "LIGHTCADENCE_JOURNAL_DIR": directory}
            item = {"ha_registry_id": "tuya", "model": "synthetic", "firmware": "1",
                    "host": "127.0.0.2", "interval": .1, "lan_id": b.lan_id, "transport": "tuya_v35",
                    "tuya": {"local_key": b.local_key, "power_dp": 20, "mode_dp": 21, "colour_dp": 24}}
            def save(devices):
                path.write_text(json.dumps({"schema_version": 1, "owner_hardware_test": True,
                    "devices": devices}))
            save([item])
            with patch("socket.socket", side_effect=AssertionError("network forbidden")):
                runtime = configured_runtime(env)
                try:
                    serialized = json.dumps(runtime.state())
                    self.assertNotIn(b.local_key, serialized)
                    self.assertNotIn(b.lan_id, serialized)
                    self.assertEqual(runtime.state()["device_transports"]["tuya"]["kind"], "tuya_v35")
                finally:
                    await runtime.close()
            for changed in ({**item, "tuya": {**item["tuya"], "mode_dp": 20}},
                            {**item, "tuya": {**item["tuya"], "local_key": ""}},
                            {**item, "chroma_port": 55444}, {**item, "host": "8.8.8.8"}):
                save([changed])
                with self.assertRaises(ValueError):
                    configured_runtime(env)
