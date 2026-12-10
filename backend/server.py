"""
Serveur HTTP de la plateforme GeoDetect.

API REST :
  GET  /                          -> tableau de bord (frontend)
  GET  /api/config                -> types de sol, valeurs par defaut
  POST /api/survey                -> cree une prospection (simulation GPR + magneto)
  GET  /api/survey/<id>           -> donnees completes de la prospection
  POST /api/survey/<id>/detect    -> lance le pipeline de detection
  GET  /api/survey/<id>/report    -> rapport JSON
  GET  /api/survey/<id>/report.csv-> rapport CSV (telechargeable)
  GET  /api/surveys               -> liste des prospections
  GET  /api/satellite/connectors  -> etat des connecteurs API reelles
  POST /api/satellite             -> couches satellite (lat, lon, rayon km)
  GET  /api/satellite/<id>        -> couches satellitaires d'une acquisition
  POST /api/satellite/<id>/fusion -> fusion avec une prospection locale
  GET  /api/satellite/<id>/export -> export KML/GPX/CSV (query : format,
                                     survey_id, tomo_id)
  GET  /api/satellite/<id>/report.html -> rapport d'analyse imprimable
  GET  /api/geo/convert?text=...  -> conversion decimal / DMS / UTM
  GET  /api/profile?lat1&lon1&lat2&lon2 -> profil topographique reel
  POST /api/tomography            -> tomographie du sous-sol (coupe 2D + cibles)
  GET  /api/tomography/<id>       -> tomographie enregistree
  POST /api/orbital               -> tomographie ORBITALE (SAR L/P, thermique,
                                     gravimag : aucun equipement au sol,
                                     mode de ciblage physique optional)
  POST /api/vip/compare           -> VIP avant/apres : deformation InSAR,
                                     excavations recentes, AI Geo-Advisor
  GET  /api/vip/<id>              -> analyse VIP enregistree
  GET  /api/orbital/<id>          -> tomographie orbitale enregistree
  GET  /api/commander/scan_window -> fenetre optimale de scan orbital
                                     (indice de penetrabilite 0-100 %,
                                     donnees reelles Open-Meteo)
  POST /api/commander/superres    -> AI Super-Resolution 4x d'une coupe
                                     orbitale (pan-sharpening + contours)

Sans dependance externe : http.server de la bibliotheque standard.
"""

import csv
import io
import json
import os
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from simulation import SOIL_TYPES, build_model, simulate_gpr, simulate_magnetic
from detection import run_detection
from satellite import simulate_satellite, GRID_N
from fusion import fuse as fuse_data
from connectors import connectors_status
import connectors as connectors_mod
import realdata
import geo as geoconv
import orbital as orbital_mod
import tomography as tomo_mod
import vip as vip_mod
import commander as commander_mod
import exports

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")

DEFAULT_PARAMS = {
    "width": 20.0,
    "depth": 3.0,
    "site_length": 20.0,
    "soil": "sable_humide",
    "antenna_freq_mhz": 400,
    "n_objects": 6,
    "void_ratio": 0.5,
    "noise_level": 0.15,
    "n_traces": 160,
    "mag_nx": 80,
    "mag_ny": 40,
    "water_table": False,
    "detection_threshold": 0.9,
    "seed": 42,
}

LOCK = threading.Lock()
SURVEYS = {}   # id -> survey dict
SATELLITE = {}  # id -> satellite acquisition dict
BOUND_HOST = "127.0.0.1"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
TOMOGRAPHY = {}  # id -> tomographie du sous-sol
ORBITAL = {}  # id -> tomographie orbitale
VIP = {}  # id -> analyses avant/apres (InSAR + AI Geo-Advisor)


def _sanitize_params(body):
    params = dict(DEFAULT_PARAMS)
    if not isinstance(body, dict):
        return params
    for k in DEFAULT_PARAMS:
        if k in body:
            v = body[k]
            if k in ("soil",):
                if v in SOIL_TYPES:
                    params[k] = v
            elif k in ("water_table",):
                params[k] = bool(v)
            elif isinstance(DEFAULT_PARAMS[k], float):
                try:
                    params[k] = max(0.05, min(200.0, float(v)))
                except (TypeError, ValueError):
                    pass
            elif isinstance(DEFAULT_PARAMS[k], int):
                try:
                    params[k] = max(1, min(5000, int(v)))
                except (TypeError, ValueError):
                    pass
    return params


