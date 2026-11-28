"""
Donnees reelles gratuites, sans cle API, pour GeoDetect.

Sources ouvertes (CORS ouvert, acces libre) :
  - Open-Meteo Elevation API  : elevation reelle du terrain (Copernicus DEM)
  - Open-Meteo Archive API    : temperature du sol mesuree (modeles ERA5)
  - NASA POWER                : temperature de surface (climatologie, secours)
  - WMM-2025 (NOAA/NCEI)      : champ magnetique principal, calcul local
    exact via backend/wmm.py (aucune API necessaire, valeurs officielles)

Produits :
  - elevation_grid   : grille d'elevation reelle de la zone
  - bouguer_grid     : anomalie de Bouguer relative calculee a partir de
                       l'elevation reelle (air libre - plaque de Bouguer,
                       rho = 2670 kg/m3, + correction de terrain approchee)
  - thermal          : temperature du sol mesuree (moyenne, amplitude)
  - geomag           : D, I, F, H, X, Y, Z du WMM-2025 aux coordonnees

Toutes les fonctions acceptent un injecteur `fetcher` pour les tests
hors-ligne et renvoient des structures avec un champ "status".
"""

import json
import math
import urllib.request
from datetime import date, timedelta

import wmm

BOUGUER_RHO_KG_M3 = 2670.0
G_CONST = 6.674e-11
M_TO_MGAL = 1e5 / 1e-5 / 1e5  # 1 m/s2 = 1e5 mGal ; coefficient ci-dessous
# Plaque de Bouguer : 2*pi*G*rho = 2*pi*6.674e-11*2670 = 1.1195e-6 m/s2/m
BOUGUER_SLAB_MGAL_PER_M = 2 * math.pi * G_CONST * BOUGUER_RHO_KG_M3 * 1e5
FREE_AIR_MGAL_PER_M = 0.3086

CACHE = {}
CACHE_MAX = 100

ELEV_GRID_N = 10  # 10x10 = 100 points = limite de l'API Open-Meteo


