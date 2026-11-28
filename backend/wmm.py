"""
World Magnetic Model (WMM-2025) — calcul local, sans cle API.

Port fidele en Python de l'implementation officielle NOAA/NCEI
(geomag70 / WMM.cpp, equations 20-27 du rapport technique WMM) :

  - conversion geodesique WGS84 -> spherique,
  - polynomes de Legendre associes quasi-normalises de Schmidt,
  - sommation harmonique du potentiel geomagnetique,
  - rotation geocentrique -> geodetique,
  - elements D (declinaison), I (inclinaison), H, F, X, Y, Z.

Coefficients : fichier officiel WMM2025.COF (NOAA NCEI, 11/13/2024),
integre ci-dessous. Les memes coordonnees renvoient toujours les memes
valeurs reelles du champ magnetique terrestre principal.

Validation : tests/test_satellite.py compare les resultats aux valeurs de
test officielles du WMM-2025 (WMM2025_TestValues).
"""

import math
from datetime import datetime, timezone

# Coefficients officiels WMM-2025 (NOAA NCEI) :
# n m  g[n,m] h[n,m]  dG/dt dH/dt  (nT, nT/an), epoch 2025.0
WMM2025_COF = """
    2025.0            WMM-2025     11/13/2024
  1  0  -29351.8       0.0       12.0        0.0
  1  1   -1410.8    4545.4        9.7      -21.5
  2  0   -2556.6       0.0      -11.6        0.0
  2  1    2951.1   -3133.6       -5.2      -27.7
  2  2    1649.3    -815.1       -8.0      -12.1
  3  0    1361.0       0.0       -1.3        0.0
  3  1   -2404.1     -56.6       -4.2        4.0
  3  2    1243.8     237.5        0.4       -0.3
  3  3     453.6    -549.5      -15.6       -4.1
  4  0     895.0       0.0       -1.6        0.0
  4  1     799.5     278.6       -2.4       -1.1
  4  2      55.7    -133.9       -6.0        4.1
  4  3    -281.1     212.0        5.6        1.6
  4  4      12.1    -375.6       -7.0       -4.4
  5  0    -233.2       0.0        0.6        0.0
  5  1     368.9      45.4        1.4       -0.5
  5  2     187.2     220.2        0.0        2.2
  5  3    -138.7    -122.9        0.6        0.4
  5  4    -142.0      43.0        2.2        1.7
  5  5      20.9     106.1        0.9        1.9
  6  0      64.4       0.0       -0.2        0.0
  6  1      63.8     -18.4       -0.4        0.3
  6  2      76.9      16.8        0.9       -1.6
  6  3    -115.7      48.8        1.2       -0.4
  6  4     -40.9     -59.8       -0.9        0.9
  6  5      14.9      10.9        0.3        0.7
  6  6     -60.7      72.7        0.9        0.9
  7  0      79.5       0.0       -0.0        0.0
  7  1     -77.0     -48.9       -0.1        0.6
  7  2      -8.8     -14.4       -0.1        0.5
  7  3      59.3      -1.0        0.5       -0.8
  7  4      15.8      23.4       -0.1        0.0
  7  5       2.5      -7.4       -0.8       -1.0
  7  6     -11.1     -25.1       -0.8        0.6
  7  7      14.2      -2.3        0.8       -0.2
  8  0      23.2       0.0       -0.1        0.0
  8  1      10.8       7.1        0.2       -0.2
  8  2     -17.5     -12.6        0.0        0.5
  8  3       2.0      11.4        0.5       -0.4
  8  4     -21.7      -9.7       -0.1        0.4
  8  5      16.9      12.7        0.3       -0.5
  8  6      15.0       0.7        0.2       -0.6
  8  7     -16.8      -5.2       -0.0        0.3
  8  8       0.9       3.9        0.2        0.2
  9  0       4.6       0.0       -0.0        0.0
  9  1       7.8     -24.8       -0.1       -0.3
  9  2       3.0      12.2        0.1        0.3
  9  3      -0.2       8.3        0.3       -0.3
  9  4      -2.5      -3.3       -0.3        0.3
  9  5     -13.1      -5.2        0.0        0.2
  9  6       2.4       7.2        0.3       -0.1
  9  7       8.6      -0.6       -0.1       -0.2
  9  8      -8.7       0.8        0.1        0.4
  9  9     -12.9      10.0       -0.1        0.1
 10  0      -1.3       0.0        0.1        0.0
 10  1      -6.4       3.3        0.0        0.0
 10  2       0.2       0.0        0.1       -0.0
 10  3       2.0       2.4        0.1       -0.2
 10  4      -1.0       5.3       -0.0        0.1
 10  5      -0.6      -9.1       -0.3       -0.1
 10  6      -0.9       0.4        0.0        0.1
 10  7       1.5      -4.2       -0.1        0.0
 10  8       0.9      -3.8       -0.1       -0.1
 10  9      -2.7       0.9       -0.0        0.2
 10 10      -3.9      -9.1       -0.0       -0.0
 11  0       2.9       0.0        0.0        0.0
 11  1      -1.5       0.0       -0.0       -0.0
 11  2      -2.5       2.9        0.0        0.1
 11  3       2.4      -0.6        0.0       -0.0
 11  4      -0.6       0.2        0.0        0.1
 11  5      -0.1       0.5       -0.1       -0.0
 11  6      -0.6      -0.3        0.0       -0.0
 11  7      -0.1      -1.2       -0.0        0.1
 11  8       1.1      -1.7       -0.1       -0.0
 11  9      -1.0      -2.9       -0.1        0.0
 11 10      -0.2      -1.8       -0.1        0.0
 11 11       2.6      -2.3       -0.1        0.0
 12  0      -2.0       0.0        0.0        0.0
 12  1      -0.2      -1.3        0.0       -0.0
 12  2       0.3       0.7       -0.0        0.0
 12  3       1.2       1.0       -0.0       -0.1
 12  4      -1.3      -1.4       -0.0        0.1
 12  5       0.6      -0.0       -0.0       -0.0
 12  6       0.6       0.6        0.1       -0.0
 12  7       0.5      -0.1       -0.0       -0.0
 12  8      -0.1       0.8        0.0        0.0
 12  9      -0.4       0.1        0.0       -0.0
 12 10      -0.2      -1.0       -0.1       -0.0
 12 11      -1.3       0.1       -0.0        0.0
 12 12      -0.7       0.2       -0.1       -0.1
"""

