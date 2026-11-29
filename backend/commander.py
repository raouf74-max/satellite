"""
GeoDetect AI Super-Resolution & Tactical Field Commander.

Trois briques expertes pour GeoDetect :

  1. AI Super-Resolution 4x : pan-sharpening et rehaussement des contours
     d'une coupe orbitale — sur-echantillonnage bilineaire + masque flou
     (unsharp mask) + fusion des gradients des canaux physiques (SAR,
     thermique jour/nuit, gravimag) et, si disponible, du gradient
     d'elevation reelle (Copernicus DEM) comme canal panchromatique.

  2. Fenetre optimale de scan orbital : a partir de donnees reelles
     Open-Meteo (humidite du sol 0-7 cm, precipitations, temperature 2 m),
     calcul d'un INDICE DE PENETRABILITE ORBITALE (0-100 %) : un sol sec
     et une forte amplitude thermique jour/nuit maximisent la penetration
     SAR (constante dielectrique basse) et le contraste d'inertie
     thermique ; la pluie recente degrade les deux canaux.

  3. Grille tactique de verification terrain : pour chaque cible majeure,
     5 waypoints GPS (centre exact + 4 points d'encadrement Nord / Sud /
     Est / Ouest a 5 m), exportables KML/GPX/CSV.

  + fiches d'alerte automatiques (cavites et objets metalliques) avec
    recommandations techniques d'intervention.

Aucune dependance externe.
"""

import math

import realdata

M_PER_DEG_LAT = 111320.0
WAYPOINT_SPACING_M = 5.0

ALERT_NATURES = ("cavite", "metal_ferreux", "metal_non_ferreux",
                 "signature_metallique")

MORPHOLOGIES = {
    "rectangulaire": u"R\u00e9guli\u00e8re \u2014 rectangulaire, angles droits (objet manufactur\u00e9 probable)",
    "circulaire": u"Circulaire \u2014 puits / silo probable",
    "irreguliere": u"Irr\u00e9guli\u00e8re \u2014 morphologie naturelle ou objet d\u00e9form\u00e9",
}

INTERVENTIONS = {
    "metal_ferreux": [
        u"Confirmer au sol par d\u00e9tecteur \u00e0 induction puls\u00e9e (mode ferreux) :"
        u" le dip\u00f4le magn\u00e9tique doit \u00eatre retrouv\u00e9 \u00e0 la position estim\u00e9e.",
        u"V\u00e9rifier le point de masse par pinces amp\u00e8rem\u00e9triques avant toute"
        u" excavation (risque de c\u00e2ble ou canalisation).",
        u"D\u00e9capage vertical prudent en gradins depuis le flanc, jamais au-dessus"
        u" de la cible (charge de couverture).",
    ],
    "metal_non_ferreux": [
        u"Confirmer par conductivim\u00e8tre EMI large gamme : signature conductrice"
        u" sans dip\u00f4le statique = cuivre/bronze probable.",
        u"Balayage en quadrillage serr\u00e9 (1 m) \u00e0 l'induction puls\u00e9e mode"
        u" conducteur pour circonscrire les bords.",
        u"Fouille manuelle \u00e0 la truelle sur les contours avant m\u00e9canisation"
        u" (objet potentiellement patrimonial).",
    ],
    "cavite": [
        u"Ne pas marcher au droit de la cavit\u00e9 : Rayon de s\u00e9curit\u00e9 \u2265"
        u" 1,5 \u00d7 la profondeur estim\u00e9e (risque d'effondrement de toit).",
        u"Confirmer par microgravim\u00e9trie terrestre ou GPR basse fr\u00e9quence"
        u" (200 MHz) en profil crois\u00e9.",
        u"Sonner le toit \u00e0 la barre \u00e0 mine depuis le bord avant toute"
        u" ouverture ; contr\u00f4ler la pr\u00e9sence de gaz (CO2, CH4) avant descente.",
    ],
    "maconnerie": [
        u"D\u00e9gagement superficiel prudent pour r\u00e9v\u00e9ler le parement"
        u" (structure ma\u00e7onn\u00e9e / roche en place).",
        u"Documenter avant fouille : photographies g\u00e9or\u00e9f\u00e9renc\u00e9es et"
        u" relev\u00e9 des angles droits.",
    ],
    "nappe_eau": [
        u"Aquif\u00e8re d\u00e9tect\u00e9 : pi\u00e9zom\u00e8tre de contr\u00f4le recommand\u00e9,"
        u" pas d'intervention d'excavation.",
        u"Analyser la qualit\u00e9 (conductivit\u00e9, nitrates) avant tout usage.",
    ],
    "signature_metallique": [
        u"Signature m\u00e9tallique statistique (Z-score) : confirmer au sol par"
        u" induction puls\u00e9e et conductivim\u00e8tre EMI sur la grille tactique.",
        u"Comparer les bandes spectrales B04/B11/B12 voisines pour exclure"
        u" une simple concentration d'oxydes naturels.",
        u"Si confirm\u00e9 : discrimination ferreux / non-ferreux avant fouille."
        u" (aimant de levage, test de conductivit\u00e9).",
    ],
    "anomalie_minerale": [
        u"Anomalie spectrale min\u00e9rale : v\u00e9rifier la lithologie locale avant"
        u" d'y voir un objet enfoui (alt\u00e9ration naturelle possible).",
        u"Croiser avec le relief r\u00e9siduel et le NDWI pour \u00e9carter un"
        u" artefact d'humidit\u00e9 ou de v\u00e9g\u00e9tation.",
    ],
    "vegetation_anormale": [
        u"Crop mark d\u00e9tect\u00e9 depuis l'orbite : inspection terrain p\u00f4le"
        u" v\u00e9g\u00e9tation (photos g\u00e9or\u00e9f\u00e9renc\u00e9es, quadrillage 1 m).",
        u"Un stress v\u00e9g\u00e9tal circulaire ou rectangulaire peut r\u00e9v\u00e9ler un"
        u" vide ou une structure enfouie \u2014 microgravim\u00e9trie conseill\u00e9e.",
    ],
}


