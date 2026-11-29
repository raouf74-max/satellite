# -*- coding: utf-8 -*-
"""Tests du module commander (v1.8) : super-resolution, fenetre de scan
orbitale, grille tactique, fiches d'alerte et exports de waypoints."""

import math
import sys
import unittest
from xml.etree import ElementTree

sys.path.insert(0, "backend")

import commander
import exports
import realdata


def _synthetic_section(nx=24, nz=16):
    grid = [[math.sin(x / 3.0) * 0.5 + math.sin(z / 4.0) * 0.3
             for x in range(nx)] for z in range(nz)]
    return {"composite": grid, "sar": grid, "thermal_dn": grid,
            "gravmag": grid, "mag": grid}


class TestWaypoints(unittest.TestCase):
    def test_five_points_roles(self):
        w = commander.tactical_waypoints(36.72, 10.17)
        roles = [p["role"] for p in w["points"]]
        self.assertEqual(roles, ["centre", "nord", "sud", "est", "ouest"])
        self.assertEqual(w["spacing_m"], 5.0)

    def test_center_unchanged(self):
        w = commander.tactical_waypoints(36.72, 10.17)
        self.assertEqual(w["points"][0]["lat"], 36.72)
        self.assertEqual(w["points"][0]["lon"], 10.17)

    def test_spacing_five_meters(self):
        w = commander.tactical_waypoints(36.72, 10.17)
        c = w["points"][0]
        for p in w["points"][1:]:
            d = realdata.haversine_m(c["lat"], c["lon"], p["lat"], p["lon"])
            self.assertAlmostEqual(d, 5.0, delta=0.5)

    def test_lon_offset_scales_with_cos(self):
        w60 = commander.tactical_waypoints(60.0, 5.0)
        w0 = commander.tactical_waypoints(0.0, 5.0)
        d60 = abs(w60["points"][3]["lon"] - 5.0)
        d0 = abs(w0["points"][3]["lon"] - 5.0)
        ratio = d60 / d0
        self.assertAlmostEqual(ratio, 2.0, delta=0.2)

    def test_custom_spacing(self):
        w = commander.tactical_waypoints(36.72, 10.17, spacing_m=10.0)
        c = w["points"][0]
        d = realdata.haversine_m(c["lat"], c["lon"],
                                 w["points"][1]["lat"], w["points"][1]["lon"])
        self.assertAlmostEqual(d, 10.0, delta=0.6)


class TestAlertsAndEnrichment(unittest.TestCase):
    def _orb(self):
        return {
            "lat": 36.72, "lon": 10.17,
            "targets": [
                {"nature": "cavite", "nature_label": "Cavité / Puits",
                 "forme": "circulaire", "depth_m": 3.2, "size_m": 2.0,
                 "volume_m3": 12.0, "confidence_pct": 78.0,
                 "geo": {"lat": 36.7201, "lon": 10.1701}},
                {"nature": "metal_non_ferreux",
                 "nature_label": "Coffre métallique — Dominance Cuivre",
                 "forme": "rectangulaire", "depth_m": 1.5, "size_m": 1.2,
                 "volume_m3": 0.9, "confidence_pct": 61.0,
                 "geo": {"lat": 36.7202, "lon": 10.1702}},
                {"nature": "nappe_eau", "nature_label": "Nappe phréatique",
                 "forme": "rectangulaire", "depth_m": 8.0, "size_m": 10.0,
                 "volume_m3": 200.0, "confidence_pct": 55.0,
                 "geo": {"lat": 36.7203, "lon": 10.1703}},
            ],
        }

    def test_enrich_adds_tactical(self):
        orb = commander.enrich_targets(self._orb())
        for t in orb["targets"]:
            self.assertIn("tactical", t)
            self.assertEqual(len(t["tactical"]["points"]), 5)

    def test_enrich_adds_recommandations_and_morphologie(self):
        orb = commander.enrich_targets(self._orb())
        t0 = orb["targets"][0]
        self.assertTrue(t0["recommandations"])
        self.assertIn("effondrement", " ".join(t0["recommandations"]).lower())
        self.assertIn("Circulaire", t0["morphologie"])

    def test_alert_only_for_cavity_and_metal(self):
        orb = commander.enrich_targets(self._orb())
        flags = [t["alert"] for t in orb["targets"]]
        self.assertEqual(flags, [True, True, False])

    def test_alert_levels(self):
        self.assertEqual(commander.alert_level(80.0), "elevee")
        self.assertEqual(commander.alert_level(55.0), "moyenne")
        self.assertEqual(commander.alert_level(30.0), "a confirmer")

    def test_build_alerts(self):
        orb = commander.enrich_targets(self._orb())
        fiches = commander.build_alerts(orb)
        self.assertEqual(len(fiches), 2)
        self.assertEqual(fiches[0]["nature"], "cavite")
        self.assertEqual(fiches[0]["index"], 1)
        self.assertIn("recommandations", fiches[0])


