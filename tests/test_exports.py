"""Tests des exports terrain (KML / GPX / CSV) et du rapport HTML."""

import os
import sys
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import exports
import tomography as T


def _sample_fusion():
    return {
        "zones": [{"rank": 1, "lat": 36.72, "lon": 3.17, "promise_score": 82.0},
                  {"rank": 2, "lat": 36.73, "lon": 3.18, "promise_score": 71.0}],
        "detections": [
            {"type": "metal", "type_label": "Corps métallique", "x_m": 5.0,
             "z_m": 1.5, "confidence": 0.87, "methods": ["gpr", "magnetic"],
             "satellite_score": 74.0, "geo": {"lat": 36.7201, "lon": 3.1701}},
            {"type": "vide", "type_label": "Vide / cavité", "x_m": 9.0,
             "z_m": 2.0, "confidence": 0.76, "methods": ["gpr"],
             "satellite_score": 55.0, "geo": {"lat": 36.7202, "lon": 3.1702}},
        ],
        "summary": {"global_score": 78.0, "local_coherence": 70.0,
                    "zone_strength": 88.0, "n_detections": 2, "n_zones": 2},
    }


def _sample_sat():
    return {
        "id": "abc123", "created": "2025-01-01 12:00:00",
        "geo": {"lat": 36.7205, "lon": 3.1762, "radius_km": 10.0},
        "layers": {
            "multispectral": {"label": "Multispectral", "unit": "0-1",
                              "stats": {"min": 0, "p02": 0, "p50": 0.5,
                                        "p98": 1, "max": 1}},
            "thermal": {"label": "Thermique IR", "unit": "°C",
                        "stats": {"min": -1, "p02": 0, "p50": 0.2,
                                  "p98": 1, "max": 1}},
            "magnetic": {"label": "Magnétisme crustal", "unit": "nT",
                         "stats": {"min": -5, "p02": -4, "p50": 0,
                                   "p98": 4, "max": 5}},
            "gravity": {"label": "Gravimétrie", "unit": "mGal",
                        "real_data": True,
                        "stats": {"min": -46, "p02": -40, "p50": 3,
                                  "p98": 20, "max": 22}},
        },
        "real_parts": {
            "geomag": {"total_intensity_nt": 47210.6,
                       "declination_deg": 2.08, "inclination_deg": 60.72},
            "thermal": {"mean_c": 8.42, "min_c": 2.1, "max_c": 15.3},
            "bouguer": {"mean_mgal": 0.01, "min_mgal": -46.56, "max_mgal": 22.06},
        },
    }


class TestKML(unittest.TestCase):
    def test_kml_valide_et_points(self):
        kml = exports.build_kml(_sample_sat(), None, _sample_fusion(), None)
        root = ET.fromstring(kml)
        ns = {"k": "http://www.opengis.net/kml/2.2"}
        placemarks = root.findall(".//k:Placemark", ns)
        self.assertGreaterEqual(len(placemarks), 4)
        self.assertIn("3.170100,36.720100", kml)  # ordre KML : lon,lat
        self.assertIn("Zone prometteuse #1", kml)

    def test_kml_ligne_axe(self):
        tomo = T.build_tomography(35.0, 3.0, length_m=40, max_depth_m=10,
                                  axis=(35.0, 3.0, 35.0, 3.0009))
        kml = exports.build_kml(None, None, None, tomo)
        self.assertIn("<LineString>", kml)
        self.assertIn("Axe de prospection", kml)


class TestGPX(unittest.TestCase):
    def test_gpx_valide(self):
        gpx = exports.build_gpx(_sample_sat(), None, _sample_fusion(), None)
        root = ET.fromstring(gpx)
        ns = {"g": "http://www.topografix.com/GPX/1/1"}
        wpts = root.findall(".//g:wpt", ns)
        self.assertGreaterEqual(len(wpts), 4)


class TestCSV(unittest.TestCase):
    def test_csv_contenu(self):
        tomo = T.build_tomography(35.0, 3.0, length_m=40, max_depth_m=10,
                                  axis=(35.0, 3.0, 35.0, 3.0009))
        csv_text = exports.build_csv(_sample_sat(), None, _sample_fusion(), tomo)
        lines = csv_text.strip().splitlines()
        self.assertIn("categorie,nom,latitude,longitude", lines[0])
        self.assertTrue(any("cible_souterraine" in ln for ln in lines))
        self.assertTrue(any("Zone prometteuse" in ln for ln in lines))


class TestRapport(unittest.TestCase):
    def test_rapport_complet(self):
        tomo = T.build_tomography(35.0, 3.0, length_m=40, max_depth_m=10,
                                  axis=(35.0, 3.0, 35.0, 3.0009))
        html = exports.build_report_html(_sample_sat(), None,
                                         _sample_fusion(), tomo)
        for fragment in ("Rapport d'analyse", "UTM", "Bouguer", "Zones prometteuses",
                         "Tomographie du sous-sol", "window.print()"):
            self.assertIn(fragment, html)
        self.assertIn("47210.6", html)

    def test_rapport_vide_minimal(self):
        html = exports.build_report_html(None, None, None, None)
        self.assertIn("<!DOCTYPE html>", html)


if __name__ == "__main__":
    unittest.main()
