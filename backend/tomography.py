"""
Tomographie du sous-sol et pénétration profonde pour GeoDetect.

Combine trois methodes virtuelles le long d'un axe de prospection :
  - GPR (georadar)          : reflexivite dielectrique, resolution cm,
                              penetration limitee par l'attenuation du sol ;
  - EMI (induction electromagnetique) : conductivite apparente,
                              sensible aux metaux et nappes ;
  - Inversion gravime/mag   : contraste de densite + dipole magnetique,
                              atteinte profonde (jusqu'a 100 m).

Les objets sont plantes de facon deterministe (seed = f(lat, lon, profondeur,
sol)), les trois mesures synthetiques sont construites a partir des
signatures physiques, puis les cibles sont extraites et classees
automatiquement (ferreux / non-ferreux / cavite / maconnerie-roche / nappe)
avec profondeur, volume et confiance.

Aucune dependance externe.
"""

import math
import random

from wmm import wmm_elements
import realdata

M_PER_DEG_LAT = 111320.0

# --------------------------------------------------------------------------
# Sols : epsr (permittivite), cond (mS/m), atten (dB/m a 100 MHz), densite
# --------------------------------------------------------------------------

TOMO_SOILS = {
    "sable_sec":      {"label": "Sable sec",             "epsr": 4.0,  "v_m_ns": 0.150,
                       "cond_ms_m": 0.5,  "atten": 0.55, "density": 1600, "mag_noise": 1.2},
    "sable_humide":   {"label": "Sable humide",          "epsr": 9.0,  "v_m_ns": 0.100,
                       "cond_ms_m": 8.0,  "atten": 1.0,  "density": 1800, "mag_noise": 2.2},
    "sol_humide":     {"label": "Sol humide / nappe proche", "epsr": 16.0, "v_m_ns": 0.075,
                       "cond_ms_m": 35.0, "atten": 1.7,  "density": 1750, "mag_noise": 3.2},
    "argile":         {"label": "Argile",                "epsr": 20.0, "v_m_ns": 0.067,
                       "cond_ms_m": 60.0, "atten": 2.6,  "density": 1500, "mag_noise": 3.8},
    "roche_calcaire": {"label": "Roche calcaire",        "epsr": 7.0,  "v_m_ns": 0.113,
                       "cond_ms_m": 0.3,  "atten": 0.8,  "density": 2450, "mag_noise": 0.9},
}

# Penetration GPR de reference (m) dans un sol d'attenuation 1.0, par antenne
GPR_PEN_REF_M = {100: 20.0, 200: 12.0, 400: 6.0, 900: 2.5}
# Portee EMI (induction, dipole horizontal) et potentielle (grav/mag)
EMI_DEPTH_M = 8.0
POT_DEPTH_M = 120.0

TARGET_TYPES = {
    "metal_ferreux":    {"label": "M\u00e9tal ferreux", "color": "#ef4444"},
    "metal_non_ferreux": {"label": "M\u00e9tal non ferreux", "color": "#f59e0b"},
    "cavite":           {"label": "Cavit\u00e9 / vide", "color": "#38bdf8"},
    "maconnerie":       {"label": "Structure ma\u00e7onn\u00e9e / rocheuse", "color": "#a78bfa"},
    "nappe_eau":        {"label": "Nappe d'eau", "color": "#22d3ee"},
}

# Signatures physiques par type de cible :
#   refl    : amplitude GPR (positive = toit clair, negative = conducteur)
#   ring    : trainee d'ondes multiples (metal)
#   double_ : echo double (fond de cavite)
#   cond_x  : multiplicateur de conductivite apparente
#   mag     : anomalie magnetique (nT a 3 m, corps de rayon 1 m, ferreux)
#   dens    : contraste de densite (g/cm3) pour l'inversion gravime
#   halo    : dispersion laterale EMI/potentielle (m)
SIGNATURES = {
    "metal_ferreux":     {"refl": -1.6, "ring": 0.55, "double_": 0.0, "cond_x": 3.5,
                          "mag": 900.0, "dens": +1.5, "halo": 2.5},
    "metal_non_ferreux": {"refl": -1.2, "ring": 0.35, "double_": 0.0, "cond_x": 2.2,
                          "mag": 40.0,  "dens": +0.8, "halo": 2.0},
    "cavite":            {"refl": +1.0, "ring": 0.0,  "double_": 0.8, "cond_x": 0.3,
                          "mag": 0.0,   "dens": -1.1, "halo": 2.0},
    "maconnerie":        {"refl": +0.55, "ring": 0.0, "double_": 0.2, "cond_x": 1.25,
                          "mag": 25.0,  "dens": +0.6, "halo": 3.5},
    "nappe_eau":         {"refl": +0.4, "ring": 0.0,  "double_": 0.1, "cond_x": 4.0,
                          "mag": 0.0,   "dens": -0.35, "halo": 8.0},
}

