"""
Tomographie orbitale HONNETE (v2.0) pour GeoDetect — zero donnee synthetique.

Contrairement aux versions anterieures (cibles plantées par seed aleatoire),
ce moteur n'invente AUCUNE cible. Il analyse uniquement de vraies valeurs
mesurées autour du point GPS :

  1. MASQUE EAU / MER OBLIGATOIRE : elevation reelle (Open-Meteo /
     Copernicus DEM) moyenne <= 0, ou indice NDWI Sentinel-2 moyen > 0.15
     (si connexion active) => prospection souterraine bloquee.
  2. DETECTION PAR ANOMALIE STATISTIQUE (Z-score) : pour chaque canal
     reel (relief residuel apres retrait du plan moyen, NDVI, NDWI, oxydes
     de fer, alteration hydrothermale), calcul de la moyenne et de
     l'ecart-type locaux. Un pixel n'est anomalie QUE si |Z| > 2.8 ET
     confiance >= 75 %.
  3. Terrain naturel homogene => conclusion honnete : "0 anomalie
     detectee — Terrain naturel homogene".

La segmentation est faite en composantes connexes (4-connexite) sur les
pixels anormaux ; la classification est deduite physiquement du canal et
du signe de l'anomalie (depression => cavite possible, NDWI eleve => nappe,
oxydes/alteration => signature minerale ou metallique a confirmer...).

Les donnees Sentinel-2 par pixel ne sont disponibles qu'avec des identifiants
Copernicus (CDSE) ; sans elles, l'analyse s'appuie sur le relief reel
uniquement et le dit explicitement. Aucune dependance externe.
"""

import math

import realdata
from tomography import M_PER_DEG_LAT

try:
    import connectors as _connectors
except ImportError:  # pragma: no cover
    _connectors = None

# --------------------------------------------------------------------------
# Metadata capteurs / terrains (physique d'attenuation, renseignee a
# l'utilisateur ; ne genere aucune donnee)
# --------------------------------------------------------------------------

ORBITAL_TERRAINS = {
    "sable_sec":         {"label": "Sable sec", "epsr": 3.0,
                          "atten_sar": 0.35, "inertia": 300,
                          "density": 1600, "mag_noise": 1.2},
    "sol_aride":         {"label": "Sol aride", "epsr": 5.0,
                          "atten_sar": 0.70, "inertia": 520,
                          "density": 1800, "mag_noise": 2.0},
    "roche_sedimentaire": {"label": "Roche sédimentaire", "epsr": 6.5,
                           "atten_sar": 1.10, "inertia": 1800,
                           "density": 2400, "mag_noise": 1.0},
    "argile":            {"label": "Argile", "epsr": 22.0,
                          "atten_sar": 3.50, "inertia": 1100,
                          "density": 1500, "mag_noise": 3.6},
}

SAR_BANDS = {
    "L": {"label": "Bande L (1.27 GHz — ALOS-2 PALSAR / NISAR)",
          "wavelength_m": 0.24, "pen_ref_m": 4.0, "res_m": 3.0},
    "P": {"label": "Bande P (0.435 GHz — ESA BIOMASS)",
          "wavelength_m": 0.70, "pen_ref_m": 10.0, "res_m": 10.0},
}

SECTION_NX = 128   # echantillons le long de l'axe
SECTION_NZ = 96    # echantillons transversaux (vue de dessus)

Z_THRESHOLD = 2.8      # seuil statistique exige (spec v2.0)
CONF_MIN = 75.0        # confiance minimale pour declarer une anomalie
NDWI_WATER = 0.15      # seuil du masque eau (spec v2.0)

