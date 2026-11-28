"""Tests de la tomographie orbitale (v1.4) : penetration 100 % satellite."""

import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import orbital  # noqa: E402
from tomography import TARGET_TYPES  # noqa: E402


class TestTerrainPenetration(unittest.TestCase):
    def test_terrain_attenuation_ordering(self):
        """Sable sec > sol aride > roche sedimentaire > argile (penetration SAR)."""
        vals = {name: orbital.penetration_orbitale(name, "L")["sar_m"]
                for name in orbital.ORBITAL_TERRAINS}
        self.assertGreater(vals["sable_sec"], vals["sol_aride"])
        self.assertGreater(vals["sol_aride"], vals["roche_sedimentaire"])
        self.assertGreater(vals["roche_sedimentaire"], vals["argile"])

    def test_band_p_penetrates_more_than_l(self):
        for terrain in orbital.ORBITAL_TERRAINS:
            p = orbital.penetration_orbitale(terrain, "P")["sar_m"]
            l = orbital.penetration_orbitale(terrain, "L")["sar_m"]
            self.assertGreater(p, l, terrain)

    def test_penetration_keys(self):
        pen = orbital.penetration_orbitale("sable_sec", "P")
        for key in ("sar_m", "thermal_m", "gravmag_m", "atten_sar_db_m"):
            self.assertIn(key, pen)
        self.assertEqual(pen["gravmag_m"], 100.0)
        self.assertGreater(pen["atten_sar_db_m"], 0.0)

    def test_accepts_props_dict_or_name(self):
        by_name = orbital.penetration_orbitale("sable_sec", "L")
        by_props = orbital.penetration_orbitale(
            orbital.ORBITAL_TERRAINS["sable_sec"], "L")
        self.assertEqual(by_name, by_props)

    def test_unknown_terrain_fallback(self):
        pen = orbital.penetration_orbitale("terrain_inexistant", "L")
        ref = orbital.penetration_orbitale("sol_aride", "L")
        self.assertEqual(pen, ref)


