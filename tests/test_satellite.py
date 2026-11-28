"""
Tests du module satellite + fusion GeoDetect (unittest, sans dependance).

Lancement :  python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from satellite import (simulate_satellite, sample_layer, LAYER_KEYS,  # noqa: E402
                       GRID_N)
from fusion import (correlate_detections, find_promise_zones, fuse,  # noqa: E402
                    site_to_geo, PROMISE_N)
from connectors import connectors_status, get_connector  # noqa: E402
from server import create_satellite, satellite_payload  # noqa: E402
from test_geodetect import make_survey, run_detection  # noqa: E402


def make_sat(lat=35.0, lon=3.0, radius_km=10.0, seed=None):
    return simulate_satellite(lat, lon, radius_km, seed=seed)


class TestSatelliteSimulation(unittest.TestCase):

    def test_four_layers_present(self):
        sat = make_sat()
        self.assertEqual(set(sat["layers"].keys()), set(LAYER_KEYS))

    def test_grid_shapes(self):
        sat = make_sat()
        for key, layer in sat["layers"].items():
            self.assertEqual(len(layer["data"]), GRID_N)
            self.assertEqual(len(layer["data"][0]), GRID_N)
            self.assertIn("stats", layer)
            self.assertIn("bbox", layer)

    def test_deterministic_by_coordinates(self):
        a = make_sat(lat=45.2, lon=6.7, seed=None)
        b = make_sat(lat=45.2, lon=6.7, seed=None)
        self.assertEqual(a["layers"]["gravity"]["data"],
                         b["layers"]["gravity"]["data"])
        c = make_sat(lat=45.3, lon=6.7, seed=None)
        self.assertNotEqual(a["layers"]["gravity"]["data"],
                            c["layers"]["gravity"]["data"])

    def test_value_ranges(self):
        sat = make_sat()
        ndvi = sat["layers"]["multispectral"]["sub_layers"]["ndvi"]["data"]
        for row in ndvi:
            for v in row:
                self.assertGreaterEqual(v, 0.0)
                self.assertLessEqual(v, 1.0)
        mag = sat["layers"]["magnetic"]["data"]
        peak = max(abs(v) for row in mag for v in row)
        self.assertGreater(peak, 20.0)

    def test_bounding_box_matches_radius(self):
        sat = make_sat(lat=35.0, lon=3.0, radius_km=10.0)
        bbox = sat["geo"]["bbox"]
        self.assertAlmostEqual(bbox["lat_max"] - bbox["lat_min"],
                               2 * 10.0 / 111.32, delta=0.02)
        # rayon 1 deg de latitude ~ 111.32 km : cohérence interne
        sat2 = make_sat(lat=0.0, lon=0.0, radius_km=111.32)
        self.assertAlmostEqual(sat2["geo"]["bbox"]["lat_max"], 1.0, delta=0.01)

    def test_bilinear_sample_center_and_outside(self):
        sat = make_sat(lat=10.0, lon=20.0)
        v = sample_layer(sat["layers"]["gravity"], 10.0, 20.0)
        self.assertIsNotNone(v)
        self.assertIsNone(sample_layer(sat["layers"]["gravity"], 50.0, 20.0))

    def test_subspectral_layers(self):
        sat = make_sat()
        subs = sat["layers"]["multispectral"]["sub_layers"]
        self.assertEqual(set(subs.keys()),
                         {"ndvi", "iron_oxide", "hydrothermal_alteration"})


class TestFusion(unittest.TestCase):

    def setUp(self):
        self.survey = make_survey(seed=7)
        self.survey["detections"] = run_detection(self.survey)
        self.sat = make_sat(lat=45.0, lon=2.0, radius_km=5.0, seed=123)
        self.result = fuse(self.survey, self.sat)

    def test_fusion_structure(self):
        for key in ("detections", "zones", "promise_grid", "summary"):
            self.assertIn(key, self.result)
        # la carte de promesse est echantillonnee a la resolution satellite
        self.assertEqual(len(self.result["promise_grid"]), self.sat["n"])
        self.assertGreaterEqual(PROMISE_N, 1)

    def test_every_detection_geolocated_and_scored(self):
        for d in self.result["detections"]:
            self.assertIn("geo", d)
            self.assertGreaterEqual(d["geo"]["lat"], 44.9)
            self.assertLessEqual(d["geo"]["lat"], 45.1)
            self.assertIsNotNone(d["satellite_score"])
            self.assertGreaterEqual(d["satellite_score"], 0.0)
            self.assertLessEqual(d["satellite_score"], 100.0)

    def test_zone_count_and_scores(self):
        zones = self.result["zones"]
        self.assertGreaterEqual(len(zones), 1)
        self.assertLessEqual(len(zones), 5)
        scores = [z["promise_score"] for z in zones]
        self.assertEqual(scores, sorted(scores, reverse=True))
        for z in zones:
            self.assertTrue(-90 <= z["lat"] <= 90)
            self.assertTrue(-180 <= z["lon"] <= 180)

    def test_global_summary(self):
        s = self.result["summary"]
        self.assertTrue(0 <= s["global_score"] <= 100)
        self.assertTrue(0 <= s["local_coherence"] <= 100)
        self.assertTrue(0 <= s["zone_strength"] <= 100)

    def test_site_to_geo_center(self):
        lat, lon = site_to_geo(self.survey, self.sat,
                               self.survey["model"]["width"] / 2, 10.0)
        self.assertAlmostEqual(lat, 45.0, delta=0.01)
        self.assertAlmostEqual(lon, 2.0, delta=0.01)


class TestConnectors(unittest.TestCase):

    def test_registry(self):
        status = connectors_status()
        names = {s["name"] for s in status}
        self.assertEqual(names, {"sentinel_hub", "nasa_earthdata",
                                 "esa_swarm", "grace_goce"})
        for s in status:
            self.assertIn("configured", s)
            self.assertIn("missing_env", s)

    def test_unconfigured_fetch_raises_clear_error(self):
        os.environ.pop("SENTINEL_HUB_CLIENT_ID", None)
        conn = get_connector("sentinel_hub")
        self.assertFalse(conn.is_configured())
        bbox = {"lat_min": 0, "lat_max": 1, "lon_min": 0, "lon_max": 1}
        with self.assertRaises(RuntimeError):
            conn.fetch("multispectral", bbox)

    def test_swarm_and_grace_open(self):
        self.assertTrue(get_connector("esa_swarm").is_configured())
        self.assertTrue(get_connector("grace_goce").is_configured())


class TestServerSatellite(unittest.TestCase):

    def test_create_satellite_payload(self):
        sat = create_satellite({"lat": 33.5, "lon": -7.6, "radius_km": 8,
                                "use_real": False})
        payload = satellite_payload(sat, include_data=True)
        self.assertEqual(payload["geo"]["lat"], 33.5)
        self.assertEqual(set(payload["layers"].keys()), set(LAYER_KEYS))
        self.assertIn("data", payload["layers"]["gravity"])
        self.assertEqual(len(payload["layers"]["gravity"]["data"]), GRID_N)

    def test_sanitize_seed(self):
        sat = create_satellite({"lat": 33.5, "lon": -7.6, "radius_km": 8,
                                "seed": "42", "use_real": False})
        self.assertIsNotNone(sat["id"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
