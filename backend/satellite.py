"""
Module de teledetection par satellite pour GeoDetect.

Simule 4 familles de couches satellitaires pour une zone d'etude definie par
des coordonnees GPS (latitude, longitude, rayon en km) :

  a) multispectral : NDVI, oxydes de fer, alteration hydrothermale
     (style Sentinel-2 MSI / Landsat OLI / imaging hyperspectral)
  b) thermique : anomalies de temperature de surface (nuit) et inertie
     thermique jour-nuit (style Landsat TIRS / ECOSTRESS)
  c) magnetometrie : anomalies du champ magnetique crustal a grande
     echelle (style ESA Swarm / CHAMP / MAGSAT)
  d) gravimetrie : anomalies de Bouguer (style GRACE / GOCE / gravimetrie
     aerienne reechantillonnee)

La simulation est deterministe par (lat, lon, seed) : les memes coordonnees
produisent toujours les memes couches. Les structures simulees sont
realistes : gradients regionaux basse frequence, structures circulaires
(bassins, dômes, intrusions), anomalies ponctuelles, bruit mesure.

Chaque couche prete a l'emploi pour la fusion est renvoyee avec ses
statistiques, son unites, son bbox geographique et ses bornes de rendu.

Connecteurs API reelles : voir backend/connectors.py
"""

import math
import random

# Resolution typique d'une grille d'analyse par couche
GRID_N = 64

M_PER_DEG_LAT = 111320.0

LAYER_KEYS = ("multispectral", "thermal", "magnetic", "gravity")

LAYER_DEFS = {
    "multispectral": {
        "label": "Imagerie multispectrale / hyperspectrale",
        "unit": "indice (0-1)",
        "description": "NDVI, oxydes de fer, alteration hydrothermale ; "
                       "score d'anomalie spectrale combine.",
        "sensor_hint": "Sentinel-2 MSI / Landsat 9 OLI-2 / PRISMA",
    },
    "thermal": {
        "label": "Thermique infrarouge",
        "unit": "K (anomalie)",
        "description": "Temperature de surface de nuit + inertie thermique "
                       "jour-nuit ; anomalies de conduction/convexion.",
        "sensor_hint": "Landsat 9 TIRS-2 / ECOSTRESS / ASTER",
    },
    "magnetic": {
        "label": "Magnetometrie satellitaire",
        "unit": "nT",
        "description": "Anomalies du champ magnetique crustal a grande "
                       "echelle (structures profondes, intrusions).",
        "sensor_hint": "ESA Swarm / CHAMP / MagSAT",
    },
    "gravity": {
        "label": "Gravimetrie satellitaire",
        "unit": "mGal",
        "description": "Anomalies de Bouguer : variations de densite, "
                       "bassins, dômes, failles profondes.",
        "sensor_hint": "GRACE-FO / GOCE / GGM plus gravimetrie aeroportee",
    },
}


def _coord_seed(lat, lon, salt):
    """Graine deterministe a partir des coordonnees."""
    base = int(round((lat + 90.0) * 10000)) * 7919 + int(round((lon + 180.0) * 10000)) * 104729
    return (base ^ (salt * 2654435761)) & 0x7FFFFFFF


def _bbox(lat, lon, radius_km):
    dlat = radius_km * 1000.0 / M_PER_DEG_LAT
    coslat = max(0.05, math.cos(math.radians(lat)))
    dlon = radius_km * 1000.0 / (M_PER_DEG_LAT * coslat)
    return {
        "lat_min": round(lat - dlat, 5),
        "lat_max": round(lat + dlat, 5),
        "lon_min": round(lon - dlon, 5),
        "lon_max": round(lon + dlon, 5),
    }


def _grid_axes(bbox, n=GRID_N):
    """Axe lat du nord (row 0) vers le sud ; lon d'ouest en est."""
    lats = [bbox["lat_max"] - (bbox["lat_max"] - bbox["lat_min"]) * j / (n - 1)
            for j in range(n)]
    lons = [bbox["lon_min"] + (bbox["lon_max"] - bbox["lon_min"]) * i / (n - 1)
            for i in range(n)]
    return lats, lons