def _http_get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={
        "User-Agent": "GeoDetect/1.2 (plateforme geophysique open source)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _cache(key, producer):
    if key in CACHE:
        return CACHE[key]
    value = producer()
    if len(CACHE) >= CACHE_MAX:
        CACHE.pop(next(iter(CACHE)))
    CACHE[key] = value
    return value


# --------------------------------------------------------------------------
# Elevation reelle (Open-Meteo, Copernicus DEM GLO-90)
# --------------------------------------------------------------------------

def fetch_elevation_grid(lat, lon, radius_km, n=ELEV_GRID_N, fetcher=_http_get_json):
    """Grille d'elevation reelle (m) couvrant le bbox de la zone."""
    bbox = _zone_bbox(lat, lon, radius_km)
    lats = [bbox["lat_max"] - (bbox["lat_max"] - bbox["lat_min"]) * j / (n - 1)
            for j in range(n)]
    lons = [bbox["lon_min"] + (bbox["lon_max"] - bbox["lon_min"]) * i / (n - 1)
            for i in range(n)]

    points = []
    for la in lats:
        for lo in lons:
            points.append((la, lo))

    elevations = []
    chunk = 100  # limite Open-Meteo
    for k in range(0, len(points), chunk):
        sub = points[k:k + chunk]
        la_q = ",".join(f"{la:.5f}" for la, _ in sub)
        lo_q = ",".join(f"{lo:.5f}" for _, lo in sub)
        url = (f"https://api.open-meteo.com/v1/elevation"
               f"?latitude={la_q}&longitude={lo_q}")
        data = fetcher(url)
        values = data.get("elevation")
        if not values or len(values) != len(sub):
            raise ValueError("reponse elevation Open-Meteo inattendue")
        elevations.extend(values)

    grid = [[0.0] * n for _ in range(n)]
    idx = 0
    for j in range(n):
        for i in range(n):
            grid[j][i] = float(elevations[idx])
            idx += 1
    flat = [v for row in grid for v in row]
    return {
        "status": "ok",
        "source": "Open-Meteo Elevation (Copernicus DEM GLO-90)",
        "n": n,
        "grid_m": grid,
        "bbox": bbox,
        "min_m": round(min(flat), 1),
        "mean_m": round(sum(flat) / len(flat), 1),
        "max_m": round(max(flat), 1),
    }


def _zone_bbox(lat, lon, radius_km):
    m_per_deg = 111320.0
    dlat = radius_km * 1000.0 / m_per_deg
    dlon = radius_km * 1000.0 / (m_per_deg * max(0.05, math.cos(math.radians(lat))))
    return {"lat_min": lat - dlat, "lat_max": lat + dlat,
            "lon_min": lon - dlon, "lon_max": lon + dlon}


def _resample_to(grid, target_n):
    """Reechantillonnage bilineaire d'une grille carree vers target_n."""
    src_n = len(grid)
    out = []
    for j in range(target_n):
        row = []
        fy = j * (src_n - 1) / (target_n - 1)
        j0 = int(fy)
        j1 = min(j0 + 1, src_n - 1)
        ty = fy - j0
        for i in range(target_n):
            fx = i * (src_n - 1) / (target_n - 1)
            i0 = int(fx)
            i1 = min(i0 + 1, src_n - 1)
            tx = fx - i0
            v = (grid[j0][i0] * (1 - ty) * (1 - tx) + grid[j1][i0] * ty * (1 - tx) +
                 grid[j0][i1] * (1 - ty) * tx + grid[j1][i1] * ty * tx)
            row.append(v)
        out.append(row)
    return out


# --------------------------------------------------------------------------
# Profil topographique reel (axe de prospection)
# --------------------------------------------------------------------------

def haversine_m(lat1, lon1, lat2, lon2):
    """Distance geodesique (m) entre deux points (formule de haversine)."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def fetch_elevation_profile(lat1, lon1, lat2, lon2, n=40, fetcher=_http_get_json):
    """Profil d'elevation reel le long d'un axe (Open-Meteo, Copernicus DEM)."""
    n = max(2, min(100, int(n)))
    points = [(lat1 + (lat2 - lat1) * k / (n - 1),
               lon1 + (lon2 - lon1) * k / (n - 1)) for k in range(n)]
    elevations = []
    chunk = 100
    for k in range(0, len(points), chunk):
        sub = points[k:k + chunk]
        la_q = ",".join(f"{la:.5f}" for la, _ in sub)
        lo_q = ",".join(f"{lo:.5f}" for _, lo in sub)
        url = f"https://api.open-meteo.com/v1/elevation?latitude={la_q}&longitude={lo_q}"
        data = fetcher(url)
        values = data.get("elevation")
        if not values or len(values) != len(sub):
            raise ValueError("reponse elevation Open-Meteo inattendue")
        elevations.extend(values)

    cum = 0.0
    out_points = []
    gain = loss = 0.0
    for k, ((la, lo), e) in enumerate(zip(points, elevations)):
        if k > 0:
            d = haversine_m(points[k - 1][0], points[k - 1][1], la, lo)
            cum += d
            de = e - elevations[k - 1]
            if de > 0:
                gain += de
            else:
                loss -= de
        out_points.append({"lat": round(la, 6), "lon": round(lo, 6),
                           "elevation_m": e, "distance_m": round(cum, 1)})
    return {
        "status": "ok",
        "source": "Open-Meteo Elevation (Copernicus DEM GLO-90)",
        "n": n,
        "distance_m": round(cum, 1),
        "gain_m": round(gain, 1),
        "loss_m": round(loss, 1),
        "min_m": round(min(elevations), 1),
        "max_m": round(max(elevations), 1),
        "points": out_points,
    }


# --------------------------------------------------------------------------
# Anomalie de Bouguer reelle (a partir de l'elevation reelle)
# --------------------------------------------------------------------------

def bouguer_from_elevation(elev_result):
    """
    Anomalie de Bouguer relative (mGal) calculee sur l'elevation reelle :

      dG = (C_air_libre - C_plaque_Bouguer) * (h - h_mean)
           + correction de terrain approchee (gradient local)

    avec C_air_libre = 0.3086 mGal/m et
         C_plaque = 2*pi*G*rho = 0.1119 mGal/m (rho = 2.67 g/cm3).
    """
    grid = elev_result["grid_m"]
    n = len(grid)
    h_mean = elev_result["mean_m"]
    out = [[0.0] * n for _ in range(n)]
    for j in range(n):
        for i in range(n):
            dh = grid[j][i] - h_mean
            slab = BOUGUER_SLAB_MGAL_PER_M * dh
            fa = FREE_AIR_MGAL_PER_M * dh
            # correction de terrain approchee : effet des voisins proches
            terrain = 0.0
            for dj in (-1, 1):
                for di in (-1, 1):
                    jj, ii = min(max(j + dj, 0), n - 1), min(max(i + di, 0), n - 1)
                    d = max(1e-3, math.hypot(dj, di)) * _cell_size_m(elev_result)
                    dh_n = grid[jj][ii] - grid[j][i]
                    terrain += BOUGUER_SLAB_MGAL_PER_M * dh_n / (1.0 + d / 500.0) * 0.25
            out[j][i] = fa - slab + terrain
    flat = [v for row in out for v in row]
    return {
        "status": "ok",
        "method": ("Bouguer relatif : air libre (0.3086 mGal/m) - plaque "
                   "2.67 g/cm3 (0.1119 mGal/m) + correction de terrain "
                   "approchee, elevation reelle Copernicus DEM"),
        "unit": "mGal",
        "grid_mgal": out,
        "mean_mgal": round(sum(flat) / len(flat), 2),
        "min_mgal": round(min(flat), 2),
        "max_mgal": round(max(flat), 2),
    }


def _cell_size_m(elev_result):
    bbox = elev_result["bbox"]
    n = elev_result["n"]
    dlat = (bbox["lat_max"] - bbox["lat_min"]) / (n - 1)
    return dlat * 111320.0


# --------------------------------------------------------------------------
# Thermique reelle : temperature du sol (Open-Meteo ERA5, NASA POWER secours)
# --------------------------------------------------------------------------

def fetch_soil_thermal(lat, lon, days=30, fetcher=_http_get_json):
    """Temperature du sol mesuree (0-7 cm, ERA5) sur les derniers jours."""
    end = date.today() - timedelta(days=5)   # latence ERA5 ~5 jours
    start = end - timedelta(days=days)
    url = (f"https://archive-api.open-meteo.com/v1/archive"
           f"?latitude={lat:.5f}&longitude={lon:.5f}"
           f"&start_date={start.isoformat()}&end_date={end.isoformat()}"
           f"&hourly=soil_temperature_0_to_7cm&timezone=UTC")
    data = fetcher(url)
    series = (data.get("hourly") or {}).get("soil_temperature_0_to_7cm") or []
    values = [float(v) for v in series if v is not None]
    if len(values) < 24:
        raise ValueError("serie thermique Open-Meteo trop courte")
    return {
        "status": "ok",
        "source": "Open-Meteo Archive (ERA5, soil_temperature_0_to_7cm)",
        "period_days": days,
        "mean_c": round(sum(values) / len(values), 2),
        "min_c": round(min(values), 2),
        "max_c": round(max(values), 2),
        "amplitude_c": round(max(values) - min(values), 2),
        "n_samples": len(values),
    }


def fetch_surface_temperature_power(lat, lon, fetcher=_http_get_json):
    """Secours : temperature de surface (climatologie NASA POWER)."""
    url = (f"https://power.larc.nasa.gov/api/temporal/climatology/point"
           f"?parameters=TS&community=RE&longitude={lon:.4f}&latitude={lat:.4f}"
           f"&format=JSON")
    data = fetcher(url)
    ts = (data.get("properties") or {}).get("parameter", {}).get("TS")
    if not ts:
        raise ValueError("reponse NASA POWER inattendue")
    monthly = {k: v for k, v in ts.items() if k != "ANN" and v is not None}
    return {
        "status": "ok",
        "source": "NASA POWER (climatologie TS)",
        "mean_c": round(sum(monthly.values()) / len(monthly), 2),
        "min_c": round(min(monthly.values()), 2),
        "max_c": round(max(monthly.values()), 2),
        "monthly_c": {k: round(v, 2) for k, v in monthly.items()},
    }


# --------------------------------------------------------------------------
# Champ magnetique principal : WMM-2025 local (valeurs reelles officielles)
# --------------------------------------------------------------------------

def geomag(lat, lon, elevation_m=0.0):
    elements = wmm.wmm_elements(lat, lon, elevation_m / 1000.0)
    return {
        "status": "ok",
        "source": elements["model"],
        **elements,
    }


# --------------------------------------------------------------------------
# Agregation
# --------------------------------------------------------------------------

def fetch_all(lat, lon, radius_km, fetcher=_http_get_json):
    """Toutes les donnees reelles de la zone, avec degration gracieuse."""
    result = {"lat": lat, "lon": lon, "radius_km": radius_km, "parts": {}}
    errors = {}

    try:
        elev = _cache(("elev", round(lat, 4), round(lon, 4), round(radius_km, 2)),
                      lambda: fetch_elevation_grid(lat, lon, radius_km, fetcher=fetcher))
        result["parts"]["elevation"] = elev
        result["parts"]["bouguer"] = bouguer_from_elevation(elev)
    except Exception as exc:
        errors["elevation"] = f"{type(exc).__name__}: {exc}"

    try:
        result["parts"]["thermal"] = _cache(
            ("soil", round(lat, 3), round(lon, 3)),
            lambda: fetch_soil_thermal(lat, lon, fetcher=fetcher))
    except Exception:
        try:
            result["parts"]["thermal"] = _cache(
                ("power", round(lat, 3), round(lon, 3)),
                lambda: fetch_surface_temperature_power(lat, lon, fetcher=fetcher))
        except Exception as exc:
            errors["thermal"] = f"{type(exc).__name__}: {exc}"

    try:
        elev_mean = result["parts"]["elevation"]["mean_m"]
    except KeyError:
        elev_mean = 0.0
    result["parts"]["geomag"] = geomag(lat, lon, elev_mean)

    result["errors"] = errors
    result["status"] = "ok" if not errors else "partiel" if result["parts"] else "indisponible"
    return result
