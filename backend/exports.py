"""
Exportations terrain et rapport d'analyse pour GeoDetect.

Formats :
  - KML : Google Earth (zones prometteuses, detections, cibles tomographie)
  - GPX : GPS mobile (waypoints)
  - CSV : tableur / SIG
  - Rapport HTML imprimable (PDF via impression navigateur)

Aucune dependance externe.
"""

import csv
import io
import math
from xml.sax.saxutils import escape

import geo as geoconv


def _esc(text):
    return escape(str(text))


# --------------------------------------------------------------------------
# Collecte des entites a exporter
# --------------------------------------------------------------------------

def collect_entities(sat=None, survey=None, fusion=None, tomo=None,
                     orbital=None, vip=None):
    """Renvoie (points, lignes) a exporter.

    points : [{name, lat, lon, description}]
    lines  : [{name, coords:[(lat, lon)], description}]
    """
    points, lines = [], []

    if fusion:
        for z in fusion.get("zones", []):
            points.append({
                "name": f"Zone prometteuse #{z['rank']}",
                "lat": z["lat"], "lon": z["lon"],
                "description": f"Score de promesse : {z['promise_score']}/100",
            })
        for i, d in enumerate(fusion.get("detections", []), 1):
            g = d.get("geo") or {}
            if not g:
                continue
            points.append({
                "name": f"{d.get('type_label', d.get('type', 'cible'))} #{i}",
                "lat": g["lat"], "lon": g["lon"],
                "description": (
                    f"Profondeur {d['z_m']} m, confiance "
                    f"{round(d['confidence'] * 100)}%, methodes : "
                    f"{'+'.join(d.get('methods', []))}. Score satellite : "
                    f"{d.get('satellite_score', 'n/d')}/100"),
            })

    if survey and survey.get("detections") and sat:
        # detections sans fusion : projection simple centre sur le point GPS
        from fusion import site_to_geo
        geo0 = sat["geo"]
        site_len = survey["params"].get("site_length", 20.0)
        have = {(round(d.get("geo", {}).get("lat", 1e9), 6),
                 round(d.get("geo", {}).get("lon", 1e9), 6))
                for d in points}
        for i, d in enumerate(survey["detections"].get("fused", []), 1):
            y = d["y_m"] if d.get("y_m") is not None else site_len / 2.0
            la, lo = site_to_geo(survey, sat, d["x_m"], y)
            if (round(la, 6), round(lo, 6)) in have:
                continue
            points.append({
                "name": f"{d.get('type_label', d.get('type', 'cible'))} (local) #{i}",
                "lat": la, "lon": lo,
                "description": (f"Profondeur {d['z_m']} m, confiance "
                                f"{round(d['confidence'] * 100)}%"),
            })

    if tomo:
        axis = tomo.get("axis") or {}
        if axis:
            coords = [(axis["lat1"], axis["lon1"]), (axis["lat2"], axis["lon2"])]
            lines.append({
                "name": "Axe de prospection (tomographie)",
                "coords": coords,
                "description": (f"Longueur {axis.get('length_m')} m, azimuth "
                                f"{axis.get('azimuth_deg')} deg, sol : "
                                f"{tomo.get('soil_label', '?')}"),
            })
        for i, t in enumerate(tomo.get("targets", []), 1):
            g = t.get("geo")
            if not g:
                continue
            points.append({
                "name": f"{t['nature_label']} #{i}",
                "lat": g["lat"], "lon": g["lon"],
                "description": (
                    f"Profondeur {t['depth_m']} m, volume estime "
                    f"{t['volume_m3']} m3, confiance {t['confidence_pct']}%"),
            })

    if orbital:
        axis = orbital.get("axis") or {}
        if axis:
            coords = [(axis["lat1"], axis["lon1"]), (axis["lat2"], axis["lon2"])]
            lines.append({
                "name": "Axe de scan orbital",
                "coords": coords,
                "description": (f"Longueur {axis.get('length_m')} m, azimuth "
                                f"{axis.get('azimuth_deg')} deg, terrain : "
                                f"{orbital.get('terrain_label', '?')}, bande : "
                                f"{orbital.get('band', '?')}"),
            })
        for i, t in enumerate(orbital.get("targets", []), 1):
            g = t.get("geo")
            if not g:
                continue
            m = t.get("measured", {})
            depth_txt = (f"{t['depth_m']} m" if t.get("depth_m") is not None
                         else "n/d (analyse de surface)")
            if "z_score_max" in m:
                desc = (f"Z-score max {m.get('z_score_max')} (canal "
                        f"{m.get('canal_label')}), confiance "
                        f"{t['confidence_pct']}%, geometrie reguliere "
                        f"{t['geometrie_pct']}% (forme {t['forme']}), "
                        f"concordance canaux "
                        f"{round(100 * m.get('concordance_canaux', 0))}%")
            else:
                desc = (f"Profondeur {depth_txt}, volume estime "
                        f"{t.get('volume_m3')} m3, confiance "
                        f"{t['confidence_pct']}%, geometrie reguliere "
                        f"{t['geometrie_pct']}% (forme {t['forme']})")
            points.append({
                "name": f"Cible satellite : {t['nature_label']} #{i}",
                "lat": g["lat"], "lon": g["lon"],
                "description": desc,
            })
        for i, t in enumerate(orbital.get("targets", []), 1):
            tac = t.get("tactical") or {}
            for w in tac.get("points", []):
                points.append({
                    "name": (f"Waypoint tactique {w['role'].upper()} "
                             f"\u2014 cible #{i}"),
                    "lat": w["lat"], "lon": w["lon"],
                    "description": (
                        f"Grille tactique {tac.get('spacing_m', 5)} m autour de "
                        f"{t['nature_label']} (profondeur {t['depth_m']} m, "
                        f"confiance {t['confidence_pct']}%)")})
    if vip:
        for i, z in enumerate(vip.get("zones", []), 1):
            points.append({
                "name": f"VIP InSAR : {z['type_label']} #{i}",
                "lat": z["latitude"], "lon": z["longitude"],
                "description": (
                    f"{z['description']} \u2014 d\u00e9placement "
                    f"{z['displacement_mm']} mm, coh\u00e9rence {z['coherence']}, "
                    f"confiance {z['confidence_pct']}%"),
            })

    return points, lines