def _large_scale_field(rng, n, n_waves=6, amp=1.0):
    """Champ regional basse frequence : superposition de sinusoides."""
    out = [[0.0] * n for _ in range(n)]
    for _ in range(n_waves):
        kx = rng.uniform(-3.0, 3.0)
        ky = rng.uniform(-3.0, 3.0)
        phase = rng.uniform(0, 2 * math.pi)
        a = amp * rng.uniform(0.4, 1.0)
        for j in range(n):
            for i in range(n):
                out[j][i] += a * math.sin(2 * math.pi * (kx * i + ky * j) / n + phase)
    return out


def _blobs(rng, n, n_blobs, amp_range, sigma_range):
    """Anomalies ponctuelles / circulaires (bassins, dômes, intrusions)."""
    out = [[0.0] * n for _ in range(n)]
    specs = []
    for _ in range(n_blobs):
        cj = rng.uniform(0.15, 0.85) * n
        ci = rng.uniform(0.15, 0.85) * n
        sigma = rng.uniform(*sigma_range) * n
        amp = rng.uniform(*amp_range) * rng.choice([-1.0, 1.0])
        specs.append((cj, ci, sigma, amp))
    for j in range(n):
        for i in range(n):
            v = 0.0
            for (cj, ci, sigma, amp) in specs:
                d2 = ((j - cj) ** 2 + (i - ci) ** 2) / (2 * sigma * sigma)
                if d2 < 12.0:
                    v += amp * math.exp(-d2)
            out[j][i] = v
    return out


def _add_noise(grid, rng, sigma):
    n = len(grid)
    for j in range(n):
        for i in range(n):
            grid[j][i] += rng.gauss(0.0, sigma)
    return grid