def create_survey(body):
    params = _sanitize_params(body)
    model = build_model(params)
    t0 = time.time()
    gpr = simulate_gpr(model, params)
    mag = simulate_magnetic(model, params)
    elapsed = round(time.time() - t0, 3)
    sid = uuid.uuid4().hex[:12]
    survey = {
        "id": sid,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "params": params,
        "model": model,
        "gpr": gpr,
        "mag": mag,
        "sim_seconds": elapsed,
        "detections": None,
    }
    with LOCK:
        SURVEYS[sid] = survey
        if len(SURVEYS) > 30:
            oldest = min(SURVEYS, key=lambda s: SURVEYS[s]["created"])
            del SURVEYS[oldest]
    return survey


def survey_payload(survey, include_data=True):
    model = survey["model"]
    out = {
        "id": survey["id"],
        "created": survey["created"],
        "params": survey["params"],
        "sim_seconds": survey["sim_seconds"],
        "model": {
            "width": model["width"],
            "depth": model["depth"],
            "soil_label": model["soil_label"],
            "v_m_ns": model["v_m_ns"],
            "epsr": model["epsr"],
            "antenna_freq_mhz": model["antenna_freq_mhz"],
            "water_table_z": model["water_table_z"],
            "objects": model["objects"],
        },
        "gpr_meta": {k: survey["gpr"][k] for k in
                     ("n_traces", "n_samples", "dt_ns", "x_step")},
        "mag_meta": {k: survey["mag"][k] for k in
                     ("nx", "ny", "x_step", "y_step", "site_length", "unit")},
    }
    if include_data:
        out["gpr_data"] = survey["gpr"]["data"]
        out["mag_data"] = survey["mag"]["data"]
    if survey["detections"] is not None:
        out["detections"] = survey["detections"]
    return out


def report_rows(fused):
    rows = []
    for i, d in enumerate(fused, 1):
        rows.append({
            "N": i,
            "Type": d.get("type_label", d.get("type", "?")),
            "X_m": d["x_m"],
            "Y_m": d.get("y_m") if d.get("y_m") is not None else "-",
            "Profondeur_m": d["z_m"],
            "Confiance": d["confidence"],
            "Methodes": "+".join(d.get("methods", [])),
            "Amplitude": d.get("amplitude_nT", d.get("amplitude", "-")),
        })
    return rows


def report_csv(survey):
    dets = (survey.get("detections") or {}).get("fused", [])
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=[
        "N", "Type", "X_m", "Y_m", "Profondeur_m", "Confiance", "Methodes", "Amplitude"])
    writer.writeheader()
    for row in report_rows(dets):
        writer.writerow(row)
    return buf.getvalue()