# --------------------------------------------------------------------------
# Grille tactique de verification terrain (5 waypoints)
# --------------------------------------------------------------------------

def tactical_waypoints(lat, lon, spacing_m=WAYPOINT_SPACING_M):
    """Centre exact + 4 points d'encadrement N/S/E/O a `spacing_m`."""
    m_per_deg_lon = M_PER_DEG_LAT * max(0.05, math.cos(math.radians(lat)))
    dlat = spacing_m / M_PER_DEG_LAT
    dlon = spacing_m / m_per_deg_lon
    pts = [
        {"role": "centre", "lat": round(lat, 6), "lon": round(lon, 6)},
        {"role": "nord", "lat": round(lat + dlat, 6), "lon": round(lon, 6)},
        {"role": "sud", "lat": round(lat - dlat, 6), "lon": round(lon, 6)},
        {"role": "est", "lat": round(lat, 6), "lon": round(lon + dlon, 6)},
        {"role": "ouest", "lat": round(lat, 6), "lon": round(lon - dlon, 6)},
    ]
    return {"spacing_m": spacing_m, "points": pts}


def interventions_for(nature):
    return list(INTERVENTIONS.get(nature, INTERVENTIONS["maconnerie"]))


def alert_level(confidence_pct):
    if confidence_pct >= 70.0:
        return "elevee"
    if confidence_pct >= 50.0:
        return "moyenne"
    return "a confirmer"


def enrich_targets(orb):
    """Ajoute a chaque cible orbitale : grille tactique, morphologie,
    recommandations d'intervention et indicateur de fiche d'alerte."""
    for t in orb.get("targets", []):
        g = t.get("geo") or {}
        t["tactical"] = tactical_waypoints(g.get("lat", orb.get("lat", 0.0)),
                                           g.get("lon", orb.get("lon", 0.0)))
        t["morphologie"] = MORPHOLOGIES.get(t.get("forme"),
                                            MORPHOLOGIES["irreguliere"])
        t["recommandations"] = interventions_for(t["nature"])
        t["alert"] = t["nature"] in ALERT_NATURES
        t["alert_level"] = alert_level(t["confidence_pct"]) if t["alert"] else None
    return orb