# Ellipsoide WGS84 + rayon de reference du modele
WGS84_A = 6378.137          # km
WGS84_F = 1.0 / 298.257223563
WGS84_EPSSQ = WGS84_F * (2.0 - WGS84_F)
MODEL_RE = 6371.2           # km, rayon de reference du modele
N_MAX = 12
EPOCH = 2025.0


def _parse_cof(text):
    g = {}
    h = {}
    gd = {}
    hd = {}
    for line in text.strip().splitlines()[1:]:
        parts = line.split()
        if len(parts) != 6:
            continue
        try:
            n, m = int(parts[0]), int(parts[1])
            gv, hv, gdv, hdv = (float(p) for p in parts[2:])
        except ValueError:
            continue
        g[(n, m)] = gv
        h[(n, m)] = hv
        gd[(n, m)] = gdv
        hd[(n, m)] = hdv
    return g, h, gd, hd


G, H, G_DOT, H_DOT = _parse_cof(WMM2025_COF)


def decimal_year(date=None):
    if date is None:
        now = datetime.now(timezone.utc)
    else:
        now = date
    year_start = datetime(now.year, 1, 1, tzinfo=timezone.utc)
    year_end = datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
    return now.year + (now - year_start).total_seconds() / \
        (year_end - year_start).total_seconds()


def _timed_coeffs(year):
    dt = year - EPOCH
    g = {k: v + G_DOT[k] * dt for k, v in G.items()}
    h = {k: v + H_DOT[k] * dt for k, v in H.items()}
    return g, h


def _geodetic_to_spherical(lat_deg, lon_deg, h_km):
    cos_lat = math.cos(math.radians(lat_deg))
    sin_lat = math.sin(math.radians(lat_deg))
    rc = WGS84_A / math.sqrt(1.0 - WGS84_EPSSQ * sin_lat * sin_lat)
    xp = (rc + h_km) * cos_lat
    zp = (rc * (1.0 - WGS84_EPSSQ) + h_km) * sin_lat
    r = math.sqrt(xp * xp + zp * zp)
    phig = math.degrees(math.asin(zp / r))
    return r, phig


def _legendre(sin_phi, n_max):
    """Polynomes de Legendre associes quasi-normalises de Schmidt et
    derivees par rapport a la latitude (index = n(n+1)/2 + m)."""
    p = {}
    dp = {}
    p[0] = 1.0
    dp[0] = 0.0
    z = math.sqrt((1.0 - sin_phi) * (1.0 + sin_phi))  # cos(colat)
    n_terms = (n_max + 1) * (n_max + 2) // 2

    norm = [1.0] * (n_terms + 1)
    for n in range(1, n_max + 1):
        for m in range(0, n + 1):
            idx = n * (n + 1) // 2 + m
            if n == m:
                idx1 = (n - 1) * n // 2 + m - 1
                p[idx] = z * p[idx1]
                dp[idx] = z * dp[idx1] + sin_phi * p[idx1]
            elif n == 1 and m == 0:
                idx1 = 0
                p[idx] = sin_phi * p[idx1]
                dp[idx] = sin_phi * dp[idx1] - z * p[idx1]
            else:
                idx1 = (n - 2) * (n - 1) // 2 + m
                idx2 = (n - 1) * n // 2 + m
                if m > n - 2:
                    p[idx] = sin_phi * p[idx2]
                    dp[idx] = sin_phi * dp[idx2] - z * p[idx2]
                else:
                    k = ((n - 1) ** 2 - m * m) / ((2 * n - 1) * (2 * n - 3))
                    p[idx] = sin_phi * p[idx2] - k * p[idx1]
                    dp[idx] = sin_phi * dp[idx2] - z * p[idx2] - k * dp[idx1]

    # normalisation de Schmidt
    norm[0] = 1.0
    for n in range(1, n_max + 1):
        idx = n * (n + 1) // 2
        idx1 = (n - 1) * n // 2
        norm[idx] = norm[idx1] * (2 * n - 1) / n
        for m in range(1, n + 1):
            idx = n * (n + 1) // 2 + m
            idx1 = idx - 1
            norm[idx] = norm[idx1] * math.sqrt(
                (n - m + 1) * (2 if m == 1 else 1) / (n + m))

    for n in range(1, n_max + 1):
        for m in range(0, n + 1):
            idx = n * (n + 1) // 2 + m
            p[idx] *= norm[idx]
            dp[idx] = -dp[idx] * norm[idx]  # derivee par rapport a la latitude
    return p, dp


