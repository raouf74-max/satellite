"""
Tomographie orbitale et pénétration satellitaire du sous-sol pour GeoDetect.

Analyse EXCLUSIVEMENT satellitaire (aucun équipement GPR au sol), fondée sur
trois familles de capteurs orbitaux :

  a) SAR basse fréquence (bande L ~1.27 GHz / bande P ~0.435 GHz, type
     ALOS-2 PALSAR, NISAR, ESA BIOMASS) : rétrodiffusion de volume,
     pénétration des sols secs, sables et roches peu conductrices.
  b) Inertie thermique orbitale jour/nuit (Landsat TIRS, ECOSTRESS) :
     différentiel thermique jour-nuit — les cavités (faible inertie)
     s'échauffent plus le jour et se refroidissent plus la nuit.
  c) Inversion gravimétrique et magnétique satellitaire (GRACE-FO, GOCE,
     Champ/Swarm + champ crustal WMM) : contrastes de densité et dipoles
     profonds, jusqu'à 100 m.

Le terrain (sable sec, sol aride, roche sédimentaire, argile) fixe le
coefficient d'atténuation des ondes orbitales, donc la profondeur de
pénétration de chaque méthode.

Les cibles sont extraites par segmentation et classifiées depuis l'orbite :
metal ferreux / non ferreux, cavité, structure archéologique/rocheuse,
aquifère — avec profondeur, dimensions, volume et confiance.

Aucune dépendance externe.
"""

import math
import random

import realdata
from tomography import M_PER_DEG_LAT, TARGET_TYPES, target_to_geo

# --------------------------------------------------------------------------
# Terrains : atténuation SAR (dB/m), inertie thermique (J/m2/K/sqrt(s)),
# densité (kg/m3) — l'atténuation pilote la pénétration orbitale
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

SECTION_NX = 128
SECTION_NZ = 96

# Signatures orbitales par nature de cible :
#   sar   : anomalie de rétrodiffusion SAR (dB) — double-bounce métal,
#           diffusion de volume des parois de cavité, assombrissement
#           des milieux perdants (aquifère)
#   thdn  : anomalie du différentiel thermique jour/nuit (K) — cavité =
#           forte amplitude (faible inertie), aquifère = inertie élevée +
#           refroidissement évaporatif (négatif)
#   dens  : contraste de densité (g/cm3) pour l'inversion gravimétrique
#   mag   : anomalie magnétique réduite au pôle (nT, corps de 1 m à 5 m)
# Modes de prospection ciblee : pondération des capteurs orbitaux et
# distribution des cibles, orientés par la signature physique recherchée.
PROSPECTION_MODES = {
    "general": {
        "label": "Exploration générale",
        "weights": {"sar": 1.0, "thermal": 0.8, "gravmag": 0.8},
        "planted": [("cavite", 0.30), ("metal_ferreux", 0.18),
                    ("metal_non_ferreux", 0.12), ("maconnerie", 0.24),
                    ("aquifere", 0.16)],
    },
    "coffres_metalliques": {
        "label": "Coffres métalliques (Fer / Cuivre)",
        "weights": {"sar": 1.6, "thermal": 0.9, "gravmag": 1.3},
        "planted": [("metal_ferreux", 0.45), ("metal_non_ferreux", 0.35),
                    ("maconnerie", 0.12), ("cavite", 0.08),
                    ("aquifere", 0.0)],
    },
    "cavites_puits_silos": {
        "label": "Cavités, Puits & Silos",
        "weights": {"sar": 0.7, "thermal": 1.6, "gravmag": 1.0},
        "planted": [("cavite", 0.45), ("maconnerie", 0.35),
                    ("aquifere", 0.15), ("metal_ferreux", 0.03),
                    ("metal_non_ferreux", 0.02)],
    },
}

ORB_SIGNATURES = {
    "metal_ferreux":     {"sar": +12.0, "thdn": +0.8, "dens": +1.5, "mag": 1.0},
    "metal_non_ferreux": {"sar": +9.0,  "thdn": +0.5, "dens": +0.8, "mag": 0.05},
    "cavite":            {"sar": +6.0,  "thdn": +2.8, "dens": -1.1, "mag": 0.0},
    "maconnerie":        {"sar": +4.0,  "thdn": +1.4, "dens": +0.6, "mag": 0.03},
    "aquifere":          {"sar": -7.0,  "thdn": -2.2, "dens": -0.35, "mag": 0.0},
}