def build_alerts(orb):
    """Fiches d'alerte (cavites + objets metalliques, toutes formes)."""
    fiches = []
    for i, t in enumerate(orb.get("targets", []), 1):
        if not t.get("alert"):
            continue
        g = t.get("geo") or {}
        fiches.append({
            "index": i,
            "nature": t["nature"],
            "nature_label": t["nature_label"],
            "morphologie": t["morphologie"],
            "forme": t.get("forme", "irreguliere"),
            "depth_m": t["depth_m"],
            "size_m": t["size_m"],
            "volume_m3": t["volume_m3"],
            "confidence_pct": t["confidence_pct"],
            "alert_level": t.get("alert_level"),
            "latitude": g.get("lat"),
            "longitude": g.get("lon"),
            "recommandations": t.get("recommandations", []),
        })
    return fiches


# --------------------------------------------------------------------------
# AI Super-Resolution 4x (pan-sharpening + rehaussement des contours)
# --------------------------------------------------------------------------

def _bilinear_up(grid, fx, fz):
    """Sur-echantillonnage bilineaire d'une grille 2D [ligne][colonne]."""
    src_rows, src_cols = len(grid), len(grid[0])
    out_rows = max(2, int(src_rows * fz))
    out_cols = max(2, int(src_cols * fx))
    out = []
    for jr in range(out_rows):
        fy = jr * (src_rows - 1) / (out_rows - 1)
        j0 = int(fy)
        j1 = min(j0 + 1, src_rows - 1)
        ty = fy - j0
        row = []
        for ir in range(out_cols):
            fxx = ir * (src_cols - 1) / (out_cols - 1)
            i0 = int(fxx)
            i1 = min(i0 + 1, src_cols - 1)
            tx = fxx - i0
            row.append(grid[j0][i0] * (1 - ty) * (1 - tx)
                       + grid[j1][i0] * ty * (1 - tx)
                       + grid[j0][i1] * (1 - ty) * tx
                       + grid[j1][i1] * ty * tx)
        out.append(row)
    return out


def _blur(grid, passes=2):
    """Flou separable [1,2,1]/4 (bords replicates)."""
    rows, cols = len(grid), len(grid[0])
    cur = [row[:] for row in grid]
    for _ in range(passes):
        h = []
        for j in range(rows):
            r = cur[j]
            h.append([r[max(0, i - 1)] * 0.25 + r[i] * 0.5
                      + r[min(cols - 1, i + 1)] * 0.25 for i in range(cols)])
        nxt = []
        for j in range(rows):
            ju, jd = max(0, j - 1), min(rows - 1, j + 1)
            nxt.append([h[ju][i] * 0.25 + h[j][i] * 0.5 + h[jd][i] * 0.25
                        for i in range(cols)])
        cur = nxt
    return cur


def _grad_energy(grid):
    """Energie moyenne du Laplacien (mesure de netteté)."""
    rows, cols = len(grid), len(grid[0])
    total, count = 0.0, 0
    for j in range(1, rows - 1):
        for i in range(1, cols - 1):
            lap = (grid[j - 1][i] + grid[j + 1][i] + grid[j][i - 1]
                   + grid[j][i + 1] - 4.0 * grid[j][i])
            total += lap * lap
            count += 1
    return (total / count) if count else 0.0


def _detail(grid):
    """Gradient fin d'un canal, normalise (pan-chromatic detail)."""
    up = grid
    base = _blur(up)
    rows, cols = len(up), len(up[0])
    det = [[up[j][i] - base[j][i] for i in range(cols)] for j in range(rows)]
    flat = [abs(v) for row in det for v in row]
    mx = max(flat) if flat else 0.0
    if mx <= 1e-12:
        return det
    return [[v / mx for v in row] for row in det]