# --------------------------------------------------------------------------
# KML
# --------------------------------------------------------------------------

def build_kml(sat=None, survey=None, fusion=None, tomo=None, title="GeoDetect",
              orbital=None, vip=None):
    points, lines = collect_entities(sat, survey, fusion, tomo, orbital, vip)
    placemarks = []
    for p in points:
        placemarks.append(f"""    <Placemark>
      <name>{_esc(p["name"])}</name>
      <description>{_esc(p["description"])}</description>
      <Style><IconStyle><color>ff00a5ff</color><scale>1.1</scale></IconStyle></Style>
      <Point><coordinates>{p["lon"]:.6f},{p["lat"]:.6f},0</coordinates></Point>
    </Placemark>""")
    for ln in lines:
        coords = " ".join(f"{lo:.6f},{la:.6f},0" for la, lo in ln["coords"])
        placemarks.append(f"""    <Placemark>
      <name>{_esc(ln["name"])}</name>
      <description>{_esc(ln["description"])}</description>
      <Style><LineStyle><color>ff38bdf8</color><width>3</width></LineStyle></Style>
      <LineString><tessellate>1</tessellate><coordinates>{coords}</coordinates></LineString>
    </Placemark>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>{_esc(title)}</name>
{chr(10).join(placemarks)}
  </Document>
</kml>
"""


# --------------------------------------------------------------------------
# GPX
# --------------------------------------------------------------------------

def build_gpx(sat=None, survey=None, fusion=None, tomo=None, title="GeoDetect",
              orbital=None, vip=None):
    points, _ = collect_entities(sat, survey, fusion, tomo, orbital, vip)
    wpts = []
    for p in points:
        wpts.append(f"""<wpt lat="{p['lat']:.6f}" lon="{p['lon']:.6f}">
  <name>{_esc(p["name"])}</name>
  <desc>{_esc(p["description"])}</desc>
</wpt>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="GeoDetect 1.3" xmlns="http://www.topografix.com/GPX/1/1">
  <metadata><name>{_esc(title)}</name></metadata>
{chr(10).join(wpts)}
</gpx>
"""


# --------------------------------------------------------------------------
# CSV
# --------------------------------------------------------------------------

def build_csv(sat=None, survey=None, fusion=None, tomo=None, orbital=None,
              vip=None):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["categorie", "nom", "latitude", "longitude",
                     "profondeur_m", "volume_m3", "confiance_pct", "details"])
    points, lines = collect_entities(sat, survey, fusion, tomo, orbital, vip)
    for p in points:
        writer.writerow(["point", p["name"], round(p["lat"], 6), round(p["lon"], 6),
                         "", "", "", p["description"]])
    for ln in lines:
        for la, lo in ln["coords"]:
            writer.writerow(["ligne", ln["name"], round(la, 6), round(lo, 6),
                             "", "", "", ln["description"]])
    if tomo:
        for t in tomo.get("targets", []):
            g = t.get("geo") or {}
            writer.writerow(["cible_souterraine", t["nature_label"],
                             g.get("lat", ""), g.get("lon", ""),
                             t["depth_m"], t["volume_m3"], t["confidence_pct"],
                             f"taille {t['size_m']} m, axe x={t['x_m']} m"])
    if orbital:
        for t in orbital.get("targets", []):
            g = t.get("geo") or {}
            m = t.get("measured", {})
            if "z_score_max" in m:
                detail = (f"taille {t.get('size_m')} m, axe x={t.get('x_m')} m, "
                          f"y={t.get('y_m')} m, forme {t.get('forme', '?')}, "
                          f"geometrie {m.get('geometrie_pct')}%, canal "
                          f"{m.get('canal_label')}, Z-score max "
                          f"{m.get('z_score_max')} (seuil {orbital.get('z_threshold', 2.8)}), "
                          f"concordance "
                          f"{round(100 * m.get('concordance_canaux', 0))}%")
            else:
                detail = (f"taille {t.get('size_m')} m, axe x={t.get('x_m')} m, "
                          f"forme {t.get('forme', '?')}, geometrie "
                          f"{m.get('geometrie_pct')}%, SAR {m.get('sar_db')} dB, "
                          f"dT jour-nuit {m.get('delta_t_jour_nuit_k')} K, "
                          f"densite {m.get('contraste_densite')} g/cm3, "
                          f"dipole {m.get('anomalie_mag_nt')} nT, "
                          f"polarimetrie EM {m.get('polarimetrie_em_pct')}%")
            writer.writerow(["cible_orbitale", t["nature_label"],
                             g.get("lat", ""), g.get("lon", ""),
                             t.get("depth_m", ""), t.get("volume_m3", ""),
                             t["confidence_pct"], detail])
    if vip:
        for z in vip.get("zones", []):
            writer.writerow(["zone_vip", z["type_label"], z["latitude"],
                             z["longitude"], "", "", z["confidence_pct"],
                             f"{z['description']}, deplacement "
                             f"{z['displacement_mm']} mm, coherence "
                             f"{z['coherence']}, rayon {z['radius_m']} m"])
    return buf.getvalue()


# --------------------------------------------------------------------------
# Rapport HTML imprimable
# --------------------------------------------------------------------------

def _table(headers, rows):
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in row) + "</tr>"
                   for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def build_report_html(sat=None, survey=None, fusion=None, tomo=None,
                      orbital=None, vip=None):
    lat = lon = None
    if sat:
        lat, lon = sat["geo"]["lat"], sat["geo"]["lon"]

    coord_html = ""
    if lat is not None:
        try:
            f = geoconv.format_all(lat, lon)
            coord_html = _table(
                ["Format", "Valeur"],
                [["Decimal", f["decimal"]],
                 ["DMS", f["dms"]],
                 ["UTM (WGS84)", f["utm"]["label"]
                  + f" (bande {f['utm']['band']})"]])
        except Exception:
            coord_html = f"<p>{lat}, {lon}</p>"

    real_html = ""
    parts = (sat or {}).get("real_parts") or {}
    if parts:
        rows = []
        if "geomag" in parts:
            g = parts["geomag"]
            rows += [["Champ magnetique total", f"{g['total_intensity_nt']} nT"],
                     ["Declinaison / Inclinaison",
                      f"{g['declination_deg']} deg / {g['inclination_deg']} deg"]]
        if "thermal" in parts:
            t = parts["thermal"]
            rows.append(["Temperature du sol (moyenne)",
                         f"{t['mean_c']} degC (min {t['min_c']} / max {t['max_c']})"])
        if "elevation" in parts:
            e = parts["elevation"]
            rows.append(["Elevation reelle",
                         f"min {e['min_m']} / moy {e['mean_m']} / max {e['max_m']} m"])
        if "bouguer" in parts:
            b = parts["bouguer"]
            rows.append(["Anomalie de Bouguer",
                         f"moy {b['mean_mgal']} / min {b['min_mgal']} / "
                         f"max {b['max_mgal']} mGal"])
        real_html = "<h2>1. Donnees mesurees reelles (sans cle API)</h2>" + \
            _table(["Grandeur", "Valeur"], rows)

    layers_html = ""
    if sat:
        rows = []
        for key, layer in sat["layers"].items():
            s = layer["stats"]
            rows.append([layer["label"], layer["unit"],
                         f"{s['min']} / {s['p50']} / {s['max']}",
                         "donnees reelles" if layer.get("real_data") else "simulee"])
        layers_html = "<h2>2. Couches satellitaires</h2>" + \
            _table(["Couche", "Unite", "Min / Med / Max", "Source"], rows)

    det_html = "<h2>3. Detections locales (GPR + magnetometrie)</h2><p>Aucune " \
        "detection : lancer une prospection et l'analyse.</p>"
    if fusion and fusion.get("detections"):
        rows = []
        for i, d in enumerate(fusion["detections"], 1):
            rows.append([i, d.get("type_label", d.get("type")), d["x_m"],
                         d["z_m"], f"{round(d['confidence'] * 100)}%",
                         round(d.get("satellite_score") or 0, 1),
                         "+".join(d.get("methods", []))])
        det_html = "<h2>3. Detections locales (GPR + magnetometrie)</h2>" + \
            _table(["#", "Type", "X (m)", "Profondeur (m)", "Confiance",
                    "Score satellite", "Methodes"], rows)

    zone_html = "<h2>4. Zones prometteuses (fusion multi-capteurs)</h2>" \
        "<p>Fusion non calculee.</p>"
    if fusion and fusion.get("zones"):
        rows = [[z["rank"], f"{z['lat']:.5f}", f"{z['lon']:.5f}",
                 z["promise_score"]] for z in fusion["zones"]]
        score = fusion["summary"]["global_score"]
        zone_html = f"<h2>4. Zones prometteuses (fusion multi-capteurs)</h2>" \
            f"<p><b>Score de correlation global : {score}/100</b></p>" + \
            _table(["Rang", "Latitude", "Longitude", "Score /100"], rows)

    tomo_html = "<h2>5. Tomographie du sous-sol</h2><p>Non realisee.</p>"
    if tomo:
        pen = tomo["penetration"]
        rows = [[t["nature_label"], t["x_m"], t["depth_m"], t["size_m"],
                 t["volume_m3"], f"{t['confidence_pct']}%"] for t in tomo["targets"]]
        tomo_html = f"""
<h2>5. Tomographie du sous-sol</h2>
<p>Axe : {tomo['axis']['source']} &mdash; longueur {tomo['axis']['length_m']} m,
azimuth {tomo['axis']['azimuth_deg']}&deg;. Sol : {tomo['soil_label']}
(epsilon_r = {tomo['soil_props']['epsr']}, conductivite
{tomo['soil_props']['cond_ms_m']} mS/m). Antenne GPR : {tomo['freq_mhz']} MHz.
Penetration : GPR {pen['gpr_m']} m, EMI {pen['emi_m']} m,
gravimagnetique {pen['gravmag_m']} m.</p>
{_table(["Nature", "X sur axe (m)", "Profondeur (m)", "Taille (m)",
         "Volume (m3)", "Confiance"], rows)}
<p class="note">Classification : metal ferreux = reflecteur GPR negatif + dipole
magnetique + conductivite elevee ; metal non ferreux = reflecteur negatif +
conductivite elevee sans dipole ; cavite = echo double + resistivite elevee +
deficit de densite ; maconnerie/roche = contraste positif modere ; nappe =
reflecteur planaire + conductivite elevee + deficit de densite.</p>"""

    orbital_html = "<h2>6. Tomographie orbitale (satellite)</h2>" \
        "<p>Non realisee.</p>"
    if orbital and orbital.get("blocked"):
        orbital_html = f"""
<h2>6. Tomographie orbitale (satellite)</h2>
<p><b>{_esc(orbital.get('message', 'Prospection bloquee'))}</b></p>
<ul>{''.join(f'<li>{_esc(r)}</li>' for r in orbital.get('reasons', []))}</ul>"""
    elif orbital:
        pen = orbital["penetration"]

        def _v(v):
            return "n/d" if v is None else v

        rows = []
        for t in orbital["targets"]:
            m = t.get("measured", {})
            if "z_score_max" in m:
                sig_txt = (f"Z max {m.get('z_score_max')} "
                           f"({m.get('canal_label')})")
            else:
                sig_txt = (f"SAR {m.get('sar_db', 'n/d')} dB, "
                           f"dT {m.get('delta_t_jour_nuit_k', 'n/d')} K")
            rows.append([t["nature_label"], t.get("x_m"),
                         _v(t.get("depth_m")), t.get("size_m"),
                         _v(t.get("volume_m3")),
                         f"{t['geometrie_pct']}% ({t['forme']})",
                         sig_txt,
                         f"{round(100 * m.get('concordance_canaux', 0))}%",
                         f"{t['confidence_pct']}%"])
        mode_html = ""
        if orbital.get("prospection_mode_label"):
            mode_html = (f"Mode de ciblage : <b>"
                         f"{orbital['prospection_mode_label']}</b>. ")
        channels_txt = ""
        if orbital.get("channels_note"):
            channels_txt = " " + _esc(orbital["channels_note"]) + "."
        orbital_html = f"""
<h2>6. Tomographie orbitale (satellite, sans GPR au sol)</h2>
<p>Axe : {orbital['axis']['source']} &mdash; longueur {orbital['axis']['length_m']} m,
azimuth {orbital['axis']['azimuth_deg']}&deg;. Terrain : {orbital['terrain_label']}
(attenuation SAR {orbital['terrain_props']['atten_sar_db_m']} dB/m). Bande SAR :
{orbital['band_label']}. {mode_html}Penetration orbitale metadata : SAR
{pen['sar_m']} m, thermique {pen['thermal_m']} m, gravimagnetique
{pen['gravmag_m']} m. Moteur : {_esc(orbital.get('engine', ''))}.
Constat : <b>{_esc(orbital.get('conclusion', ''))}</b>.{channels_txt}</p>
{_table(["Nature", "X axe (m)", "Y transverse (m)", "Profondeur (m)",
         "Taille (m)", "Volume (m3)", "Geometrie", "Signature",
         "Concordance", "Confiance"], rows)}
<p class="note">Capteurs : {orbital['sensors']['relief']} ;
{orbital['sensors']['spectral']}. Champ magnetique local (WMM) :
{orbital['geomag']['total_intensity_nt']} nT, inclinaison
{orbital['geomag']['inclination_deg']}&deg;. Seuil statistique : Z &gt;
{orbital.get('z_threshold', 2.8)} et confiance &ge; 75 % requis pour toute
anomalie declaree.</p>"""

    vip_html = "<h2>7. Mode VIP &mdash; InSAR avant/apr&egrave;s</h2>" \
        "<p>Comparaison non realisee.</p>"
    if vip:
        rows = [[z["type_label"], f"{z['latitude']:.5f}", f"{z['longitude']:.5f}",
                 f"{z['displacement_mm']} mm", f"{z['radius_m']} m",
                 f"{round(z['coherence'] * 100)}%", f"{z['confidence_pct']}%",
                 z["description"]] for z in vip.get("zones", [])]
        diag = vip.get("diagnostic") or {}
        reco_html = ""
        if diag.get("recommendations"):
            reco_html = "<ul>" + "".join(
                f"<li>{_esc(r)}</li>" for r in diag["recommendations"]) + "</ul>"
        vip_html = f"""
<h2>7. Mode VIP &mdash; InSAR avant/apr&egrave;s (Time Machine)</h2>
<p>Intervalle analys&eacute; : <b>{_esc(str(vip.get('date_before', '?')))}
&rarr; {_esc(str(vip.get('date_after', '?')))}</b>
({vip.get('days_elapsed', '?')} jours) &mdash; rayon {vip.get('radius_km', '?')} km.
Niveau de risque : <b>{_esc(str(diag.get('risk_level', '?')))}</b>.
Mod&eacute;lisation d&eacute;terministe type InSAR &mdash; cha&icirc;ne
Sentinel-1 r&eacute;elle &agrave; connecter (COMET-LiCS / ASF).</p>
{_table(["Nature", "Latitude", "Longitude", "D&eacute;placement", "Rayon",
         "Coh&eacute;rence", "Confiance", "Description"], rows)}
<p><b>AI Geo-Advisor :</b> {_esc(diag.get('text', ''))}</p>
{reco_html}"""

    summary_html = ""
    if fusion and fusion.get("summary"):
        s = fusion["summary"]
        summary_html = f"<p class='kpi'>Detections : {s['n_detections']} &mdash; " \
            f"Zones : {s['n_zones']} &mdash; Score global : <b>{s['global_score']}/100</b></p>"

    title = f"GeoDetect &mdash; Rapport d'analyse {sat['id'] if sat else ''}"
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<title>{title}</title>
<style>
  body {{ font-family: -apple-system, 'Segoe UI', Roboto, sans-serif; margin: 32px;
         color: #1a2233; max-width: 900px; }}
  h1 {{ border-bottom: 3px solid #0ea5e9; padding-bottom: 8px; }}
  h2 {{ color: #0369a1; margin-top: 28px; font-size: 17px; }}
  table {{ border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 13px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 9px; text-align: left; }}
  th {{ background: #e0f2fe; }}
  .kpi {{ background: #f0f9ff; border-left: 4px solid #0ea5e9; padding: 8px 12px; }}
  .note {{ font-size: 12px; color: #64748b; }}
  .meta {{ color: #64748b; font-size: 12px; }}
  @media print {{ .noprint {{ display: none; }} }}
</style></head><body>
<button class="noprint" onclick="window.print()"
        style="float:right;padding:8px 16px;cursor:pointer">
  Imprimer / Enregistrer en PDF</button>
<h1>{title}</h1>
<p class="meta">Genere le {sat['created'] if sat else ''} &mdash;
GeoDetect v1.7 (simulation + donnees reelles Open-Meteo / NASA POWER /
WMM-2025 / Copernicus Sentinel). Valeurs a but pedagogique et de
demonstration.</p>
<h2>0. Localisation</h2>
{coord_html}
{summary_html}
{real_html}
{layers_html}
{det_html}
{zone_html}
{tomo_html}\n{orbital_html}\n{vip_html}
</body></html>
"""
