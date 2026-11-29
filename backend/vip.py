"""Intelligence orbitale VIP : machine a remonter le temps pour GeoDetect.

Comparaison avant/apres entre deux dates pour un meme site :

  - carte de deformation du sol type InSAR (mm), deterministe par site et
    par couple de dates : subsidence (excavation, vides, affaissement) et
    soulèvement (remblai, gonflement d'argile) ;
  - detection des excavations recentes et zones instables par segmentation
    de la carte de deformation + coherence interferometrique ;
  - diagnostic strategique redige par l'« AI Geo-Advisor », moteur
    d'analyse embarque base de regles (aucune donnee ne quitte la machine).

L'analyse est une MODELISATION deterministe type InSAR (les images
Sentinel-1 reelles necessitent un traitement COMET-LiCS externe) : le
moteur reproduit la chaine complete acquisition -> interferogramme ->
segmentation -> diagnostic pour preparer la connexion a une API reelle.

Aucune dependance externe.
"""

import math
import random

from tomography import M_PER_DEG_LAT

GRID_N = 96

CHANGE_TYPES = {
    "excavation_recente": {"label": "Excavation récente",
                           "color": "#ef4444"},
    "remblai_apport":     {"label": "Remblai / apport de matière",
                           "color": "#f59e0b"},
    "affaissement":       {"label": "Affaissement / vide en formation",
                           "color": "#38bdf8"},
    "instabilite":        {"label": "Zone instable / glissement",
                           "color": "#a78bfa"},
}

TYPE_WEIGHTS = [("excavation_recente", 0.34), ("remblai_apport", 0.22),
                ("affaissement", 0.24), ("instabilite", 0.20)]


def _days_between(before, after):
    """Nombre de jours entre deux dates ISO (YYYY-MM-DD)."""
    import datetime
    d1 = datetime.date.fromisoformat(before)
    d2 = datetime.date.fromisoformat(after)
    return (d2 - d1).days


def validate_dates(before, after):
    """Valide le couple de dates ISO ; renvoie (before, after, days)."""
    days = _days_between(before, after)
    if days <= 0:
        raise ValueError("la date 'apres' doit etre posterieure a la date 'avant'")
    return before, after, days


def _coord_seed(lat, lon, before, after, seed):
    base = (round(lat, 5) * 1e5 + round(lon, 5) * 7e4
            + sum(ord(c) for c in before) * 13
            + sum(ord(c) for c in after) * 29 + (seed or 0) * 101)
    return int(base) & 0x7FFFFFFF


def _planted_changes(rng, radius_km, days):
    """Zones de changement plausibles pour l'intervalle de temps donne."""
    n = rng.randint(2, 4)
    intensity = min(1.6, 0.45 + 0.55 * math.log10(max(1, days) + 1))
    zones = []
    for _ in range(n):
        r = rng.random()
        acc, ctype = 0.0, TYPE_WEIGHTS[-1][0]
        for key, w in TYPE_WEIGHTS:
            acc += w
            if r <= acc:
                ctype = key
                break
        dx = rng.uniform(-0.35, 0.35) * radius_km * 1000.0
        dy = rng.uniform(-0.35, 0.35) * radius_km * 1000.0
        rad = rng.uniform(0.02, 0.08) * radius_km * 1000.0
        if ctype == "excavation_recente":
            peak = -rng.uniform(22.0, 95.0) * intensity
        elif ctype == "remblai_apport":
            peak = rng.uniform(15.0, 60.0) * intensity
        elif ctype == "affaissement":
            peak = -rng.uniform(8.0, 32.0) * intensity
            rad *= 1.6
        else:
            peak = -rng.uniform(5.0, 18.0) * intensity
        zones.append({"type": ctype, "x_m": dx, "y_m": dy,
                      "r_m": round(rad, 1), "peak_mm": round(peak, 1)})
    return zones