def super_resolve(section, factor=4, hs_grid=None, amount=0.65):
    """Pan-sharpening 4x d'une coupe orbitale.

    `section` : dict orbital avec composite / sar / thermal_dn / gravmag.
    `hs_grid` : grille d'elevation reelle (canal panchromatique optionnel).
    Retourne un payload avec grilles avant/apres quantifiees 0-255 (plat,
    row-major) + metriques de netteté.
    """
    factor = max(2, min(6, int(factor)))
    composite = section["composite"]
    rows, cols = len(composite), len(composite[0])

    vmin = min(min(r) for r in composite)
    vmax = max(max(r) for r in composite)
    span = max(1e-9, vmax - vmin)

    up = _bilinear_up(composite, factor, factor)
    base = _blur(up)
    n_rows, n_cols = len(up), len(up[0])

    sharp = [[up[j][i] + amount * (up[j][i] - base[j][i])
              for i in range(n_cols)] for j in range(n_rows)]

    # fusion des gradients physiques : SAR + thermique + gravimag
    weights = {"sar": 0.40, "thermal_dn": 0.35, "gravmag": 0.25}
    for key, w in weights.items():
        ch = section.get(key)
        if not ch:
            continue
        det = _detail(_bilinear_up(ch, factor, factor))
        for j in range(n_rows):
            row_s = sharp[j]
            row_d = det[j]
            for i in range(n_cols):
                row_s[i] += w * 0.35 * row_d[i] * span

    # canal panchromatique : gradient d'elevation reelle
    inputs = ["SAR", "thermique jour/nuit", "gravimagnetique"]
    if hs_grid and len(hs_grid) >= 2 and len(hs_grid[0]) >= 2:
        hs = _bilinear_up(hs_grid, n_cols / len(hs_grid[0]),
                          n_rows / len(hs_grid))
        det = _detail(hs)
        for j in range(n_rows):
            row_s = sharp[j]
            row_d = det[j]
            for i in range(n_cols):
                row_s[i] += 0.45 * row_d[i] * span
        inputs.append("elevation reelle (Copernicus DEM)")

    for j in range(n_rows):
        for i in range(n_cols):
            sharp[j][i] = max(vmin, min(vmax, sharp[j][i]))

    energy_before = _grad_energy(up)
    energy_after = _grad_energy(sharp)
    gain = min(999.0, 100.0 * (energy_after / max(1e-12, energy_before) - 1.0))

    def quant(grid):
        return [int(round(255.0 * (v - vmin) / span))
                for row in grid for v in row]

    before = quant(composite)
    after = quant(sharp)

    return {
        "factor": factor,
        "n_before": {"nx": cols, "nz": rows},
        "n_after": {"nx": n_cols, "nz": n_rows},
        "method": (f"AI Super-Resolution {factor}x : sur-echantillonnage "
                   "bilineaire + masque flou (unsharp "
                   f"{amount:.2f}) + pan-sharpening gradients "
                   + " + ".join(inputs)),
        "inputs": inputs,
        "before_flat": before,
        "after_flat": after,
        "value_min": round(vmin, 4),
        "value_max": round(vmax, 4),
        "energy_before": round(energy_before, 6),
        "energy_after": round(energy_after, 6),
        "gain_pct": round(max(0.0, gain), 1),
    }


# --------------------------------------------------------------------------
# Fenetre optimale de scan orbital (conditions physiques reelles)
# --------------------------------------------------------------------------

TERRAIN_PEN_MULT = {
    "sable_sec": 1.00, "sol_aride": 0.85,
    "roche_sedimentaire": 0.60, "argile": 0.25,
}


def penetrability_index(soil_moisture_pct, precip_72h_mm, precip_24h_mm,
                        thermal_amplitude_c, terrain="sol_aride"):
    """Indice de penetrabilite orbitale (0-100 %) + verdict + facteurs."""
    moisture = max(0.0, min(60.0, float(soil_moisture_pct)))
    p72 = max(0.0, float(precip_72h_mm))
    p24 = max(0.0, float(precip_24h_mm))
    amp = float(thermal_amplitude_c)

    mult = TERRAIN_PEN_MULT.get(terrain, 0.70)

    sar_score = 100.0 * (1.0 - min(1.0, moisture / 30.0))
    th_score = max(0.0, min(100.0, amp / 15.0 * 100.0))
    weather = (100.0 - min(100.0, p72 * 6.0) - min(40.0, p24 * 20.0))
    weather = max(0.0, min(100.0, weather))

    index = 0.45 * sar_score * mult + 0.25 * th_score + 0.30 * weather
    index = max(0.0, min(100.0, index))

    if index >= 75.0:
        verdict = "Idéal — scan recommandé maintenant"
    elif index >= 55.0:
        verdict = "Correct — conditions acceptables"
    elif index >= 35.0:
        verdict = "Médiocre — pénétration réduite"
    else:
        verdict = "Déconseillé — attendre une fenêtre plus sèche"

    advice = []
    if moisture > 22.0:
        advice.append(u"Sol humide : la p\u00e9n\u00e9tration SAR est fortement "
                      u"r\u00e9duite (constante di\u00e9lectrique \u00e9lev\u00e9e).")
    if p72 > 8.0:
        advice.append(u"Pluie r\u00e9cente : attendre 24\u201348 h de s\u00e9chage.")
    if p24 > 2.0:
        advice.append(u"Pr\u00e9cipitations annonc\u00e9es : scanner avant la pluie.")
    if amp < 6.0:
        advice.append(u"Faible amplitude thermique jour/nuit : privil\u00e9gier "
                      u"le canal SAR/gravimag.")
    if not advice:
        advice.append(u"Conditions favorables : p\u00e9n\u00e9tration SAR et "
                      u"contraste thermique optimaux.")

    return {
        "index": round(index, 1),
        "verdict": verdict,
        "factors": {
            "soil_moisture_pct": round(moisture, 1),
            "precip_72h_mm": round(p72, 1),
            "precip_24h_mm": round(p24, 1),
            "thermal_amplitude_c": round(amp, 1),
            "terrain": terrain,
            "sar_score": round(sar_score * mult, 1),
            "thermal_score": round(th_score, 1),
            "weather_score": round(weather, 1),
        },
        "advice": advice,
    }