def wmm_elements(lat_deg, lon_deg, h_km=0.0, year=None):
    """
    Champ magnetique principal (WMM-2025) en (lat, lon, altitude km).

    Retourne dict : declination_deg, inclination_deg, total_intensity_nt,
    horizontal_nt, north_nt, east_nt, vertical_nt, model.
    """
    if year is None:
        year = decimal_year()
    lat_deg = max(-89.9, min(89.9, float(lat_deg)))
    lon_deg = ((float(lon_deg) + 180.0) % 360.0) - 180.0
    h_km = float(h_km)

    r, phig = _geodetic_to_spherical(lat_deg, lon_deg, h_km)
    g, h = _timed_coeffs(year)

    sin_phi = math.sin(math.radians(phig))
    p, dp = _legendre(sin_phi, N_MAX)

    cos_lambda = math.cos(math.radians(lon_deg))
    sin_lambda = math.sin(math.radians(lon_deg))
    rrp = [(MODEL_RE / r) ** 2]
    for _ in range(N_MAX):
        rrp.append(rrp[-1] * (MODEL_RE / r))

    # cos(m*lambda) / sin(m*lambda) recursifs
    cos_ml = [1.0] * (N_MAX + 1)
    sin_ml = [0.0] * (N_MAX + 1)
    for m in range(1, N_MAX + 1):
        cos_ml[m] = cos_ml[m - 1] * cos_lambda - sin_ml[m - 1] * sin_lambda
        sin_ml[m] = sin_ml[m - 1] * cos_lambda + cos_ml[m - 1] * sin_lambda

    bx = by = bz = 0.0
    for n in range(1, N_MAX + 1):
        for m in range(0, n + 1):
            idx = n * (n + 1) // 2 + m
            gc = g[(n, m)] * cos_ml[m] + h[(n, m)] * sin_ml[m]
            gs = g[(n, m)] * sin_ml[m] - h[(n, m)] * cos_ml[m]
            bz -= rrp[n] * gc * (n + 1) * p[idx]
            by += rrp[n] * gs * m * p[idx]
            bx -= rrp[n] * gc * dp[idx]

    cos_phig = math.cos(math.radians(phig))
    if abs(cos_phig) > 1e-10:
        by /= cos_phig
    else:
        # pole : calcul special (equation 24 du rapport technique)
        p_s = {}
        p_s[0] = 1.0
        norm_s = 1.0
        by = 0.0
        for n in range(1, N_MAX + 1):
            idx = n * (n + 1) // 2 + 1
            norm_s2 = norm_s * (2 * n - 1) / n
            norm_s3 = norm_s2 * math.sqrt(2.0 * n / (n + 1.0))
            norm_s = norm_s2
            if n == 1:
                p_s[n] = p_s[n - 1]
            else:
                k = ((n - 1) ** 2 - 1) / ((2 * n - 1) * (2 * n - 3))
                p_s[n] = sin_phi * p_s[n - 1] - k * p_s[n - 2]
            by += rrp[n] * (g[(n, 1)] * sin_lambda -
                            h[(n, 1)] * cos_lambda) * p_s[n] * norm_s3

    # rotation geocentrique -> geodetique (equation 26)
    psi = math.radians(phig - lat_deg)
    bz_geo = bx * math.sin(psi) + bz * math.cos(psi)
    bx_geo = bx * math.cos(psi) - bz * math.sin(psi)

    h_horiz = math.hypot(bx_geo, by)   # By invariant par la rotation
    f = math.hypot(h_horiz, bz_geo)
    decl = math.degrees(math.atan2(by, bx_geo))
    incl = math.degrees(math.atan2(bz_geo, h_horiz))

    return {
        "model": "WMM-2025 (NOAA/NCEI, calcul local)",
        "epoch": EPOCH,
        "year": round(year, 3),
        "declination_deg": round(decl, 2),
        "inclination_deg": round(incl, 2),
        "total_intensity_nt": round(f, 1),
        "horizontal_nt": round(h_horiz, 1),
        "north_nt": round(bx_geo, 1),
        "east_nt": round(by, 1),
        "vertical_nt": round(bz_geo, 1),
    }