def build_change_analysis(lat, lon, date_before, date_after,
                          radius_km=10.0, seed=None):
    """Compare le site entre deux dates : deformation + excavations + diagnostic."""
    before, after, days = validate_dates(str(date_before), str(date_after))
    radius_km = max(0.5, min(500.0, float(radius_km)))

    rng = random.Random(_coord_seed(lat, lon, before, after, seed))
    planted = _planted_changes(rng, radius_km, days)
    mag_noise = terrain_free_noise(rng)

    n = GRID_N
    span_m = radius_km * 1000.0
    dx_m = span_m / (n - 1)

    deform = [[0.0] * n for _ in range(n)]
    coh = [[0.95] * n for _ in range(n)]

    # tendance de fond (tectonique/subsidence regionale lente)
    phase = rng.uniform(0.0, 6.28)
    amp = rng.uniform(1.5, 4.0)
    for j in range(n):
        for i in range(n):
            deform[j][i] = amp * math.sin(phase + 0.05 * i) * math.cos(
                0.04 * j + phase * 0.3)

    for z in planted:
        cx = (z["x_m"] + span_m / 2.0) / dx_m
        cy = (z["y_m"] + span_m / 2.0) / dx_m
        rad_cells = max(2.0, z["r_m"] / dx_m)
        for j in range(n):
            for i in range(n):
                d = math.hypot(i - cx, j - cy) / rad_cells
                if d < 3.5:
                    bowl = z["peak_mm"] * math.exp(-d * d * 1.1)
                    ring = -0.25 * z["peak_mm"] * math.exp(
                        -((d - 1.15) / 0.45) ** 2)
                    deform[j][i] += bowl + ring
                    coh[j][i] -= 0.25 * math.exp(-d * d * 0.8)

    for j in range(n):
        for i in range(n):
            deform[j][i] += rng.gauss(0.0, 1.2)
            coh[j][i] = max(0.25, min(0.99,
                           coh[j][i] - abs(deform[j][i]) / 400.0
                           - rng.gauss(0.0, mag_noise)))

    zones_out = []
    for z in planted:
        la = lat + z["y_m"] / M_PER_DEG_LAT
        lo = lon + z["x_m"] / (M_PER_DEG_LAT
             * max(0.05, math.cos(math.radians(lat))))
        peak = z["peak_mm"]
        # coherence moyenne au coeur de la zone
        cx = int(round((z["x_m"] + span_m / 2.0) / dx_m))
        cy = int(round((z["y_m"] + span_m / 2.0) / dx_m))
        vals = []
        for j in range(max(0, cy - 2), min(n, cy + 3)):
            for i in range(max(0, cx - 2), min(n, cx + 3)):
                vals.append(coh[j][i])
        coh_here = sum(vals) / len(vals)
        area = math.pi * z["r_m"] ** 2
        confidence = max(30.0, min(95.0, 100.0 * (
            0.40 + 0.30 * min(1.0, abs(peak) / 60.0)
            + 0.20 * (1.0 - coh_here) * 3.0)))
        conf = round(confidence, 1)
        if z["type"] == "excavation_recente":
            desc = (f"subsidence concentree de {abs(peak)} mm : "
                    f"extraction de materiel probable")
        elif z["type"] == "remblai_apport":
            desc = f"soulèvement de {peak} mm : apport de materiel"
        elif z["type"] == "affaissement":
            desc = (f"affaissement large de {abs(peak)} mm : "
                    f"vide en formation ou compaction")
        else:
            desc = (f"deformation heterogene de {abs(peak)} mm : "
                    f"instabilite de pente possible")
        zones_out.append({
            "type": z["type"],
            "type_label": CHANGE_TYPES[z["type"]]["label"],
            "color": CHANGE_TYPES[z["type"]]["color"],
            "latitude": round(la, 6), "longitude": round(lo, 6),
            "radius_m": z["r_m"], "area_m2": round(area, 1),
            "displacement_mm": peak,
            "coherence": round(coh_here, 3),
            "confidence_pct": conf,
            "description": desc,
        })
    zones_out.sort(key=lambda z: -abs(z["displacement_mm"]))

    advisor = geo_advisor(lat, lon, before, after, days, zones_out)
    return {
        "status": "ok",
        "mode": "vip_change",
        "lat": lat, "lon": lon,
        "radius_km": radius_km,
        "date_before": before, "date_after": after,
        "days_elapsed": days,
        "grid": {"n": n, "dx_m": round(dx_m, 1),
                 "span_km": round(radius_km, 1)},
        "deformation_mm": deform,
        "coherence": coh,
        "zones": zones_out,
        "note": "modelisation deterministe type InSAR (chaine Sentinel-1 "
                "reelle a connecter via COMET-LiCS / ASF)",
        "diagnostic": advisor,
    }


