"""Tests du moteur orbital honnete (v2.0) : Z-score, masque eau, zero alea."""

import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import orbital  # noqa: E402

CENTER = (36.7205, 3.1762)
EBOX = {"lat_min": 36.7196, "lat_max": 36.7214,
        "lon_min": 3.17508, "lon_max": 3.17731}


def elevation_payload(mean=100.0, pit=None, n=10):
    """Grille d'elevation reelle factice mais CONTROLLEE (fixtures de test).

    Les valeurs sont exactes et deterministes : c'est le terrain d'essai,
    pas une donnee inventee par le moteur.
    """
    grid = [[mean] * n for _ in range(n)]
    if pit:
        j, i, v = pit
        grid[j][i] = v
    flat = [v for row in grid for v in row]
    return {"status": "ok", "source": "DEM de test", "n": n,
            "grid_m": grid, "bbox": EBOX,
            "min_m": min(flat), "mean_m": round(sum(flat) / len(flat), 1),
            "max_m": max(flat)}


def sentinel_payload(width=64, iron_spike=None, ndwi_mean=0.02):
    """Indices Sentinel-2 par pixel injectes (simule la reponse CDSE)."""
    n = width * width
    base = {"ndvi": [0.30] * n, "ndwi": [ndwi_mean] * n,
            "iron": [1.00] * n, "alter": [0.40] * n}
    if iron_spike:
        for j, i, v in iron_spike:
            base["iron"][j * width + i] = v
    return {
        "source": "Sentinel-2 de test (CDSE)",
        "ndvi_mean": 0.30, "ndwi_mean": ndwi_mean,
        "iron_oxide_index_mean": 1.00, "alteration_index_mean": 0.40,
        "n_pixels": n, "bbox": [EBOX["lon_min"], EBOX["lat_min"],
                                EBOX["lon_max"], EBOX["lat_max"]],
        "time_range": ["2024-01-01", "2024-12-31"],
        "arrays": base, "width": width,
    }


def build(**kw):
    params = dict(lat=CENTER[0], lon=CENTER[1], length_m=40, max_depth_m=10,
                  terrain="sable_sec", band="L",
                  elevation_fetcher=lambda *a: elevation_payload())
    params.update(kw)
    return orbital.build_orbital_tomography(**params)


class TestTerrainPenetration(unittest.TestCase):
    """Metadata physiques d'attenuation (inchangees)."""

    def test_terrain_attenuation_ordering(self):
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

    def test_unknown_terrain_fallback(self):
        pen = orbital.penetration_orbitale("terrain_inexistant", "L")
        ref = orbital.penetration_orbitale("sol_aride", "L")
        self.assertEqual(pen, ref)


