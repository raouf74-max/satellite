"""
Convertisseur intelligent de coordonnees geographiques pour GeoDetect.

Formats geres (saisie libre) :
  - decimal          : 36.7205   /  -5.2833
  - DMS              : 36deg43'14.1"N 3deg10'34.3"E  (degres-minutes-secondes)
  - DDM              : 36 43 14.1 N   (degres minutes, separateurs libres)
  - UTM              : 31N 621663 4064456  / 31 N 621663.4 4064456.2

Projection UTM : WGS84, formules de Snyder (USGS PP 1395) 3-x et 8-x,
k0 = 0.9996. Aucune dependance externe.

API principale :
  convert_input(text)  -> {lat, lon, formats:{decimal, dms, utm, utm_zone...}}
  format_all(lat, lon) -> idem pour des coordonnees decimales
"""

import math
import re

# Ellipsoide WGS84
WGS84_A = 6378137.0
WGS84_F = 1.0 / 298.257223563
WGS84_E2 = WGS84_F * (2.0 - WGS84_F)
WGS84_E = math.sqrt(WGS84_E2)
WGS84_EP2 = WGS84_E2 / (1.0 - WGS84_E2)
UTM_K0 = 0.9996

LAT_BANDS = "CDEFGHJKLMNPQRSTUVWX"


# --------------------------------------------------------------------------
# Analyse de saisie
# --------------------------------------------------------------------------

def _clean(text):
    return (text or "").strip()


def dms_to_decimal(deg, minutes=0.0, seconds=0.0, hemisphere=""):
    """Convertit degres/minutes/secondes (+ hemisphere N/S/E/W) en decimal."""
    value = abs(float(deg)) + abs(float(minutes)) / 60.0 + abs(float(seconds)) / 3600.0
    hemi = (hemisphere or "").strip().upper()
    if hemi in ("S", "W", "O"):
        value = -value
    elif float(deg) < 0:
        value = -value
    return value


def parse_coordinate(text):
    """Analyse une seule coordonnee (decimale, DMS ou DDM).
    Renvoie un float ou None."""
    s = _clean(text).replace(",", ".")
    if not s:
        return None
    hemi = ""
    m_hemi = [c for c in s.upper() if c in "NSWEO"]
    if m_hemi:
        hemi = m_hemi[-1] if m_hemi[-1] != "O" else "W"
    for sep in ("\u00b0", "'", '"', "d", "m", "s"):
        s = s.replace(sep, " ")
    s = "".join(c for c in s if c.isdigit() or c in ".- ")
    parts = [p for p in s.split() if p]
    if not parts:
        return None
    try:
        deg = float(parts[0])
        minutes = float(parts[1]) if len(parts) > 1 else 0.0
        seconds = float(parts[2]) if len(parts) > 2 else 0.0
    except ValueError:
        return None
    if hemi not in ("N", "S", "E", "W") and deg < 0:
        return -abs(deg) + abs(minutes) / 60.0 + abs(seconds) / 3600.0
    return dms_to_decimal(deg, minutes, seconds, hemi)


_HEMI_SPLIT = re.compile(r"([NSEWnsew])\s+(?=\d)")


def parse_lat_lon(text):
    """Analyse 'lat, lon' ou 'lat lon' en decimal, DMS ou mixte.
    Renvoie (lat, lon) ou None."""
    s = _clean(text)
    if not s:
        return None
    s = re.sub(r"\bO\b", "W", s)
    if "," in s and "\u00b0" not in s and "'" not in s:
        a, b = s.split(",", 1)
        lat, lon = parse_coordinate(a), parse_coordinate(b)
        if lat is not None and lon is not None:
            return lat, lon
        return None
    m = _HEMI_SPLIT.search(s)
    if m:
        cut = m.start() + 1
        lat = parse_coordinate(s[:cut])
        lon = parse_coordinate(s[cut:])
        if lat is not None and lon is not None:
            return lat, lon
        return None
    tokens = s.split()
    if len(tokens) == 2:
        lat, lon = parse_coordinate(tokens[0]), parse_coordinate(tokens[1])
        if lat is not None and lon is not None:
            return lat, lon
    elif len(tokens) == 6:
        lat = parse_coordinate(" ".join(tokens[:3]))
        lon = parse_coordinate(" ".join(tokens[3:]))
        if lat is not None and lon is not None:
            return lat, lon
    return None


