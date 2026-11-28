"""
Moteur de simulation geophysique pour la plateforme GeoDetect.

Simule deux methodes de prospection du sous-sol :
  - GPR (radar geologique / georadar) : B-scan (radargramme) le long d'un profil.
  - Magnetometrie : cartographie de l'anomalie du champ magnetique total.

Modele physique simplifie mais realiste :
  - Stratigraphie en couches (permittivite dielectrique epsilon_r croissante).
  - Vides (air, epsilon_r=1) et corps metalliques (conducteurs magnetiques).
  - Reflexions de Fresnel, attenuation, ondelette de Ricker, bruit gaussien.
  - Anomalie magnetique de dipole aligne sur le champ geomagnetique local.

Aucune dependance externe : Python 3 standard uniquement.
"""

import math
import random

# Vitesse de la lumiere dans le vide (m/ns)
C_M_NS = 0.299792458

# Types de sols : epsilon_r typique, attenuation (dB/m par MHz), bruit magnetique nT
SOIL_TYPES = {
    "sable_sec":     {"epsr": 4.0,  "v_m_ns": 0.150, "label": "Sable sec"},
    "sable_humide":  {"epsr": 9.0,  "v_m_ns": 0.100, "label": "Sable humide"},
    "limon":         {"epsr": 12.0, "v_m_ns": 0.087, "label": "Limon"},
    "argile":        {"epsr": 20.0, "v_m_ns": 0.067, "label": "Argile"},
    "roche_frac":    {"epsr": 7.0,  "v_m_ns": 0.113, "label": "Roche fracturee"},
}


def _gauss(rng, mu=0.0, sigma=1.0):
    return rng.gauss(mu, sigma)


def ricker(t, t0, f):
    """Ondelette de Ricker (pic a t0, frequence centrale f en GHz si t en ns)."""
    a = (math.pi * f * (t - t0)) ** 2
    return (1.0 - 2.0 * a) * math.exp(-a)


def build_model(params):
    """
    Construit le modele de sous-sol.

    params:
      width, depth            : dimensions de la coupe (m)
      soil                    : cle de SOIL_TYPES
      antenna_freq_mhz        : frequence de l'antenne GPR
      n_objects               : nombre d'objets a enfouir
      void_ratio              : proportion de vides (0..1)
      noise_level             : 0..1
      seed                    : graine aleatoire
    """
    rng = random.Random(params.get("seed", 42))
    soil = SOIL_TYPES.get(params.get("soil", "sable_humide"), SOIL_TYPES["sable_humide"])
    width = float(params.get("width", 20.0))
    depth = float(params.get("depth", 3.0))
    v = soil["v_m_ns"]

    model = {
        "width": width,
        "depth": depth,
        "soil": params.get("soil", "sable_humide"),
        "soil_label": soil["label"],
        "v_m_ns": v,
        "epsr": soil["epsr"],
        "antenna_freq_mhz": float(params.get("antenna_freq_mhz", 400)),
        "noise_level": float(params.get("noise_level", 0.15)),
        "seed": params.get("seed", 42),
        "objects": [],
    }

    n = int(params.get("n_objects", 6))
    void_ratio = float(params.get("void_ratio", 0.5))
    n_void = max(0, round(n * void_ratio))
    n_metal = n - n_void

    margins = (1.5, width - 1.5)

    for _ in range(n_void):
        model["objects"].append({
            "type": "vide",
            "x": rng.uniform(*margins),
            "z": rng.uniform(0.6, depth - 0.4),
            "r": rng.uniform(0.25, 0.8),
        })
    for _ in range(n_metal):
        model["objects"].append({
            "type": "metal",
            "x": rng.uniform(*margins),
            "z": rng.uniform(0.4, depth - 0.4),
            "r": rng.uniform(0.15, 0.5),
        })

    # Couche d'eau souterraine optionnelle (reflecteur plan)
    if params.get("water_table", False):
        model["water_table_z"] = round(depth * rng.uniform(0.55, 0.75), 2)
    else:
        model["water_table_z"] = None

    return model