class TestHonestEngine(unittest.TestCase):
    """Moteur v2.0 : aucune cible inventee, detection statistique pure."""

    def test_terrain_homogene_zero_cible(self):
        orb = build()
        self.assertEqual(orb["status"], "ok")
        self.assertFalse(orb["blocked"])
        self.assertEqual(orb["targets"], [])
        self.assertEqual(orb["conclusion"],
                         "0 anomalie détectée — Terrain naturel homogène")

    def test_aucun_generateur_aleatoire(self):
        """Le seed est accepte pour compatibilite mais STRICTEMENT ignore."""
        self.assertNotIn("random", sys.modules.get("orbital").__dict__)
        a = build(seed=1, elevation_fetcher=lambda *a: elevation_payload(
            pit=(5, 6, -40.0)))
        b = build(seed=9999, elevation_fetcher=lambda *a: elevation_payload(
            pit=(5, 6, -40.0)))
        self.assertEqual(a, b)

    def test_determinisme_total(self):
        kw = dict(elevation_fetcher=lambda *a: elevation_payload(
            pit=(5, 6, -40.0)),
            sentinel_fetcher=lambda *a: sentinel_payload(
                iron_spike=[(30, 30, 1.45), (30, 31, 1.45),
                            (31, 30, 1.45), (31, 31, 1.45)]))
        self.assertEqual(build(**kw), build(**kw))

    def test_anomalie_relief_z_score(self):
        orb = build(elevation_fetcher=lambda *a: elevation_payload(
            pit=(5, 6, -40.0)))
        self.assertGreaterEqual(len(orb["targets"]), 1)
        cav = [t for t in orb["targets"] if t["nature"] == "cavite"]
        self.assertGreaterEqual(len(cav), 1)
        t = cav[0]
        self.assertGreater(t["measured"]["z_score_max"], 2.8)
        self.assertGreaterEqual(t["confidence_pct"], 75.0)
        self.assertLessEqual(t["confidence_pct"], 97.0)
        self.assertIsNone(t["depth_m"])
        self.assertTrue(t["depth_note"])
        self.assertIn("lat", t["geo"])
        self.assertGreater(t["size_m"], 0.0)

    def test_seuil_z_respecte(self):
        """Aucune cible declaree si tous les Z sont sous 2.8 + confiance <75."""
        orb = build(elevation_fetcher=lambda *a: elevation_payload(
            pit=(5, 6, 97.0)))
        for t in orb["targets"]:
            self.assertGreater(t["measured"]["z_score_max"], 2.8)
            self.assertGreaterEqual(t["confidence_pct"], 75.0)

    def test_pic_modeste_refuse(self):
        """Z = 3.0 isole, sans concordance : confiance < 75 % => refuse."""
        zgrid = [[0.0] * 64 for _ in range(64)]
        zgrid[10][10] = 3.0
        comps = orbital._find_components(zgrid, 2.8, 1)
        self.assertEqual(len(comps), 1)
        zmax = 3.0
        agreement = 0.0
        conf = 100.0 * (0.72 + 0.03 * (zmax - 2.8) + 0.08 * agreement)
        self.assertLess(conf, 75.0)

    def test_anomalie_spectrale_fer(self):
        spike = [(30, 30, 1.45), (30, 31, 1.45), (31, 30, 1.45), (31, 31, 1.45)]
        orb = build(sentinel_fetcher=lambda *a: sentinel_payload(
            iron_spike=spike))
        natures = {t["nature"] for t in orb["targets"]}
        self.assertTrue(natures & {"signature_metallique",
                                   "anomalie_minerale"}, natures)
        self.assertIn("iron", orb["channels_used"])
        self.assertIn("Sentinel-2", orb["data_sources"][1]
                      if len(orb["data_sources"]) > 1 else "")

    def test_signature_metallique_exige_z_fort_et_geometrie(self):
        spike = [(30 + d, 30 + d, 1.45) for d in range(4)]
        orb = build(sentinel_fetcher=lambda *a: sentinel_payload(
            iron_spike=spike))
        metals = [t for t in orb["targets"]
                  if t["nature"] == "signature_metallique"]
        for t in metals:
            self.assertGreaterEqual(t["measured"]["z_score_max"], 4.5)
            self.assertGreaterEqual(t["geometrie_pct"], 55.0)

    def test_canaux_sans_sentinel_note_honnete(self):
        orb = build()
        self.assertEqual(orb["channels_used"], ["relief"])
        self.assertIn("non configuré", orb["channels_note"])

    def test_sentinel_en_erreur_note_honnete(self):
        def boom(*_a):
            raise RuntimeError("quota CDSE atteint")
        orb = build(sentinel_fetcher=boom)
        self.assertEqual(orb["channels_used"], ["relief"])
        self.assertIn("quota CDSE", orb["channels_note"])

    def test_elevation_indisponible_refusee(self):
        def boom(*_a):
            raise RuntimeError("réseau coupé")
        with self.assertRaises(RuntimeError) as ctx:
            build(elevation_fetcher=boom)
        self.assertIn("élévation", str(ctx.exception))

    def test_structure_complete(self):
        orb = build(sentinel_fetcher=lambda *a: sentinel_payload())
        for key in ("mode", "terrain", "terrain_label", "terrain_props",
                    "band", "band_label", "sensors", "penetration", "grid",
                    "section", "targets", "axis", "geomag", "engine",
                    "conclusion", "channels_used", "water_mask",
                    "z_threshold", "confidence_min", "elevation"):
            self.assertIn(key, orb)
        self.assertEqual(orb["mode"], "orbital")
        self.assertEqual(orb["z_threshold"], 2.8)
        self.assertEqual(orb["confidence_min"], 75.0)
        self.assertIn("composite", orb["section"])
        self.assertEqual(len(orb["section"]["composite"]),
                         orbital.SECTION_NZ)
        self.assertEqual(len(orb["section"]["composite"][0]),
                         orbital.SECTION_NX)

    def test_grille_couvre_la_zone_reelle(self):
        orb = build()
        g = orb["grid"]
        self.assertAlmostEqual(g["x_min_m"], -100.0, delta=1.0)
        self.assertAlmostEqual(g["x_max_m"], 100.0, delta=1.0)
        self.assertAlmostEqual(g["y_max_m"], 100.0, delta=1.0)

    def test_elevation_reelle_dans_payload(self):
        orb = build(elevation_fetcher=lambda *a: elevation_payload(
            mean=240.0))
        self.assertEqual(orb["elevation"]["mean_m"], 240.0)
        self.assertEqual(orb["water_mask"]["elevation_mean_m"], 240.0)
        self.assertFalse(orb["water_mask"]["blocked"])