def parse_utm(text):
    """Analyse une saisie UTM '31N 621663 4064456'.
    Renvoie (zone, hemi, easting, northing) ou None."""
    s = _clean(text).upper().replace(",", " ")
    s = s.replace("UTM", " ").replace("WGS84", " ").replace("WGS-84", " ")
    tokens = [t for t in s.split() if t]
    if len(tokens) != 3:
        return None
    zone_txt, hemi, east_txt, north_txt = tokens[0], "", tokens[1], tokens[2]
    if len(zone_txt) > 1 and zone_txt[-1] in "NS":
        hemi = zone_txt[-1]
        zone_txt = zone_txt[:-1]
    elif tokens[1] in ("N", "S"):
        hemi = tokens[1]
        east_txt, north_txt = tokens[2], (tokens[3] if len(tokens) > 3 else "")
        if not north_txt:
            return None
    try:
        zone = int("".join(c for c in zone_txt if c.isdigit()))
        easting = float(east_txt)
        northing = float(north_txt)
    except (TypeError, ValueError):
        return None
    if not (1 <= zone <= 60) or hemi not in ("N", "S"):
        return None
    return zone, hemi, easting, northing


# --------------------------------------------------------------------------
# Formats de sortie
# --------------------------------------------------------------------------

def decimal_to_dms(value, is_lat=True):
    """Decimal -> '36deg43'14.1"N' (ou E/W pour la longitude)."""
    hemi = ("N" if value >= 0 else "S") if is_lat else ("E" if value >= 0 else "W")
    a = abs(value)
    deg = int(a)
    minutes_f = (a - deg) * 60.0
    minutes = int(minutes_f)
    seconds = (minutes_f - minutes) * 60.0
    if round(seconds, 1) >= 60.0:
        seconds = 0.0
        minutes += 1
    if minutes >= 60:
        minutes = 0
        deg += 1
    sign = "\u00b0"
    return f"{deg}{sign}{minutes:02d}'{seconds:04.1f}\"{hemi}"


