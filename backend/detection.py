"""
Algorithmes de detection pour la plateforme GeoDetect.

  1. GPR : migration par diffraction (diffraction stack) -> image d'energie
     migree ; les maxima locaux au-dessus d'un seuil donnent des hyperboles
     detectees, positionnees en (x, z). Classification vide vs metal par
     polarite de la reflexion (vide = polarite positive au toit + echo double,
     metal = polarite negative + trainee d'ondes) et par amplitude.

  2. Magnetometrie : detection de pics de l'anomalie, estimation de la
     profondeur par la demi-largeur de l'anomalie (regle du dipole),
     estimation du moment magnetique.

  3. Fusion : les detections coherentes entre les deux methodes renforcent
     la confiance (metal confirme). Les vides ne donnent pas d'anomalie
     magnetique : ils restent GPR seul.

Aucune dependance externe.
"""

import math


# --------------------------------------------------------------------------
# Utilitaires signaux
# --------------------------------------------------------------------------

def _moving_average(signal, w):
    if w <= 1 or len(signal) < 3:
        return list(signal)
    half = w // 2
    out = []
    n = len(signal)
    for i in range(n):
        a = max(0, i - half)
        b = min(n, i + half + 1)
        out.append(sum(signal[a:b]) / (b - a))
    return out


def remove_direct_wave(data):
    """Soustrait la trace moyenne (fond) de chaque trace : supprime l'onde
    directe et le ringing de l'antenne."""
    n_tr = len(data)
    n_s = len(data[0])
    avg = [sum(data[t][k] for t in range(n_tr)) / n_tr for k in range(n_s)]
    return [[data[t][k] - avg[k] for k in range(n_s)] for t in range(n_tr)]


def envelope_energy(trace, w=7):
    """Energie d'enveloppe locale (approximation sans Hilbert)."""
    sq = [s * s for s in trace]
    return _moving_average(sq, w)


# --------------------------------------------------------------------------
# Detection GPR par migration de diffraction
# --------------------------------------------------------------------------

def _hyperbola_energy(data, x_idx, t_idx, v_m_ns, dx, dt, max_dx):
    """Somme d'energie le long de l'hyperbole de diffraction centree en
    (x_idx, t_idx) pour une vitesse v."""
    n_tr = len(data)
    n_s = len(data[0])
    t0 = t_idx * dt
    if t0 <= 0:
        return 0.0
    energy = 0.0
    count = 0
    for di in range(-max_dx, max_dx + 1, 2):
        tr = x_idx + di
        if tr < 0 or tr >= n_tr:
            continue
        xoff = di * dx
        t = math.sqrt(t0 * t0 + (2.0 * xoff / v_m_ns) ** 2)
        k = int(t / dt)
        if 0 <= k < n_s:
            # moyenne sur 3 echantillons (tolerance)
            e = data[tr][k]
            if k > 0:
                e += data[tr][k - 1]
            if k < n_s - 1:
                e += data[tr][k + 1]
            energy += e * e
            count += 1
    return energy / max(1, count)