SECTION_NX = 128
SECTION_NZ = 96


def _coord_seed(lat, lon, depth, soil, seed):
    base = (round(lat, 5) * 1e5 + round(lon, 5) * 7e4 + round(depth, 2) * 13
            + sum(ord(c) for c in soil) * 31 + (seed or 0) * 101)
    return int(base) & 0x7FFFFFFF


def penetration(freq_mhz, soil):
    """Profondeurs de penetration (m) par methode pour ce sol/frequence."""
    atten = soil["atten"]
    gpr_max = GPR_PEN_REF_M.get(int(freq_mhz), 6.0) / max(0.3, atten)
    emi_max = EMI_DEPTH_M / (0.6 + 0.4 * soil["cond_ms_m"] / 60.0)
    return {
        "gpr_m": round(gpr_max, 1),
        "emi_m": round(emi_max, 1),
        "gravmag_m": round(POT_DEPTH_M, 1),
        "note": ("GPR limite par l'attenuation (dB/m) du sol ; EMI par la "
                 "conductivite (effet d'ecran electromagnetique) ; "
                 "gravimagnique limite par la taille de la cible."),
    }


def _planted_targets(rng, length, max_depth, soil_key):
    """Objets enfouis deterministes avec types physiquement plausibles."""
    n = rng.randint(4, 7)
    targets = []
    weights = [("cavite", 0.28), ("metal_ferreux", 0.20), ("metal_non_ferreux", 0.14),
               ("maconnerie", 0.22), ("nappe_eau", 0.16)]
    margin = max(1.5, length * 0.05)
    for _ in range(n):
        r = rng.random()
        acc = 0.0
        ttype = weights[-1][0]
        for key, w in weights:
            acc += w
            if r <= acc:
                ttype = key
                break
        if ttype == "nappe_eau":
            continue
        size = rng.uniform(0.4, 2.2) if ttype != "maconnerie" else rng.uniform(1.0, 4.0)
        z = rng.uniform(0.5, max(0.8, max_depth - 0.3))
        targets.append({
            "type": ttype,
            "x": rng.uniform(margin, length - margin),
            "z": round(z, 2),
            "r": round(size, 2),
        })
    # nappe : couche planaire continue a une profondeur donnee
    targets.append({
        "type": "nappe_eau",
        "x": length / 2.0,
        "z": round(max_depth * rng.uniform(0.35, 0.7), 2),
        "r": round(length * rng.uniform(0.12, 0.25), 2),
    })
    return targets


def _gpr_contribution(sig, dx, dz, r, dt_cell):
    """Reflexivite GPR d'une cible au point relatif (dx, dz) [m]."""
    dist = math.sqrt(dx * dx + dz * dz)
    beam = math.exp(-(dist / (1.2 * r + 0.6)) ** 2)
    amp = sig["refl"] * beam / (1.0 + dist * 0.25)
    if sig["double_"] > 0 and dz > r * 0.8:
        amp += sig["double_"] * beam * 0.7
    if sig["ring"] > 0:
        amp += sig["ring"] * beam * 0.5
    return amp