def latitude_band(lat):
    if lat < -80.0 or lat >= 84.0:
        return "-"
    idx = int((lat + 80.0) // 8.0)
    return LAT_BANDS[min(idx, len(LAT_BANDS) - 1)]


def utm_zone(lat, lon):
    zone = int((lon + 180.0) // 6.0) + 1
    return max(1, min(60, zone))


def to_utm(lat, lon):
    """Decimal -> UTM (WGS84, Snyder). Renvoie un dict."""
    zone = utm_zone(lat, lon)
    lon0 = (zone - 1) * 6.0 - 180.0 + 3.0
    phi = math.radians(lat)
    dlam = math.radians(lon - lon0)

    sin_phi = math.sin(phi)
    cos_phi = math.cos(phi)
    tan_phi = math.tan(phi)
    n = WGS84_A / math.sqrt(1.0 - WGS84_E2 * sin_phi * sin_phi)
    t = tan_phi * tan_phi
    c = WGS84_EP2 * cos_phi * cos_phi
    a_ = cos_phi * dlam

    e2 = WGS84_E2
    e4 = e2 * e2
    e6 = e4 * e2
    m = WGS84_A * (
        (1.0 - e2 / 4.0 - 3.0 * e4 / 64.0 - 5.0 * e6 / 256.0) * phi
        - (3.0 * e2 / 8.0 + 3.0 * e4 / 32.0 + 45.0 * e6 / 1024.0) * math.sin(2.0 * phi)
        + (15.0 * e4 / 256.0 + 45.0 * e6 / 1024.0) * math.sin(4.0 * phi)
        - (35.0 * e6 / 3072.0) * math.sin(6.0 * phi))

    easting = UTM_K0 * n * (
        a_ + (1.0 - t + c) * a_ ** 3 / 6.0
        + (5.0 - 18.0 * t + t * t + 72.0 * c - 58.0 * WGS84_EP2) * a_ ** 5 / 120.0) \
        + 500000.0
    northing = UTM_K0 * (m + n * tan_phi * (
        a_ * a_ / 2.0
        + (5.0 - t + 9.0 * c + 4.0 * c * c) * a_ ** 4 / 24.0
        + (61.0 - 58.0 * t + t * t + 600.0 * c - 330.0 * WGS84_EP2)
        * a_ ** 6 / 720.0))
    if lat < 0.0:
        northing += 10000000.0
    return {
        "zone": zone,
        "band": latitude_band(lat),
        "hemisphere": "N" if lat >= 0 else "S",
        "easting": round(easting, 1),
        "northing": round(northing, 1),
        "label": f"{zone}{'N' if lat >= 0 else 'S'} "
                 f"{round(easting, 1)} {round(northing, 1)}",
    }


def utm_to_decimal(zone, hemisphere, easting, northing):
    """UTM (WGS84, Snyder inverse) -> (lat, lon)."""
    x = easting - 500000.0
    y = northing if hemisphere == "N" else northing - 10000000.0
    lon0 = math.radians((zone - 1) * 6.0 - 180.0 + 3.0)

    e1 = (1.0 - math.sqrt(1.0 - WGS84_E2)) / (1.0 + math.sqrt(1.0 - WGS84_E2))
    m = y / UTM_K0
    e2 = WGS84_E2
    e4 = e2 * e2
    e6 = e4 * e2
    mu = m / (WGS84_A * (1.0 - e2 / 4.0 - 3.0 * e4 / 64.0 - 5.0 * e6 / 256.0))

    def _sin_pow(mu_, k):
        return math.sin((2.0 * k) * mu_) * e1 ** (2.0 * k)

    phi1 = (mu + (3.0 * e1 / 2.0 - 27.0 * e1 ** 3 / 32.0) * math.sin(2.0 * mu)
            + (21.0 * e1 ** 2 / 16.0 - 55.0 * e1 ** 4 / 32.0) * math.sin(4.0 * mu)
            + (151.0 * e1 ** 3 / 96.0) * math.sin(6.0 * mu)
            + (1097.0 * e1 ** 4 / 512.0) * math.sin(8.0 * mu))
    sin_phi1 = math.sin(phi1)
    cos_phi1 = math.cos(phi1)
    tan_phi1 = math.tan(phi1)
    c1 = WGS84_EP2 * cos_phi1 * cos_phi1
    t1 = tan_phi1 * tan_phi1
    n1 = WGS84_A / math.sqrt(1.0 - WGS84_E2 * sin_phi1 * sin_phi1)
    r1 = WGS84_A * (1.0 - WGS84_E2) / \
        (1.0 - WGS84_E2 * sin_phi1 * sin_phi1) ** 1.5
    d = x / (n1 * UTM_K0)

    lat = phi1 - (n1 * tan_phi1 / r1) * (
        d * d / 2.0
        - (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * c1 * c1 - 9.0 * WGS84_EP2)
        * d ** 4 / 24.0
        + (61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * t1 * t1
           - 252.0 * WGS84_EP2 - 3.0 * c1 * c1) * d ** 6 / 720.0)
    lon = lon0 + (d - (1.0 + 2.0 * t1 + c1) * d ** 3 / 6.0
                  + (5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * c1 * c1
                     + 8.0 * WGS84_EP2 + 24.0 * t1 * t1) * d ** 5 / 120.0) \
        / cos_phi1
    return math.degrees(lat), math.degrees(lon)


# --------------------------------------------------------------------------
# API principale
# --------------------------------------------------------------------------

def format_all(lat, lon):
    return {
        "decimal": f"{round(lat, 6)}, {round(lon, 6)}",
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "dms": f"{decimal_to_dms(lat, True)} {decimal_to_dms(lon, False)}",
        "utm": to_utm(lat, lon),
    }


def convert_input(text):
    """Convertit une saisie libre (decimal / DMS / UTM) en tous formats."""
    s = _clean(text)
    if not s:
        raise ValueError("saisie vide")
    utm = parse_utm(s)
    if utm:
        zone, hemi, easting, northing = utm
        lat, lon = utm_to_decimal(zone, hemi, easting, northing)
        source = "utm"
    else:
        pair = parse_lat_lon(s)
        if not pair:
            raise ValueError(
                "format non reconnu : utiliser decimal (36.7205), "
                "DMS (36deg43'14.1\"N 3deg10'34.3\"E) ou UTM (31N 621663 4064456)")
        lat, lon = pair
        source = "dms" if ("\u00b0" in s or "'" in s) else "decimal"
    if not (-90.0 <= lat <= 90.0):
        raise ValueError("latitude hors limites (-90..90)")
    if not (-180.0 <= lon <= 180.0):
        lon = ((lon + 180.0) % 360.0) - 180.0
    out = format_all(lat, lon)
    out["source_format"] = source
    out["input"] = s
    return out