# Modes de prospection ciblee : ponderation des canaux reels disponibles
# (relief + indices spectraux Sentinel-2) pour la carte de synthese.
PROSPECTION_MODES = {
    "general": {
        "label": "Exploration générale",
        "weights": {"relief": 1.0, "ndvi": 0.8, "ndwi": 0.8,
                    "iron": 1.0, "alter": 0.9},
    },
    "coffres_metalliques": {
        "label": "Coffres métalliques (Fer / Cuivre)",
        "weights": {"relief": 0.7, "ndvi": 0.6, "ndwi": 0.4,
                    "iron": 1.6, "alter": 1.3},
    },
    "cavites_puits_silos": {
        "label": "Cavités, Puits & Silos",
        "weights": {"relief": 1.6, "ndvi": 1.2, "ndwi": 1.0,
                    "iron": 0.5, "alter": 0.5},
    },
}

ORB_TARGET_TYPES = {
    "cavite":               {"label": "Cavité / vide", "color": "#38bdf8"},
    "nappe_eau":            {"label": "Nappe d'eau", "color": "#22d3ee"},
    "anomalie_minerale":    {"label": "Signature minérale",
                             "color": "#f59e0b"},
    "signature_metallique": {"label": "Signature métallique possible",
                             "color": "#ef4444"},
    "vegetation_anormale":  {"label": "Anomalie de végétation",
                             "color": "#4ade80"},
    "maconnerie":           {"label": "Structure / roche",
                             "color": "#a78bfa"},
}

ENGINE_LABEL = ("Moteur scientifique honnête v2.0 — Z-score sur données "
                "réelles mesurées, aucune donnée synthétique")

MSG_BLOCKED = ("Zone aquatique / Mer détectée : "
               "prospection souterraine impossible")
MSG_HOMOGENE = "0 anomalie détectée — Terrain naturel homogène"


def penetration_orbitale(terrain, band):
    """Profondeurs de penetration orbitale (m) pour ce terrain/cette bande.

    Metadata physique (attenuation dielectrique, profondeur de peau
    thermique) — renseigne l'utilisateur sur la portee des capteurs.
    """
    if isinstance(terrain, str):
        terrain = ORBITAL_TERRAINS.get(terrain, ORBITAL_TERRAINS["sol_aride"])
    atten = terrain["atten_sar"]
    band_def = SAR_BANDS[band]
    sar_m = band_def["pen_ref_m"] * (0.35 / max(0.2, atten))
    thermal_m = 2.0 + 3.0 * (300.0 / terrain["inertia"])
    return {
        "sar_m": round(sar_m, 1),
        "thermal_m": round(thermal_m, 1),
        "gravmag_m": 100.0,
        "atten_sar_db_m": atten,
        "note": ("SAR limite par l'atténuation diélectrique du terrain ; "
                 "thermique par la profondeur de peau diurne ; "
                 "gravimagnétique par le contraste de masse."),
    }


# --------------------------------------------------------------------------
# Outils statistiques (deterministes, sans alea)
# --------------------------------------------------------------------------

def _solve3(m, b):
    """Resolution d'un systeme 3x3 par la regle de Cramer (plan moyen)."""

    def d3(a):
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
                - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))

    det = d3(m)
    if abs(det) < 1e-12:
        return None
    out = []
    for c in range(3):
        rows = [[m[i][j] for j in range(3)] for i in range(3)]
        for i in range(3):
            rows[i][c] = b[i]
        out.append(d3(rows) / det)
    return out


def _plane_residual_z(grid):
    """Z-score du relief residuel apres retrait du plan de tendance.

    Retire la pente regionale (fit planaire moindres carres) puis
    normalise : z = (residu - moyenne) / ecart-type.
    """
    rows, cols = len(grid), len(grid[0])
    n = rows * cols
    sx = sy = sxx = syy = sxy = sz = sxz = syz = 0.0
    for j in range(rows):
        for i in range(cols):
            v = grid[j][i]
            sx += i
            sy += j
            sxx += i * i
            syy += j * j
            sxy += i * j
            sz += v
            sxz += i * v
            syz += j * v
    coef = _solve3([[n, sx, sy], [sx, sxx, sxy], [sy, sxy, syy]],
                   [sz, sxz, syz])
    if coef is None:
        coef = [sz / max(1, n), 0.0, 0.0]
    resid = [[grid[j][i] - (coef[0] + coef[1] * i + coef[2] * j)
              for i in range(cols)] for j in range(rows)]
    flat = [v for row in resid for v in row]
    mean = sum(flat) / n
    var = sum((v - mean) ** 2 for v in flat) / n
    std = math.sqrt(var)
    if std < 1e-9:
        return [[0.0] * cols for _ in range(rows)], mean, 0.0
    z = [[(resid[j][i] - mean) / std for i in range(cols)] for j in range(rows)]
    return z, mean, std