def detect_gpr(data, meta, model, threshold=0.35):
    """
    Migration par diffraction + extraction de maxima locaux.

    Retourne liste de detections GPR :
      {x, z, t_ns, amplitude, polarity, confidence, type_suspect}
    """
    v = model["v_m_ns"]
    dt = meta["dt_ns"]
    dx = meta["x_step"]
    n_tr = meta["n_traces"]
    n_s = meta["n_samples"]
    f_ghz = model["antenna_freq_mhz"] / 1000.0
    half_wav = max(4, int(1.5 / f_ghz / dt))

    clean = remove_direct_wave(data)

    # Grille de migration (pas grossier puis raffinement)
    step_tr = max(1, n_tr // 60)
    step_s = max(1, int(0.5 / (v * dt * 8)))  # ~ resolution verticale 5 cm
    max_dx = max(1, int(1.2 / dx))  # ouverture +/- 1.2 m

    image = {}
    for ti in range(2, n_tr - 2, step_tr):
        for ki in range(int(0.5 / (v * 0.5) / dt) + 5, n_s - 2, step_s):
            image[(ti, ki)] = _hyperbola_energy(clean, ti, ki, v, dx, dt, max_dx)

    if not image:
        return []

    vals = sorted(image.values())
    med = vals[len(vals) // 2]
    p99 = vals[min(len(vals) - 1, int(len(vals) * 0.99))]
    dyn = p99 - med
    if dyn <= 0:
        return []
    cutoff = med + threshold * dyn

    # Maxima locaux dans l'image migree
    candidates = []
    for (ti, ki), e in image.items():
        if e < cutoff:
            continue
        is_max = True
        for dtr in (-step_tr, step_tr):
            for dki in (-step_s, step_s):
                e2 = image.get((ti + dtr, ki + dki), 0.0)
                if e2 > e:
                    is_max = False
                    break
            if not is_max:
                break
        if is_max:
            candidates.append((ti, ki, e))

    # Suppression des non-maxima (NMS) classee par energie :
    # garde le pic le plus fort dans une cellule physique de 1.0 m x 0.5 m
    candidates.sort(key=lambda c: -c[2])
    kept = []
    for (ti, ki, e) in candidates:
        x0 = ti * dx
        z0 = ki * dt * v / 2.0
        dup = False
        for (tj, kj, _) in kept:
            if abs(x0 - tj * dx) < 1.0 and abs(z0 - kj * dt * v / 2.0) < 0.5:
                dup = True
                break
        if not dup:
            kept.append((ti, ki, e))

    # Classification par signature d'echo apres le sommet :
    #   metal  -> multiples de meme polarite (negatifs), trainee d'ondes
    #   vide   -> echo inverse (positif) du fond de la cavite
    detections = []
    for (ti, ki, e) in kept:
        t0 = ki * dt
        x0 = ti * dx
        z0 = t0 * v / 2.0

        apex_win = [clean[tr][k]
                    for tr in range(max(0, ti - 1), min(n_tr, ti + 2))
                    for k in range(max(0, ki - 30), min(n_s, ki + half_wav))]
        apex_neg = -min(apex_win) if apex_win else 0.0
        apex_pos = max(apex_win) if apex_win else 0.0

        k_end = min(n_s, ki + int(22.0 / dt))
        after = [clean[tr][k]
                 for tr in range(max(0, ti - 1), min(n_tr, ti + 2))
                 for k in range(min(n_s, ki + half_wav), k_end)]
        neg_after = -min(after) if after else 0.0
        pos_after = max(after) if after else 0.0

        apex = max(apex_neg, apex_pos, 1e-6)
        neg_ratio = neg_after / apex
        pos_ratio = pos_after / apex

        if apex_neg >= apex_pos and neg_ratio > 0.45:
            typ = "metal"
            conf = min(0.95, 0.5 + 0.3 * min(1.0, neg_ratio) + 0.1 * min(1.0, apex / 1.0))
        elif pos_ratio > 0.40:
            typ = "vide"
            conf = min(0.9, 0.45 + 0.3 * min(1.0, pos_ratio) + 0.1 * min(1.0, apex / 1.0))
        else:
            typ = "reflexion"
            conf = 0.25

        detections.append({
            "method": "gpr",
            "x_m": round(x0, 2),
            "y_m": None,
            "z_m": round(z0, 2),
            "t_ns": round(t0, 2),
            "type": typ,
            "polarity": "negative" if apex_neg >= apex_pos else "positive",
            "amplitude": round(float(math.sqrt(e)), 4),
            "confidence": round(conf, 2),
        })

    # Déduplication spatiale finale (garde la plus énergétique par zone)
    detections.sort(key=lambda d: -d["amplitude"])
    final = []
    for d in detections:
        dup = False
        for k in final:
            if abs(d["x_m"] - k["x_m"]) < 1.0 and abs(d["z_m"] - k["z_m"]) < 0.5:
                dup = True
                break
        if not dup:
            final.append(d)
    return final


# --------------------------------------------------------------------------
# Detection magnetique
# --------------------------------------------------------------------------

def detect_magnetic(data, meta, model, min_sigma=4.0):
    """
    Detection de pics d'anomalie magnetique.
      - seuil : min_sigma * sigma du bruit (estime par ecart absolu median),
      - profondeur ~ 0.9 * demi-largeur a mi-hauteur (regle du dipole/sphere),
      - moment ~ amplitude * r^3.

    Retourne liste de detections {x_m, y_m, z_m, amplitude_nT, confidence}.
    """
    ny = len(data)
    nx = len(data[0]) if ny else 0
    if nx == 0:
        return []
    dxs = meta["x_step"]
    dys = meta["y_step"]

    flat = sorted(abs(v) for row in data for v in row)
    med = flat[len(flat) // 2]
    sigma = 1.4826 * med if med > 0 else 1.0
    cutoff = max(min_sigma * sigma, 5.0)

    detections = []
    for j in range(1, ny - 1):
        for i in range(1, nx - 1):
            v = data[j][i]
            if abs(v) < cutoff:
                continue
            if any(abs(data[j + dj][i + di]) > abs(v)
                   for dj in (-1, 0, 1) for di in (-1, 0, 1) if (di, dj) != (0, 0)):
                continue

            # demi-largeur a mi-hauteur le long de x
            half = 0.0
            for di in range(1, nx - i):
                if abs(data[j][i + di]) < abs(v) / 2.0:
                    break
                half += dxs
            if half < dxs * 1.5:
                for di in range(1, i):
                    if abs(data[j][i - di]) < abs(v) / 2.0:
                        break
                    half += dxs
            half = max(half, dxs)

            depth = 0.9 * half
            x = i * dxs
            y = j * dys
            moment = abs(v) * (depth ** 3)

            detections.append({
                "method": "magnetic",
                "x_m": round(x, 2),
                "y_m": round(y, 2),
                "z_m": round(max(0.15, depth), 2),
                "amplitude_nT": round(float(v), 1),
                "moment": round(moment, 1),
                "type": "metal",
                "confidence": round(min(0.95, 0.5 + min(0.45, abs(v) / (20.0 * cutoff))), 2),
            })

    # fusion des doublons proches
    detections.sort(key=lambda d: -abs(d["amplitude_nT"]))
    kept = []
    for d in detections:
        dup = any(abs(d["x_m"] - k["x_m"]) < 1.0 and abs(d["y_m"] - k["y_m"]) < 1.0
                  for k in kept)
        if not dup:
            kept.append(d)
    return kept


# --------------------------------------------------------------------------
# Fusion multi-methode
# --------------------------------------------------------------------------

def fuse(gpr_dets, mag_dets, match_xy=1.2, match_z=0.8):
    """Associe les detections GPR et magnetiques coherentes."""
    fused = []
    used_mag = set()
    for g in gpr_dets:
        match = None
        for mi, m in enumerate(mag_dets):
            if mi in used_mag:
                continue
            if abs(g["x_m"] - m["x_m"]) <= match_xy and \
               (g.get("y_m") is None or abs(g["y_m"] - m["y_m"]) <= 2.0) and \
               abs(g["z_m"] - m["z_m"]) <= match_z:
                match = m
                used_mag.add(mi)
                break
        if match:
            fused.append({
                **g,
                "type": "metal",
                "type_label": "Corps metallique (GPR + magnetique)",
                "confidence": round(min(0.98, max(g["confidence"], match["confidence"]) + 0.25), 2),
                "anomaly_nT": match["amplitude_nT"],
                "methods": ["gpr", "magnetic"],
            })
        else:
            label = {
                "vide": "Vide / cavity suspecte (GPR)",
                "metal": "Corps metallique suspect (GPR)",
                "reflexion": "Reflecteur non identifie (GPR)",
            }.get(g["type"], g["type"])
            fused.append({
                **g,
                "type_label": label,
                "methods": ["gpr"],
            })
    for mi, m in enumerate(mag_dets):
        if mi not in used_mag:
            fused.append({
                **m,
                "type_label": "Corps metallique (magnetique seul)",
                "methods": ["magnetic"],
            })
    fused.sort(key=lambda d: -d["confidence"])
    return fused


def run_detection(survey):
    """Pipeline complet sur une enquête en memoire."""
    model = survey["model"]
    gpr = survey["gpr"]
    mag = survey["mag"]
    gpr_dets = detect_gpr(gpr["data"], gpr, model,
                          threshold=survey["params"].get("detection_threshold", 0.35))
    mag_dets = detect_magnetic(mag["data"], mag, model)
    fused = fuse(gpr_dets, mag_dets)
    return {"gpr": gpr_dets, "magnetic": mag_dets, "fused": fused}