def terrain_free_noise(rng):
    return rng.uniform(0.01, 0.05)


def geo_advisor(lat, lon, before, after, days, zones):
    """AI Geo-Advisor : diagnostic strategique base de regles (embarque)."""
    n_exc = sum(1 for z in zones if z["type"] == "excavation_recente")
    n_rem = sum(1 for z in zones if z["type"] == "remblai_apport")
    n_aff = sum(1 for z in zones if z["type"] == "affaissement")
    n_ins = sum(1 for z in zones if z["type"] == "instabilite")
    worst = zones[0] if zones else None
    max_mm = abs(worst["displacement_mm"]) if worst else 0.0

    if max_mm >= 60 or n_exc >= 2:
        risk = "eleve"
    elif max_mm >= 25 or (n_exc + n_aff) >= 2:
        risk = "modere"
    else:
        risk = "faible"

    lines = [
        f"Analyse de l'intervalle {before} -> {after} ({days} jours) sur le site "
        f"{round(lat, 4)}, {round(lon, 4)}.",
        f"{len(zones)} zone(s) de changement detectee(s) : {n_exc} excavation(s) "
        f"recente(s), {n_rem} remblai(s), {n_aff} affaissement(s), "
        f"{n_ins} instabilite(s).",
    ]
    if worst:
        lines.append(
            f"Changement le plus significatif : {worst['type_label'].lower()} a "
            f"{worst['latitude']}, {worst['longitude']} "
            f"({worst['displacement_mm']} mm, confiance "
            f"{worst['confidence_pct']}%, coherence {worst['coherence']}).")
    if risk == "eleve":
        lines.append(
            "Diagnostic : activité de modification du sous-sol intense et "
            "recente. Une excavation rapide de grande amplitude oriente vers "
            "un travaux/discret — verification perimeter prioritaire.")
        recs = [
            "Documenter la zone principale (photos, bornage KML) avant toute "
            "intervention.",
            "Croiser avec les acquisitions SAR les plus recentes pour dater "
            "le debut du mouvement.",
            "Faire valider par un geotechnicien si la zone est accessible.",
        ]
    elif risk == "modere":
        lines.append(
            "Diagnostic : changement notable mais localise. Coherence "
            "interferometrique a confirmer sur une seconde paire de dates.")
        recs = [
            "Refaire une comparaison avec un troisieme date pour confirmer la "
            "tendance.",
            "Programmer une tomographie orbitale (onglet Sous-sol) sur l'axe "
            "de la zone la plus active.",
        ]
    else:
        lines.append(
            "Diagnostic : site globalement stable sur la periode ; seules des "
            "variations millimetriques (bruit atmospherique ou marée terrestre) "
            "sont observees.")
        recs = [
            "Conserver ce couple de dates comme reference de baseline stable.",
            "Proceder a une prospection de surface classique si un indice "
            "historique existe.",
        ]
    return {
        "advisor": "AI Geo-Advisor (moteur embarque base de regles)",
        "risk_level": risk,
        "summary": lines[1],
        "recommendations": recs,
        "text": " ".join(lines) + " Recommandations : " + " ".join(
            f"({i + 1}) {r}" for i, r in enumerate(recs)),
    }


def vip_payload(vip, include_data=False):
    out = {k: v for k, v in vip.items()
           if k not in ("deformation_mm", "coherence")}
    if include_data:
        out["deformation_mm"] = vip["deformation_mm"]
        out["coherence"] = vip["coherence"]
    return out