def build_tomography(lat, lon, length_m=40.0, max_depth_m=10.0, soil="sable_humide",
                     freq_mhz=0, seed=None, axis=None):
    """Construit la coupe tomographique et les cibles detectees.

    freq_mhz = 0 -> frequence automatique adaptee a la profondeur demandee.
    axis = (lat1, lon1, lat2, lon2) : axe de prospection mesure sur la carte
           (les cibles sont geolocalisees le long de cet axe).
    """
    if soil not in TOMO_SOILS:
        soil = "sable_humide"
    soil_props = TOMO_SOILS[soil]
    length_m = max(5.0, min(500.0, float(length_m)))
    max_depth_m = max(0.5, min(100.0, float(max_depth_m)))

    if not freq_mhz or int(freq_mhz) not in GPR_PEN_REF_M:
        # antenne adaptee : plus le sol attenuant et la cible profonde, plus basse freq
        f = 100 if max_depth_m > 8.0 else (200 if max_depth_m > 4.0 else 400)
    else:
        f = int(freq_mhz)

    pen = penetration(f, soil_props)
    v = soil_props["v_m_ns"]
    rng = random.Random(_coord_seed(lat, lon, max_depth_m, soil, seed))
    planted = _planted_targets(rng, length_m, max_depth_m, soil)

    nx, nz = SECTION_NX, SECTION_NZ
    dx_cell = length_m / (nx - 1)
    dz_cell = max_depth_m / (nz - 1)

    gpr = [[0.0] * nx for _ in range(nz)]
    emi = [[0.0] * nx for _ in range(nz)]
    pot = [[0.0] * nx for _ in range(nz)]

    for tgt in planted:
        sig = SIGNATURES[tgt["type"]]
        z0 = tgt["z"]
        r = tgt["r"]
        x0 = tgt["x"]
        # attenuation de la methode selon la profondeur
        w_gpr = math.exp(-(z0 / max(0.5, pen["gpr_m"])) ** 2 * 2.0)
        w_emi = math.exp(-(z0 / max(0.5, pen["emi_m"])) ** 2 * 1.2)
        w_pot = 1.0 / (1.0 + z0 / 40.0)
        # extension verticale de la cible
        if tgt["type"] == "nappe_eau":
            z_span = max_depth_m  # couche planaire jusqu'au fond
            x_span = length_m
        else:
            z_span = 2.0 * r
            x_span = 2.0 * r

        for j in range(nz):
            z = j * dz_cell
            for i in range(nx):
                x = i * dx_cell
                dzr = z - z0
                dxr = x - x0
                if tgt["type"] == "nappe_eau":
                    if abs(dzr) < dz_cell * 1.2:
                        dist = abs(dxr)
                        beam = math.exp(-(dist / (r * 1.5 + 2.0)) ** 2)
                        gpr[j][i] += w_gpr * sig["refl"] * beam * 0.8
                        emi[j][i] += w_emi * (sig["cond_x"] - 1.0) * beam / (1.0 + abs(dzr) * 4.0)
                        pot[j][i] += w_pot * sig["dens"] * beam * 0.5
                    continue
                if abs(dzr) > z_span or abs(dxr) > x_span * 2.5:
                    continue
                inside = abs(dxr) < x_span / 2.0 and 0.0 < dzr < z_span
                if inside:
                    continue  # interieur de la cible : pas de reflexion interne
                # diffusion depuis la bordure la plus proche
                edge_x = max(-x_span / 2.0, min(x_span / 2.0, dxr))
                edge_z = max(0.0, min(z_span, dzr))
                g = _gpr_contribution(sig, dxr - edge_x, dzr - edge_z, r, dz_cell)
                gpr[j][i] += w_gpr * g
                lateral = math.exp(-(dxr * dxr) / (2.0 * sig["halo"] ** 2))
                vertical = math.exp(-(dzr * dzr) / (2.0 * sig["halo"] ** 2))
                emi[j][i] += w_emi * (sig["cond_x"] - 1.0) * lateral * vertical
                pot[j][i] += w_pot * sig["dens"] * lateral * vertical * 0.8

    # bruit de mesure
    noise_g = soil_props["mag_noise"] / 60.0
    for j in range(nz):
        for i in range(nx):
            gpr[j][i] += rng.gauss(0.0, 0.05 * noise_g * 2.0)
            emi[j][i] += rng.gauss(0.0, 0.04)
            pot[j][i] += rng.gauss(0.0, 0.02)

    # ---- image composite ponderee par la couverture de chaque methode ----
    composite = []
    for j in range(nz):
        z = j * dz_cell
        w_gpr = math.exp(-(z / max(0.5, pen["gpr_m"])) ** 2 * 2.0)
        w_emi = math.exp(-(z / max(0.5, pen["emi_m"])) ** 2 * 1.2)
        w_pot = 1.0 / (1.0 + z / 40.0)
        row = []
        for i in range(nx):
            row.append(abs(w_gpr * gpr[j][i]) + 0.5 * abs(w_emi * emi[j][i])
                       + 0.5 * abs(w_pot * pot[j][i]))
        composite.append(row)

    flat = sorted(vv for row in composite for vv in row)
    med = flat[len(flat) // 2]
    p99 = flat[int(0.99 * len(flat))]
    cutoff = med + 0.7 * (p99 - med)

    # ---- extraction des cibles : composantes connexes du composite ----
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

    # fusion des composantes proches (meme cible fragmentee)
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
        # centroide energie-pondere
        e_sum = sum(composite[j][i] for j, i in cells)
        cj = sum(j * composite[j][i] for j, i in cells) / e_sum
        ci = sum(i * composite[j][i] for j, i in cells) / e_sum
        js = [c[0] for c in cells]
        is_ = [c[1] for c in cells]
        z = cj * dz_cell
        x = ci * dx_cell
        width_cells = max(is_) - min(is_)
        height_cells = max(js) - min(js)
        width_m = width_cells * dx_cell
        height_m = height_cells * dz_cell

        # traits mesures moyens sur la composante
        top_j = min(js)
        refl_vals = [gpr[j][i] for j, i in cells if j <= top_j + 1]
        refl_top = sum(refl_vals) / len(refl_vals)
        cond_vals = [emi[j][i] for j, i in cells]
        cond_anom = sum(cond_vals) / len(cond_vals)
        pot_vals = [pot[j][i] for j, i in cells]
        dens_here = sum(pot_vals) / len(pot_vals)
        mag_here = abs(dens_here) * 300.0 * (2.0 + z) / 2.0
        cond_local = 1.0 + cond_anom
        # echo double sous la composante (fond de cavite)
        j2 = min(nz - 1, max(js) + max(1, int(1.0 / dz_cell)))
        i0 = min(nx - 1, max(0, int(ci)))
        double_echo = 0.0
        if gpr[j2][i0] < 0 and refl_top > 0:
            double_echo = -gpr[j2][i0] / (refl_top + 1e-9)

        # forme : couche planaire etendue = nappe
        is_layer = height_cells <= 3 and width_m > 0.4 * length_m

        feats = {
            "refl": -1.0 if refl_top < -0.05 else (0.5 if refl_top > 0.05 else 0.0),
            "double": min(1.0, double_echo),
            "cond": cond_local,
            "mag": mag_here,
            "dens": dens_here,
        }
        scores = {}
        for tkey, sig in SIGNATURES.items():
            d = 0.0
            d += (feats["refl"] - (-1.0 if sig["refl"] < 0 else 0.5)) ** 2 * 1.0
            d += (feats["double"] - sig["double_"]) ** 2 * 1.5
            d += (min(4.0, feats["cond"]) - sig["cond_x"]) ** 2 * 0.15
            d += (min(1.0, feats["mag"] / 900.0)
                  - min(1.0, sig["mag"] / 900.0)) ** 2 * 2.0
            d += (max(-1.0, min(1.0, feats["dens"]))
                  - max(-1.0, min(1.0, sig["dens"] / 1.5))) ** 2 * 1.0
            scores[tkey] = d
        nature = "nappe_eau" if is_layer else min(scores, key=scores.get)
        d_sorted = sorted(scores.values())
        d_best = scores[nature]
        d_second = [v for v in d_sorted if v != d_best] and \
            (d_sorted[1] if d_sorted[0] == d_best else d_sorted[0]) or d_best
        margin_norm = min(1.0, (d_second - d_best) / (d_best + 1e-9) * 1.5)

        cover = (math.exp(-(z / max(0.5, pen["gpr_m"])) ** 2) * 0.35
                 + math.exp(-(z / max(0.5, pen["emi_m"])) ** 2) * 0.20
                 + 1.0 / (1.0 + z / 30.0) * 0.45)
        snr = min(1.0, (k_peak := max(composite[j][i] for j, i in cells)) / (cutoff + 1e-9) - 0.5)
        confidence = 100.0 * (0.35 + 0.30 * margin_norm + 0.25 * cover + 0.10 * snr)
        confidence = max(25.0, min(95.0, confidence - 5.0 * z / max(1.0, max_depth_m)))

        if nature == "maconnerie":
            r_est = max(width_m, height_m) / 2.0
            volume = r_est * r_est * height_m * 1.6
        elif nature == "nappe_eau":
            volume = length_m * width_m * max(1.0, height_m) * 0.5
        else:
            r_est = max(0.4, (width_m + height_m) / 4.0)
            volume = 4.18879 * r_est ** 3
        volume = max(0.05, volume)

        targets.append({
            "nature": nature,
            "nature_label": TARGET_TYPES[nature]["label"],
            "color": TARGET_TYPES[nature]["color"],
            "x_m": round(x, 2),
            "depth_m": round(z, 2),
            "size_m": round(max(width_m, height_m), 2),
            "volume_m3": round(volume, 2),
            "confidence_pct": round(confidence, 1),
            "measured": {
                "reflexion_gpr": round(refl_top, 3),
                "conductivite_apparente_ms_m":
                    round(soil_props["cond_ms_m"] * cond_local, 1),
                "anomalie_mag_nt": round(mag_here, 1),
                "contraste_densite": round(dens_here, 2),
            },
        })

    targets.sort(key=lambda t: -t["confidence_pct"])

    # champ magnetique local reel (WMM-2025) pour orienter l'interpretation
    try:
        field = wmm_elements(lat, lon)
        f_total = field["total_intensity_nt"]
        inclination = field["inclination_deg"]
    except Exception:
        f_total, inclination = 48000.0, 62.0

    # geolocalisation des cibles le long de l'axe mesure (ou E-W par defaut)
    if axis and len(axis) == 4:
        lat1, lon1, lat2, lon2 = map(float, axis)
        axis_len = realdata.haversine_m(lat1, lon1, lat2, lon2)
        azimuth = (math.degrees(math.atan2(
            math.radians(lon2 - lon1) * math.cos(math.radians(lat1)),
            math.radians(lat2 - lat1))) + 360.0) % 360.0
        axis_info = {"lat1": lat1, "lon1": lon1, "lat2": lat2, "lon2": lon2,
                     "length_m": round(axis_len, 1),
                     "azimuth_deg": round(azimuth, 1),
                     "source": "axe mesure sur la carte"}
    else:
        axis_info = {"lat1": lat, "lon1": lon,
                     "lat2": lat, "lon2": lon + length_m / (M_PER_DEG_LAT
                     * max(0.05, math.cos(math.radians(lat)))),
                     "length_m": round(length_m, 1),
                     "azimuth_deg": 90.0,
                     "source": "axe est-ouest par defaut (point GPS)"}
    for tgt in targets:
        la, lo = target_to_geo(axis_info["lat1"], axis_info["lon1"],
                               axis_info["azimuth_deg"], tgt["x_m"])
        tgt["geo"] = {"lat": round(la, 6), "lon": round(lo, 6)}

    result = {
        "status": "ok",
        "axis": axis_info,
        "lat": lat, "lon": lon,
        "length_m": round(length_m, 1),
        "max_depth_m": round(max_depth_m, 1),
        "soil": soil,
        "soil_label": soil_props["label"],
        "soil_props": {"epsr": soil_props["epsr"], "v_m_ns": v,
                       "cond_ms_m": soil_props["cond_ms_m"],
                       "atten_db_m_100mhz": soil_props["atten"],
                       "density_kg_m3": soil_props["density"]},
        "freq_mhz": f,
        "freq_auto": not freq_mhz,
        "penetration": pen,
        "grid": {"nx": nx, "nz": nz, "dx_m": round(dx_cell, 3),
                 "dz_m": round(dz_cell, 3)},
        "section": {
            "composite": composite,
            "gpr": gpr,
            "emi": emi,
            "pot": pot,
        },
        "targets": targets,
        "geomag": {"total_intensity_nt": f_total, "inclination_deg": inclination},
    }
    return result


def tomo_payload(tomo, include_data=True):
    """Payload allégé pour le frontend (donnees de coupe incluses par defaut)."""
    out = {k: tomo[k] for k in tomo if k != "section"}
    if include_data:
        out["section"] = tomo["section"]
    return out


def target_to_geo(lat, lon, azimuth_deg, x_m):
    """Geolocalise un point de l'axe de prospection (x = distance depuis le
    debut de l'axe, azimuth = direction de l'axe depuis le nord)."""
    ang = math.radians(azimuth_deg)
    dy = x_m * math.cos(ang)
    dx = x_m * math.sin(ang)
    la = lat + dy / M_PER_DEG_LAT
    lo = lon + dx / (M_PER_DEG_LAT * max(0.05, math.cos(math.radians(lat))))
    return la, lo
