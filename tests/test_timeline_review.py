"""Original renderer and offline review contract; entirely synthetic fixtures."""
from copy import deepcopy
from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from engine.lightcadence_engine.timeline_review import main, review, sample_times
from engine.lightcadence_engine.effects import decode_effect
from test_timed_scene import template


def candidate_file():
    keys = [f"synthetic-{i}" for i in range(16)]
    return {"schema":"lightcadence.local-effects-review.v1",
            "status":"UNBOUND_REVIEW_ONLY_DO_NOT_SAVE_OR_START",
            "device_keys":{k:{"entity_id":f"light.synthetic_{i}","registry_id":None} for i,k in enumerate(keys)},
            "shows":[{"id":f"variant-{n}","name":"Synthetic variant","duration_s":900,
                      "loop":False,"stop_policy":"restore","physical_admission":False,
                      "devices":keys[:n],"effect":template(keys[:n])}
                     for n in (2,3,7,9,16)]}


class TimelineReviewTests(unittest.TestCase):
    def test_all_variants_render_boundary_and_midpoint_samples_without_io(self):
        doc=candidate_file()
        original=deepcopy(doc)
        with patch("socket.socket",side_effect=AssertionError("unexpected network")):
            result=review(doc)
        self.assertEqual(doc,original)
        self.assertEqual(result["result"],"REVIEW_ONLY")
        self.assertEqual(result["identity_scope"],"source_keys_only")
        self.assertEqual([r["participants"] for r in result["variants"]],[2,3,7,9,16])
        for r in result["variants"]:
            self.assertEqual(r["clips"],3*r["participants"])
            self.assertEqual(r["dark_at_end"],r["participants"])
            self.assertEqual(r["max_sampled_nominal_brightness"],.5)
            self.assertGreater(r["rendered_device_samples"],r["participants"]*10)
        self.assertEqual(result["device_io"],0)
        self.assertFalse(result["hardware_qualified"])
        self.assertFalse(result["calibration_applied"])

    def test_musical_boundaries_use_native_seconds(self):
        raw=template(("a",))
        raw["tempo_map"]=[{"beat":0,"bpm":120},{"beat":300,"bpm":60}]
        effect=decode_effect(raw,template=True)
        times=sample_times(effect,"a")
        self.assertIn(150.,times)
        self.assertIn(210.,times)
        self.assertIn(750.,times)
        self.assertIn(149.999,times)

    def test_bad_variants_are_not_silently_filtered(self):
        for mutate in (lambda s:s.update(physical_admission=True),
                       lambda s:s.update(duration_s=899),
                       lambda s:s["effect"]["tracks"][0].pop("devices"),
                       lambda s:s["effect"]["tracks"].pop(),
                       lambda s:s["devices"].append("missing"),
                       lambda s:s["effect"]["tracks"][0]["clips"][0]["layer"]["effect"].update(kind="audio_spectrum")):
            doc=candidate_file()
            mutate(doc["shows"][1])
            report=review(doc)
            self.assertEqual(report["result"],"BLOCKED")
            self.assertEqual(report["variants"][1],{"ordinal":2,"status":"BLOCKED"})
            self.assertEqual(len(report["variants"]),5)

    def test_reference_exact_primary_no_alias_or_registry_fallback(self):
        doc=candidate_file()
        reference={"primary":[{"id":"sim-"+str(i),"entity_id":row["entity_id"]}
                              for i,row in enumerate(doc["device_keys"].values())]}
        self.assertEqual(review(doc,reference)["identity_scope"],"verified_synthetic_reference")
        self.assertEqual(review(doc,reference)["result"],"REVIEW_ONLY")
        moved=reference["primary"].pop()
        reference["aliases"]=[moved]
        self.assertEqual(review(doc,reference)["variants"][-1]["status"],"BLOCKED")
        reference["primary"].append(moved)
        doc["device_keys"]["synthetic-0"]["registry_id"]="real-id"
        self.assertEqual(review(doc,reference)["result"],"BLOCKED")

    def test_cli_digest_and_sanitized_output_source_unchanged(self):
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/"private.json"
            raw=json.dumps(candidate_file()).encode()
            file.write_bytes(raw)
            for digest, expected in ((sha256(raw).hexdigest(),0),("0"*64,2)):
                out=io.StringIO()
                with patch("sys.argv",["review",str(file),"--sha256",digest]), redirect_stdout(out), patch("socket.socket",side_effect=AssertionError("unexpected socket")):
                    self.assertEqual(main(),expected)
                self.assertNotIn(str(file),out.getvalue())
                self.assertNotIn("light.synthetic",out.getvalue())
                self.assertNotIn("variant-",out.getvalue())
                self.assertEqual(file.read_bytes(),raw)
                self.assertEqual(list(Path(root).iterdir()),[file])