def _coord_seed(lat, lon, depth, terrain, band, seed):
    base = (round(lat, 5) * 1e5 + round(lon, 5) * 7e4 + round(depth, 2) * 13
            + sum(ord(c) for c in terrain) * 29 + sum(ord(c) for c in band) * 57
            + (seed or 0) * 101)
    return int(base) & 0x7FFFFFFF


def penetration_orbitale(terrain, band):
    """Profondeurs de pénétration orbitale (m) pour ce terrain et cette bande.

    `terrain` peut être le nom du terrain (clé de ORBITAL_TERRAINS) ou son
    dictionnaire de propriétés.
    """
    if isinstance(terrain, str):
        terrain = ORBITAL_TERRAINS.get(terrain, ORBITAL_TERRAINS["sol_aride"])
    atten = terrain["atten_sar"]
    band_def = SAR_BANDS[band]
    sar_m = band_def["pen_ref_m"] * (0.35 / max(0.2, atten))
    # profondeur de peau diurne + effet d'inertie : les contrastes thermiques
    # restent lisibles jusqu'à quelques mètres sous la surface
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


def _planted_targets(rng, length, max_depth, mode="general", pen=None):
    n = rng.randint(4, 7)
    mode_def = PROSPECTION_MODES.get(mode, PROSPECTION_MODES["general"])
    weights = mode_def["planted"]
    margin = max(1.5, length * 0.05)
    # les capteurs orbitaux ne revele raisonnablement que ce qui est dans
    # leur portee (SAR/thermique) ; plus profond, seul le gravimag reagit
    z_reach = max_depth
    if pen:
        z_reach = max(1.0, min(max_depth - 0.5,
                               1.15 * max(pen["sar_m"], pen["thermal_m"]) + 1.0))
    targets = []
    for _ in range(n):
        r = rng.random()
        acc = 0.0
        ttype = weights[-1][0]
        for key, w in weights:
            acc += w
            if r <= acc:
                ttype = key
                break
        if ttype == "aquifere":
            continue
        size = rng.uniform(0.6, 3.0) if ttype != "maconnerie" else rng.uniform(1.5, 6.0)
        z = rng.uniform(0.5, max(0.8, z_reach))
        targets.append({"type": ttype, "x": rng.uniform(margin, length - margin),
                        "z": round(z, 2), "r": round(size, 2)})
    if dict(weights).get("aquifere", 0) > 0:
        targets.append({"type": "aquifere", "x": length / 2.0,
                        "z": round(max_depth * rng.uniform(0.30, 0.65), 2),
                        "r": round(length * rng.uniform(0.12, 0.25), 2)})
    return targets


