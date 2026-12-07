"""Boundary regressions for the read-only maintenance policy."""
from types import SimpleNamespace
import unittest

from engine.lightcadence_engine.quota_maintenance import review_uptime, PREVENTIVE_SECONDS


class QuotaMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.profile = SimpleNamespace(ha_registry_id="synthetic", model="color4", firmware="2.1.7_0039")
        self.now = 2_000_000_000
        self.sample = {"ha_registry_id":"synthetic","model":"color4","firmware":"2.1.7_0039",
                       "observed_at":self.now,"uptime_seconds":0}

    def status(self, uptime):
        return review_uptime(self.profile, {**self.sample,"uptime_seconds":uptime}, self.now)["uptime_status"]

    def test_exact_preventive_and_overflow_boundaries(self):
        for uptime, expected in ((0,"reported_below_preventive_threshold"),
                                (PREVENTIVE_SECONDS-1,"reported_below_preventive_threshold"),
                                (PREVENTIVE_SECONDS,"reported_maintenance_due"),
                                (4294967,"reported_maintenance_due"),
                                (4294968,"reported_overflow_window")):
            with self.subTest(uptime=uptime):
                self.assertEqual(self.status(uptime), expected)

    def test_absence_staleness_and_other_firmware_are_not_healthy(self):
        self.assertEqual(review_uptime(self.profile,None,self.now)["uptime_status"],"unknown")
        for age, expected in ((900,"reported_maintenance_due"),(901,"stale")):
            result = review_uptime(self.profile,{**self.sample,"observed_at":self.now-age,
                                                 "uptime_seconds":PREVENTIVE_SECONDS},self.now)
            self.assertEqual(result["uptime_status"],expected)
        other = SimpleNamespace(ha_registry_id="synthetic",model="color4",firmware="other")
        row = review_uptime(other,{**self.sample,"firmware":"other"},self.now)
        self.assertEqual(row["uptime_status"],"risk_unestablished")
        self.assertIsNone(row["preventive_threshold_seconds"])

    def test_malformed_identity_units_and_timestamp_rejected(self):
        for delta in ({"ha_registry_id":"wrong"},{"firmware":"other"},{"uptime_seconds":-1},
                      {"uptime_seconds":True},{"uptime_seconds":1.5},{"uptime_seconds":2**53},
                      {"observed_at":self.now+1},{"observed_at":False},{"token":"not accepted"}):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                review_uptime(self.profile,{**self.sample,**delta},self.now)