class TestOrbitalTomography(unittest.TestCase):
    def _build(self, **kw):
        params = dict(lat=36.7205, lon=3.1762, length_m=60, max_depth_m=15,
                      terrain="sable_sec", band="P")
        params.update(kw)
        return orbital.build_orbital_tomography(**params)

    def test_determinism(self):
        a = self._build()
        b = self._build()
        self.assertEqual(a, b)

    def test_seed_changes_result(self):
        a = self._build(seed=1)
        b = self._build(seed=2)
        self.assertNotEqual(a["section"], b["section"])

    def test_result_structure(self):
        orb = self._build()
        for key in ("mode", "terrain", "terrain_label", "terrain_props", "band",
                    "band_label", "sensors", "penetration", "grid", "section",
                    "targets", "axis", "geomag"):
            self.assertIn(key, orb)
        self.assertEqual(orb["mode"], "orbital")
        for key in ("sar", "thermal", "gravmag"):
            self.assertIn(key, orb["sensors"])
        for key in ("sar", "thermal_dn", "gravmag", "composite"):
            self.assertIn(key, orb["section"])
        self.assertEqual(orb["grid"]["nx"], orbital.SECTION_NX)
        self.assertEqual(orb["grid"]["nz"], orbital.SECTION_NZ)

    def test_depth_clamping(self):
        self.assertEqual(self._build(max_depth_m=0.1)["max_depth_m"], 1.0)
        self.assertEqual(self._build(max_depth_m=500.0)["max_depth_m"], 100.0)
        self.assertEqual(self._build(max_depth_m=42.0)["max_depth_m"], 42.0)

    def test_unknown_band_and_terrain_fallback(self):
        orb = self._build(band="X", terrain="tourbe")
        self.assertEqual(orb["band"], "L")
        self.assertEqual(orb["terrain"], "sable_sec")

    def test_targets_coherence(self):
        for terrain in orbital.ORBITAL_TERRAINS:
            orb = self._build(terrain=terrain, band="P", length_m=80,
                              max_depth_m=25)
            self.assertGreater(len(orb["targets"]), 0, terrain)
            for t in orb["targets"]:
                self.assertIn(t["nature"], TARGET_TYPES)
                self.assertTrue(t["nature_label"])
                self.assertTrue(t["color"].startswith("#"))
                self.assertGreaterEqual(t["depth_m"], 0.0)
                self.assertLessEqual(t["depth_m"], orb["max_depth_m"] * 1.05)
                self.assertGreater(t["size_m"], 0.0)
                self.assertGreater(t["volume_m3"], 0.0)
                self.assertGreaterEqual(t["confidence_pct"], 25.0)
                self.assertLessEqual(t["confidence_pct"], 97.0)
                self.assertGreaterEqual(t["x_m"], 0.0)
                self.assertLessEqual(t["x_m"], orb["length_m"])
                m = t["measured"]
                self.assertIn("sar_db", m)
                self.assertIn("delta_t_jour_nuit_k", m)
                self.assertIn("contraste_densite", m)
                self.assertIn("anomalie_mag_nt", m)

    def test_default_axis_east_west(self):
        orb = self._build(length_m=40)
        self.assertIn("par d", orb["axis"]["source"])
        self.assertAlmostEqual(orb["axis"]["length_m"], 40.0, delta=0.1)

    def test_axis_geolocation(self):
        axis = (36.7205, 3.1762, 36.7212, 3.1768)
        orb = self._build(axis=axis)
        self.assertEqual(orb["axis"]["lat1"], axis[0])
        self.assertEqual(orb["axis"]["lat2"], axis[2])
        self.assertGreater(orb["axis"]["length_m"], 0.0)
        self.assertTrue(orb["axis"]["azimuth_deg"] >= 0.0)
        for t in orb["targets"]:
            g = t.get("geo")
            self.assertIsNotNone(g)
            self.assertGreaterEqual(g["lat"], min(axis[0], axis[2]) - 0.001)
            self.assertLessEqual(g["lat"], max(axis[0], axis[2]) + 0.001)
            self.assertGreaterEqual(g["lon"], min(axis[1], axis[3]) - 0.001)
            self.assertLessEqual(g["lon"], max(axis[1], axis[3]) + 0.001)

    def test_geomag_real_wmm(self):
        orb = self._build()
        g = orb["geomag"]
        self.assertIn("total_intensity_nt", g)
        self.assertGreater(g["total_intensity_nt"], 20000.0)
        self.assertLess(g["total_intensity_nt"], 70000.0)
        self.assertIn("WMM", g["source"])

    def test_payload_without_section_data(self):
        orb = self._build()
        payload = orbital.orbital_payload(orb, include_data=False)
        self.assertNotIn("section", payload)
        self.assertIn("targets", payload)
        self.assertIn("penetration", payload)


