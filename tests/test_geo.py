"""Tests du convertisseur de coordonnees (decimal / DMS / UTM WGS84)."""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import geo


class TestDMS(unittest.TestCase):
    def test_decimal_to_dms(self):
        self.assertEqual(geo.decimal_to_dms(36.7205, True),
                         "36\u00b043'13.8\"N")
        self.assertEqual(geo.decimal_to_dms(-5.2833, True),
                         "5\u00b016'59.9\"S")
        self.assertEqual(geo.decimal_to_dms(3.1762, False),
                         "3\u00b010'34.3\"E")

    def test_dms_to_decimal(self):
        self.assertAlmostEqual(
            geo.dms_to_decimal(36, 43, 14.1, "N"), 36.720583, places=5)
        self.assertAlmostEqual(
            geo.dms_to_decimal(3, 10, 34.3, "E"), 3.176194, places=5)
        self.assertAlmostEqual(geo.dms_to_decimal(5, 16, 59.9, "W"), -5.2833, places=4)


class TestParsing(unittest.TestCase):
    def test_parse_decimal_pair_coma(self):
        self.assertEqual(geo.parse_lat_lon("36.7205, 3.1762"), (36.7205, 3.1762))

    def test_parse_decimal_pair_espace(self):
        self.assertEqual(geo.parse_lat_lon("36.7205 3.1762"), (36.7205, 3.1762))

    def test_parse_dms_pair(self):
        lat, lon = geo.parse_lat_lon("36\u00b043'14.1\"N 3\u00b010'34.3\"E")
        self.assertAlmostEqual(lat, 36.720583, places=4)
        self.assertAlmostEqual(lon, 3.176194, places=4)

    def test_parse_dms_sans_symboles(self):
        lat, lon = geo.parse_lat_lon("36 43 14.1 N 3 10 34.3 E")
        self.assertAlmostEqual(lat, 36.720583, places=4)
        self.assertAlmostEqual(lon, 3.176194, places=4)

    def test_parse_negatif(self):
        self.assertEqual(geo.parse_lat_lon("-33.86, 151.21"), (-33.86, 151.21))

    def test_parse_invalide(self):
        self.assertIsNone(geo.parse_lat_lon("bonjour"))
        self.assertIsNone(geo.parse_lat_lon(""))
        self.assertIsNone(geo.parse_utm("31X 621663 4064456"))

    def test_parse_utm(self):
        self.assertEqual(geo.parse_utm("31N 621663 4064456"),
                         (31, "N", 621663.0, 4064456.0))
        self.assertEqual(geo.parse_utm("31n 621663.5 4064456.2"),
                         (31, "N", 621663.5, 4064456.2))


class TestUTM(unittest.TestCase):
    def test_round_trip_multiples_zones(self):
        for lat, lon in [(36.7205, 3.1762), (45.0, 2.0), (-33.86, 151.21),
                         (0.5, 30.0), (60.0, -120.0), (-79.0, -75.0)]:
            u = geo.to_utm(lat, lon)
            la2, lo2 = geo.utm_to_decimal(u["zone"], u["hemisphere"],
                                          u["easting"], u["northing"])
            self.assertAlmostEqual(la2, lat, delta=1e-5, msg=(lat, lon))
            self.assertAlmostEqual(lo2, lon, delta=1e-5, msg=(lat, lon))

    def test_meridien_central_easting_500000(self):
        self.assertAlmostEqual(geo.to_utm(45.0, 3.0)["easting"], 500000.0, delta=2.0)
        self.assertAlmostEqual(geo.to_utm(10.0, -75.0)["easting"], 500000.0, delta=2.0)

    def test_zone_et_bande(self):
        u = geo.to_utm(36.7205, 3.1762)
        self.assertEqual(u["zone"], 31)
        self.assertEqual(u["band"], "S")
        self.assertEqual(u["hemisphere"], "N")
        u2 = geo.to_utm(0.5, 30.0)
        self.assertEqual(u2["zone"], 36)
        self.assertLess(abs(u2["northing"] - 55341), 500.0)

    def test_hemisphere_sud_offset(self):
        u = geo.to_utm(-33.86, 151.21)
        self.assertEqual(u["hemisphere"], "S")
        la, lo = geo.utm_to_decimal(56, "S", u["easting"], u["northing"])
        self.assertAlmostEqual(la, -33.86, places=4)


class TestConvertInput(unittest.TestCase):
    def test_decimal(self):
        out = geo.convert_input("36.7205, 3.1762")
        self.assertEqual(out["source_format"], "decimal")
        self.assertEqual(out["lat"], 36.7205)

    def test_dms(self):
        out = geo.convert_input("36\u00b043'14.1\"N 3\u00b010'34.3\"E")
        self.assertEqual(out["source_format"], "dms")
        self.assertIn("31N", out["utm"]["label"])

    def test_utm(self):
        out = geo.convert_input("31N 621663 4064456")
        self.assertEqual(out["source_format"], "utm")
        self.assertAlmostEqual(out["lat"], 36.718, delta=0.01)
        self.assertAlmostEqual(out["lon"], 4.3623, delta=0.01)

    def test_invalide_leve_erreur(self):
        with self.assertRaises(ValueError):
            geo.convert_input("n'importe quoi")

    def test_longitude_normalisee(self):
        out = geo.convert_input("0.0, 190.0")
        self.assertLessEqual(out["lon"], 180.0)


if __name__ == "__main__":
    unittest.main()
