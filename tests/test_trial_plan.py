"""Original effect parser and isolated comparison plan regressions."""
import unittest
from copy import deepcopy
from dataclasses import asdict

from engine.lightcadence_engine.effects import decode_effect
from engine.lightcadence_engine.trial_plan import (
    COUNTERS, colour_cases, rate_cases, receipt, request, blue_probe_cases, blue_wire_audit,
    stationary_cases, studio_cases,
)


class TrialPlanTests(unittest.TestCase):
    def setUp(self):
        self.devices = ["a","b"]

    def payload(self,case,**kw):
        return request(case,self.devices,instance_id="instance",request_id=case.label,**kw)

    def test_rate_cases_have_identical_effect_and_positions(self):
        rows = [self.payload(c) for c in rate_cases()]
        self.assertEqual([r["trial_fps"] for r in rows],[10,15,20,25])
        for row in rows:
            self.assertEqual(row["effect"],rows[0]["effect"])
            self.assertEqual(row["positions"],{"a":0.,"b":0.})
            self.assertEqual(row["stop_policy"],"restore")
            effect = decode_effect(row["effect"])
            self.assertEqual(effect.duration,24)
            self.assertTrue(effect.auto_end)
            self.assertFalse(effect.loop)
            self.assertEqual(effect.render(8,0.,device_id="a"),
                             effect.render(8,0.,device_id="b"))

    def test_blue_sector_brightness_and_spatial_explicitness(self):
        cases = colour_cases(20,include_spatial=True)
        for case,brightness in zip(cases[:3],(.1,.25,.5),strict=True):
            row = self.payload(case)
            effect = decode_effect(row["effect"])
            self.assertEqual(row["positions"],{"a":.5,"b":.5})
            cyan = effect.render(0,.5,device_id="a")
            blue = effect.render(12,.5,device_id="a")
            violet = effect.render(23.99,.5,device_id="a")
            self.assertAlmostEqual(cyan.green,1.)
            self.assertAlmostEqual(cyan.blue,1.)
            self.assertAlmostEqual(blue.red,0.)
            self.assertAlmostEqual(blue.green,0.)
            self.assertAlmostEqual(blue.blue,1.)
            self.assertGreater(violet.red,.99)
            self.assertAlmostEqual(violet.blue,1.)
            self.assertAlmostEqual(blue.brightness,brightness)
        with self.assertRaises(ValueError):
            self.payload(cases[-1])
        with self.assertRaises(ValueError):
            self.payload(cases[-1],spatial_positions={"a":0})
        row = self.payload(cases[-1],spatial_positions={"a":.25,"b":.75})
        self.assertEqual(row["positions"],{"a":.25,"b":.75})

    def test_blue_wire_mapping_and_phase_shift_use_original_renderer(self):
        base = colour_cases(25)[1]
        code, shifted = blue_probe_cases()
        a,b,c = (blue_wire_audit(case) for case in (base,code,shifted))
        for row in (a,b,c):
            self.assertEqual(row["samples"],600)
            self.assertEqual(row["black_frames"],0)
            self.assertEqual(row["minimum_blue_code"],255)
            self.assertEqual(row["brightness_codes"],[25])
            self.assertFalse(row["calibration_applied"])
            self.assertFalse(row["optical_measurement"])
        self.assertEqual(a["first_pure_blue_seconds"],12.)
        self.assertAlmostEqual(c["first_pure_blue_seconds"],6.,delta=.05)
        self.assertLess(b["max_rgb_step"],a["max_rgb_step"])
        self.assertLessEqual(b["max_rgb_step"],2)
        for case in (code,shifted):
            payload = self.payload(case)
            effect = decode_effect(payload["effect"])
            self.assertEqual(effect.duration,24)
            self.assertTrue(effect.auto_end)
            self.assertEqual(payload["trial_fps"],25)
            self.assertEqual(payload["stop_policy"],"restore")
            self.assertEqual(effect.render(6,.5,device_id="a"),
                             effect.render(6,.5,device_id="b"))

    def test_receipt_is_delta_only_and_never_optical_pass(self):
        metric = dict.fromkeys(COUNTERS,0)
        metric.update(submitted=100,queued=0,in_flight=0,terminal_fenced=False)
        before = {"instance_id":"i","output_mode":"physical_candidate","library":{},
                  "recovery_required":[],"maintenance_holds":[],"recovery_journal_fault":False,
                  "sessions":[],"transport_metrics":{d:dict(metric) for d in self.devices}}
        admitted = deepcopy(before)
        payload = self.payload(rate_cases()[0])
        admitted["sessions"] = [{"id":"s","phase":"running","stop_policy":"restore",
                                 "zone_id":payload["zone_id"],"started_at":100.,
                                 "effect":asdict(decode_effect(payload["effect"])),
                                 "revision":1,"generation":1,
                                 "devices":self.devices,"detached":[]}]
        admitted["trial_frame_rates"] = {"s":10}
        admitted["trial_evidence"] = {"s":{"positions":payload["positions"],
                                          "stop_reason":None,"active_seconds":None}}
        after = deepcopy(admitted)
        after["sessions"][0].update(phase="stopped",devices=[],revision=5,generation=2)
        after["trial_evidence"]["s"].update(stop_reason="auto_end",active_seconds=24.)
        for d in self.devices:
            after["transport_metrics"][d]["submitted"] += 230
        result = receipt(rate_cases()[0],self.devices,before,admitted,after,"s")
        self.assertEqual(result["submitted"],460)
        self.assertAlmostEqual(result["mean_submitted_fps"],230/24)
        self.assertTrue(result["transport_pass"])
        self.assertTrue(result["measurement_complete"])
        self.assertTrue(result["comparison_valid"])
        self.assertEqual(result["visual_acceptance"],"pending")
        early = deepcopy(after)
        early["trial_evidence"]["s"].update(stop_reason="manual",active_seconds=1.)
        partial = receipt(rate_cases()[0],self.devices,before,admitted,early,"s")
        self.assertTrue(partial["restore_confirmed_by_engine"])
        self.assertFalse(partial["measurement_complete"])
        self.assertFalse(partial["comparison_valid"])
        self.assertIsNone(partial["mean_submitted_fps"])
        edited = deepcopy(after)
        edited["sessions"][0]["generation"] = 3
        self.assertFalse(receipt(rate_cases()[0],self.devices,before,admitted,edited,"s")["comparison_valid"])
        wrong_positions = deepcopy(admitted)
        wrong_positions["trial_evidence"]["s"]["positions"]["a"] = .5
        with self.assertRaises(ValueError):
            receipt(rate_cases()[0],self.devices,before,wrong_positions,after,"s")
        wrong = deepcopy(admitted)
        wrong["sessions"][0]["effect"]["brightness"] = .1
        with self.assertRaises(ValueError):
            receipt(rate_cases()[0],self.devices,before,wrong,after,"s")
        self.assertFalse(result["hardware_qualified"])
        after["transport_metrics"]["a"]["errors"] += 1
        self.assertFalse(receipt(rate_cases()[0],self.devices,before,admitted,after,"s")["transport_pass"])
        bad = deepcopy(admitted)
        bad["sessions"][0]["devices"] = ["a"]
        with self.assertRaises(ValueError):
            receipt(rate_cases()[0],self.devices,before,bad,after,"s")
        bad = deepcopy(after)
        bad["sessions"][0]["detached"] = ["a"]
        with self.assertRaises(ValueError):
            receipt(rate_cases()[0],self.devices,before,admitted,bad,"s")
        after["recovery_required"] = ["a"]
        with self.assertRaises(ValueError):
            receipt(rate_cases()[0],self.devices,before,admitted,after,"s")

    def test_stationary_controls_match_cadence_level_duration_without_transition(self):
        from engine.lightcadence_engine.chroma import scene_parameters
        from dataclasses import replace
        blue,red=stationary_cases()
        self.assertIn(blue,studio_cases())
        self.assertIn(red,studio_cases())
        for case,expected in ((blue,0x0000ff),(red,0xff0000)):
            payload=self.payload(case)
            effect=decode_effect(payload["effect"])
            self.assertEqual(payload["trial_fps"],25)
            self.assertEqual(payload["stop_policy"],"restore")
            self.assertEqual(effect.duration,24)
            self.assertTrue(effect.auto_end)
            self.assertFalse(effect.loop)
            for device in self.devices:
                for i in range(600):
                    target=effect.render(i/25,.5,device_id=device)
                    self.assertEqual(scene_parameters(target)[1:3],[expected,25])
            with self.assertRaises(ValueError):
                replace(case,fps=20)
            with self.assertRaises(ValueError):
                replace(case,brightness=.5)