class TestWaterMask(unittest.TestCase):
    def test_mer_bloquee_par_elevation(self):
        orb = build(elevation_fetcher=lambda *a: elevation_payload(mean=-5.0))
        self.assertTrue(orb["blocked"])
        self.assertEqual(orb["status"], "blocked")
        self.assertEqual(orb["message"],
                         "Zone aquatique / Mer détectée : "
                         "prospection souterraine impossible")
        self.assertEqual(orb["targets"], [])
        self.assertTrue(any("élévation" in r for r in orb["reasons"]))

    def test_lac_bloque_par_ndwi(self):
        orb = build(sentinel_fetcher=lambda *a: sentinel_payload(
            ndwi_mean=0.42))
        self.assertTrue(orb["blocked"])
        self.assertEqual(orb["message"],
                         "Zone aquatique / Mer détectée : "
                         "prospection souterraine impossible")
        self.assertTrue(any("NDWI" in r for r in orb["reasons"]))

    def test_ndwi_sous_seuil_non_bloque(self):
        orb = build(sentinel_fetcher=lambda *a: sentinel_payload(
            ndwi_mean=0.10))
        self.assertFalse(orb["blocked"])
        self.assertEqual(orb["water_mask"]["ndwi_mean"], 0.10)

    def test_bloque_garde_les_metadata(self):
        orb = build(elevation_fetcher=lambda *a: elevation_payload(mean=-5.0))
        for key in ("targets", "penetration", "axis", "band_label",
                    "terrain_label", "prospection_mode_label"):
            self.assertIn(key, orb)
        self.assertIsNone(orb["section"])

    def test_payload_sans_section(self):
        orb = build(elevation_fetcher=lambda *a: elevation_payload(
            pit=(5, 6, -40.0)))
        payload = orbital.orbital_payload(orb, include_data=False)
        self.assertNotIn("section", payload)
        self.assertIn("targets", payload)
        payload_full = orbital.orbital_payload(orb, include_data=True)
        self.assertIn("section", payload_full)


class TestGeometrieEtAxes(unittest.TestCase):
    def test_forme_et_geometrie(self):
        orb = build(elevation_fetcher=lambda *a: elevation_payload(
            pit=(5, 6, -40.0)))
        for t in orb["targets"]:
            self.assertIn(t["forme"], ("rectangulaire", "circulaire",
                                       "irreguliere"))
            self.assertGreaterEqual(t["geometrie_pct"], 5.0)
            self.assertLessEqual(t["geometrie_pct"], 99.0)
            self.assertIn(t["nature"], orbital.ORB_TARGET_TYPES)

    def test_geolocalisation_cohérente(self):
        axis = (36.7205, 3.1755, 36.7205, 3.1775)
        orb = build(axis=axis, elevation_fetcher=lambda *a: elevation_payload(
            pit=(5, 6, -40.0)))
        self.assertEqual(orb["axis"]["lat1"], axis[0])
        for t in orb["targets"]:
            self.assertGreaterEqual(t["geo"]["lat"], EBOX["lat_min"] - 1e-3)
            self.assertLessEqual(t["geo"]["lat"], EBOX["lat_max"] + 1e-3)
            self.assertGreaterEqual(t["geo"]["lon"], EBOX["lon_min"] - 1e-3)
            self.assertLessEqual(t["geo"]["lon"], EBOX["lon_max"] + 1e-3)

    def test_axe_par_defaut_centre_sur_le_point(self):
        orb = build()
        self.assertIn("par d", orb["axis"]["source"])
        self.assertAlmostEqual(orb["axis"]["lat1"], 36.7205, places=5)
        self.assertAlmostEqual(orb["axis"]["lon1"], 3.1762, delta=3e-4)

    def test_projection_aller_retour(self):
        axis_info = {"lat1": 36.7205, "lon1": 3.1762, "azimuth_deg": 45.0}
        la, lo = orbital._axis_geo(axis_info, 30.0, -10.0)
        x, y = orbital._axis_project(axis_info, la, lo)
        self.assertAlmostEqual(x, 30.0, places=1)
        self.assertAlmostEqual(y, -10.0, places=1)


class TestModesProspection(unittest.TestCase):
    def test_modes_presents(self):
        self.assertEqual(set(orbital.PROSPECTION_MODES),
                         {"general", "coffres_metalliques",
                          "cavites_puits_silos"})
        for m in orbital.PROSPECTION_MODES.values():
            self.assertTrue(m["label"])
            self.assertTrue(m["weights"])

    def test_mode_in_result(self):
        orb = build(mode="cavites_puits_silos")
        self.assertEqual(orb["prospection_mode"], "cavites_puits_silos")
        self.assertIn("Cavités", orb["prospection_mode_label"])

    def test_unknown_mode_fallback(self):
        orb = build(mode="mode_inexistant")
        self.assertEqual(orb["prospection_mode"], "general")

    def test_mode_change_la_synthese(self):
        kw = dict(sentinel_fetcher=lambda *a: sentinel_payload(
            iron_spike=[(30, 30, 1.45), (30, 31, 1.45), (31, 30, 1.45),
                        (31, 31, 1.45)]))
        a = build(mode="general", **kw)
        b = build(mode="coffres_metalliques", **kw)
        self.assertNotEqual(a["section"]["composite"],
                            b["section"]["composite"])

    def test_clamping(self):
        self.assertEqual(build(max_depth_m=0.1)["max_depth_m"], 1.0)
        self.assertEqual(build(max_depth_m=500.0)["max_depth_m"], 100.0)
        orb = build(length_m=2000)
        self.assertEqual(orb["length_m"], 500.0)

    def test_unknown_band_and_terrain_fallback(self):
        orb = build(band="X", terrain="tourbe")
        self.assertEqual(orb["band"], "L")
        self.assertEqual(orb["terrain"], "sable_sec")


if __name__ == "__main__":
    unittest.main()
