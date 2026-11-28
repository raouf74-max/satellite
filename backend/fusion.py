"""
Fusion multi-capteurs pour GeoDetect.

Combine :
  - les detections locales (GPR / magnetometrie au sol) d'une prospection,
  - les 4 couches satellitaires (multispectral, thermique, magnetique,
    gravimetrie) acquises pour la zone GPS.

Produits :
  1. Pour chaque detection locale : echantillonnage bilineaire des couches
     satellite a sa position geographique -> score satellite (0-100) et
     correlation multicapteurs.
  2. Carte de promesse (promise map) : normalisation percentile de chaque
     couche, somme ponderee -> zones les plus prometteuses (maxima locaux,
     top N) avec coordonnees GPS.
  3. Score de correlation global (0-100) combinant la coherence
     detections locales / signatures satellitaires et l'intensite des
     anomalies regionales.

Grille de promesse echantillonnee a PROMISE_N sur le bbox satellite.
"""

import math

from satellite import sample_layer, M_PER_DEG_LAT

PROMISE_N = 48

LAYER_WEIGHTS = {
    "multispectral": 0.30,
    "thermal": 0.25,
    "magnetic": 0.25,
    "gravity": 0.20,
}


def site_to_geo(survey, sat, x_m, y_m):
    """Convertit les coordonnees locales du site (m, x=est, y=nord, centre
    = point GPS) en (lat, lon)."""
    geo = sat["geo"]
    lat0, lon0 = geo["lat"], geo["lon"]
    width = survey["model"]["width"]
    site_len = survey["params"].get("site_length", 20.0)

    dx = x_m - width / 2.0
    dy = y_m - site_len / 2.0

    lat = lat0 + dy / M_PER_DEG_LAT
    lon = lon0 + dx / (M_PER_DEG_LAT * max(0.05, math.cos(math.radians(lat0))))
    return lat, lon


def detection_geo_positions(survey, sat):
    """Positions geographiques des detections locales (y = ligne de profil
    pour les detections GPR sans y)."""
    site_len = survey["params"].get("site_length", 20.0)
    fused = (survey.get("detections") or {}).get("fused", [])
    out = []
    for d in fused:
        y = d["y_m"] if d.get("y_m") is not None else site_len / 2.0
        lat, lon = site_to_geo(survey, sat, d["x_m"], y)
        out.append((d, lat, lon))
    return out


def _normalize(v, stats):
    """Normalisation percentile 2-98 vers 0..1."""
    lo, hi = stats["p02"], stats["p98"]
    if hi - lo < 1e-9:
        return 0.5
    return max(0.0, min(1.0, (v - lo) / (hi - lo)))


def correlate_detections(survey, sat):
    """Score satellite (0-100) pour chaque detection locale."""
    layers = sat["layers"]
    enriched = []
    for (d, lat, lon) in detection_geo_positions(survey, sat):
        values = {}
        total, wsum = 0.0, 0.0
        for key, weight in LAYER_WEIGHTS.items():
            layer = layers[key]
            v = sample_layer(layer, lat, lon)
            if v is None:
                continue
            nv = _normalize(v, layer["stats"])
            values[key] = round(nv, 3)
            total += weight * nv
            wsum += weight
        score = round(100.0 * total / wsum, 1) if wsum > 0 else None
        enriched.append({
            **d,
            "geo": {"lat": round(lat, 6), "lon": round(lon, 6)},
            "satellite_values": values,
            "satellite_score": score,
        })
    enriched.sort(key=lambda d: -(d["satellite_score"] or 0))
    return enriched


def promise_grid(sat):
    """Carte de promesse : somme ponderee des couches normalisees."""
    layers = sat["layers"]
    n = sat["n"]
    grid = [[0.0] * n for _ in range(n)]
    for key, weight in LAYER_WEIGHTS.items():
        layer = layers[key]
        stats = layer["stats"]
        data = layer["data"]
        for j in range(n):
            for i in range(n):
                grid[j][i] += weight * _normalize(data[j][i], stats)
    return grid


def find_promise_zones(sat, top=5, min_percentile=85.0, nms_frac=0.12):
    """Top zones prometteuses : maxima locaux de la carte de promesse."""
    grid = promise_grid(sat)
    n = len(grid)
    bbox = sat["layers"]["multispectral"]["bbox"]

    flat = sorted(v for row in grid for v in row)
    cutoff = flat[min(n * n - 1, int(min_percentile / 100.0 * n * n))]

    candidates = []
    radius = max(1, int(nms_frac * n))
    for j in range(n):
        for i in range(n):
            v = grid[j][i]
            if v < cutoff:
                continue
            is_max = True
            for dj in range(-radius, radius + 1):
                for di in range(-radius, radius + 1):
                    jj, ii = j + dj, i + di
                    if 0 <= jj < n and 0 <= ii < n and grid[jj][ii] > v:
                        is_max = False
                        break
                if not is_max:
                    break
            if is_max:
                candidates.append((j, i, v))

    candidates.sort(key=lambda c: -c[2])
    zones = []
    for (j, i, v) in candidates[:top]:
        lat = bbox["lat_max"] - (bbox["lat_max"] - bbox["lat_min"]) * j / (n - 1)
        lon = bbox["lon_min"] + (bbox["lon_max"] - bbox["lon_min"]) * i / (n - 1)
        zones.append({
            "rank": len(zones) + 1,
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "promise_score": round(100.0 * v, 1),
            "grid": {"row": j, "col": i},
        })
    return zones, grid


def global_correlation(survey, sat, enriched, zones):
    """
    Score de correlation global (0-100) :
      - coherence moyenne detections locales / signatures satellitaires,
      - presence de zones prometteuses dans la zone d'etude.
    """
    scored = [d["satellite_score"] for d in enriched if d["satellite_score"] is not None]
    if scored:
        local_coherence = sum(scored) / len(scored)
    else:
        local_coherence = 50.0
    zone_strength = zones[0]["promise_score"] if zones else 50.0
    score = 0.6 * local_coherence + 0.4 * zone_strength
    return {
        "global_score": round(score, 1),
        "local_coherence": round(local_coherence, 1),
        "zone_strength": round(zone_strength, 1),
        "n_detections": len(scored),
        "n_zones": len(zones),
    }


def fuse(survey, sat, top_zones=5):
    """Pipeline de fusion complet."""
    enriched = correlate_detections(survey, sat)
    zones, grid = find_promise_zones(sat, top=top_zones)
    summary = global_correlation(survey, sat, enriched, zones)
    return {
        "detections": enriched,
        "zones": zones,
        "promise_grid": grid,
        "summary": summary,
        "layer_weights": dict(LAYER_WEIGHTS),
    }