class TestModesProspection(unittest.TestCase):
    """v1.5 : modes de prospection ciblee (coffres fer/cuivre, cavites)."""

    def _build(self, **kw):
        params = dict(lat=36.7205, lon=3.1762, length_m=80, max_depth_m=20,
                      terrain="sable_sec", band="P")
        params.update(kw)
        return orbital.build_orbital_tomography(**params)

    def test_modes_presents(self):
        self.assertEqual(set(orbital.PROSPECTION_MODES),
                         {"general", "coffres_metalliques", "cavites_puits_silos"})
        for m in orbital.PROSPECTION_MODES.values():
            self.assertIn("label", m)
            self.assertIn("weights", m)
            self.assertIn("planted", m)

    def test_mode_in_result_and_determinism(self):
        for mode in orbital.PROSPECTION_MODES:
            a = self._build(mode=mode)
            b = self._build(mode=mode)
            self.assertEqual(a, b)
            self.assertEqual(a["prospection_mode"], mode)
            self.assertTrue(a["prospection_mode_label"])

    def test_unknown_mode_fallback(self):
        orb = self._build(mode="inexistant")
        self.assertEqual(orb["prospection_mode"], "general")

    def test_mode_changes_scan(self):
        a = self._build(mode="general")
        b = self._build(mode="coffres_metalliques")
        self.assertNotEqual(a["targets"], b["targets"])

    def test_section_has_magnetic_channel(self):
        orb = self._build()
        self.assertIn("mag", orb["section"])
        self.assertEqual(len(orb["section"]["mag"]), orbital.SECTION_NZ)

    def test_targets_have_geometry_and_signature(self):
        for mode in orbital.PROSPECTION_MODES:
            orb = self._build(mode=mode, seed=7)
            for t in orb["targets"]:
                self.assertGreaterEqual(t["geometrie_pct"], 5.0)
                self.assertLessEqual(t["geometrie_pct"], 99.0)
                self.assertIn(t["forme"],
                              ("rectangulaire", "circulaire", "irreguliere"))
                sig = t["signature"]
                for key in ("dipole_mag_nt", "retrodiffusion_sar_db",
                            "inertie_thermique_k", "polarimetrie_em_pct",
                            "geometrie_pct", "forme"):
                    self.assertIn(key, sig)
                self.assertIn("polarimetrie_em_pct", t["measured"])
                self.assertGreaterEqual(t["measured"]["polarimetrie_em_pct"], 5.0)
                self.assertLessEqual(t["measured"]["polarimetrie_em_pct"], 99.0)

    def test_coffre_fer_signature(self):
        """Dipole magnetique fort pour le fer (ferromagnetique)."""
        found = False
        for seed in range(15):
            orb = self._build(mode="coffres_metalliques", seed=seed)
            for t in orb["targets"]:
                if "Fer" in t["nature_label"]:
                    found = True
                    self.assertGreater(t["measured"]["anomalie_mag_nt"], 100.0)
        self.assertTrue(found)

    def test_coffre_cuivre_signature(self):
        """Pas de dipole statique mais polarimetrerie EM forte pour le cuivre."""
        found = False
        for seed in range(15):
            orb = self._build(mode="coffres_metalliques", seed=seed)
            for t in orb["targets"]:
                if "Cuivre" in t["nature_label"]:
                    found = True
                    self.assertLess(t["measured"]["anomalie_mag_nt"], 150.0)
                    self.assertGreaterEqual(
                        t["measured"]["polarimetrie_em_pct"], 55.0)
        self.assertTrue(found)

    def test_cavite_mode_labels(self):
        orb = self._build(mode="cavites_puits_silos", seed=3)
        for t in orb["targets"]:
            if t["nature"] == "cavite":
                self.assertTrue("Cavit" in t["nature_label"])
                self.assertIn(t["forme"],
                              ("circulaire", "rectangulaire", "irreguliere"))

    def test_crop_marks_only_shallow(self):
        for seed in range(6):
            orb = self._build(mode="cavites_puits_silos", seed=seed)
            for t in orb["targets"]:
                crop = t["signature"]["crop_mark"]
                if crop is not None:
                    self.assertLessEqual(
                        t["depth_m"],
                        max(4.0, orb["penetration"]["thermal_m"]) + 1e-9)
                    self.assertIn("ndvi_anom_pct", crop)
                    self.assertIn("ndwi_anom_pct", crop)

    def test_mode_weights_applied(self):
        # en mode cavites, la thermique domine le composite
        self.assertGreater(
            orbital.PROSPECTION_MODES["cavites_puits_silos"]["weights"]["thermal"],
            orbital.PROSPECTION_MODES["cavites_puits_silos"]["weights"]["sar"])
        # en mode coffres, le SAR domine
        self.assertGreater(
            orbital.PROSPECTION_MODES["coffres_metalliques"]["weights"]["sar"],
            orbital.PROSPECTION_MODES["coffres_metalliques"]["weights"]["thermal"])


if __name__ == "__main__":
    unittest.main()