def simulate_gpr(model, params):
    """
    Simule un radargramme (B-scan) : n_traces traces espaciées sur la largeur,
    n_samples echantillons temporels. Retourne dict avec la matrice 2D
    [trace][sample], l'axe temps (ns) et l'axe x (m).

    Physique incluse :
      - onde directe (surface),
      - reflexion de Fresnel au toit de chaque objet (coefficient selon
        contraste epsilon_r ; metal = conducteur parfait, R = -1, trainee
        d'ondes multiples),
      - reflexion du fond des vides (signal double caractéristique),
      - reflexion plan de la nappe,
      - hyperbole de diffraction 2*sqrt(dx^2+z^2)/v,
      - attenuation geometrique 1/r^2 et bruit.
    """
    rng = random.Random(model["seed"] + 1)
    width = model["width"]
    v = model["v_m_ns"]
    f_ghz = model["antenna_freq_mhz"] / 1000.0
    noise = model["noise_level"]

    n_traces = int(params.get("n_traces", 160))
    max_time = 2.0 * (model["depth"] + 0.8) / v
    dt = 0.05
    n_samples = int(max_time / dt)
    xs = [width * i / (n_traces - 1) for i in range(n_traces)]
    times = [dt * i for i in range(n_samples)]

    epsr_soil = model["epsr"]
    data = [[0.0] * n_samples for _ in range(n_traces)]

    for ti, x0 in enumerate(xs):
        trace = data[ti]

        # Onde directe de surface
        for k in range(n_samples):
            trace[k] += 0.35 * ricker(times[k], 3.0 / f_ghz, f_ghz)

        # Reflexion sur la nappe phreatique (plan horizontal)
        if model.get("water_table_z") is not None:
            zw = model["water_table_z"]
            t0 = 2.0 * zw / v
            rcoef = 0.25
            for k in range(n_samples):
                trace[k] += rcoef * ricker(times[k], t0, f_ghz) / (1.0 + zw)

        # Reflexions sur les objets (hyperboles de diffraction)
        for obj in model["objects"]:
            dx = x0 - obj["x"]
            dist = math.sqrt(dx * dx + obj["z"] * obj["z"])
            if dist > (model["depth"] + 3.0):
                continue
            t0 = 2.0 * dist / v
            geom = 1.0 / (1.0 + dist * dist)

            if obj["type"] == "metal":
                # Conducteur parfait : reflexion forte, polarity inversee,
                # trainee d'ondes multiples (ringdown)
                amp = -1.6 * geom * (obj["r"] / 0.4)
                for m in range(3):
                    tm = t0 + m * (2.0 * obj["r"] / v)
                    am = amp * (0.55 ** m)
                    for k in range(n_samples):
                        trace[k] += am * ricker(times[k], tm, f_ghz)
            else:
                # Vide rempli d'air : fort contraste positif au toit,
                # reflexion inversee au fond (signal double)
                epsr_air = 1.0
                r_top = (math.sqrt(epsr_air) - math.sqrt(epsr_soil)) / (
                    math.sqrt(epsr_air) + math.sqrt(epsr_soil))
                r_bot = -r_top * 0.8
                t_top = t0
                t_bot = t0 + 2.0 * obj["r"] / v
                a_top = 4.0 * r_top * geom * (obj["r"] / 0.5)
                a_bot = 4.0 * r_bot * geom * 0.6 * (obj["r"] / 0.5)
                for k in range(n_samples):
                    trace[k] += a_top * ricker(times[k], t_top, f_ghz)
                    trace[k] += a_bot * ricker(times[k], t_bot, f_ghz)

        # Bruit gaussien
        if noise > 0:
            for k in range(n_samples):
                trace[k] += _gauss(rng, 0.0, 0.06 * noise * 3.0)

    return {
        "n_traces": n_traces,
        "n_samples": n_samples,
        "dt_ns": dt,
        "x_start": 0.0,
        "x_step": xs[1] - xs[0] if n_traces > 1 else 0.0,
        "data": data,
        "time_axis": times[:: max(1, n_samples // 300)],
    }


def simulate_magnetic(model, params):
    """
    Simule la carte d'anomalie magnetique (nT) du site.

    Modele : chaque corps metallique est un dipole aligne sur le champ
    geomagnetique local (inclinaison 65 deg, azimuth nord). Le vide ne cree
    PAS d'anomalie magnetique (contrast de susceptibilite nul).

    Anomalie de dipole : dB = C * m / r^3 * (3 (u.r^) r^ - u), projettee
    sur la direction du champ (anomalie du champ total).
    """
    rng = random.Random(model["seed"] + 2)
    noise = model["noise_level"]
    nx = int(params.get("mag_nx", 80))
    ny = int(params.get("mag_ny", 40))
    width = model["width"]
    depth = model["depth"]

    # Grille : y repartit la longueur du site sur 20 m virtuels
    site_len = float(params.get("site_length", 20.0))
    xs = [width * i / (nx - 1) for i in range(nx)]
    ys = [site_len * j / (ny - 1) for j in range(ny)]

    # Champ geomagnetique local (unitaire), inclinaison 65 deg vers le bas
    inc = math.radians(65.0)
    ux, uy, uz = 0.0, math.cos(inc), math.sin(inc)
    sensor_h = 0.3  # hauteur du capteur au-dessus du sol

    data = [[0.0] * nx for _ in range(ny)]

    # Position des objets : un seul profil GPR en y = site_len/2
    # on projette les objets sur cette ligne pour la carte magnetique
    profile_y = site_len / 2.0

    objects_3d = []
    for obj in model["objects"]:
        if obj["type"] != "metal":
            continue
        # moment magnetique ~ r^3 (masse volumique constante)
        moment = 900.0 * (obj["r"] ** 3) / (0.3 ** 3)
        objects_3d.append((obj["x"], profile_y, obj["z"] + sensor_h, moment))

    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            val = 0.0
            for (ox, oy, oz, m) in objects_3d:
                dx, dy, dz = x - ox, y - oy, sensor_h - oz
                r2 = dx * dx + dy * dy + dz * dz
                r = math.sqrt(r2)
                if r < 0.05:
                    continue
                rhat = (dx / r, dy / r, dz / r)
                ur = ux * rhat[0] + uy * rhat[1] + uz * rhat[2]
                # projection de (3(u.r)r^ - u) sur u : 3(u.r)^2 - 1
                proj = 3.0 * ur * ur - 1.0
                val += m * proj / (r ** 3)
            data[j][i] = val

    if noise > 0:
        sigma = 3.0 * noise
        for j in range(ny):
            for i in range(nx):
                data[j][i] += _gauss(rng, 0.0, sigma)

    return {
        "nx": nx, "ny": ny,
        "x_step": xs[1] - xs[0] if nx > 1 else 0.0,
        "y_step": ys[1] - ys[0] if ny > 1 else 0.0,
        "site_length": site_len,
        "profile_y": profile_y,
        "data": data,
        "unit": "nT",
    }