def _apply_real_data(sat, real):
    """Enrichit les couches satellite avec les donnees reelles disponibles :
    gravimetrie remplacee par l'anomalie de Bouguer reelle (elevation
    Copernicus), thermique renseignee par la temperature du sol ERA5,
    magnetisme complete par le champ principal WMM-2025."""
    sat["real"] = {k: v for k, v in real.items() if k != "parts"}
    sat["real_parts"] = {}
    parts = real.get("parts") or {}
    if real.get("errors"):
        sat["real"]["details"] = real["errors"]

    if "bouguer" in parts and "elevation" in parts:
        boug = parts["bouguer"]
        elev = parts["elevation"]
        layer = sat["layers"]["gravity"]
        layer["data"] = realdata._resample_to(boug["grid_mgal"], sat["n"])
        layer["stats"] = _layer_stats(layer["data"])
        layer["real_data"] = True
        layer["real_method"] = boug["method"]
        sat["real_parts"]["bouguer"] = {
            "mean_mgal": boug["mean_mgal"], "min_mgal": boug["min_mgal"],
            "max_mgal": boug["max_mgal"], "unit": boug["unit"],
            "method": boug["method"]}
        sat["real_parts"]["elevation"] = {
            "min_m": elev["min_m"], "mean_m": elev["mean_m"],
            "max_m": elev["max_m"], "source": elev["source"],
            "grid_m": elev["grid_m"], "bbox": elev["bbox"], "n": elev["n"]}

    if "thermal" in parts:
        th = parts["thermal"]
        layer = sat["layers"]["thermal"]
        layer["real_data"] = True
        layer["real_mean_c"] = th["mean_c"]
        layer["real_amplitude_c"] = th["amplitude_c"]
        layer["real_source"] = th["source"]
        sat["real_parts"]["thermal"] = {
            "mean_c": th["mean_c"], "min_c": th["min_c"], "max_c": th["max_c"],
            "amplitude_c": th["amplitude_c"], "source": th["source"]}

    if "geomag" in parts:
        mag = parts["geomag"]
        layer = sat["layers"]["magnetic"]
        layer["real_data"] = True
        layer["real_field"] = mag
        sat["real_parts"]["geomag"] = {
            "total_intensity_nt": mag["total_intensity_nt"],
            "declination_deg": mag["declination_deg"],
            "inclination_deg": mag["inclination_deg"],
            "source": mag["source"]}

    if "elevation" in parts:
        sat["real_parts"].setdefault("elevation", {})