class TestSuperResolve(unittest.TestCase):
    def test_output_dimensions(self):
        section = _synthetic_section(24, 16)
        r = commander.super_resolve(section, factor=4)
        self.assertEqual(r["n_after"]["nx"], 96)
        self.assertEqual(r["n_after"]["nz"], 64)
        self.assertEqual(len(r["after_flat"]), 96 * 64)
        self.assertEqual(len(r["before_flat"]), 24 * 16)

    def test_values_quantized_0_255(self):
        r = commander.super_resolve(_synthetic_section(), factor=2)
        self.assertTrue(all(0 <= v <= 255 for v in r["after_flat"]))
        self.assertTrue(all(0 <= v <= 255 for v in r["before_flat"]))

    def test_sharpening_increases_energy(self):
        r = commander.super_resolve(_synthetic_section(), factor=4)
        self.assertGreater(r["energy_after"], r["energy_before"])
        self.assertGreater(r["gain_pct"], 0.0)

    def test_with_elevation_grid(self):
        hs = [[100.0 + 5.0 * math.sin(x / 2.0) for x in range(10)]
              for _ in range(10)]
        r = commander.super_resolve(_synthetic_section(), factor=4, hs_grid=hs)
        self.assertIn("elevation", " ".join(r["inputs"]))

    def test_factor_clamped(self):
        r = commander.super_resolve(_synthetic_section(8, 6), factor=99)
        self.assertEqual(r["factor"], 6)


class TestPenetrability(unittest.TestCase):
    def test_bounds(self):
        for moist, p72, p24, amp in [(0, 0, 0, 20), (60, 100, 40, 0),
                                     (15, 3, 1, 10)]:
            r = commander.penetrability_index(moist, p72, p24, amp)
            self.assertGreaterEqual(r["index"], 0.0)
            self.assertLessEqual(r["index"], 100.0)

    def test_dry_beats_wet(self):
        dry = commander.penetrability_index(3, 0, 0, 16, "sable_sec")
        wet = commander.penetrability_index(38, 30, 12, 4, "argile")
        self.assertGreater(dry["index"], wet["index"] + 40)

    def test_verdicts_ordering(self):
        ideal = commander.penetrability_index(2, 0, 0, 18, "sable_sec")
        bad = commander.penetrability_index(40, 20, 10, 2, "argile")
        self.assertIn("Idéal", ideal["verdict"])
        self.assertIn("Déconseillé", bad["verdict"])

    def test_factors_present(self):
        r = commander.penetrability_index(10, 2, 0, 12, "sol_aride")
        f = r["factors"]
        for key in ("soil_moisture_pct", "precip_72h_mm", "precip_24h_mm",
                    "thermal_amplitude_c", "sar_score", "thermal_score",
                    "weather_score", "terrain"):
            self.assertIn(key, f)
        self.assertTrue(r["advice"])


