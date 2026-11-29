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


def _sample_vip():
    return {
        "mode": "vip_change",
        "date_before": "2023-01-01",
        "date_after": "2024-06-01",
        "days_elapsed": 517,
        "radius_km": 10.0,
        "zones": [{
            "type": "excavation_recente",
            "type_label": "Excavation r\u00e9cente",
            "color": "#ef4444",
            "latitude": 36.7405,
            "longitude": 10.1757,
            "radius_m": 300.3,
            "area_m2": 283309.1,
            "displacement_mm": -108.6,
            "coherence": 0.623,
            "confidence_pct": 92.6,
            "description": "subsidence concentree de 108.6 mm",
        }],
        "diagnostic": {
            "advisor": "AI Geo-Advisor (moteur embarque base de regles)",
            "risk_level": "eleve",
            "text": "Diagnostic de test.",
            "recommendations": ["Reco 1", "Reco 2", "Reco 3"],
        },
    }


class TestExportsVip(unittest.TestCase):
    def test_collect_entities_avec_vip(self):
        points, _ = exports.collect_entities(vip=_sample_vip())
        vip_pts = [p for p in points if "VIP InSAR" in p["name"]]
        self.assertEqual(len(vip_pts), 1)
        self.assertAlmostEqual(vip_pts[0]["lat"], 36.7405)
        self.assertIn("-108.6", vip_pts[0]["description"])

    def test_kml_contient_les_zones_vip(self):
        kml = exports.build_kml(vip=_sample_vip())
        self.assertIn("VIP InSAR", kml)
        ET.fromstring(kml)

    def test_gpx_contient_les_zones_vip(self):
        gpx = exports.build_gpx(vip=_sample_vip())
        self.assertIn("VIP InSAR", gpx)
        ET.fromstring(gpx)

    def test_csv_lignes_zone_vip(self):
        csv_text = exports.build_csv(vip=_sample_vip())
        self.assertIn("zone_vip", csv_text)
        self.assertIn("Excavation", csv_text)

    def test_rapport_section_vip(self):
        html = exports.build_report_html(vip=_sample_vip())
        for fragment in ("Mode VIP", "InSAR", "AI Geo-Advisor", "eleve", "Reco 1"):
            self.assertIn(fragment, html)
        html_vide = exports.build_report_html(None, None, None, None)
        self.assertIn("Comparaison non realisee", html_vide)



if __name__ == "__main__":
    unittest.main()