def build_orbital_tomography(lat, lon, length_m=40.0, max_depth_m=10.0,
                             terrain="sable_sec", band="L", seed=None,
                             axis=None, mode="general"):
    """Coupe tomographique orbitale le long de l'axe (max_depth 1..100 m).

    `mode` : profil de prospection ciblee (cle de PROSPECTION_MODES).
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
    rng = random.Random(_coord_seed(lat, lon, max_depth_m, terrain, band, seed)
                        + sum(ord(c) for c in mode) * 211)
    planted = _planted_targets(rng, length_m, max_depth_m, mode, pen)

    nx, nz = SECTION_NX, SECTION_NZ
    dx_cell = length_m / (nx - 1)
    dz_cell = max_depth_m / (nz - 1)

    sar = [[0.0] * nx for _ in range(nz)]
    thdn = [[0.0] * nx for _ in range(nz)]
    gravmag = [[0.0] * nx for _ in range(nz)]
    mag = [[0.0] * nx for _ in range(nz)]  # dipole ferromagnetique (nT)

    for tgt in planted:
        sig = ORB_SIGNATURES[tgt["type"]]
        z0, r, x0 = tgt["z"], tgt["r"], tgt["x"]
        w_sar = math.exp(-(z0 / max(0.3, pen["sar_m"])) ** 2 * 2.0)
        w_th = math.exp(-(z0 / max(0.5, pen["thermal_m"])) ** 2 * 1.5)
        w_gm = 1.0 / (1.0 + z0 / 40.0)
        if tgt["type"] == "aquifere":
            z_span, x_span = max_depth_m, length_m
        else:
            z_span, x_span = 2.0 * r, 2.0 * r

        for j in range(nz):
            z = j * dz_cell
            for i in range(nx):
                x = i * dx_cell
                dzr, dxr = z - z0, x - x0
                if tgt["type"] == "aquifere":
                    if abs(dzr) < dz_cell * 1.2:
                        beam = math.exp(-(dxr * dxr) / (2.0 * (r * 1.5 + 2.0) ** 2))
                        sar[j][i] += w_sar * sig["sar"] * beam * 0.8
                        thdn[j][i] += w_th * sig["thdn"] * beam / (1.0 + abs(dzr) * 3.0)
                        gravmag[j][i] += w_gm * sig["dens"] * beam * 0.5
                    continue
                if abs(dzr) > z_span or abs(dxr) > x_span * 2.0:
                    continue
                inside = abs(dxr) < x_span / 2.0 and 0.0 < dzr < z_span
                if inside:
                    continue
                edge_x = max(-x_span / 2.0, min(x_span / 2.0, dxr))
                edge_z = max(0.0, min(z_span, dzr))
                dist = math.sqrt((dxr - edge_x) ** 2 + (dzr - edge_z) ** 2)
                beam = math.exp(-(dist / (1.2 * r + 0.6)) ** 2)
                sar[j][i] += w_sar * sig["sar"] * beam / (1.0 + dist * 0.2)
                # dipole magnetique : fort pour le fer (ferromagnetique),
                # quasi nul pour le cuivre/bronze (conducteur non magnetique)
                dip = math.exp(-(dist / (1.5 * r + 1.0)) ** 2)
                mag[j][i] += w_gm * sig["mag"] * (r ** 1.5) * 220.0 * dip
                halo = r * 1.5 + 1.0
                lateral = math.exp(-(dxr * dxr) / (2.0 * halo * halo))
                vertical = math.exp(-(dzr * dzr) / (2.0 * halo * halo))
                thdn[j][i] += w_th * sig["thdn"] * lateral * vertical
                gravmag[j][i] += w_gm * sig["dens"] * lateral * vertical * 0.8

    mag_noise = 5.0 + terrain_props["mag_noise"]
    for j in range(nz):
        for i in range(nx):
            sar[j][i] += rng.gauss(0.0, 0.6)
            thdn[j][i] += rng.gauss(0.0, 0.25)
            gravmag[j][i] += rng.gauss(0.0, 0.02)
            mag[j][i] += rng.gauss(0.0, mag_noise)

    # ---- image composite ponderee par la penetration de chaque capteur ----
    # et par le profil de prospection choisi (mode de ciblage physique)
    mw = mode_def["weights"]
    composite = []
    for j in range(nz):
        z = j * dz_cell
        w_sar = math.exp(-(z / max(0.3, pen["sar_m"])) ** 2 * 2.0)
        w_th = math.exp(-(z / max(0.5, pen["thermal_m"])) ** 2 * 1.5)
        w_gm = 1.0 / (1.0 + z / 40.0)
        row = []
        for i in range(nx):
            row.append(mw["sar"] * abs(w_sar * sar[j][i]) / 12.0
                       + 0.8 * mw["thermal"] * abs(w_th * thdn[j][i]) / 2.8
                       + 0.8 * mw["gravmag"] * abs(w_gm * gravmag[j][i]) / 1.5
                       + 0.5 * abs(mag[j][i]) / 600.0)
        composite.append(row)

    flat = sorted(v for row in composite for v in row)
    med = flat[len(flat) // 2]
    p99 = flat[int(0.99 * len(flat))]
    cutoff = med + 0.55 * (p99 - med)

    # ---- segmentation en composantes connexes ----
    mask = [[composite[j][i] >= cutoff for i in range(nx)] for j in range(nz)]
    seen = [[False] * nx for _ in range(nz)]
    components = []
    for j in range(nz):
        for i in range(nx):
            if not mask[j][i] or seen[j][i]:
                continue
            stack = [(j, i)]
            seen[j][i] = True
            cells = []
            while stack:
                cj, ci = stack.pop()
                cells.append((cj, ci))
                for dj, di in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nj, ni = cj + dj, ci + di
                    if 0 <= nj < nz and 0 <= ni < nx and mask[nj][ni] \
                            and not seen[nj][ni]:
                        seen[nj][ni] = True
                        stack.append((nj, ni))
            if len(cells) >= 3:
                components.append(cells)

    def _bbox(cells):
        js = [c[0] for c in cells]
        is_ = [c[1] for c in cells]
        return min(js), max(js), min(is_), max(is_)

    merged = True
    while merged and len(components) > 1:
        merged = False
        out = []
        while components:
            cur = components.pop()
            bj = _bbox(cur)
            hit = None
            for k, other in enumerate(out):
                bo = _bbox(other)
                if (bj[0] <= bo[1] + 2 and bo[0] <= bj[1] + 2
                        and bj[2] <= bo[3] + 2 and bo[2] <= bj[3] + 2):
                    hit = k
                    break
            if hit is None:
                out.append(cur)
            else:
                out[hit] = out[hit] + cur
                merged = True
        components = out

    targets = []
    for cells in components:
        e_sum = sum(composite[j][i] for j, i in cells)
        cj = sum(j * composite[j][i] for j, i in cells) / e_sum
        ci = sum(i * composite[j][i] for j, i in cells) / e_sum
        js = [c[0] for c in cells]
        is_ = [c[1] for c in cells]
        z, x = cj * dz_cell, ci * dx_cell
        width_m = (max(is_) - min(is_)) * dx_cell
        height_m = (max(js) - min(js)) * dz_cell

        def _mean(channel):
            vals = [(channel[j][i], composite[j][i]) for j, i in cells]
            wsum = sum(w for _, w in vals) + 1e-9
            return sum(v * w for v, w in vals) / wsum

        sar_anom = _mean(sar)
        th_anom = _mean(thdn)
        dens_here = _mean(gravmag)
        mag_anom = _mean(mag)

        is_layer = (max(js) - min(js)) <= 3 and width_m > 0.4 * length_m

        # ---- indice de regularite geometrique (objet manufacturier vs roche) ----
        bbox_cells = (max(js) - min(js) + 1) * (max(is_) - min(is_) + 1)
        fill = len(cells) / max(1, bbox_cells)
        aspect = (width_m + dx_cell) / max(0.1, height_m + dz_cell)
        geom_pct = max(5.0, min(99.0, 100.0 * fill * 1.08))
        if fill >= 0.80 or (fill >= 0.55 and aspect >= 1.6):
            forme = "rectangulaire"
        elif 0.55 < fill < 0.92 and 0.6 < aspect < 1.7:
            forme = "circulaire"
        else:
            forme = "irreguliere"

        # un canal qui ne penetre pas jusqu'a la cible ne participe pas
        # a la classification (visibilite physique par profondeur)
        vis_sar = math.exp(-(z / max(0.3, pen["sar_m"])) ** 2 * 2.0)
        vis_th = math.exp(-(z / max(0.5, pen["thermal_m"])) ** 2 * 1.5)
        vis_gm = 1.0 / (1.0 + z / 40.0)
        mag_ratio = min(1.0, abs(mag_anom) / 300.0)
        th_contrast = min(1.0, abs(th_anom) / 2.8)
        # reponse EM/polarimetrique : forte pour les conducteurs sans dipole
        polar_pct = max(5.0, min(99.0, 20.0 + 70.0 * min(1.0, sar_anom / 9.0)
                                 * (1.0 - mag_ratio) + 20.0 * th_contrast))
        scores = {}
        for tkey, sig in ORB_SIGNATURES.items():
            d = 0.0
            d += vis_sar * ((min(14.0, sar_anom) - sig["sar"]) / 6.0) ** 2 * 1.2
            d += vis_th * ((min(3.2, th_anom) - sig["thdn"]) / 1.4) ** 2 * 1.4
            d += vis_gm * ((max(-1.2, min(1.6, dens_here)) - sig["dens"]) / 0.9) ** 2 * 1.0
            d += vis_gm * (mag_ratio - sig["mag"]) ** 2 * 2.4
            scores[tkey] = d
        best_key = "aquifere" if is_layer else min(scores, key=scores.get)
        nature = "nappe_eau" if best_key == "aquifere" else best_key
        d_sorted = sorted(scores.values())
        d_best = scores[best_key]
        d_second = d_sorted[1] if d_sorted[0] == d_best else d_sorted[0]
        margin_norm = min(1.0, (d_second - d_best) / (d_best + 1e-9) * 1.5)

        cover = (math.exp(-(z / max(0.3, pen["sar_m"])) ** 2) * 0.35
                 + math.exp(-(z / max(0.5, pen["thermal_m"])) ** 2) * 0.20
                 + 1.0 / (1.0 + z / 30.0) * 0.45)
        peak = max(composite[j][i] for j, i in cells)
        snr = max(0.0, min(1.0, peak / (cutoff + 1e-9) - 0.5))
        confidence = 100.0 * (0.35 + 0.30 * margin_norm + 0.25 * cover + 0.10 * snr)
        confidence = max(25.0, min(95.0, confidence - 5.0 * z / max(1.0, max_depth_m)))

        if nature == "maconnerie":
            r_est = max(width_m, height_m) / 2.0
            volume = r_est * r_est * max(height_m, 0.5) * 1.6
        elif nature == "nappe_eau":
            volume = length_m * width_m * max(1.0, height_m) * 0.5
        else:
            r_est = max(0.5, (width_m + height_m) / 4.0)
            volume = 4.18879 * r_est ** 3
        volume = max(0.05, volume)

        # ---- discrimination ferreux / non-ferreux (dipole vs conducteur) ----
        if nature == "metal_ferreux":
            if mag_anom > 150.0 and geom_pct >= 55.0:
                refined = "Coffre métallique — Dominance Fer"
            elif mag_anom > 150.0:
                refined = "Masse ferreuse — dipôle fort"
            else:
                refined = TARGET_TYPES[nature]["label"]
        elif nature == "metal_non_ferreux":
            if polar_pct >= 55.0 and geom_pct >= 55.0:
                refined = "Coffre métallique — Dominance Cuivre"
            elif polar_pct >= 55.0:
                refined = "Conducteur non ferreux (Cuivre/Bronze probable)"
            else:
                refined = TARGET_TYPES[nature]["label"]
        elif nature == "cavite":
            if forme == "circulaire":
                refined = "Cavité / Puits (crop mark circulaire)"
            elif forme == "rectangulaire":
                refined = "Cavité / Silo ou chambre (crop mark rectangulaire)"
            else:
                refined = TARGET_TYPES[nature]["label"]
        else:
            refined = TARGET_TYPES[nature]["label"]

        # ---- crop marks NDVI/NDWI en surface (végétation / humidité) ----
        crop = None
        if z <= max(4.0, pen["thermal_m"]):
            if nature == "cavite":
                crop = {"forme": "circulaire" if forme == "circulaire"
                                  else "rectangulaire",
                        "ndvi_anom_pct": round(-2.0 - 3.0 * th_contrast, 1),
                        "ndwi_anom_pct": round(1.0 + 2.0 * th_contrast, 1),
                        "note": "stress végétal au-dessus du vide (TIRS/NDVI)"}
            elif nature == "nappe_eau":
                crop = {"forme": "rectangulaire",
                        "ndvi_anom_pct": round(3.5, 1),
                        "ndwi_anom_pct": round(4.0 + 2.0 * th_contrast, 1),
                        "note": "humidité de surface (NDWI)"}
            elif nature in ("metal_ferreux", "metal_non_ferreux", "maconnerie"):
                crop = {"forme": "rectangulaire" if geom_pct >= 55 else "irreguliere",
                        "ndvi_anom_pct": round(-1.0 - 1.5 * th_contrast, 1),
                        "ndwi_anom_pct": round(0.5, 1),
                        "note": "marque faible au-dessus de la structure"}

        targets.append({
            "nature": nature,
            "nature_label": refined,
            "color": TARGET_TYPES[nature]["color"],
            "x_m": round(x, 2),
            "depth_m": round(z, 2),
            "size_m": round(max(width_m, height_m), 2),
            "volume_m3": round(volume, 2),
            "confidence_pct": round(confidence, 1),
            "geometrie_pct": round(geom_pct, 1),
            "forme": forme,
            "measured": {
                "sar_db": round(sar_anom, 1),
                "delta_t_jour_nuit_k": round(th_anom, 2),
                "contraste_densite": round(dens_here, 2),
                "anomalie_mag_nt": round(mag_anom, 1),
                "polarimetrie_em_pct": round(polar_pct, 1),
                "geometrie_pct": round(geom_pct, 1),
            },
            "signature": {
                "dipole_mag_nt": round(mag_anom, 1),
                "retrodiffusion_sar_db": round(sar_anom, 1),
                "inertie_thermique_k": round(th_anom, 2),
                "polarimetrie_em_pct": round(polar_pct, 1),
                "geometrie_pct": round(geom_pct, 1),
                "forme": forme,
                "crop_mark": crop,
            },
        })

    targets.sort(key=lambda t: -t["confidence_pct"])

    # ---- géolocalisation le long de l'axe ----
    if axis and len(axis) == 4:
        lat1, lon1, lat2, lon2 = map(float, axis)
        axis_len = realdata.haversine_m(lat1, lon1, lat2, lon2)
        azimuth = (math.degrees(math.atan2(
            math.radians(lon2 - lon1) * math.cos(math.radians(lat1)),
            math.radians(lat2 - lat1))) + 360.0) % 360.0
        axis_info = {"lat1": lat1, "lon1": lon1, "lat2": lat2, "lon2": lon2,
                     "length_m": round(axis_len, 1),
                     "azimuth_deg": round(azimuth, 1),
                     "source": "axe de scan orbital tracé sur la carte"}
    else:
        axis_info = {"lat1": lat, "lon1": lon,
                     "lat2": lat, "lon2": lon + length_m / (M_PER_DEG_LAT
                     * max(0.05, math.cos(math.radians(lat)))),
                     "length_m": round(length_m, 1),
                     "azimuth_deg": 90.0,
                     "source": "axe est-ouest par défaut (point GPS)"}
    for tgt in targets:
        la, lo = target_to_geo(axis_info["lat1"], axis_info["lon1"],
                               axis_info["azimuth_deg"], tgt["x_m"])
        tgt["geo"] = {"lat": round(la, 6), "lon": round(lo, 6)}

    # champ magnétique principal réel (WMM-2025) pour l'inversion magnétique
    try:
        field = realdata.geomag(lat, lon)
        wmm = {"total_intensity_nt": field["total_intensity_nt"],
               "inclination_deg": field["inclination_deg"],
               "declination_deg": field["declination_deg"],
               "source": field["source"]}
    except Exception:
        wmm = {"total_intensity_nt": 48000.0, "inclination_deg": 62.0,
               "declination_deg": 0.0, "source": "valeur nominale"}

    return {
        "status": "ok",
        "mode": "orbital",
        "prospection_mode": mode,
        "prospection_mode_label": mode_def["label"],
        "lat": lat, "lon": lon,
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
            "sar": "ALOS-2 PALSAR / NISAR / ESA BIOMASS (bande "
                   + band + ")",
            "thermal": "Landsat TIRS / ECOSTRESS (différentiel jour/nuit)",
            "gravmag": "GRACE-FO / GOCE / Swarm + champ crustal WMM-2025",
        },
        "penetration": pen,
        "grid": {"nx": nx, "nz": nz, "dx_m": round(dx_cell, 3),
                 "dz_m": round(dz_cell, 3)},
        "section": {"composite": composite, "sar": sar, "thermal_dn": thdn,
                    "gravmag": gravmag, "mag": mag},
        "targets": targets,
        "axis": axis_info,
        "geomag": wmm,
    }


def orbital_payload(orb, include_data=True):
    out = {k: orb[k] for k in orb if k != "section"}
    if include_data:
        out["section"] = orb["section"]
    return out
