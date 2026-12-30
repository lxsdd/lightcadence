"""Run the original host preflight on ordinary and adversarial synthetic bind paths."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from engine.lightcadence_engine.simulation_preflight import check_paths


class SimulationPreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        primary, sim = self.root / "primary", self.root / "sim"
        primary.mkdir()
        sim.mkdir()
        self.env = {}
        for key, path, data in (
            ("LIGHTCADENCE_TOKEN_PATH", primary/"token", b"A"*32),
            ("LIGHTCADENCE_LIBRARY_PATH", primary/"library", None),
            ("LIGHTCADENCE_DEVICE_PATH", primary/"devices", b"private synthetic profile"),
            ("LIGHTCADENCE_JOURNAL_PATH", primary/"journal", None),
            ("LIGHTCADENCE_SIM_TOKEN_PATH", sim/"token", b"B"*32),
            ("LIGHTCADENCE_SIM_REFERENCE_PATH", sim/"reference.zip", b"synthetic archive bytes"),
            ("LIGHTCADENCE_SIM_LIBRARY_PATH", sim/"library", None),
        ):
            if data is None:
                path.mkdir()
            else:
                path.write_bytes(data)
            self.env[key] = str(path)
        self.digest = hashlib.sha256(b"synthetic archive bytes").hexdigest()
        self.env.update(LIGHTCADENCE_SIM_REFERENCE_SHA256=self.digest,
                        LIGHTCADENCE_SIM_REFERENCE_MEMBER="source.json")
        self.lib = Path(self.env["LIGHTCADENCE_SIM_LIBRARY_PATH"])

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): (p.read_bytes() if p.is_file() else None)
                for p in self.root.rglob("*") if not p.is_symlink()}

    def reject(self, changes, mode="physical_candidate"):
        before = self.snapshot()
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            with self.assertRaises((ValueError, KeyError, OSError)):
                check_paths({**self.env, **changes}, mode)
        self.assertEqual(self.snapshot(), before)

    def test_explicit_physical_and_preview_paths_are_read_only(self):
        before = self.snapshot()
        with patch("socket.socket", side_effect=AssertionError("unexpected network")):
            self.assertTrue(check_paths(self.env, "physical_candidate")["paths_separate"])
            preview = {k:v for k,v in self.env.items()
                       if k not in ("LIGHTCADENCE_DEVICE_PATH", "LIGHTCADENCE_JOURNAL_PATH")}
            self.assertEqual(check_paths(preview, "preview")["primary_mode"], "preview")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(list(self.lib.iterdir()), [])

    def test_equal_nested_and_ancestor_paths_rejected(self):
        library = Path(self.env["LIGHTCADENCE_LIBRARY_PATH"])
        nested = library / "child"
        nested.mkdir()
        for path in (library, nested, library.parent, self.root,
                     Path(self.env["LIGHTCADENCE_JOURNAL_PATH"]), self.lib.parent):
            with self.subTest(path=path.name):
                self.reject({"LIGHTCADENCE_SIM_LIBRARY_PATH": str(path)})

    def test_hardlinks_symlink_ancestors_and_bad_path_types_rejected(self):
        alias = self.root/"alias-token"
        os.link(self.env["LIGHTCADENCE_TOKEN_PATH"], alias)
        self.reject({"LIGHTCADENCE_SIM_TOKEN_PATH": str(alias)})
        ancestor = self.root/"alias-dir"
        ancestor.symlink_to(self.lib.parent, target_is_directory=True)
        for value in (str(ancestor/"library"), "relative", "/", str(self.root/"missing"),
                      self.env["LIGHTCADENCE_SIM_REFERENCE_PATH"]):
            self.reject({"LIGHTCADENCE_SIM_LIBRARY_PATH": value})
        self.reject({"LIGHTCADENCE_SIM_TOKEN_PATH": str(self.lib)})

    def test_tokens_digest_and_explicit_primary_mode(self):
        self.reject({"LIGHTCADENCE_SIM_REFERENCE_SHA256": "0"*64})
        self.reject({"LIGHTCADENCE_SIM_REFERENCE_MEMBER": ""})
        self.reject({}, "preview")
        self.reject({"LIGHTCADENCE_JOURNAL_PATH": ""})
        token = Path(self.env["LIGHTCADENCE_SIM_TOKEN_PATH"])
        token.write_bytes(b"A"*32+b"\n")
        self.reject({})
        token.write_bytes(b"short")
        self.reject({})

    def test_library_marker_and_unmarked_data(self):
        marker = self.lib/"SYNTHETIC-WORKBENCH"
        (self.lib/"unrelated").write_bytes(b"preserve")
        self.reject({})
        marker.write_text("private-reference-v1:"+"0"*64+"\n")
        self.reject({})
        marker.write_text("private-reference-v1:"+self.digest+"\n")
        before = self.snapshot()
        self.assertTrue(check_paths(self.env, "physical_candidate")["simulation_library_compatible"])
        self.assertEqual(self.snapshot(), before)
        marker.unlink()
        marker.symlink_to(self.root/"absent")
        self.reject({})

    def test_cli_failure_has_no_private_path_token_or_traceback(self):
        env = {**os.environ, **self.env, "LIGHTCADENCE_SIM_REFERENCE_SHA256": "0"*64}
        result = subprocess.run([sys.executable, "-B", "-m",
                                 "engine.lightcadence_engine.simulation_preflight",
                                 "--primary-mode", "physical_candidate"],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "")
        self.assertNotIn(str(self.root), result.stdout)
        self.assertNotIn("A"*32, result.stdout)
        self.assertIn('"paths_separate": false', result.stdout)
