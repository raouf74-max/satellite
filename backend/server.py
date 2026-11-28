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

Sans dependance externe : http.server de la bibliotheque standard.
"""

import csv
import io
import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from simulation import SOIL_TYPES, build_model, simulate_gpr, simulate_magnetic
from detection import run_detection
from satellite import simulate_satellite
from fusion import fuse as fuse_data
from connectors import connectors_status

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
    t0 = time.time()
    sat = simulate_satellite(lat, lon, radius_km, seed=seed)
    elapsed = round(time.time() - t0, 3)
    sid = uuid.uuid4().hex[:12]
    sat["id"] = sid
    sat["created"] = time.strftime("%Y-%m-%d %H:%M:%S")
    sat["sim_seconds"] = elapsed
    sat["source"] = "simulation"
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
        "layers": {},
    }
    for key, layer in sat["layers"].items():
        entry = {k: layer[k] for k in
                 ("key", "label", "unit", "description", "sensor_hint", "bbox", "stats")}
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
    server_version = "GeoDetect/1.1"

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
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
                "defaults": DEFAULT_PARAMS,
            })
        elif path == "/api/surveys":
            with LOCK:
                lst = [{"id": s["id"], "created": s["created"],
                        "soil": s["model"]["soil_label"]}
                       for s in SURVEYS.values()]
            self._send(200, {"surveys": lst})
        elif path == "/api/satellite/connectors":
            self._send(200, {"connectors": connectors_status()})
        elif path.startswith("/api/satellite/"):
            parts = path.strip("/").split("/")
            sid = parts[2] if len(parts) > 2 else ""
            with LOCK:
                sat = SATELLITE.get(sid)
            if not sat:
                self._send(404, {"error": "acquisition satellite inconnue"})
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
        self.end_headers()
        self.wfile.write(data)


def main(host="127.0.0.1", port=8000):
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"GeoDetect actif sur http://{host}:{port}")
    return server


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Plateforme GeoDetect")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    main(args.host, args.port).serve_forever()
