"""Tests du mode VIP : InSAR avant/apres, excavations, AI Geo-Advisor."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import vip as V


class TestDates(unittest.TestCase):
    def test_dates_valides(self):
        before, after, days = V.validate_dates("2023-01-01", "2024-06-01")
        self.assertEqual(before, "2023-01-01")
        self.assertEqual(after, "2024-06-01")
        self.assertGreater(days, 500)

    def test_ordre_inverse_refuse(self):
        with self.assertRaises(ValueError):
            V.validate_dates("2024-06-01", "2023-01-01")

    def test_dates_egales_refusees(self):
        with self.assertRaises(ValueError):
            V.validate_dates("2024-01-01", "2024-01-01")

    def test_format_invalide_refuse(self):
        with self.assertRaises(ValueError):
            V.validate_dates("01/06/2024", "2025-01-01")


class TestAnalyseChangement(unittest.TestCase):
    def setUp(self):
        self.res = V.build_change_analysis(
            36.72, 10.2, "2023-01-01", "2024-06-01",
            radius_km=10.0, seed=42)

    def test_determinisme(self):
        b = V.build_change_analysis(36.72, 10.2, "2023-01-01", "2024-06-01",
                                    radius_km=10.0, seed=42)
        self.assertEqual(self.res["zones"], b["zones"])
        self.assertEqual(self.res["deformation_mm"], b["deformation_mm"])

    def test_structure(self):
        self.assertEqual(self.res["mode"], "vip_change")
        self.assertEqual(self.res["status"], "ok")
        self.assertEqual(self.res["grid"]["n"], V.GRID_N)
        self.assertEqual(self.res["lat"], 36.72)
        self.assertEqual(self.res["date_before"], "2023-01-01")
        self.assertIn("days_elapsed", self.res)
        self.assertIn("diagnostic", self.res)

    def test_zones_detectees(self):
        self.assertGreaterEqual(len(self.res["zones"]), 1)
        for z in self.res["zones"]:
            self.assertIn(z["type"], V.CHANGE_TYPES)
            self.assertTrue(30.0 <= z["confidence_pct"] <= 95.0)
            self.assertGreater(z["area_m2"], 0.0)
            self.assertGreater(z["radius_m"], 0.0)
            self.assertGreaterEqual(z["coherence"], 0.0)
            self.assertLessEqual(z["coherence"], 1.0)
            self.assertAlmostEqual(z["latitude"], 36.72, delta=0.15)
            self.assertAlmostEqual(z["longitude"], 10.2, delta=0.15)

    def test_deformation_bornes(self):
        flat = [v for row in self.res["deformation_mm"] for v in row]
        for v in flat:
            self.assertLess(abs(v), 150.0)
        self.assertLess(min(flat), -10.0)

    def test_coherence_bornes(self):
        flat = [v for row in self.res["coherence"] for v in row]
        for v in flat:
            self.assertTrue(0.2 <= v <= 0.99)

    def test_grille_dimensionnee(self):
        n = V.GRID_N
        self.assertEqual(len(self.res["deformation_mm"]), n)
        self.assertEqual(len(self.res["deformation_mm"][0]), n)
        self.assertEqual(len(self.res["coherence"]), n)

    def test_rayon_borne(self):
        r = V.build_change_analysis(36.72, 10.2, "2023-01-01", "2024-06-01",
                                    radius_km=99999.0, seed=1)
        self.assertEqual(r["radius_km"], 500.0)
        r2 = V.build_change_analysis(36.72, 10.2, "2023-01-01", "2024-06-01",
                                     radius_km=0.01, seed=1)
        self.assertEqual(r2["radius_km"], 0.5)

    def test_dates_differentes_changent_le_resultat(self):
        other = V.build_change_analysis(36.72, 10.2, "2023-03-15", "2024-08-20",
                                        radius_km=10.0, seed=42)
        self.assertNotEqual(self.res["deformation_mm"], other["deformation_mm"])


class TestDiagnostic(unittest.TestCase):
    def test_risque_eleve(self):
        res = V.build_change_analysis(36.72, 10.2, "2023-01-01", "2024-06-01",
                                      radius_km=10.0, seed=42)
        self.assertIn(res["diagnostic"]["risk_level"], ("faible", "modere", "eleve"))
        self.assertTrue(res["diagnostic"]["text"])
        self.assertEqual(len(res["diagnostic"]["recommendations"]), 3)
        self.assertIn("Advisor", res["diagnostic"]["advisor"])

    def test_regles_de_risque_coherentes_avec_les_zones(self):
        for seed in (1, 7, 42):
            res = V.build_change_analysis(48.85, 2.35, "2024-01-01", "2024-01-15",
                                          radius_km=5.0, seed=seed)
            zones = res["zones"]
            n_exc = sum(1 for z in zones if z["type"] == "excavation_recente")
            n_aff = sum(1 for z in zones if z["type"] == "affaissement")
            max_mm = max((abs(z["displacement_mm"]) for z in zones), default=0.0)
            if max_mm >= 60 or n_exc >= 2:
                attendu = "eleve"
            elif max_mm >= 25 or (n_exc + n_aff) >= 2:
                attendu = "modere"
            else:
                attendu = "faible"
            self.assertEqual(res["diagnostic"]["risk_level"], attendu)


class TestPayload(unittest.TestCase):
    def test_payload_exclut_les_grilles_par_defaut(self):
        res = V.build_change_analysis(36.72, 10.2, "2023-01-01", "2024-06-01", seed=3)
        p = V.vip_payload(res)
        self.assertNotIn("deformation_mm", p)
        self.assertNotIn("coherence", p)
        self.assertIn("zones", p)
        self.assertIn("diagnostic", p)

    def test_payload_avec_donnees(self):
        res = V.build_change_analysis(36.72, 10.2, "2023-01-01", "2024-06-01", seed=3)
        p = V.vip_payload(res, include_data=True)
        self.assertIn("deformation_mm", p)
        self.assertIn("coherence", p)


if __name__ == "__main__":
    unittest.main()
