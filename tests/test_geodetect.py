"""
Tests unitaires GeoDetect (unittest, sans dependance externe).
Lancement :  python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from simulation import build_model, simulate_gpr, simulate_magnetic, SOIL_TYPES  # noqa: E402
from detection import detect_gpr, detect_magnetic, fuse, run_detection  # noqa: E402
import server  # noqa: E402


def make_survey(seed=7, n=6, noise=0.15, threshold=0.35):
    params = {
        "width": 20.0, "depth": 3.0, "soil": "sable_humide",
        "antenna_freq_mhz": 400, "n_objects": n, "void_ratio": 0.5,
        "noise_level": noise, "seed": seed,
        "n_traces": 160, "mag_nx": 80, "mag_ny": 40,
        "water_table": False, "detection_threshold": threshold,
    }
    model = build_model(params)
    gpr = simulate_gpr(model, params)
    mag = simulate_magnetic(model, params)
    return {"model": model, "gpr": gpr, "mag": mag, "params": params}


class TestSimulation(unittest.TestCase):

    def test_soil_types_present(self):
        self.assertIn("sable_humide", SOIL_TYPES)

    def test_model_objects(self):
        model = build_model({"n_objects": 6, "void_ratio": 0.5, "seed": 1})
        self.assertEqual(len(model["objects"]), 6)
        types = {o["type"] for o in model["objects"]}
        self.assertLessEqual(types, {"vide", "metal"})

    def test_gpr_dimensions(self):
        s = make_survey()
        meta = s["gpr"]
        self.assertEqual(len(meta["data"]), meta["n_traces"])
        self.assertEqual(len(meta["data"][0]), meta["n_samples"])

    def test_gpr_signal_is_present(self):
        s = make_survey(seed=3)
        peak = max(abs(v) for row in s["gpr"]["data"] for v in row)
        self.assertGreater(peak, 0.05)

    def test_magnetic_grid_and_anomaly(self):
        s = make_survey(seed=5)
        meta = s["mag"]
        self.assertEqual(len(meta["data"]), meta["ny"])
        self.assertEqual(len(meta["data"][0]), meta["nx"])
        peak = max(abs(v) for row in meta["data"] for v in row)
        # au moins un corps metallique doit produire une anomalie nette
        self.assertGreater(peak, 10.0)


class TestDetection(unittest.TestCase):

    def setUp(self):
        self.survey = make_survey(seed=7)
        self.dets = run_detection(self.survey)

    def test_pipeline_returns_three_sets(self):
        for key in ("gpr", "magnetic", "fused"):
            self.assertIn(key, self.dets)

    def test_metal_detected_by_magnetometer(self):
        model = self.survey["model"]
        metals = [o for o in model["objects"] if o["type"] == "metal"]
        self.assertTrue(metals)
        mag = self.dets["magnetic"]
        for m in metals:
            found = any(
                abs(d["x_m"] - m["x"]) < 1.5 and
                (abs(d["z_m"] - m["z"]) < 1.2 or d["z_m"] < 1.0)
                for d in mag)
            self.assertTrue(found, f"metal a x={m['x']:.1f} non detecte")

    def test_void_has_no_magnetic_anomaly(self):
        model = self.survey["model"]
        voids = [o for o in model["objects"] if o["type"] == "vide"]
        self.assertTrue(voids)
        for vo in voids:
            for d in self.dets["magnetic"]:
                if abs(d["x_m"] - vo["x"]) < 1.5 and abs(d["z_m"] - vo["z"]) < 1.2:
                    self.fail("anomalie magnetique faussement attribuee a un vide")

    def test_fused_confidence_boost(self):
        for d in self.dets["fused"]:
            self.assertGreaterEqual(d["confidence"], 0.2)
            self.assertLessEqual(d["confidence"], 0.99)

    def test_low_noise_recovers_most_targets(self):
        survey = make_survey(seed=11, noise=0.05)
        dets = run_detection(survey)
        model = survey["model"]
        metals = [o for o in model["objects"] if o["type"] == "metal"]
        found = 0
        for m in metals:
            hit = any(
                (abs(d["x_m"] - m["x"]) < 1.5 and
                 (abs(d["z_m"] - m["z"]) < 1.5 or d["z_m"] < 1.0))
                for d in dets["fused"] if d["type"] == "metal")
            found += hit
        self.assertGreaterEqual(found, max(1, len(metals) - 1))


class TestServerHelpers(unittest.TestCase):

    def test_sanitize_params(self):
        p = server._sanitize_params({"soil": "argile", "width": "35",
                                     "n_objects": "8", "water_table": True,
                                     "soil_bad": "x"})
        self.assertEqual(p["soil"], "argile")
        self.assertEqual(p["width"], 35.0)
        self.assertEqual(p["n_objects"], 8)
        self.assertTrue(p["water_table"])

    def test_sanitize_rejects_bad_values(self):
        p = server._sanitize_params({"soil": "inconnu", "width": -5,
                                     "n_objects": 99999})
        self.assertEqual(p["soil"], server.DEFAULT_PARAMS["soil"])
        self.assertGreaterEqual(p["width"], 0.05)
        self.assertLessEqual(p["n_objects"], 5000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
