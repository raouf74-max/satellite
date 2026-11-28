"""Tests de la tomographie du sous-sol (penetration, classification)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import tomography as T


class TestSols(unittest.TestCase):
    def test_tous_sols_presents(self):
        for key in ("sable_sec", "sable_humide", "sol_humide", "argile",
                    "roche_calcaire"):
            self.assertIn(key, T.TOMO_SOILS)

    def test_penetration_argile_inferieure_sable(self):
        pen_sable = T.penetration(400, T.TOMO_SOILS["sable_sec"])
        pen_argile = T.penetration(400, T.TOMO_SOILS["argile"])
        self.assertLess(pen_argile["gpr_m"], pen_sable["gpr_m"])

    def test_penetration_basse_frequences_plus_profonde(self):
        pen_100 = T.penetration(100, T.TOMO_SOILS["sable_humide"])
        pen_900 = T.penetration(900, T.TOMO_SOILS["sable_humide"])
        self.assertGreater(pen_100["gpr_m"], pen_900["gpr_m"])

    def test_frequence_auto_profondeur(self):
        t = T.build_tomography(35.0, 3.0, max_depth_m=50)
        self.assertEqual(t["freq_mhz"], 100)
        self.assertTrue(t["freq_auto"])
        t2 = T.build_tomography(35.0, 3.0, max_depth_m=2.0)
        self.assertEqual(t2["freq_mhz"], 400)


class TestTomographie(unittest.TestCase):
    def test_determinisme(self):
        a = T.build_tomography(35.0, 3.0, length_m=40, max_depth_m=10)
        b = T.build_tomography(35.0, 3.0, length_m=40, max_depth_m=10)
        self.assertEqual(a["targets"], b["targets"])
        self.assertEqual(a["section"]["composite"], b["section"]["composite"])

    def test_structure_resultat(self):
        t = T.build_tomography(35.0, 3.0, length_m=40, max_depth_m=10)
        for key in ("section", "targets", "penetration", "grid", "soil_props",
                    "geomag", "axis"):
            self.assertIn(key, t)
        self.assertEqual(len(t["section"]["composite"]), T.SECTION_NZ)
        self.assertEqual(len(t["section"]["composite"][0]), T.SECTION_NX)
        self.assertGreater(len(t["targets"]), 0)
        pen = t["penetration"]
        self.assertGreater(pen["gpr_m"], 0)
        self.assertGreater(pen["emi_m"], 0)
        self.assertGreaterEqual(pen["gravmag_m"], 100.0)

    def test_cibles_coherentes(self):
        t = T.build_tomography(35.0, 3.0, length_m=60, max_depth_m=15)
        for tgt in t["targets"]:
            self.assertIn(tgt["nature"], T.TARGET_TYPES)
            self.assertIn(tgt["nature_label"],
                          [v["label"] for v in T.TARGET_TYPES.values()])
            self.assertGreaterEqual(tgt["x_m"], 0)
            self.assertLessEqual(tgt["x_m"], 60)
            self.assertGreaterEqual(tgt["depth_m"], 0)
            self.assertLessEqual(tgt["depth_m"], 15)
            self.assertGreater(tgt["volume_m3"], 0)
            self.assertGreaterEqual(tgt["confidence_pct"], 25.0)
            self.assertLessEqual(tgt["confidence_pct"], 97.0)
            self.assertIn("geo", tgt)

    def test_geolocalisation_axis_mesure(self):
        t = T.build_tomography(35.0, 3.0, length_m=100, max_depth_m=10,
                               axis=(35.0, 3.0, 35.0, 3.0009))
        self.assertEqual(t["axis"]["azimuth_deg"], 90.0)
        self.assertGreater(t["axis"]["length_m"], 80)
        for tgt in t["targets"]:
            self.assertAlmostEqual(tgt["geo"]["lat"], 35.0, delta=0.001)
            self.assertGreaterEqual(tgt["geo"]["lon"], 3.0)
            self.assertLessEqual(tgt["geo"]["lon"], 3.001)

    def test_pas_d_axis_par_defaut_ew(self):
        t = T.build_tomography(35.0, 3.0, length_m=40, max_depth_m=10)
        self.assertEqual(t["axis"]["source"], "axe est-ouest par defaut (point GPS)")

    def test_limites_profondeur(self):
        t = T.build_tomography(35.0, 3.0, max_depth_m=1000)
        self.assertLessEqual(t["max_depth_m"], 100.0)
        t2 = T.build_tomography(35.0, 3.0, max_depth_m=0.1)
        self.assertGreaterEqual(t2["max_depth_m"], 0.5)

    def test_sol_inconnu_repli(self):
        t = T.build_tomography(35.0, 3.0, soil="introuvable")
        self.assertEqual(t["soil"], "sable_humide")

    def test_geolocalisation_cible(self):
        la, lo = T.target_to_geo(35.0, 3.0, 90.0, 100.0)
        self.assertAlmostEqual(la, 35.0, delta=1e-4)
        self.assertGreater(lo, 3.0)
        la2, lo2 = T.target_to_geo(35.0, 3.0, 0.0, 100.0)
        self.assertAlmostEqual(lo2, 3.0, delta=1e-4)
        self.assertGreater(la2, 35.0)


if __name__ == "__main__":
    unittest.main()
