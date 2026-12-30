"""Original diagnostic capture; no real lamps or external network."""
import unittest
from types import SimpleNamespace
from engine.lightcadence_engine.trial_trace import TrialTrace
from engine.lightcadence_engine.trial_plan import COUNTERS


class TrialTraceTests(unittest.TestCase):
    def trace(self, devices=("a","b")):
        self.session=SimpleNamespace(id="s",generation=1,started_at=100.,
                                     effect=SimpleNamespace(duration=24),phase="stopped",
                                     detached=(),stop_policy="restore")
        self.metrics={d:dict.fromkeys(COUNTERS,0) for d in devices}
        return TrialTrace(self.session,25,dict.fromkeys(devices,.5),self.metrics)

    def send(self,t,d,seq,at,wire=True):
        frame=SimpleNamespace(session_id="s",generation=1,device_id=d,sequence=seq,
                              target_time=100+at-.001)
        t.record(frame,100+at,("s",1,seq,255,25) if wire else None,None)
        self.metrics[d]["submitted"]+=1

    def result(self,t):
        self.session.generation=2
        return t.report(self.session,{"stop_reason":"auto_end","active_seconds":24.},self.metrics)

    def test_equal_counts_distinguish_gaps_and_peer_offset(self):
        t=self.trace()
        for seq,at in enumerate((.1,.14,.18,.22),1):
            self.send(t,"a",seq,at)
        for seq,at in enumerate((.11,.15,.19,.40),1):
            self.send(t,"b",seq,at)
        row=self.result(t)
        self.assertTrue(row["cadence_assessable"])
        self.assertEqual(row["shared_sequence_count"],4)
        self.assertAlmostEqual(row["devices"]["a"]["max_gap_ms"],40)
        self.assertAlmostEqual(row["devices"]["b"]["max_gap_ms"],210)
        self.assertAlmostEqual(row["max_shared_send_offset_ms"],180)
        self.assertFalse(row["hardware_qualified"])

    def test_missing_wire_and_missing_markers_are_not_optical_evidence(self):
        t=self.trace()
        self.send(t,"a",1,.1)
        self.send(t,"a",2,.2)
        self.send(t,"b",3,.3,False)
        self.send(t,"b",4,.4,False)
        row=self.result(t)
        self.assertEqual(row["shared_sequence_count"],0)
        self.assertIsNone(row["max_shared_send_offset_ms"])
        self.assertFalse(row["devices"]["b"]["wire_values_complete"])
        self.metrics["a"]["submitted"]+=1
        self.assertFalse(self.result(t)["cadence_assessable"])

    def test_wrong_generation_and_manual_stop_never_complete(self):
        t=self.trace()
        t.record(SimpleNamespace(session_id="s",generation=2,device_id="a",
                 sequence=1,target_time=100.1),100.2,None,None)
        row=t.report(self.session,{"stop_reason":"manual","active_seconds":1.},self.metrics)
        self.assertTrue(row["restore_confirmed_by_engine"])
        self.assertFalse(row["measurement_complete"])
        self.assertFalse(row["cadence_assessable"])
        self.assertTrue(row["trace_invalid"])

    def test_active_window_includes_head_tail_and_no_submissions(self):
        t=self.trace()
        self.send(t,"a",1,.1)
        self.send(t,"a",2,.14)
        row=self.result(t)
        a,b=row["devices"]["a"],row["devices"]["b"]
        self.assertAlmostEqual(a["max_gap_ms"],40)
        self.assertAlmostEqual(a["window_timing"]["start_gap_ms"],100)
        self.assertAlmostEqual(a["window_timing"]["end_gap_ms"],23860)
        self.assertAlmostEqual(a["window_timing"]["max_gap_ms"],23860)
        self.assertEqual(b["window_timing"],{"start_gap_ms":None,"end_gap_ms":None,
                                              "max_gap_ms":24000})
        self.assertFalse(row["cadence_assessable"])
        self.assertFalse(row["hardware_qualified"])

    def test_window_unknown_when_time_or_trace_is_not_complete(self):
        t=self.trace(("a",))
        self.send(t,"a",1,.1)
        self.send(t,"a",2,.2)
        self.session.generation=2
        for elapsed in (None,True,float("nan"),-.1,.15):
            row=t.report(self.session,{"stop_reason":"manual","active_seconds":elapsed},self.metrics)
            self.assertIsNone(row["devices"]["a"]["window_timing"])
        self.assertIsNotNone(self.result(t)["devices"]["a"]["window_timing"])
        self.metrics["a"]["submitted"]+=1
        self.assertIsNone(self.result(t)["devices"]["a"]["window_timing"])
        self.metrics["a"]["submitted"]-=1
        t.truncated=True
        self.assertIsNone(self.result(t)["devices"]["a"]["window_timing"])
        t.truncated=False
        t.invalid=True
        self.assertIsNone(self.result(t)["devices"]["a"]["window_timing"])
        t.invalid=False
        self.session.detached=("a",)
        self.assertIsNone(self.result(t)["devices"]["a"]["window_timing"])

    def test_renewal_without_colour_submission_is_retained_and_deduplicated(self):
        t=self.trace(("a",))
        t.record_renewal("a",1,(108.,108.02),108.03)
        t.record_renewal("a",1,(108.,108.02),108.04)
        t.record_renewal("a",1,(116.,116.04),116.05)
        row=self.result(t)["devices"]["a"]
        self.assertEqual(row["captured"],0)
        self.assertEqual(len(row["renewals"]),2)
        self.assertAlmostEqual(row["renewals"][0]["start_seconds"],8.)
        self.assertAlmostEqual(row["renewals"][1]["end_seconds"],16.04)
        self.assertFalse(t.invalid)

    def test_renewal_rejects_stale_generation_and_invalid_order(self):
        for generation,renewal,observed in ((2,(108.,108.02),108.03),
                (1,(99.,100.),101.),(1,(108.,109.),108.5),
                (1,(109.,108.),110.)):
            t=self.trace(("a",))
            t.record_renewal("a",generation,renewal,observed)
            self.assertTrue(t.invalid)
            self.assertEqual(t.renewals["a"],[])
        t=self.trace(("a",))
        t.record_renewal("a",1,(108.,108.02),108.03)
        t.record_renewal("a",1,(107.,107.02),109.)
        self.assertTrue(t.invalid)
        self.assertEqual(len(t.renewals["a"]),1)