SCAN_WINDOW_URL = ("https://api.open-meteo.com/v1/forecast"
                   "?latitude={lat:.5f}&longitude={lon:.5f}"
                   "&hourly=soil_moisture_0_to_7cm,precipitation,temperature_2m"
                   "&past_days=3&forecast_days=7&timezone=UTC")


def scan_window(lat, lon, terrain="sol_aride", fetcher=None):
    """Fenetre optimale de scan orbital depuis les donnees reelles
    Open-Meteo (humidite du sol, precipitations, temperature)."""
    fetch = fetcher or realdata._http_get_json
    data = fetch(SCAN_WINDOW_URL.format(lat=lat, lon=lon))
    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    sm = hourly.get("soil_moisture_0_to_7cm") or []
    pr = hourly.get("precipitation") or []
    t2m = hourly.get("temperature_2m") or []
    if len(times) < 48 or len(sm) != len(times) or len(t2m) != len(times):
        raise ValueError("reponse Open-Meteo inattendue")

    n = len(times)
    moist = [float(v) * 100.0 for v in sm if v is not None]
    if not moist:
        raise ValueError("humidite du sol indisponible")

    current_moist = sum(moist[-24:]) / min(24, len(moist))
    p72 = sum(float(v) for v in pr[:72] if v is not None)

    days = []
    day_index = {}
    for k, t in enumerate(times):
        day = t[:10]
        day_index.setdefault(day, []).append(k)
    for day, ks in sorted(day_index.items()):
        day_sm = [float(sm[k]) * 100.0 for k in ks if sm[k] is not None]
        day_pr = sum(float(pr[k]) for k in ks if pr[k] is not None)
        day_t = [float(t2m[k]) for k in ks if t2m[k] is not None]
        if not day_sm or not day_t:
            continue
        amp = max(day_t) - min(day_t)
        pi = penetrability_index(sum(day_sm) / len(day_sm), day_pr, day_pr,
                                 amp, terrain)
        days.append({"date": day, "precip_mm": round(day_pr, 1),
                     "moisture_pct": round(sum(day_sm) / len(day_sm), 1),
                     "amplitude_c": round(amp, 1),
                     "index": pi["index"], "verdict": pi["verdict"]})

    current_amp = (max(t2m[-24:]) - min(t2m[-24:])) if len(t2m) >= 24 else 0.0
    p24 = sum(float(v) for v in pr[72:96] if v is not None) if n >= 96 else 0.0
    cur = penetrability_index(current_moist, p72, p24, current_amp, terrain)

    best = max(days, key=lambda d: d["index"]) if days else None
    return {
        "status": "ok",
        "source": "Open-Meteo Forecast (humidite du sol ERA5 + precipitation + T2m)",
        "lat": lat, "lon": lon, "terrain": terrain,
        "current": cur,
        "best_day": best,
        "days": days,
        "advice": (u"Fen\u00eatre optimale : "
                   + (f"{best['date']} (indice {best['index']} %)"
                      if best else u"donn\u00e9es insuffisantes")
                   + u" \u2014 " + cur["verdict"]),
    }