def _stats(grid):
    flat = sorted(v for row in grid for v in row)
    n = len(flat)
    return {
        "min": round(flat[0], 4),
        "p02": round(flat[int(0.02 * n)], 4),
        "p50": round(flat[n // 2], 4),
        "p98": round(flat[int(0.98 * n)], 4),
        "max": round(flat[-1], 4),
    }


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _simulate_multispectral(rng, n):
    ndvi = [[0.0] * n for _ in range(n)]
    iron = [[0.0] * n for _ in range(n)]
    alter = [[0.0] * n for _ in range(n)]

    base_ndvi = _large_scale_field(rng, n, 5, 0.35)
    base_iron = _large_scale_field(rng, n, 4, 0.3)
    base_alt = _large_scale_field(rng, n, 4, 0.3)
    blobs_alt = _blobs(rng, n, 3, (0.25, 0.5), (0.04, 0.1))
    blobs_iron = _blobs(rng, n, 3, (0.2, 0.45), (0.04, 0.12))

    for j in range(n):
        for i in range(n):
            ndvi[j][i] = _clamp(0.42 + base_ndvi[j][i] + rng.gauss(0, 0.05), 0.0, 1.0)
            iron[j][i] = _clamp(0.35 + base_iron[j][i] + blobs_iron[j][i]
                                + rng.gauss(0, 0.06), 0.0, 1.0)
            alter[j][i] = _clamp(0.3 + base_alt[j][i] + blobs_alt[j][i]
                                 + rng.gauss(0, 0.06), 0.0, 1.0)

    # score d'anomalie spectrale : alteration + oxydes de fer + roche nue (NDVI bas)
    score = [[0.0] * n for _ in range(n)]
    for j in range(n):
        for i in range(n):
            score[j][i] = 0.45 * alter[j][i] + 0.35 * iron[j][i] + 0.20 * (1.0 - ndvi[j][i])

    return {
        "sub_layers": {
            "ndvi": {"label": "NDVI (vegetation)", "unit": "0-1", "data": ndvi,
                     "stats": _stats(ndvi)},
            "iron_oxide": {"label": "Oxydes de fer", "unit": "0-1", "data": iron,
                           "stats": _stats(iron)},
            "hydrothermal_alteration": {"label": "Alteration hydrothermale",
                                        "unit": "0-1", "data": alter,
                                        "stats": _stats(alter)},
        },
        "score": score,
        "stats": _stats(score),
    }


def _simulate_thermal(rng, n):
    night = _large_scale_field(rng, n, 4, 1.2)
    inertia = _large_scale_field(rng, n, 5, 1.0)
    blobs = _blobs(rng, n, 2, (1.5, 3.0), (0.05, 0.12))
    anomaly = [[0.0] * n for _ in range(n)]
    for j in range(n):
        for i in range(n):
            anomaly[j][i] = night[j][i] + 0.6 * inertia[j][i] + blobs[j][i]
    _add_noise(anomaly, rng, 0.35)
    return {"data": anomaly, "stats": _stats(anomaly)}


def _simulate_crustal_magnetic(rng, n):
    regional = _large_scale_field(rng, n, 5, 35.0)
    blobs = _blobs(rng, n, 3, (25.0, 60.0), (0.08, 0.2))
    field = [[regional[j][i] + blobs[j][i] for i in range(n)] for j in range(n)]
    _add_noise(field, rng, 4.0)
    return {"data": field, "stats": _stats(field)}


def _simulate_gravity(rng, n):
    regional = _large_scale_field(rng, n, 4, 18.0)
    # structures circulaires : bassins (negatif) et dômes (positif)
    blobs = _blobs(rng, n, 4, (12.0, 28.0), (0.1, 0.25))
    field = [[regional[j][i] + blobs[j][i] for i in range(n)] for j in range(n)]
    _add_noise(field, rng, 1.5)
    return {"data": field, "stats": _stats(field)}


def simulate_satellite(lat, lon, radius_km, seed=None, n=GRID_N):
    """
    Simule les 4 couches satellitaires pour la zone (lat, lon, radius_km).

    Retourne un dict :
      { created, geo {lat, lon, radius_km, bbox}, n,
        layers { key: {label, unit, description, sensor_hint, bbox,
                       data, stats, (sub_layers)} } }
    """
    lat = _clamp(float(lat), -89.9, 89.9)
    lon = _clamp(float(lon), -179.9, 179.9)
    radius_km = _clamp(float(radius_km), 0.5, 500.0)
    if seed is None:
        seed = 0

    layers = {}

    rng_ms = random.Random(_coord_seed(lat, lon, 1) ^ seed)
    ms = _simulate_multispectral(rng_ms, n)
    layers["multispectral"] = {
        **LAYER_DEFS["multispectral"],
        "data": ms["score"],
        "stats": ms["stats"],
        "sub_layers": ms["sub_layers"],
    }

    rng_th = random.Random(_coord_seed(lat, lon, 2) ^ seed)
    th = _simulate_thermal(rng_th, n)
    layers["thermal"] = {**LAYER_DEFS["thermal"], "data": th["data"], "stats": th["stats"]}

    rng_mag = random.Random(_coord_seed(lat, lon, 3) ^ seed)
    mag = _simulate_crustal_magnetic(rng_mag, n)
    layers["magnetic"] = {**LAYER_DEFS["magnetic"], "data": mag["data"], "stats": mag["stats"]}

    rng_grav = random.Random(_coord_seed(lat, lon, 4) ^ seed)
    grav = _simulate_gravity(rng_grav, n)
    layers["gravity"] = {**LAYER_DEFS["gravity"], "data": grav["data"], "stats": grav["stats"]}

    bbox = _bbox(lat, lon, radius_km)
    for key, layer in layers.items():
        layer["key"] = key
        layer["bbox"] = dict(bbox)

    return {
        "geo": {"lat": round(lat, 6), "lon": round(lon, 6),
                "radius_km": round(radius_km, 2), "bbox": bbox},
        "n": n,
        "layers": layers,
    }


def sample_layer(layer, lat, lon):
    """Echantillonne bilineairement une couche en (lat, lon) ; None hors bbox."""
    bbox = layer["bbox"]
    n = len(layer["data"])
    if not (bbox["lat_min"] <= lat <= bbox["lat_max"] and
            bbox["lon_min"] <= lon <= bbox["lon_max"]):
        return None
    fy = (bbox["lat_max"] - lat) / (bbox["lat_max"] - bbox["lat_min"]) * (n - 1)
    fx = (lon - bbox["lon_min"]) / (bbox["lon_max"] - bbox["lon_min"]) * (n - 1)
    j0, i0 = int(fy), int(fx)
    j1, i1 = min(j0 + 1, n - 1), min(i0 + 1, n - 1)
    ty, tx = fy - j0, fx - i0
    data = layer["data"]
    v = (data[j0][i0] * (1 - ty) * (1 - tx) + data[j1][i0] * ty * (1 - tx) +
         data[j0][i1] * (1 - ty) * tx + data[j1][i1] * ty * tx)
    return v