def _zscore_grid(values, rows, cols):
    """Z-score d'un tableau plat row-major, reforme en grille 2D."""
    n = len(values)
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / n
    std = math.sqrt(var)
    if std < 1e-9:
        return None, mean, 0.0
    z = [[(values[j * cols + i] - mean) / std for i in range(cols)]
         for j in range(rows)]
    return z, mean, std


def _find_components(zgrid, threshold, min_cells):
    """Composantes connexes (4-connexite) des pixels |z| > seuil."""
    rows, cols = len(zgrid), len(zgrid[0])
    seen = [[False] * cols for _ in range(rows)]
    comps = []
    for j in range(rows):
        for i in range(cols):
            if seen[j][i]:
                continue
            v = zgrid[j][i]
            if not (v > threshold or v < -threshold):
                continue
            stack = [(j, i)]
            seen[j][i] = True
            cells = []
            while stack:
                cj, ci = stack.pop()
                cells.append((cj, ci))
                for dj, di in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nj, ni = cj + dj, ci + di
                    if (0 <= nj < rows and 0 <= ni < cols
                            and not seen[nj][ni]):
                        nv = zgrid[nj][ni]
                        if nv > threshold or nv < -threshold:
                            seen[nj][ni] = True
                            stack.append((nj, ni))
            if len(cells) >= min_cells:
                comps.append(cells)
    return comps


def _sample_channel(ch, lat, lon):
    """Echantillonne un canal Z-score (interpolation bilineaire, bords
    repliques) au point geographique demande."""
    fx = (lon - ch["lon_left"]) / ch["dlon"] - 0.5
    fy = (ch["lat_top"] - lat) / ch["dlat"] - 0.5
    fx = max(0.0, min(ch["cols"] - 1.0, fx))
    fy = max(0.0, min(ch["rows"] - 1.0, fy))
    i0, j0 = int(fx), int(fy)
    i1 = min(i0 + 1, ch["cols"] - 1)
    j1 = min(j0 + 1, ch["rows"] - 1)
    tx, ty = fx - i0, fy - j0
    z = ch["z"]
    return (z[j0][i0] * (1 - ty) * (1 - tx) + z[j1][i0] * ty * (1 - tx)
            + z[j0][i1] * (1 - ty) * tx + z[j1][i1] * ty * tx)


def _axis_geo(axis_info, x_m, y_m):
    """Geolocalise un point (x = distance sur l'axe, y = distance
    perpendiculaire, positive a droite de l'axe)."""
    az = math.radians(axis_info["azimuth_deg"])
    lat1, lon1 = axis_info["lat1"], axis_info["lon1"]
    east = x_m * math.sin(az) + y_m * math.cos(az)
    north = x_m * math.cos(az) - y_m * math.sin(az)
    la = lat1 + north / M_PER_DEG_LAT
    lo = lon1 + east / (M_PER_DEG_LAT * max(0.05, math.cos(math.radians(lat1))))
    return la, lo


def _axis_project(axis_info, la, lo):
    """Projection inverse : coordonnees (x, y) d'un point geographique
    dans le repere de l'axe."""
    az = math.radians(axis_info["azimuth_deg"])
    lat1, lon1 = axis_info["lat1"], axis_info["lon1"]
    north = (la - lat1) * M_PER_DEG_LAT
    east = (lo - lon1) * M_PER_DEG_LAT * max(0.05, math.cos(math.radians(lat1)))
    x = north * math.cos(az) + east * math.sin(az)
    y = -north * math.sin(az) + east * math.cos(az)
    return x, y