def _layer_stats(grid):
    flat = sorted(v for row in grid for v in row)
    n = len(flat)
    return {"min": round(flat[0], 4), "p02": round(flat[int(0.02 * n)], 4),
            "p50": round(flat[n // 2], 4), "p98": round(flat[int(0.98 * n)], 4),
            "max": round(flat[-1], 4)}


def create_satellite(body):
    lat = body.get("lat", 0.0)
    lon = body.get("lon", 0.0)
    radius_km = body.get("radius_km", 10.0)
    seed = body.get("seed")
    if seed is not None:
        try:
            seed = int(seed) & 0x7FFFFFFF
        except (TypeError, ValueError):
            seed = None
    use_real = bool(body.get("use_real", True))
    t0 = time.time()
    sat = simulate_satellite(lat, lon, radius_km, seed=seed)
    real = None
    if use_real:
        try:
            real = realdata.fetch_all(lat, lon, radius_km)
            _apply_real_data(sat, real)
        except Exception as exc:
            sat["real"] = {"status": "indisponible",
                           "details": {"erreur": f"{type(exc).__name__}: {exc}"}}
            sat["real_parts"] = {}
    sent = None
    if use_real and connectors_mod.sentinel_configured():
        try:
            sent = connectors_mod.fetch_sentinel2_indices(lat, lon, radius_km)
            sat["layers"]["multispectral"]["sentinel"] = sent
            sat["layers"]["multispectral"]["source_label"] = sent["source"]
        except Exception as exc:
            sent = {"configured": True, "active": False,
                    "error": f"{type(exc).__name__}: {exc}"}
    sat["sentinel"] = sent
    elapsed = round(time.time() - t0, 3)
    sid = uuid.uuid4().hex[:12]
    sat["id"] = sid
    sat["created"] = time.strftime("%Y-%m-%d %H:%M:%S")
    sat["sim_seconds"] = elapsed
    sat["source"] = "satellite+reel" if sat.get("real_parts") else "simulation"
    with LOCK:
        SATELLITE[sid] = sat
        if len(SATELLITE) > 30:
            oldest = min(SATELLITE, key=lambda s: SATELLITE[s]["created"])
            del SATELLITE[oldest]
    return sat


def satellite_payload(sat, include_data=True):
    out = {
        "id": sat["id"],
        "created": sat["created"],
        "source": sat["source"],
        "sim_seconds": sat["sim_seconds"],
        "geo": sat["geo"],
        "n": sat["n"],
        "real": sat.get("real"),
        "real_parts": sat.get("real_parts"),
        "sentinel": sat.get("sentinel"),
        "layers": {},
    }
    for key, layer in sat["layers"].items():
        entry = {k: layer[k] for k in
                 ("key", "label", "unit", "description", "sensor_hint", "bbox", "stats")}
        for extra in ("real_data", "real_method", "real_mean_c",
                      "real_amplitude_c", "real_source", "real_field",
                      "sentinel", "source_label"):
            if extra in layer:
                entry[extra] = layer[extra]
        if "sub_layers" in layer:
            entry["sub_layers"] = {
                sk: {"label": sv["label"], "unit": sv["unit"], "stats": sv["stats"]}
                for sk, sv in layer["sub_layers"].items()
            }
        if include_data:
            entry["data"] = layer["data"]
            if "sub_layers" in layer:
                for sk, sv in layer["sub_layers"].items():
                    entry["sub_layers"][sk]["data"] = sv["data"]
        out["layers"][key] = entry
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "GeoDetect/2.0"

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    def log_message(self, fmt, *args):
        pass

    # ---------------- routing ----------------

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/" or path == "/index.html":
            self._static("index.html", "text/html; charset=utf-8")
        elif path == "/app.js":
            self._static("app.js", "application/javascript; charset=utf-8")
        elif path == "/style.css":
            self._static("style.css", "text/css; charset=utf-8")
        elif path == "/api/config":
            self._send(200, {
                "soil_types": {k: v["label"] for k, v in SOIL_TYPES.items()},
                "tomo_soils": {k: v["label"] for k, v in tomo_mod.TOMO_SOILS.items()},
                "target_types": {k: v["label"] for k, v in tomo_mod.TARGET_TYPES.items()},
                "orbital_terrains": {k: v["label"]
                                     for k, v in orbital_mod.ORBITAL_TERRAINS.items()},
                "prospection_modes": {k: v["label"]
                                      for k, v in orbital_mod.PROSPECTION_MODES.items()},
                "sar_bands": {k: v["label"] for k, v in orbital_mod.SAR_BANDS.items()},
                "defaults": DEFAULT_PARAMS,
            })
        elif path == "/api/surveys":
            with LOCK:
                lst = [{"id": s["id"], "created": s["created"],
                        "soil": s["model"]["soil_label"]}
                       for s in SURVEYS.values()]
            self._send(200, {"surveys": lst})
        elif path == "/api/sentinel/status":
            self._send(200, connectors_mod.sentinel_status())
        elif path == "/api/satellite/connectors":
            self._send(200, {"connectors": connectors_status()})
        elif path == "/api/real/all":
            query = dict(p.split("=", 1) for p in self.path.split("?")[1].split("&")
                         if "=" in p) if "?" in self.path else {}
            try:
                lat = float(query.get("lat", 0))
                lon = float(query.get("lon", 0))
                radius_km = max(0.5, min(500.0, float(query.get("radius_km", 10))))
            except (TypeError, ValueError):
                self._send(400, {"error": "parametres lat/lon/radius_km invalides"})
                return
            res = realdata.fetch_all(lat, lon, radius_km)
            res["parts"] = {
                k: {kk: vv for kk, vv in v.items()
                    if kk not in ("grid_m", "grid_mgal", "bbox")}
                for k, v in res["parts"].items()}
            self._send(200, res)
        elif path == "/api/geo/convert":
            query = dict(p.split("=", 1) for p in self.path.split("?")[1].split("&")
                         if "=" in p) if "?" in self.path else {}
            text = urllib.parse.unquote(query.get("text", ""))
            try:
                self._send(200, geoconv.convert_input(text))
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
        elif path == "/api/profile":
            query = dict(p.split("=", 1) for p in self.path.split("?")[1].split("&")
                         if "=" in p) if "?" in self.path else {}
            try:
                lat1 = float(query.get("lat1"))
                lon1 = float(query.get("lon1"))
                lat2 = float(query.get("lat2"))
                lon2 = float(query.get("lon2"))
                n = int(query.get("n", 40))
            except (TypeError, ValueError):
                self._send(400, {"error": "parametres lat1/lon1/lat2/lon2 invalides"})
                return
            try:
                prof = realdata.fetch_elevation_profile(lat1, lon1, lat2, lon2, n=n)
            except Exception as exc:
                self._send(502, {"error": f"elevation indisponible : {exc}"})
                return
            self._send(200, prof)
        elif path == "/api/commander/scan_window":
            query = dict(p.split("=", 1) for p in self.path.split("?")[1].split("&")
                         if "=" in p) if "?" in self.path else {}
            try:
                lat = float(query.get("lat", 0))
                lon = float(query.get("lon", 0))
            except (TypeError, ValueError):
                self._send(400, {"error": "parametres lat/lon invalides"})
                return
            terrain = query.get("terrain", "sol_aride")
            try:
                res = commander_mod.scan_window(lat, lon, terrain=terrain)
            except Exception as exc:
                self._send(200, {"status": "indisponible",
                                 "error": f"{type(exc).__name__}: {exc}",
                                 "lat": lat, "lon": lon, "terrain": terrain})
                return
            self._send(200, res)
        elif path.startswith("/api/tomography/"):
            sid = path.strip("/").split("/")[2]
            with LOCK:
                tomo = TOMOGRAPHY.get(sid)
            if not tomo:
                self._send(404, {"error": "tomographie inconnue"})
                return
            self._send(200, tomo_mod.tomo_payload(tomo, include_data=False))
        elif path.startswith("/api/vip/"):
            sid = path.strip("/").split("/")[2]
            with LOCK:
                vip = VIP.get(sid)
            if not vip:
                self._send(404, {"error": "analyse VIP inconnue"})
                return
            self._send(200, vip_mod.vip_payload(vip, include_data=False))
        elif path.startswith("/api/orbital/"):
            sid = path.strip("/").split("/")[2]
            with LOCK:
                orb = ORBITAL.get(sid)
            if not orb:
                self._send(404, {"error": "tomographie orbitale inconnue"})
                return
            self._send(200, orbital_mod.orbital_payload(orb, include_data=False))
        elif path.startswith("/api/satellite/"):
            parts = path.strip("/").split("/")
            sid = parts[2] if len(parts) > 2 else ""
            with LOCK:
                sat = SATELLITE.get(sid)
            if not sat:
                self._send(404, {"error": "acquisition satellite inconnue"})
                return
            if len(parts) > 3 and parts[3].startswith("export"):
                query = dict(p.split("=", 1) for p in self.path.split("?")[1].split("&")
                             if "=" in p) if "?" in self.path else {}
                fmt = (query.get("format") or "csv").lower()
                with LOCK:
                    survey = SURVEYS.get(query.get("survey_id", "")) \
                        if query.get("survey_id") else None
                    tomo = TOMOGRAPHY.get(query.get("tomo_id", "")) \
                        if query.get("tomo_id") else None
                    orb = ORBITAL.get(query.get("orb_id", "")) \
                        if query.get("orb_id") else None
                    vip = VIP.get(query.get("vip_id", "")) \
                        if query.get("vip_id") else None
                    fusion = sat.get("fusion")
                try:
                    if fmt == "kml":
                        body = exports.build_kml(sat, survey, fusion, tomo, orbital=orb,
                                                 title=f"GeoDetect {sid}", vip=vip)
                        ctype = "application/vnd.google-earth.kml+xml"
                        fname = f"geodetect_{sid}.kml"
                    elif fmt == "gpx":
                        body = exports.build_gpx(sat, survey, fusion, tomo, orbital=orb,
                                                 title=f"GeoDetect {sid}", vip=vip)
                        ctype = "application/gpx+xml"
                        fname = f"geodetect_{sid}.gpx"
                    else:
                        body = exports.build_csv(sat, survey, fusion, tomo, orbital=orb,
                                                 vip=vip)
                        ctype = "text/csv; charset=utf-8"
                        fname = f"geodetect_{sid}.csv"
                except Exception as exc:
                    self._send(500, {"error": f"export impossible : {exc}"})
                    return
                payload = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition",
                                 f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            if len(parts) > 3 and parts[3] == "report.html":
                query = dict(p.split("=", 1) for p in self.path.split("?")[1].split("&")
                             if "=" in p) if "?" in self.path else {}
                with LOCK:
                    survey = SURVEYS.get(query.get("survey_id", "")) \
                        if query.get("survey_id") else None
                    tomo = TOMOGRAPHY.get(query.get("tomo_id", "")) \
                        if query.get("tomo_id") else None
                    orb = ORBITAL.get(query.get("orb_id", "")) \
                        if query.get("orb_id") else None
                    fusion = sat.get("fusion")
                with LOCK:
                    vip = VIP.get(query.get("vip_id", "")) \
                        if query.get("vip_id") else None
                html = exports.build_report_html(sat, survey, fusion, tomo,
                                                 orbital=orb, vip=vip)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                payload = html.encode("utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            if len(parts) > 3 and parts[3] == "fusion":
                # la fusion se declenche en POST ; GET renvoie la derniere
                if sat.get("fusion"):
                    self._send(200, sat["fusion"])
                else:
                    self._send(404, {"error": "fusion non encore calculee "
                                             "(POST /api/satellite/<id>/fusion)"})
            else:
                self._send(200, satellite_payload(sat, include_data=True))
        elif path.startswith("/api/survey/"):
            parts = path.strip("/").split("/")
            sid = parts[2] if len(parts) > 2 else ""
            with LOCK:
                survey = SURVEYS.get(sid)
            if not survey:
                self._send(404, {"error": "prospection inconnue"})
                return
            if len(parts) > 3 and parts[3] == "report":
                dets = (survey.get("detections") or {}).get("fused", [])
                model = survey["model"]
                self._send(200, {
                    "id": sid,
                    "created": survey["created"],
                    "site": {
                        "largeur_m": model["width"],
                        "profondeur_m": model["depth"],
                        "sol": model["soil_label"],
                        "vitesse_gpr_m_ns": model["v_m_ns"],
                    },
                    "parametres": survey["params"],
                    "nombre_objets_enfouis": len(model["objects"]),
                    "detections": report_rows(dets),
                    "total": len(dets),
                })
            elif len(parts) > 3 and parts[3] == "report.csv":
                csv_text = report_csv(survey)
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition",
                                 f'attachment; filename="geodetect_rapport_{sid}.csv"')
                payload = csv_text.encode("utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            else:
                self._send(200, survey_payload(survey, include_data=True))
        else:
            self._send(404, {"error": "route inconnue"})

    def do_POST(self):
        path = self.path.split("?")[0]
        parts = path.strip("/").split("/")
        if path == "/api/survey":
            body = self._read_body()
            survey = create_survey(body)
            self._send(200, survey_payload(survey, include_data=True))
        elif path == "/api/sentinel/config":
            if BOUND_HOST not in LOOPBACK_HOSTS \
                    or self.client_address[0] not in LOOPBACK_HOSTS:
                self._send(403, {
                    "error": "Configuration Sentinel autorisee uniquement en "
                             "local. Sur un serveur public, utilisez les "
                             "variables d'environnement SENTINEL_CLIENT_ID / "
                             "SENTINEL_CLIENT_SECRET.",
                })
                return
            body = self._read_body()
            client_id = str(body.get("client_id", "")).strip()
            client_secret = str(body.get("client_secret", "")).strip()
            if not client_id or not client_secret:
                self._send(400, {"error": "client_id et client_secret requis"})
                return
            path_env = connectors_mod.save_sentinel_credentials(
                client_id, client_secret)
            self._send(200, {
                "status": "ok",
                "configured": True,
                "env_file": os.path.basename(path_env),
                "source": connectors_mod.sentinel_status()["data_source"],
            })
        elif path == "/api/satellite":
            body = self._read_body()
            sat = create_satellite(body)
            self._send(200, satellite_payload(sat, include_data=True))
        elif len(parts) == 4 and parts[0] == "api" and parts[1] == "satellite" \
                and parts[3] == "fusion":
            sid = parts[2]
            body = self._read_body()
            survey_id = body.get("survey_id") if isinstance(body, dict) else None
            with LOCK:
                sat = SATELLITE.get(sid)
                survey = SURVEYS.get(survey_id) if survey_id else None
            if not sat:
                self._send(404, {"error": "acquisition satellite inconnue"})
                return
            if not survey or not survey.get("detections"):
                self._send(400, {"error": "prospection inconnue ou sans detection — "
                                         "lancer d'abord une prospection + detection"})
                return
            top = int(body.get("top_zones", 5) or 5)
            t0 = time.time()
            result = fuse_data(survey, sat, top_zones=max(1, min(10, top)))
            result["fusion_seconds"] = round(time.time() - t0, 3)
            result["survey_id"] = survey_id
            result["satellite_id"] = sid
            with LOCK:
                sat["fusion"] = result
            self._send(200, result)
        elif path == "/api/geo/convert":
            body = self._read_body()
            text = (body.get("text") if isinstance(body, dict) else "") or ""
            try:
                self._send(200, geoconv.convert_input(str(text)))
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
        elif path == "/api/tomography":
            body = self._read_body()
            if not isinstance(body, dict):
                body = {}
            try:
                lat = float(body.get("lat", 0.0))
                lon = float(body.get("lon", 0.0))
            except (TypeError, ValueError):
                self._send(400, {"error": "lat/lon invalides"})
                return
            length = body.get("length_m", 40.0)
            depth = body.get("max_depth_m", 10.0)
            soil = body.get("soil", "sable_humide")
            freq = body.get("freq_mhz", 0) or 0
            seed = body.get("seed")
            axis = body.get("axis")
            t0 = time.time()
            try:
                tomo = tomo_mod.build_tomography(
                    lat, lon, length_m=float(length), max_depth_m=float(depth),
                    soil=soil, freq_mhz=int(freq), seed=seed, axis=axis)
            except Exception as exc:
                self._send(500, {"error": f"tomographie impossible : {exc}"})
                return
            tomo["tomography_seconds"] = round(time.time() - t0, 3)
            tid = uuid.uuid4().hex[:12]
            tomo["id"] = tid
            tomo["created"] = time.strftime("%Y-%m-%d %H:%M:%S")
            with LOCK:
                TOMOGRAPHY[tid] = tomo
                if len(TOMOGRAPHY) > 30:
                    oldest = min(TOMOGRAPHY, key=lambda s: TOMOGRAPHY[s]["created"])
                    del TOMOGRAPHY[oldest]
            self._send(200, tomo_mod.tomo_payload(tomo, include_data=True))
        elif path == "/api/orbital":
            body = self._read_body()
            if not isinstance(body, dict):
                body = {}
            try:
                lat = float(body.get("lat", 0.0))
                lon = float(body.get("lon", 0.0))
            except (TypeError, ValueError):
                self._send(400, {"error": "lat/lon invalides"})
                return
            length = body.get("length_m", 40.0)
            depth = body.get("max_depth_m", 10.0)
            terrain = body.get("terrain", "sable_sec")
            band = body.get("band", "L")
            seed = body.get("seed")
            axis = body.get("axis")
            mode = body.get("mode", "general")
            t0 = time.time()
            try:
                orb = orbital_mod.build_orbital_tomography(
                    lat, lon, length_m=float(length), max_depth_m=float(depth),
                    terrain=terrain, band=band, seed=seed, axis=axis, mode=mode)
            except Exception as exc:
                self._send(500, {"error": f"tomographie orbitale impossible : {exc}"})
                return
            commander_mod.enrich_targets(orb)
            orb["alerts"] = commander_mod.build_alerts(orb)
            orb["orbital_seconds"] = round(time.time() - t0, 3)
            oid = uuid.uuid4().hex[:12]
            orb["id"] = oid
            orb["created"] = time.strftime("%Y-%m-%d %H:%M:%S")
            with LOCK:
                ORBITAL[oid] = orb
                if len(ORBITAL) > 30:
                    oldest = min(ORBITAL, key=lambda s: ORBITAL[s]["created"])
                    del ORBITAL[oldest]
            self._send(200, orbital_mod.orbital_payload(orb, include_data=True))
        elif path == "/api/commander/superres":
            body = self._read_body()
            if not isinstance(body, dict):
                body = {}
            oid = str(body.get("orb_id", ""))
            with LOCK:
                orb = ORBITAL.get(oid)
            if not orb:
                self._send(404, {"error": "tomographie orbitale inconnue "
                                          "(lancez d'abord un scan orbital)"})
                return
            if orb.get("blocked"):
                self._send(400, {"error": orb.get(
                    "message", "scan bloqué (zone aquatique)")})
                return
            factor = body.get("factor", 4)
            hs_grid = None
            try:
                elev = realdata.fetch_elevation_grid(
                    orb["lat"], orb["lon"],
                    max(0.5, orb["length_m"] / 2000.0))
                hs_grid = elev["grid_m"]
            except Exception:
                hs_grid = None
            try:
                res = commander_mod.super_resolve(orb["section"],
                                                  factor=factor,
                                                  hs_grid=hs_grid)
            except Exception as exc:
                self._send(500, {"error": f"super-resolution impossible : {exc}"})
                return
            res["orb_id"] = oid
            res["lat"] = orb["lat"]
            res["lon"] = orb["lon"]
            self._send(200, res)
        elif path == "/api/vip/compare":
            body = self._read_body()
            if not isinstance(body, dict):
                body = {}
            try:
                lat = float(body.get("lat", 0.0))
                lon = float(body.get("lon", 0.0))
            except (TypeError, ValueError):
                self._send(400, {"error": "lat/lon invalides"})
                return
            before = str(body.get("date_before", "")).strip()
            after = str(body.get("date_after", "")).strip()
            radius = body.get("radius_km", 10.0)
            seed = body.get("seed")
            t0 = time.time()
            try:
                vip = vip_mod.build_change_analysis(
                    lat, lon, before, after, radius_km=float(radius), seed=seed)
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
                return
            except Exception as exc:
                self._send(500, {"error": f"analyse VIP impossible : {exc}"})
                return
            vip["vip_seconds"] = round(time.time() - t0, 3)
            vid = uuid.uuid4().hex[:12]
            vip["id"] = vid
            vip["created"] = time.strftime("%Y-%m-%d %H:%M:%S")
            with LOCK:
                VIP[vid] = vip
                if len(VIP) > 30:
                    oldest = min(VIP, key=lambda s: VIP[s]["created"])
                    del VIP[oldest]
            self._send(200, vip_mod.vip_payload(vip, include_data=True))
        elif len(parts) == 4 and parts[0] == "api" and parts[1] == "survey" \
                and parts[3] == "detect":
            sid = parts[2]
            with LOCK:
                survey = SURVEYS.get(sid)
            if not survey:
                self._send(404, {"error": "prospection inconnue"})
                return
            body = self._read_body()
            if isinstance(body, dict) and "detection_threshold" in body:
                survey["params"]["detection_threshold"] = max(
                    0.1, min(0.9, float(body["detection_threshold"])))
            t0 = time.time()
            survey["detections"] = run_detection(survey)
            elapsed = round(time.time() - t0, 3)
            fused = survey["detections"]["fused"]
            self._send(200, {
                "id": sid,
                "detection_seconds": elapsed,
                "detections": survey["detections"],
                "summary": {
                    "total": len(fused),
                    "voids": sum(1 for d in fused if d.get("type") == "vide"),
                    "metals": sum(1 for d in fused if d.get("type") == "metal"),
                },
            })
        else:
            self._send(404, {"error": "route inconnue"})

    def _static(self, name, ctype):
        fp = os.path.join(FRONTEND_DIR, name)
        if not os.path.isfile(fp):
            self._send(404, {"error": "fichier manquant"})
            return
        with open(fp, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


def main(host="127.0.0.1", port=8000):
    global BOUND_HOST
    BOUND_HOST = host
    loaded = connectors_mod.load_env()
    if loaded:
        print("Variables .env chargees : " + ", ".join(loaded))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"GeoDetect actif sur http://{host}:{port}")
    return server


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Plateforme GeoDetect")
    ap.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int,
                    default=int(os.environ.get("PORT", "8000")))
    args = ap.parse_args()
    main(args.host, args.port).serve_forever()
