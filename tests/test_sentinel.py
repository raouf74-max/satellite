# -*- coding: utf-8 -*-
"""Tests de la connexion reelle Copernicus / Sentinel Hub (CDSE)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import connectors as C


class TestLoadEnv(unittest.TestCase):
    def setUp(self):
        self.saved = {k: os.environ.pop(k, None)
                      for k in ("SENTINEL_CLIENT_ID", "SENTINEL_CLIENT_SECRET",
                                "GEO_TEST_KEY")}

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        os.environ.pop("GEO_TEST_KEY", None)

    def test_fichier_inexistant(self):
        self.assertEqual(C.load_env("/tmp/inexistant_env_geodetect"), [])

    def test_chargement_et_priorite_environnement(self):
        os.environ["GEO_TEST_KEY"] = "systeme"
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as fh:
            fh.write("# commentaire\n"
                     "SENTINEL_CLIENT_ID=sa-test-123\n"
                     "GEO_TEST_KEY=fichier\n"
                     "LIGNE_INVALIDE\n")
            path = fh.name
        loaded = C.load_env(path)
        self.assertIn("SENTINEL_CLIENT_ID", loaded)
        self.assertEqual(os.environ["SENTINEL_CLIENT_ID"], "sa-test-123")
        self.assertNotIn("GEO_TEST_KEY", loaded)
        self.assertEqual(os.environ["GEO_TEST_KEY"], "systeme")
        os.unlink(path)


class TestCredentials(unittest.TestCase):
    def tearDown(self):
        for k in ("SENTINEL_CLIENT_ID", "SENTINEL_CLIENT_SECRET",
                  "SENTINEL_HUB_CLIENT_ID", "SENTINEL_HUB_CLIENT_SECRET"):
            os.environ.pop(k, None)
        C.sentinel_reset_token()

    def test_non_configure(self):
        self.assertFalse(C.sentinel_configured())
        with self.assertRaises(RuntimeError):
            C.sentinel_token()

    def test_fallback_anciens_noms(self):
        os.environ["SENTINEL_HUB_CLIENT_ID"] = "hub-id"
        os.environ["SENTINEL_HUB_CLIENT_SECRET"] = "hub-sec"
        self.assertTrue(C.sentinel_configured())

    def test_save_credentials_ecrit_le_fichier(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, ".env")
            out = C.save_sentinel_credentials("cid-1", "sec-1", path=path)
            self.assertEqual(out, path)
            body = open(path, encoding="utf-8").read()
            self.assertIn("SENTINEL_CLIENT_ID=cid-1", body)
            self.assertIn("SENTINEL_CLIENT_SECRET=sec-1", body)
            self.assertTrue(C.sentinel_configured())
            C.save_sentinel_credentials("cid-2", "sec-2", path=path)
            body = open(path, encoding="utf-8").read()
            self.assertEqual(body.count("SENTINEL_CLIENT_ID="), 1)
            self.assertIn("SENTINEL_CLIENT_ID=cid-2", body)


class TestToken(unittest.TestCase):
    def tearDown(self):
        for k in ("SENTINEL_CLIENT_ID", "SENTINEL_CLIENT_SECRET"):
            os.environ.pop(k, None)
        C.sentinel_reset_token()

    def test_cache_du_token(self):
        os.environ["SENTINEL_CLIENT_ID"] = "cid"
        os.environ["SENTINEL_CLIENT_SECRET"] = "sec"
        calls = []

        def fetcher(cid, sec):
            calls.append((cid, sec))
            return "tok-1", 3600

        self.assertEqual(C.sentinel_token(fetcher=fetcher, now=1000.0), "tok-1")
        self.assertEqual(C.sentinel_token(fetcher=fetcher, now=1100.0), "tok-1")
        self.assertEqual(len(calls), 1)
        C.sentinel_token(fetcher=fetcher, now=5000.0)
        self.assertEqual(len(calls), 2)

    def test_reset_token(self):
        os.environ["SENTINEL_CLIENT_ID"] = "cid"
        os.environ["SENTINEL_CLIENT_SECRET"] = "sec"
        C._TOKEN_CACHE["token"] = "vieux"
        C._TOKEN_CACHE["expires"] = 9e12
        C.sentinel_reset_token()
        self.assertEqual(
            C.sentinel_token(fetcher=lambda c, s: ("nouv", 600)), "nouv")


class TestProcessPayload(unittest.TestCase):
    def test_structure_et_bbox(self):
        p = C.sentinel2_process_payload(36.72, 10.2, 10.0)
        bbox = p["input"]["bounds"]["bbox"]
        self.assertEqual(len(bbox), 4)
        self.assertLess(bbox[0], bbox[2])
        self.assertLess(bbox[1], bbox[3])
        self.assertAlmostEqual((bbox[1] + bbox[3]) / 2, 36.72, places=5)
        self.assertAlmostEqual((bbox[0] + bbox[2]) / 2, 10.2, places=5)
        self.assertEqual(p["input"]["data"][0]["type"], "sentinel-2-l2a")
        self.assertIn("B08", p["evalscript"])
        self.assertIn("B11", p["evalscript"])
        self.assertIn("B12", p["evalscript"])
        self.assertIn("B03", p["evalscript"])
        self.assertIn("ndwi", p["evalscript"])
        self.assertEqual(p["input"]["bounds"]["properties"]["crs"],
                         "http://www.opengis.net/def/crs/EPSG/0/4326")


class TestFetchIndices(unittest.TestCase):
    def tearDown(self):
        for k in ("SENTINEL_CLIENT_ID", "SENTINEL_CLIENT_SECRET",
                  "SENTINEL_HUB_CLIENT_ID", "SENTINEL_HUB_CLIENT_SECRET"):
            os.environ.pop(k, None)
        C.sentinel_reset_token()

    def test_fetch_avec_fetchers_injectes(self):
        os.environ["SENTINEL_CLIENT_ID"] = "cid"
        os.environ["SENTINEL_CLIENT_SECRET"] = "sec"
        C.sentinel_reset_token()

        def token_fetcher(cid, sec):
            self.assertEqual(cid, "cid")
            return "tok", 3600

        seen = {}

        def process_fetcher(url, payload, headers):
            seen["url"] = url
            seen["auth"] = headers.get("Authorization")
            return {"data": [[0.82, 0.10, 1.20, 0.50],
                             [0.62, 0.12, 0.80, 0.30]]}

        out = C.fetch_sentinel2_indices(36.72, 10.2, 10.0,
                                        token_fetcher=token_fetcher,
                                        process_fetcher=process_fetcher)
        self.assertEqual(seen["url"], C.CDSE_PROCESS_URL)
        self.assertEqual(seen["auth"], "Bearer tok")
        self.assertIn("Donn", out["source"])
        self.assertAlmostEqual(out["ndvi_mean"], 0.72, places=3)
        self.assertAlmostEqual(out["ndwi_mean"], 0.11, places=3)
        self.assertAlmostEqual(out["iron_oxide_index_mean"], 1.0, places=3)
        self.assertAlmostEqual(out["alteration_index_mean"], 0.4, places=3)
        self.assertEqual(out["n_pixels"], 2)
        self.assertEqual(len(out["arrays"]["ndvi"]), 2)
        self.assertEqual(len(out["arrays"]["ndwi"]), 2)
        self.assertEqual(out["arrays"]["iron"][0], 1.20)

    def test_format_dict_par_pixel(self):
        raw = {"data": [{"ndvi": 0.5, "ndwi": 0.05, "iron": 1.1,
                         "alteration": 0.4},
                        {"ndvi": 0.7, "ndwi": 0.07, "iron": 0.9,
                         "alter": 0.6}]}
        out = C._normalize_sentinel2(raw, [0, 0, 0, 0], ("a", "b"))
        self.assertAlmostEqual(out["ndvi_mean"], 0.6, places=3)
        self.assertAlmostEqual(out["alteration_index_mean"], 0.5, places=3)
        self.assertAlmostEqual(out["ndwi_mean"], 0.06, places=3)

    def test_grille_carree_reconnue(self):
        n = 16
        raw = {"data": [[0.5, 0.05, 1.0, 0.4]] * n}
        out = C._normalize_sentinel2(raw, [0, 0, 0, 0], ("a", "b"), width=4)
        self.assertEqual(out["width"], 4)
        self.assertEqual(len(out["arrays"]["iron"]), 16)

    def test_grille_non_carree_width_null(self):
        raw = {"data": [[0.5, 0.05, 1.0, 0.4]] * 10}
        out = C._normalize_sentinel2(raw, [0, 0, 0, 0], ("a", "b"), width=4)
        self.assertIsNone(out["width"])

    def test_format_legacy_3_bandes(self):
        raw = {"data": [[0.82, 1.20, 0.50]]}
        out = C._normalize_sentinel2(raw, [0, 0, 0, 0], ("a", "b"))
        self.assertAlmostEqual(out["ndvi_mean"], 0.82, places=3)
        self.assertAlmostEqual(out["iron_oxide_index_mean"], 1.2, places=3)
        self.assertAlmostEqual(out["alteration_index_mean"], 0.5, places=3)
        self.assertEqual(out["ndwi_mean"], 0.0)

    def test_reponse_vide_refusee(self):
        with self.assertRaises(ValueError):
            C._normalize_sentinel2({"data": []}, [0, 0, 0, 0], ("a", "b"))

    def test_non_configure_message_clair(self):
        for k in ("SENTINEL_CLIENT_ID", "SENTINEL_CLIENT_SECRET",
                  "SENTINEL_HUB_CLIENT_ID", "SENTINEL_HUB_CLIENT_SECRET"):
            os.environ.pop(k, None)
        with self.assertRaises(RuntimeError) as ctx:
            C.fetch_sentinel2_indices(36.0, 10.0)
        self.assertIn("SENTINEL_CLIENT_ID", str(ctx.exception))

    def test_status(self):
        st = C.sentinel_status()
        self.assertIn("configured", st)
        self.assertIn("identity.dataspace.copernicus.eu", st["token_url"])
        self.assertIn("sh.dataspace.copernicus.eu", st["process_url"])


if __name__ == "__main__":
    unittest.main()