def _default_sentinel_fetcher(lat, lon, radius_km):
    """Recuperation des vrais indices Sentinel-2 si les cles CDSE sont
    configurees ; None sinon (l'analyse continue sur le relief reel)."""
    if _connectors is None or not _connectors.sentinel_configured():
        return None
    return _connectors.fetch_sentinel2_indices(lat, lon, radius_km=radius_km)


# --------------------------------------------------------------------------
# Moteur honnete
# --------------------------------------------------------------------------

def build_orbital_tomography(lat, lon, length_m=40.0, max_depth_m=10.0,
                             terrain="sable_sec", band="L", seed=None,
                             axis=None, mode="general",
                             elevation_fetcher=None, sentinel_fetcher=None):
    """Analyse orbitale honnete autour du point GPS (aucune cible inventee).

    `seed` est accepte pour compatibilite d'API mais STRICTEMENT ignore :
    le moteur v2.0 ne contient aucun generateur aleatoire.
    `elevation_fetcher` / `sentinel_fetcher` sont injectables pour les
    tests hors ligne.
    """
    if mode not in PROSPECTION_MODES:
        mode = "general"
    mode_def = PROSPECTION_MODES[mode]
    if terrain not in ORBITAL_TERRAINS:
        terrain = "sable_sec"
    terrain_props = ORBITAL_TERRAINS[terrain]
    band = band.upper() if band in SAR_BANDS else "L"
    length_m = max(5.0, min(500.0, float(length_m)))
    max_depth_m = max(1.0, min(100.0, float(max_depth_m)))
    pen = penetration_orbitale(terrain_props, band)

    if axis and len(axis) == 4:
        lat1, lon1, lat2, lon2 = map(float, axis)
        axis_len = realdata.haversine_m(lat1, lon1, lat2, lon2)
        east_rad = math.radians(lon2 - lon1) * math.cos(math.radians(lat1))
        north_rad = math.radians(lat2 - lat1)
        azimuth = (math.degrees(math.atan2(east_rad, north_rad)) + 360.0) % 360.0
        axis_info = {"lat1": lat1, "lon1": lon1, "lat2": lat2, "lon2": lon2,
                     "length_m": round(axis_len, 1),
                     "azimuth_deg": round(azimuth, 1),
                     "source": "axe de scan orbital tracé sur la carte"}
        center_lat, center_lon = (lat1 + lat2) / 2.0, (lon1 + lon2) / 2.0
    else:
        half_len = length_m / 2.0
        dlon_half = half_len / (M_PER_DEG_LAT
                                * max(0.05, math.cos(math.radians(lat))))
        axis_info = {"lat1": lat, "lon1": lon - dlon_half,
                     "lat2": lat, "lon2": lon + dlon_half,
                     "length_m": round(length_m, 1),
                     "azimuth_deg": 90.0,
                     "source": "axe est-ouest par défaut (centré sur le "
                               "point GPS)"}
        center_lat, center_lon = lat, lon

    radius_km = max(0.1, min(5.0, (length_m * 0.75) / 1000.0 + 0.05))
    radius_m = radius_km * 1000.0

    # ---- donnee reelle 1 : elevation (Copernicus DEM via Open-Meteo) ----
    elev_fetch = elevation_fetcher or realdata.fetch_elevation_grid
    try:
        elev = elev_fetch(center_lat, center_lon, radius_km)
    except Exception as exc:
        raise RuntimeError(
            "données d'élévation réelles indisponibles : " + str(exc))
    if not elev or not elev.get("grid_m"):
        raise RuntimeError("aucune donnée d'élévation réelle disponible")
    egrid = elev["grid_m"]
    e_rows = len(egrid)
    e_cols = len(egrid[0])
    e_flat = [v for row in egrid for v in row]
    e_mean = sum(e_flat) / len(e_flat)
    ebbox = elev["bbox"]

    # ---- donnee reelle 2 : indices Sentinel-2 par pixel (si cles actives) --
    sentinel_data = None
    sentinel_error = None
    sfetch = sentinel_fetcher or _default_sentinel_fetcher
    try:
        sentinel_data = sfetch(center_lat, center_lon, radius_km)
    except Exception as exc:
        sentinel_error = str(exc)
    if sentinel_data is not None and sentinel_data.get("error"):
        sentinel_error = sentinel_data["error"]
        sentinel_data = None
    if sentinel_data is not None and not (sentinel_data.get("arrays")
                                          and sentinel_data.get("width")):
        sentinel_data = None
        if not sentinel_error:
            sentinel_error = "réponse Sentinel-2 sans valeurs par pixel"

    # ---- MASQUE EAU / MER OBLIGATOIRE ----
    water_reasons = []
    if e_mean <= 0.0:
        water_reasons.append(
            "élévation réelle moyenne ≤ 0 m ("
            + str(round(e_mean, 1)) + " m — Copernicus DEM)")
    ndwi_mean = None
    if sentinel_data:
        ndwi_mean = sentinel_data.get("ndwi_mean")
        if ndwi_mean is not None and ndwi_mean > NDWI_WATER:
            water_reasons.append(
                "indice d'eau NDWI moyen = " + str(ndwi_mean)
                + " (> " + str(NDWI_WATER) + ") — surface en eau")

    # champ magnetique principal reel (WMM-2025, calcul local)
    try:
        field = realdata.geomag(lat, lon)
        wmm = {"total_intensity_nt": field["total_intensity_nt"],
               "inclination_deg": field["inclination_deg"],
               "declination_deg": field["declination_deg"],
               "source": field["source"]}
    except Exception:
        wmm = {"total_intensity_nt": 48000.0, "inclination_deg": 62.0,
               "declination_deg": 0.0, "source": "valeur nominale"}

    base = {
        "mode": "orbital",
        "prospection_mode": mode,
        "prospection_mode_label": mode_def["label"],
        "lat": lat, "lon": lon,
        "analysis_center": {"lat": round(center_lat, 6),
                            "lon": round(center_lon, 6)},
        "length_m": round(length_m, 1),
        "max_depth_m": round(max_depth_m, 1),
        "terrain": terrain,
        "terrain_label": terrain_props["label"],
        "terrain_props": {"epsr": terrain_props["epsr"],
                          "inertia": terrain_props["inertia"],
                          "atten_sar_db_m": terrain_props["atten_sar"],
                          "density_kg_m3": terrain_props["density"]},
        "band": band,
        "band_label": SAR_BANDS[band]["label"],
        "sensors": {
            "relief": "Open-Meteo Elevation / Copernicus DEM GLO-90 (réel)",
            "spectral": ("Sentinel-2 L2A — Copernicus Data Space (réel, "
                         "clés CDSE actives)") if sentinel_data else
            ("Sentinel-2 indisponible — clés CDSE non configurées ou en "
             "erreur (aucune donnée spectrale inventée)"),
            "sar": "ALOS-2 PALSAR / NISAR / ESA BIOMASS (bande " + band + ")",
            "thermal": "Landsat TIRS / ECOSTRESS (différentiel jour/nuit)",
            "gravmag": "GRACE-FO / GOCE / Swarm + champ crustal WMM-2025",
        },
        "penetration": pen,
        "grid": {"nx": SECTION_NX, "nz": SECTION_NZ,
                 "cross_width_m": round(2 * radius_m, 1),
                 "x_min_m": round(-radius_m, 1),
                 "x_max_m": round(radius_m, 1),
                 "y_min_m": round(-radius_m, 1),
                 "y_max_m": round(radius_m, 1),
                 "axe": "x = distance sur l'axe (m, négatif = en amont)",
                 "transverse": "y = distance perpendiculaire (m)"},
        "section": None,
        "targets": [],
        "axis": axis_info,
        "geomag": wmm,
        "engine": ENGINE_LABEL,
        "z_threshold": Z_THRESHOLD,
        "confidence_min": CONF_MIN,
        "ndwi_water_threshold": NDWI_WATER,
        "elevation": {"source": elev.get("source"),
                      "mean_m": round(e_mean, 1),
                      "min_m": round(min(e_flat), 1),
                      "max_m": round(max(e_flat), 1)},
    }

    if water_reasons:
        base.update({
            "status": "blocked",
            "blocked": True,
            "message": MSG_BLOCKED,
            "reasons": water_reasons,
            "water_mask": {"blocked": True, "reasons": water_reasons,
                           "elevation_mean_m": round(e_mean, 1),
                           "ndwi_mean": ndwi_mean,
                           "seuil_ndwi": NDWI_WATER},
            "conclusion": MSG_BLOCKED,
        })
        return base

    # ---- canaux reels + Z-score ----
    channels = []
    e_dlat = (ebbox["lat_max"] - ebbox["lat_min"]) / e_rows
    e_dlon = (ebbox["lon_max"] - ebbox["lon_min"]) / e_cols
    ez, ez_mean, ez_std = _plane_residual_z(egrid)
    channels.append({
        "key": "relief",
        "label": "Relief résiduel (Copernicus DEM)",
        "z": ez, "rows": e_rows, "cols": e_cols,
        "lat_top": ebbox["lat_max"], "dlat": e_dlat,
        "lon_left": ebbox["lon_min"], "dlon": e_dlon,
        "res_m": round(max(e_dlat * M_PER_DEG_LAT,
                           e_dlon * M_PER_DEG_LAT
                           * math.cos(math.radians(center_lat))), 1),
        "mean": ez_mean, "std": ez_std,
        "source": elev.get("source"),
    })

    channels_note = None
    if sentinel_data:
        w = sentinel_data["width"]
        sbbox = sentinel_data["bbox"]
        s_dlat = (sbbox[3] - sbbox[1]) / w
        s_dlon = (sbbox[2] - sbbox[0]) / w
        s_res = max(s_dlat * M_PER_DEG_LAT,
                    s_dlon * M_PER_DEG_LAT * math.cos(math.radians(center_lat)))
        for key, label in (("ndvi", "NDVI (végétation)"),
                           ("ndwi", "NDWI (humidité / eau)"),
                           ("iron", "Oxydes de fer (B04/B11)"),
                           ("alter", "Altération hydrothermale (B11/B12)")):
            vals = sentinel_data["arrays"].get(key)
            if not vals or len(vals) != w * w:
                continue
            z, mean, std = _zscore_grid(vals, w, w)
            if z is None:
                continue
            channels.append({
                "key": key, "label": label,
                "z": z, "rows": w, "cols": w,
                "lat_top": sbbox[3], "dlat": s_dlat,
                "lon_left": sbbox[0], "dlon": s_dlon,
                "res_m": round(s_res, 1),
                "mean": mean, "std": std,
                "source": sentinel_data.get("source"),
            })
    elif sentinel_error:
        channels_note = ("Sentinel-2 indisponible (" + sentinel_error
                         + ") — analyse fondée sur le relief réel uniquement")
    else:
        channels_note = ("Sentinel-2 non configuré (clés CDSE absentes) — "
                         "analyse fondée sur le relief réel uniquement")

    # ---- detection : |Z| > 2.8 par pixel, composantes connexes, confiance --
    targets = []
    for ch in channels:
        for cells in _find_components(ch["z"], Z_THRESHOLD, 1):
            zvals = [(abs(ch["z"][j][i]), ch["z"][j][i]) for j, i in cells]
            zmax, peak = max(zvals)
            positive = peak > 0
            wsum = sum(a for a, _ in zvals) + 1e-12
            cj = sum(j * a for (j, i), (a, _) in zip(cells, zvals)) / wsum
            ci = sum(i * a for (j, i), (a, _) in zip(cells, zvals)) / wsum
            lat_c = ch["lat_top"] - (cj + 0.5) * ch["dlat"]
            lon_c = ch["lon_left"] + (ci + 0.5) * ch["dlon"]
            x_m, y_m = _axis_project(axis_info, lat_c, lon_c)
            if abs(x_m) > radius_m * 1.05 or abs(y_m) > radius_m * 1.05:
                continue

            js = [c[0] for c in cells]
            is_ = [c[1] for c in cells]
            extent_r = (max(js) - min(js) + 1) * ch["dlat"] * M_PER_DEG_LAT
            extent_c = ((max(is_) - min(is_) + 1) * ch["dlon"] * M_PER_DEG_LAT
                        * math.cos(math.radians(lat_c)))
            size_m = max(extent_r, extent_c)
            bbox_cells = (max(js) - min(js) + 1) * (max(is_) - min(is_) + 1)
            fill = len(cells) / bbox_cells
            aspect = extent_c / max(0.1, extent_r)
            geom_pct = max(5.0, min(99.0, 100.0 * fill * 1.08))
            if fill >= 0.80 or (fill >= 0.55 and aspect >= 1.6):
                forme = "rectangulaire"
            elif 0.55 < fill < 0.92 and 0.6 < aspect < 1.7:
                forme = "circulaire"
            else:
                forme = "irreguliere"

            others = [c for c in channels if c is not ch]
            agree = 0
            for c2 in others:
                zv = _sample_channel(c2, lat_c, lon_c)
                if (abs(zv) > Z_THRESHOLD) and (zv > 0) == positive:
                    agree += 1
            agreement = agree / len(others) if others else 0.0

            # calibration : Z = 2.8 isole => 72 % (refuse) ; Z ~ 3.7 isole
            # ou Z ~ 2.9 confirme par un autre canal => >= 75 % (declare)
            confidence = 100.0 * min(0.97, 0.72 + 0.03 * (zmax - Z_THRESHOLD)
                                     + 0.08 * agreement)
            if confidence < CONF_MIN:
                continue

            key = ch["key"]
            if key == "ndwi" and positive:
                nature = "nappe_eau"
                label = "Zone humide / nappe probable (NDWI élevé)"
            elif key == "ndwi":
                nature = "maconnerie"
                label = "Assèchement localisé (NDWI bas) — structure possible"
            elif key == "relief" and not positive:
                nature = "cavite"
                label = ("Dépression localisée — cavité / puits possible "
                         "(à confirmer au sol)")
            elif key == "relief":
                nature = "maconnerie"
                label = ("Relief résiduel positif — butte / structure "
                         "affleurante possible")
            elif key in ("iron", "alter") and positive:
                if zmax >= 4.5 and geom_pct >= 55.0:
                    nature = "signature_metallique"
                    label = "Signature métallique possible (à confirmer au sol)"
                else:
                    nature = "anomalie_minerale"
                    label = "Signature minérale — oxydes de fer / altération"
            elif key in ("iron", "alter"):
                nature = "anomalie_minerale"
                label = "Déficit spectral atypique — signature minérale à étudier"
            elif key == "ndvi" and not positive:
                nature = "vegetation_anormale"
                label = ("Crop mark (stress végétal) — vide / structure "
                         "enfouie possible")
            else:
                nature = "vegetation_anormale"
                label = "Végétation anormalement dense — humidité locale"

            targets.append({
                "nature": nature,
                "nature_label": label,
                "color": ORB_TARGET_TYPES[nature]["color"],
                "x_m": round(x_m, 2),
                "y_m": round(y_m, 2),
                "depth_m": None,
                "depth_note": ("profondeur non déterminable par analyse "
                               "statistique de surface — à confirmer au sol"),
                "size_m": round(size_m, 2),
                "volume_m3": None,
                "confidence_pct": round(confidence, 1),
                "geometrie_pct": round(geom_pct, 1),
                "forme": forme,
                "measured": {
                    "z_score_max": round(zmax, 2),
                    "canal": ch["key"],
                    "canal_label": ch["label"],
                    "moyenne_locale": round(ch["mean"], 4),
                    "ecart_type": round(ch["std"], 4),
                    "valeur_pic": round(peak, 4),
                    "n_pixels": len(cells),
                    "concordance_canaux": round(agreement, 2),
                    "geometrie_pct": round(geom_pct, 1),
                },
                "signature": {
                    "z_score_max": round(zmax, 2),
                    "canal": ch["label"],
                    "seuil_z": Z_THRESHOLD,
                    "confiance_min_pct": CONF_MIN,
                    "concordance_canaux": round(agreement, 2),
                    "forme": forme,
                },
            })

    targets.sort(key=lambda t: -t["confidence_pct"])
    for tgt in targets:
        la, lo = _axis_geo(axis_info, tgt["x_m"], tgt["y_m"])
        tgt["geo"] = {"lat": round(la, 6), "lon": round(lo, 6)}

    # ---- carte de synthese (vue de dessus, Z-scores reels ponderes) ----
    nx, nz = SECTION_NX, SECTION_NZ
    dx_cell = (2 * radius_m) / (nx - 1)
    dz_cell = (2 * radius_m) / (nz - 1)
    weights = mode_def["weights"]
    wsum_total = sum(weights.get(ch["key"], 0.5) for ch in channels) or 1.0
    composite = [[0.0] * nx for _ in range(nz)]
    for j in range(nz):
        y = (j / (nz - 1.0) - 0.5) * 2 * radius_m
        for i in range(nx):
            x = (i / (nx - 1.0) - 0.5) * 2 * radius_m
            la, lo = _axis_geo(axis_info, x, y)
            acc = 0.0
            for ch in channels:
                acc += weights.get(ch["key"], 0.5) * _sample_channel(ch, la, lo)
            composite[j][i] = acc / wsum_total

    if targets:
        conclusion = (str(len(targets)) + " anomalie(s) statistique(s) "
                      "détectée(s) (Z > " + str(Z_THRESHOLD)
                      + ", confiance ≥ " + str(int(CONF_MIN))
                      + "%) — à confirmer au sol")
    else:
        conclusion = MSG_HOMOGENE

    base.update({
        "status": "ok",
        "blocked": False,
        "channels_used": [ch["key"] for ch in channels],
        "channels_detail": [{"key": ch["key"], "label": ch["label"],
                             "res_m": ch["res_m"],
                             "n_pixels": ch["rows"] * ch["cols"],
                             "source": ch["source"]} for ch in channels],
        "channels_note": channels_note,
        "data_sources": [ch["source"] for ch in channels],
        "water_mask": {"blocked": False, "elevation_mean_m": round(e_mean, 1),
                       "ndwi_mean": ndwi_mean, "seuil_ndwi": NDWI_WATER},
        "grid": {"nx": nx, "nz": nz, "dx_m": round(dx_cell, 3),
                 "dz_m": round(dz_cell, 3),
                 "cross_width_m": round(2 * radius_m, 1),
                 "x_min_m": round(-radius_m, 1),
                 "x_max_m": round(radius_m, 1),
                 "y_min_m": round(-radius_m, 1),
                 "y_max_m": round(radius_m, 1),
                 "axe": "x = distance sur l'axe (m, négatif = en amont)",
                 "transverse": "y = distance perpendiculaire (m)"},
        "section": {"composite": composite},
        "targets": targets,
        "conclusion": conclusion,
    })
    return base


def orbital_payload(orb, include_data=True):
    out = {k: v for k, v in orb.items() if k != "section"}
    if include_data and orb.get("section") is not None:
        out["section"] = orb["section"]
    return out
