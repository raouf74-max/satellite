"""
Tests des donnees reelles GeoDetect : WMM-2025 (valeurs officielles NOAA),
anomalie de Bouguer, thermique, et degration gracieuse hors-ligne.

Lancement :  python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import wmm  # noqa: E402
import realdata  # noqa: E402
from server import create_satellite  # noqa: E402


class TestWMM2025(unittest.TestCase):
    """Validation contre les valeurs de test officielles du WMM-2025
    (fichier WMM2025_TestValues.txt distribue par NOAA NCEI)."""

    # (annee, altitude_km, lat, lon, declinaison, inclinaison, F_nT)
    OFFICIAL = [
        (2025.0, 28, 89, -121, -99.77, 88.47, 56214.419888),
        (2025.0, 48, 80, -96, -29.91, 87.77, 55665.134163),
        (2025.0, 54, 82, 87, 54.89, 87.68, 56787.466800),
        (2025.0, 65, 43, 93, 0.50, 64.10, 55626.621348),
        (2025.0, 51, -33, 109, -5.49, -67.50, 57054.752538),
        (2025.0, 39, -59, -8, -15.75, -58.55, 28589.818346),
        (2025.0, 3, -50, -103, 27.96, -54.89, 38431.724126),
        (2025.0, 94, -29, -110, 15.74, -38.25, 30792.688931),
        (2025.0, 66, 14, 143, -0.19, 12.82, 35898.700342),
        (2025.0, 18, 0, 21, 1.29, -26.06, 32594.761714),
        (2025.5, 6, -36, -137, 20.28, -52.11, 41280.516301),
        (2025.5, 63, 26, 81, 0.51, 41.07, 46166.554053),
    ]

    def test_official_values(self):
        worst = 0.0
        for (year, alt, lat, lon, d_ref, i_ref, f_ref) in self.OFFICIAL:
            r = wmm.wmm_elements(lat, lon, alt, year=year)
            self.assertAlmostEqual(r["declination_deg"], d_ref, delta=0.02,
                                   msg=f"declinaison {lat},{lon}")
            self.assertAlmostEqual(r["inclination_deg"], i_ref, delta=0.02,
                                   msg=f"inclinaison {lat},{lon}")
            err = abs(r["total_intensity_nt"] - f_ref)
            worst = max(worst, err)
            self.assertLess(err, 1.0, msg=f"intensite {lat},{lon}")
        self.assertLess(worst, 1.0)

    def test_typical_mid_latitude_values(self):
        # France (45N, 2E) : F ~ 47000-47500 nT, D ~ 1-4 deg
        r = wmm.wmm_elements(45.0, 2.0, 0.0, year=2025.5)
        self.assertTrue(46500 < r["total_intensity_nt"] < 48000)
        self.assertTrue(-1 < r["declination_deg"] < 6)
        self.assertTrue(55 < r["inclination_deg"] < 68)

    def test_deterministic_and_date(self):
        a = wmm.wmm_elements(10.0, 20.0, 0.5, year=2026.0)
        b = wmm.wmm_elements(10.0, 20.0, 0.5, year=2026.0)
        self.assertEqual(a, b)
        c = wmm.wmm_elements(10.0, 20.0, 0.5, year=2030.0)
        self.assertNotEqual(a["total_intensity_nt"], c["total_intensity_nt"])

    def test_decimal_year(self):
        dy = wmm.decimal_year(datetime(2025, 7, 2, tzinfo=timezone.utc))
        self.assertTrue(2025.4 < dy < 2025.6)

    def test_extreme_latitudes_clamped(self):
        r = wmm.wmm_elements(95.0, 400.0, 0.0, year=2025.5)
        self.assertTrue(20000 < r["total_intensity_nt"] < 70000)


class TestBouguer(unittest.TestCase):

    def test_slab_coefficient(self):
        # 2*pi*G*rho pour rho = 2670 kg/m3 : ~0.1119 mGal/m
        self.assertAlmostEqual(realdata.BOUGUER_SLAB_MGAL_PER_M, 0.1119, delta=0.001)

    def test_bouguer_positive_hill_negative_valley(self):
        elev = {
            "grid_m": [[500.0] * 10 for _ in range(10)],
            "mean_m": 500.0, "bbox": {"lat_min": 44, "lat_max": 46,
                                      "lon_min": 1, "lon_max": 3},
            "n": 10,
        }
        elev["grid_m"][0][0] = 700.0    # colline
        elev["grid_m"][9][9] = 300.0    # vallee
        res = realdata.bouguer_from_elevation(elev)
        self.assertEqual(res["status"], "ok")
        # colline : anomalie positive (air libre - plaque = +0.1967 mGal/m)
        self.assertGreater(res["grid_mgal"][0][0], 20.0)
        self.assertLess(res["grid_mgal"][9][9], -20.0)
        self.assertAlmostEqual(res["grid_mgal"][5][5], 0.0, delta=2.0)

    def test_resample(self):
        src = [[0.0, 2.0], [4.0, 6.0]]
        out = realdata._resample_to(src, 4)
        self.assertEqual(len(out), 4)
        self.assertEqual(len(out[0]), 4)
        self.assertAlmostEqual(out[0][0], 0.0)
        self.assertAlmostEqual(out[3][3], 6.0)


class TestRealData(unittest.TestCase):
    """Tests hors-ligne avec fetcher simule."""

    @staticmethod
    def fake_fetcher(url):
        if "elevation" in url:
            n = url.split("latitude=")[1].split("&")[0].count(",") + 1
            return {"elevation": [100.0 + i for i in range(n)]}
        if "archive-api.open-meteo" in url:
            return {"hourly": {"soil_temperature_0_to_7cm":
                               [10.0 + (i % 24) * 0.1 for i in range(24 * 10)]}}
        if "power.larc.nasa.gov" in url:
            return {"properties": {"parameter": {"TS":
                    {"JAN": 5.0, "JUL": 25.0, "ANN": 15.0}}}}
        raise ValueError("url inconnue: " + url[:60])

    def test_elevation_grid(self):
        res = realdata.fetch_elevation_grid(45.0, 2.0, 5.0,
                                            fetcher=self.fake_fetcher)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["n"], realdata.ELEV_GRID_N)
        self.assertEqual(len(res["grid_m"]), realdata.ELEV_GRID_N)
        self.assertEqual(res["min_m"], 100.0)

    def test_soil_thermal(self):
        res = realdata.fetch_soil_thermal(45.0, 2.0, fetcher=self.fake_fetcher)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["n_samples"], 240)
        self.assertAlmostEqual(res["min_c"], 10.0, delta=0.01)
        self.assertAlmostEqual(res["max_c"], 12.3, delta=0.01)

    def test_power_fallback(self):
        res = realdata.fetch_surface_temperature_power(45.0, 2.0,
                                                       fetcher=self.fake_fetcher)
        self.assertEqual(res["mean_c"], 15.0)

    def test_fetch_all_offline_degrades_gracefully(self):
        def failing_fetcher(url):
            raise ConnectionError("pas de reseau")

        res = realdata.fetch_all(45.0, 2.0, 5.0, fetcher=failing_fetcher)
        self.assertEqual(res["parts"].get("geomag", {}).get("status"), "ok")
        self.assertIn("elevation", res["errors"])
        self.assertIn("thermal", res["errors"])

    def test_fetch_all_with_fake_network(self):
        res = realdata.fetch_all(45.0, 2.0, 5.0, fetcher=self.fake_fetcher)
        self.assertEqual(res["status"], "ok")
        for key in ("elevation", "bouguer", "thermal", "geomag"):
            self.assertIn(key, res["parts"])
        self.assertEqual(res["parts"]["geomag"]["status"], "ok")


class TestServerRealIntegration(unittest.TestCase):

    def test_create_satellite_without_network(self):
        sat = create_satellite({"lat": 45.0, "lon": 2.0, "radius_km": 5,
                                "use_real": False, "seed": 3})
        self.assertEqual(sat["source"], "simulation")
        self.assertFalse(sat["layers"]["gravity"].get("real_data", False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