def _scan_window_fetcher(url):
    """Reponse Open-Meteo synthetique : 3 jours passes + 7 prevus."""
    from datetime import date, timedelta
    start = date.today() - timedelta(days=3)
    times, sm, pr, t2m = [], [], [], []
    for d in range(10):
        day = start + timedelta(days=d)
        for h in range(24):
            times.append(f"{day.isoformat()}T{h:02d}:00")
            base = 0.12 + 0.10 * math.sin(d / 2.0)
            sm.append(round(base + 0.02 * (h % 2), 3))
            pr.append(2.0 if (d == 1 and h < 3) else 0.0)
            t2m.append(20.0 + 8.0 * math.sin((h - 6) / 24.0 * 2 * math.pi))
    return {"hourly": {"time": times, "soil_moisture_0_to_7cm": sm,
                       "precipitation": pr, "temperature_2m": t2m}}


class TestScanWindow(unittest.TestCase):
    def test_structure(self):
        sw = commander.scan_window(36.72, 10.17, terrain="sable_sec",
                                   fetcher=_scan_window_fetcher)
        self.assertEqual(sw["status"], "ok")
        self.assertIn("Open-Meteo", sw["source"])
        self.assertIn("index", sw["current"])
        self.assertIn("verdict", sw["current"])
        self.assertTrue(sw["days"])
        self.assertLessEqual(len(sw["days"]), 10)

    def test_best_day_has_max_index(self):
        sw = commander.scan_window(36.72, 10.17, fetcher=_scan_window_fetcher)
        if sw["best_day"]:
            self.assertEqual(sw["best_day"]["index"],
                             max(d["index"] for d in sw["days"]))

    def test_bad_payload_raises(self):
        with self.assertRaises(ValueError):
            commander.scan_window(36.72, 10.17,
                                  fetcher=lambda url: {"hourly": {}})


class TestExportsTactical(unittest.TestCase):
    def _orbital(self):
        orb = {
            "terrain_label": "Sable sec", "band": "L",
            "axis": {"lat1": 36.72, "lon1": 10.17, "lat2": 36.7205,
                     "lon2": 10.1710, "length_m": 60.0, "azimuth_deg": 65.0},
            "targets": [{
                "nature": "cavite",
                "nature_label": "Cavité / Puits",
                "forme": "circulaire", "depth_m": 3.0, "size_m": 2.0,
                "volume_m3": 10.0, "confidence_pct": 72.0, "x_m": 12.0,
                "geometrie_pct": 48.0,
                "measured": {"sar_db": 6.5, "delta_t_jour_nuit_k": 2.9,
                             "anomalie_mag_nt": 0.2,
                             "polarimetrie_em_pct": 12.0,
                             "geometrie_pct": 48.0},
                "geo": {"lat": 36.7201, "lon": 10.1701},
            }],
        }
        return commander.enrich_targets(orb)

    def test_kml_contains_waypoints(self):
        kml = exports.build_kml(orbital=self._orbital(), title="T")
        root = ElementTree.fromstring(kml)
        names = [e.text for e in root.findall(".//{*}name")]
        self.assertTrue(any("Waypoint tactique" in (n or "") for n in names))

    def test_gpx_contains_waypoints(self):
        gpx = exports.build_gpx(orbital=self._orbital(), title="T")
        root = ElementTree.fromstring(gpx)
        names = [e.text for e in root.findall(".//{*}name")]
        self.assertTrue(any("Waypoint tactique" in (n or "") for n in names))
        wpts = list(root.findall(".//{*}wpt"))
        self.assertGreaterEqual(len(wpts), 5)

    def test_csv_contains_waypoints(self):
        csv_txt = exports.build_csv(orbital=self._orbital())
        self.assertIn("Waypoint tactique", csv_txt)
        self.assertIn("Grille tactique 5.0 m", csv_txt)

    def test_without_tactical_still_works(self):
        orb = self._orbital()
        for t in orb["targets"]:
            del t["tactical"]
        kml = exports.build_kml(orbital=orb, title="T")
        ElementTree.fromstring(kml)


if __name__ == "__main__":
    unittest.main()
