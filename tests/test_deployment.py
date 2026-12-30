"""Offline tests for the owner-local deployment boundary and real API admission."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.lightcadence_engine.deployment import configured_runtime, prepare_tuya_extension, prepare_native_extension
from engine.lightcadence_engine.server import check_configuration, create_configured_app, RUNTIME
from engine.lightcadence_engine.runtime import PhysicalRuntime, PreviewRuntime


class DeploymentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "devices.json"
        self.env = {"LIGHTCADENCE_MODE": "physical_candidate", "LIGHTCADENCE_DEVICE_FILE": str(self.path), "LIGHTCADENCE_JOURNAL_DIR": tmp.name}
        self.device = {"ha_registry_id": "synthetic", "model": "synthetic", "firmware": "1",
                       "host": "127.0.0.1", "interval": .02, "lan_id": "0x1234"}
        self.document = {"schema_version": 1, "owner_hardware_test": True, "devices": [self.device]}

    def save(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")

    async def test_default_preview_and_mode_mismatch(self):
        self.assertIs(type(configured_runtime({})), PreviewRuntime)
        for env in ({"LIGHTCADENCE_DEVICE_FILE": str(self.path)}, {"LIGHTCADENCE_MODE": "physical_candidate"},
                    {"LIGHTCADENCE_MODE": "typo"}):
            with self.assertRaises(ValueError):
                configured_runtime(env)

    async def test_explicit_binding_constructs_without_socket(self):
        self.save(self.document)
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            runtime = configured_runtime(self.env)
            self.assertIsInstance(runtime, PhysicalRuntime)
            self.assertEqual(runtime.state()["enrolled_devices"], ("synthetic",))
            self.assertFalse(runtime.state()["hardware_qualified"])
            await runtime.close()

    async def test_explicit_tcp_profile_requires_documented_cadence(self):
        self.save({**self.document, "devices": [{**self.device, "transport": "yeelight_tcp", "interval": 1.0}]})
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            runtime = configured_runtime(self.env)
            self.assertEqual(runtime.state()["device_transports"]["synthetic"], {"kind": "yeelight_tcp", "interval_seconds": 1.0})
            await runtime.close()
        for changes in ({"transport": "yeelight_tcp", "interval": .02}, {"transport": "unknown"},
                        {"transport": "yeelight_tcp", "interval": 1., "chroma_port": 55444}, {"host": 2130706433}):
            self.save({**self.document, "devices": [{**self.device, **changes}]})
            with self.assertRaises(ValueError):
                configured_runtime(self.env)

    async def test_owner_local_external_reserve_is_explicit_and_no_io(self):
        self.save({**self.document,"devices":[{**self.device,"external_reserve_per_minute":80}]})
        with patch("socket.socket",side_effect=AssertionError("unexpected network")):
            runtime=configured_runtime(self.env)
            budget=runtime.state()["communication_budgets"]["synthetic"]
            self.assertEqual(budget["local_limit"],64)
            self.assertEqual(budget["continuous_limit"],59)
            self.assertEqual(budget["attempts"],0)
            self.assertFalse(budget["external_traffic_observed"])
            await runtime.close()
        for value in (True,-1,140,1.5,"80"):
            self.save({**self.document,"devices":[{**self.device,"external_reserve_per_minute":value}]})
            with self.assertRaises(ValueError): configured_runtime(self.env)

    async def test_white_profile_explicit_range_and_transport(self):
        white = {**self.device, "transport": "yeelight_tcp", "interval": 1.,
                 "white_kelvin": 4000, "ct_min_kelvin": 2700, "ct_max_kelvin": 6500}
        self.save({**self.document, "devices": [white]})
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            runtime = configured_runtime(self.env)
            self.assertEqual(runtime.state()["device_transports"]["synthetic"]["white_kelvin"], 4000)
            await runtime.close()
        for changes in ({"white_kelvin": 2000}, {"ct_min_kelvin": None},
                        {"white_kelvin": True}, {"transport": "chroma_v2"}):
            self.save({**self.document, "devices": [{**white, **changes}]})
            with self.assertRaises(ValueError):
                configured_runtime(self.env)

    async def test_dual_mode_explicit_range_and_no_network(self):
        for transport, interval in (("chroma_v2", .02), ("yeelight_tcp", 1.)):
            dual = {**self.device, "transport": transport, "interval": interval,
                    "ct_min_kelvin": 2700, "ct_max_kelvin": 6500}
            self.save({**self.document, "devices": [dual]})
            with patch("socket.socket", side_effect=AssertionError("unexpected network")):
                runtime = configured_runtime(self.env)
                self.assertEqual(runtime.state()["device_transports"]["synthetic"],
                    {"kind": transport, "interval_seconds": interval, "dual_mode": True,
                     "ct_min_kelvin": 2700, "ct_max_kelvin": 6500})
                await runtime.close()
            for changes in ({"ct_min_kelvin": None}, {"ct_min_kelvin": True},
                            {"ct_min_kelvin": 7000}, {"ct_max_kelvin": 9000}):
                self.save({**self.document, "devices": [{**dual, **changes}]})
                with self.assertRaises(ValueError):
                    configured_runtime(self.env)

    async def test_invalid_local_documents_fail_closed(self):
        for doc in ({**self.document, "owner_hardware_test": False},
                    {**self.document, "schema_version": True},
                    {**self.document, "devices": []},
                    {**self.document, "devices": [self.device, self.device]},
                    {**self.document, "devices": [{**self.device, "host": "8.8.8.8"}]},
                    {**self.document, "devices": [{**self.device, "unexpected": True}]}):
            self.save(doc)
            with self.assertRaisesRegex(ValueError, "invalid owner-local"):
                configured_runtime(self.env)
        self.path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
        with self.assertRaises(ValueError):
            configured_runtime(self.env)

    async def test_read_only_preflight_for_physical_calibration(self):
        root = self.path.parent
        token = root / "token"
        token.write_text("synthetic_" + "a" * 32)
        library = root / "library"
        library.mkdir()
        self.save({**self.document, "devices": [{**self.device,
            "transport": "yeelight_tcp", "interval": 1.,
            "ct_min_kelvin": 2700, "ct_max_kelvin": 6500}]})
        env = {**self.env, "LIGHTCADENCE_TOKEN_FILE": str(token),
               "LIGHTCADENCE_LIBRARY_DIR": str(library)}
        def snapshot():
            return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        before = snapshot()
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            result = check_configuration(env)
        self.assertEqual(result, {"mode": "physical_candidate", "persistent_library": True,
            "devices": 1, "native_kelvin_devices": 1, "recovery_records": 0,
            "unmatched_recovery_records": 0, "hardware_qualified": False})
        self.assertEqual(snapshot(), before)
        self.assertFalse((root / "recovery.lock").exists())
        self.assertFalse((library / "library.lock").exists())
        # The original startup accepts the very same document.
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            runtime = configured_runtime(env)
            await runtime.close()
        before = snapshot()
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            self.assertEqual(check_configuration(env), result)
        self.assertEqual(snapshot(), before)

    async def test_preflight_reports_durable_maintenance_without_mutation(self):
        root=self.path.parent
        token=root/"token"
        token.write_text("synthetic_"+"a"*32)
        env={**self.env,"LIGHTCADENCE_TOKEN_FILE":str(token)}
        self.save(self.document)
        runtime=configured_runtime(self.env)
        runtime.physical.reserve_maintenance("synthetic")
        await runtime.close()
        journal=root/"recovery-v1.json"
        before=journal.read_bytes()
        with patch("socket.socket",side_effect=AssertionError("unexpected network")):
            result=check_configuration(env)
        self.assertEqual(result["maintenance_reservations"],1)
        self.assertEqual(result["unmatched_maintenance_reservations"],0)
        self.assertEqual(journal.read_bytes(),before)
        self.save({**self.document,"devices":[{**self.device,"firmware":"2"}]})
        self.assertEqual(check_configuration(env)["unmatched_maintenance_reservations"],1)
        self.assertEqual(journal.read_bytes(),before)

    async def test_preflight_invalid_input_and_pending_recovery(self):
        root = self.path.parent
        token = root / "token"
        token.write_text("synthetic_" + "a" * 32)
        env = {**self.env, "LIGHTCADENCE_TOKEN_FILE": str(token)}
        self.save(self.document)
        for changes in ({"LIGHTCADENCE_PORT": "0"}, {"LIGHTCADENCE_LIBRARY_DIR": str(root)},
                        {"LIGHTCADENCE_MODE": "preview"}, {"LIGHTCADENCE_DEVICE_FILE": str(root)}):
            with self.assertRaises(ValueError):
                check_configuration({**env, **changes})
        self.save({**self.document, "devices": [self.device, self.device]})
        with self.assertRaises(ValueError):
            check_configuration(env)
        self.save(self.document)
        journal = root / "recovery-v1.json"
        record = {"id": "synthetic-record", "binding": "old-binding",
                  "original": {"power": True, "target": {"red": 1, "green": 0, "blue": 0, "brightness": .5}},
                  "policy": "restore"}
        journal.write_text(json.dumps({"schema_version": 1, "records": {"synthetic": record}}))
        before = journal.read_bytes()
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            result = check_configuration(env)
        self.assertEqual(result["recovery_records"], 1)
        self.assertEqual(result["unmatched_recovery_records"], 1)
        self.assertNotIn("synthetic-record", json.dumps(result))
        self.assertEqual(journal.read_bytes(), before)
        self.assertFalse((root / "recovery.lock").exists())
        journal.write_text("invalid json")
        with self.assertRaises(ValueError):
            check_configuration(env)
        token.write_text("too-short")
        with self.assertRaises(ValueError):
            check_configuration(env)
        self.assertFalse((root / "recovery.lock").exists())

    async def test_preview_preflight_rejects_corrupt_library_without_mutation(self):
        root = self.path.parent
        token = root / "token"
        token.write_text("synthetic_" + "a" * 32)
        env = {"LIGHTCADENCE_TOKEN_FILE": str(token), "LIGHTCADENCE_LIBRARY_DIR": str(root)}
        library = root / "library-v1.json"
        old = b'{"schema_version":1,"revision":0,"zones":[],"scenes":[]}'
        library.write_bytes(old)
        result = check_configuration(env)
        self.assertEqual(result["mode"], "preview")
        self.assertTrue(result["persistent_library"])
        self.assertEqual(library.read_bytes(), old)
        library.write_text('{"schema_version":2}')
        with self.assertRaises(ValueError):
            check_configuration(env)
        self.assertFalse((root / "library.lock").exists())


    async def test_prepare_inactive_tuya_extension_never_overwrites_or_uses_network(self):
        import stat
        root=self.path.parent
        source=root/"original.json"
        profile=root/"explicit-tuya.json"
        candidate=root/"candidate.json"
        source.write_text(json.dumps(self.document))
        tuya={"ha_registry_id":"fixture-tuya","model":"fixture-rgb","firmware":"1",
              "host":"127.0.0.2","interval":.25,"lan_id":"fixture-lan","transport":"tuya_v35",
              "tuya":{"local_key":"synthetic-key-12","power_dp":20,"mode_dp":21,"colour_dp":24}}
        profile.write_text(json.dumps(tuya))
        original={p.name:p.read_bytes() for p in root.iterdir()}
        with patch("socket.socket",side_effect=AssertionError("unexpected network")):
            report=prepare_tuya_extension(source,profile,candidate)
            self.assertEqual(report,{"unchanged_devices":1,"added_tuya_devices":1,"candidate_devices":2,
                                     "hardware_qualified":False,"candidate_prepared":True,"activated":False,"device_io":False})
            self.assertEqual(json.loads(candidate.read_text()),{**self.document,"devices":[self.device,tuya]})
            self.assertEqual(stat.S_IMODE(candidate.stat().st_mode),0o600)
            self.assertEqual({p.name:p.read_bytes() for p in (source,profile)},original)
            candidate_bytes=candidate.read_bytes()
            for dst in (candidate,source,profile):
                with self.assertRaises((ValueError,OSError)):
                    prepare_tuya_extension(source,profile,dst)
            self.assertEqual(candidate.read_bytes(),candidate_bytes)
            self.assertEqual({p.name:p.read_bytes() for p in (source,profile)},original)
            for wrong in ({**tuya,"ha_registry_id":self.device["ha_registry_id"]},
                          {**tuya,"host":self.device["host"]},
                          {**tuya,"transport":"yeelight_tcp"},
                          {**tuya,"tuya":{**tuya["tuya"],"mode_dp":20}}):
                profile.write_text(json.dumps(wrong))
                dst=root/"refused.json"
                with self.assertRaises(ValueError):
                    prepare_tuya_extension(source,profile,dst)
                self.assertFalse(dst.exists())
            profile.write_text(json.dumps(tuya))
            alias=root/"symlink.json"
            alias.symlink_to(candidate)
            with self.assertRaises(ValueError):
                prepare_tuya_extension(source,profile,alias)
            self.assertEqual(candidate.read_bytes(),candidate_bytes)
            token=root/"token";token.write_text("synthetic_"+"a"*32)
            env={**self.env,"LIGHTCADENCE_DEVICE_FILE":str(candidate),"LIGHTCADENCE_TOKEN_FILE":str(token)}
            checked=check_configuration(env,baseline_device_file=source)
            self.assertEqual(checked["tuya_extension"]["added_tuya_devices"],1)
            self.assertFalse((root/"recovery.lock").exists())
            self.assertFalse(list(root.glob(".lightcadence-candidate-*")))
        for value in (tuya["tuya"]["local_key"],tuya["lan_id"],tuya["host"],tuya["ha_registry_id"]):
            self.assertNotIn(value,json.dumps(report))

    async def test_additive_tuya_preflight_preserves_existing_enrollment(self):
        root = self.path.parent
        baseline = root / "baseline.json"
        token = root / "token"
        token.write_text("synthetic_" + "a" * 32)
        existing = {**self.device, "transport": "yeelight_tcp", "interval": 1.0,
                    "ct_min_kelvin": 2700, "ct_max_kelvin": 6500}
        tuya = {"ha_registry_id": "fixture-tuya", "model": "fixture-rgb", "firmware": "1",
                "host": "127.0.0.2", "interval": .25, "lan_id": "fixture-lan",
                "transport": "tuya_v35",
                "tuya": {"local_key": "synthetic-key-12", "power_dp": 20,
                         "mode_dp": 21, "colour_dp": 24}}
        baseline.write_text(json.dumps({**self.document, "devices": [existing]}))
        self.save({**self.document, "devices": [existing, tuya]})
        env = {**self.env, "LIGHTCADENCE_TOKEN_FILE": str(token)}
        before = {p.name: p.read_bytes() for p in root.iterdir()}
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            result = check_configuration(env, baseline_device_file=baseline)
        self.assertEqual(result["tuya_extension"], {"unchanged_devices": 1,
                         "added_tuya_devices": 1, "candidate_devices": 2,
                         "hardware_qualified": False})
        self.assertEqual(result["devices"], 2)
        self.assertEqual(result["native_kelvin_devices"], 1)
        self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, before)
        for private in (tuya["lan_id"], tuya["host"], tuya["tuya"]["local_key"], tuya["ha_registry_id"]):
            self.assertNotIn(private, json.dumps(result))
        other = {**existing, "ha_registry_id": "other", "host": "127.0.0.3", "lan_id": "0x5678"}
        for candidate in ([tuya], [existing], [existing, other],
                          [{**existing, "interval": 2.0}, tuya],
                          [{**existing, "host": "127.0.0.4"}, tuya],
                          [existing, {**tuya, "host": existing["host"]}],
                          [existing, {**tuya, "ha_registry_id": existing["ha_registry_id"]}],
                          [existing, {**tuya, "tuya": {**tuya["tuya"], "mode_dp": 20}}]):
            self.save({**self.document, "devices": candidate})
            with patch("socket.socket", side_effect=AssertionError("unexpected network")):
                with self.assertRaises(ValueError):
                    check_configuration(env, baseline_device_file=baseline)
        # Existing Tuya credential changes are not invisible just because the
        # recovery binding digest intentionally excludes the credential.
        baseline.write_text(json.dumps({**self.document, "devices": [existing, tuya]}))
        other_tuya = {**tuya, "ha_registry_id": "other-tuya", "host": "127.0.0.3",
                      "lan_id": "fixture-second"}
        changed = {**tuya, "tuya": {**tuya["tuya"], "local_key": "synthetic-key-34"}}
        self.save({**self.document, "devices": [existing, changed, other_tuya]})
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            with self.assertRaises(ValueError):
                check_configuration(env, baseline_device_file=baseline)
        self.save({**self.document, "devices": [existing, tuya, other_tuya]})
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            result = check_configuration(env, baseline_device_file=baseline)
        self.assertEqual(result["tuya_extension"]["unchanged_devices"], 2)
        self.assertEqual(result["tuya_extension"]["added_tuya_devices"], 1)
        with self.assertRaises(ValueError):
            check_configuration({"LIGHTCADENCE_TOKEN_FILE": str(token)}, baseline_device_file=baseline)
        self.assertFalse((root / "recovery.lock").exists())


    async def test_native_batch_preparation(self):
        root=self.path.parent
        source=root/"baseline.json"; profiles=root/"batch.json"; candidate=root/"candidate.json"
        source.write_text(json.dumps(self.document))
        first={"ha_registry_id":"fixture-a","model":"fixture-rgb","firmware":"unreported",
               "host":"127.0.0.2","interval":1.,"lan_id":"fixture-a","transport":"tuya_v35",
               "tuya":{"local_key":"synthetic-key-12","power_dp":20,"mode_dp":21,"colour_dp":24}}
        second={**first,"ha_registry_id":"fixture-b","host":"127.0.0.3","lan_id":"fixture-b"}
        third={**self.device,"ha_registry_id":"fixture-c","host":"127.0.0.4","lan_id":"0x5678",
               "transport":"yeelight_tcp","interval":1.}
        fourth={**self.device,"ha_registry_id":"fixture-d","host":"127.0.0.5","lan_id":"0x9012",
                "transport":"chroma_v2"}
        before=source.read_bytes()
        with patch("socket.socket",side_effect=AssertionError("unexpected network")):
            profiles.write_text(json.dumps([first,second,third,fourth]))
            private_before=profiles.read_bytes()
            report=prepare_native_extension(source,profiles,candidate)
            self.assertEqual(report,{"unchanged_devices":1,"added_by_transport":{"tuya_v35":2,"yeelight_tcp":1,"chroma_v2":1},
                                     "candidate_devices":5,"hardware_qualified":False,"candidate_prepared":True,
                                     "activated":False,"device_io":False})
            self.assertEqual(json.loads(candidate.read_text())["devices"],[self.device,first,second,third,fourth])
            self.assertEqual(candidate.stat().st_mode & 0o777,0o600)
            self.assertEqual(profiles.read_bytes(),private_before)
            token=root/"token";token.write_text("synthetic_"+"a"*32)
            env={**self.env,"LIGHTCADENCE_DEVICE_FILE":str(candidate),"LIGHTCADENCE_TOKEN_FILE":str(token)}
            check=check_configuration(env,baseline_device_file=source,native_extension=True)
            self.assertEqual(check["device_extension"]["added_by_transport"],report["added_by_transport"])
            with self.assertRaises(ValueError):
                check_configuration(env,baseline_device_file=source)
            with self.assertRaises(ValueError):
                check_configuration(env,native_extension=True)
            profiles.write_text(json.dumps([first,second]))
            old_report=prepare_tuya_extension(source,profiles,root/"legacy-batch.json")
            self.assertEqual(old_report["added_tuya_devices"],2)
            candidate_bytes=candidate.read_bytes()
            for wrong in ([],first,[first,{**second,"host":first["host"]}],
                          [first,{**second,"ha_registry_id":first["ha_registry_id"]}],
                          [first,{**second,"transport":"unknown"}],
                          [first,{**third,"interval":.1}],
                          [first,{**second,"tuya":{**second["tuya"],"mode_dp":20}}],
                          [first,{**fourth,"host":self.device["host"]}]):
                profiles.write_text(json.dumps(wrong))
                dst=root/"refused.json"
                with self.assertRaises(ValueError):
                    prepare_native_extension(source,profiles,dst)
                self.assertFalse(dst.exists())
            profiles.write_text(json.dumps([first,third]))
            with self.assertRaises(ValueError):
                prepare_tuya_extension(source,profiles,root/"wrong-legacy.json")
            self.assertFalse((root/"wrong-legacy.json").exists())
            with self.assertRaises(ValueError):
                prepare_native_extension(source,profiles,candidate)
            self.assertEqual(candidate.read_bytes(),candidate_bytes)
            self.assertEqual(source.read_bytes(),before)
            self.assertFalse((root/"recovery.lock").exists())
            self.assertFalse(list(root.glob(".lightcadence-candidate-*")))
        for private in (first["ha_registry_id"],first["host"],first["tuya"]["local_key"]):
            self.assertNotIn(private,json.dumps(report))


    async def test_additive_ha_profiles_normal_startup_and_dry_check(self):
        from engine.lightcadence_engine.deployment import read_bindings
        self.save(self.document)
        original=self.path.read_bytes()
        keys=read_bindings(self.path)[2]
        root=self.path.parent
        token=root/"token"; token.write_text("synthetic_"+"a"*32)
        channel_token=root/"ha-token"; channel_token.write_text("synthetic_"+"b"*32)
        extension=root/"ha-profiles.json"
        row={"ha_registry_id":"fixture-ha","transport":"ha_reported_dimmer",
             "binding_sha256":"a"*64,"interval":1.0}
        document={"schema_version":1,"owner_hardware_test":True,"devices":[row]}
        extension.write_text(json.dumps(document))
        env={**self.env,"LIGHTCADENCE_TOKEN_FILE":str(token),
             "LIGHTCADENCE_HA_PROFILE_FILE":str(extension),
             "LIGHTCADENCE_HA_CHANNEL_TOKEN_FILE":str(channel_token)}
        with patch("socket.socket",side_effect=AssertionError("unexpected network")):
            report=check_configuration(env)
            self.assertEqual(report["devices"],2)
            self.assertEqual(report["ha_reported_devices"],1)
            self.assertFalse(report["hardware_qualified"])
            self.assertFalse((root/"recovery-v1.json").exists())
            app,port=create_configured_app(env)
            runtime=app[RUNTIME]
            try:
                self.assertEqual(port,17842)
                self.assertEqual(set(runtime.enrolled_devices),{"synthetic","fixture-ha"})
                self.assertEqual(runtime.physical.journal.keys["synthetic"],keys["synthetic"])
                old_key=runtime.physical.journal.keys["fixture-ha"]
                self.assertEqual(runtime.ha_channel.bindings,{"fixture-ha":"a"*64})
                self.assertEqual(runtime.state()["ha_extension_profiles"],[row])
                from engine.lightcadence_engine.effects import decode_effect
                group={"kind":"static","color":[0,0,1],"brightness":.6,"neutral_devices":["fixture-ha"]}
                self.assertTrue(runtime.effect_compatibility(decode_effect(group),["synthetic","fixture-ha"])["clear"])
                self.assertFalse(runtime.effect_compatibility(decode_effect({k:v for k,v in group.items() if k!="neutral_devices"}),["synthetic","fixture-ha"])["clear"])
                with self.assertRaises(ValueError):
                    runtime.effect_compatibility(decode_effect({**group,"neutral_devices":["synthetic"]}),["synthetic","fixture-ha"])
                self.assertFalse(runtime.ha_channel.connected)
                self.assertTrue(any(r.resource.canonical=="/v1/ha-channel" for r in app.router.routes()))
            finally:
                await runtime.close()
            added={**row,"ha_registry_id":"fixture-ha-second","binding_sha256":"c"*64,"interval":2.}
            extension.write_text(json.dumps({**document,"devices":[row,added]}))
            runtime=configured_runtime(env)
            try:
                self.assertEqual(runtime.physical.journal.keys["fixture-ha"],old_key)
                self.assertEqual(runtime.physical.journal.keys["synthetic"],keys["synthetic"])
                self.assertEqual(runtime.state()["ha_extension_profiles"],[row,added])
            finally:
                await runtime.close()
            extension.write_text(json.dumps({**document,"devices":[{**row,"binding_sha256":"b"*64}]}))
            runtime=configured_runtime(env)
            try:
                self.assertNotEqual(runtime.physical.journal.keys["fixture-ha"],old_key)
                self.assertEqual(runtime.physical.journal.keys["synthetic"],keys["synthetic"])
            finally:
                await runtime.close()
            for wrong in ([],[row,row],[{**row,"ha_registry_id":"synthetic"}],
                          [{**row,"binding_sha256":None}],[{**row,"binding_sha256":"bad"}],
                          [{**row,"interval":.1}],[{**row,"transport":"unknown"}]):
                extension.write_text(json.dumps({**document,"devices":wrong}))
                with self.assertRaises(ValueError):
                    check_configuration(env)
            extension.write_text(json.dumps(document))
            for bad in ({k:v for k,v in env.items() if k!="LIGHTCADENCE_HA_CHANNEL_TOKEN_FILE"},
                        {**env,"LIGHTCADENCE_MODE":"preview"},
                        {**env,"LIGHTCADENCE_HA_CHANNEL_TOKEN_FILE":str(token)}):
                with self.assertRaises(ValueError):
                    check_configuration(bad)
            self.assertEqual(self.path.read_bytes(),original)
            self.assertNotIn(channel_token.read_text(),json.dumps(report))
            self.assertNotIn(row["binding_sha256"],json.dumps(report))
