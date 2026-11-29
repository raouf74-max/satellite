"""
Connecteurs prets a l'emploi pour les API satellitaires reelles.

Chaque connecteur encapsule l'endpoint, l'authentification et la construction
de requete d'une source de donnees reelle. Tant que les variables
d'environnement ne sont pas definies, `is_configured()` renvoie False et
`fetch()` leve une erreur claire ; la plateforme utilise alors la simulation
(backend/satellite.py).

Sources couvertes :
  - Sentinel Hub / Copernicus  : imagerie multispectrale (Sentinel-2)
  - NASA Earthdata / Landsat   : multispectral + thermique (Landsat 9)
  - ESA Swarm                  : magnetometrie crustale
  - GRACE-FO / GOCE (ICGEM)    : gravimetrie

Variables d'environnement attendues :
  SENTINEL_HUB_CLIENT_ID, SENTINEL_HUB_CLIENT_SECRET
  EARTHDATA_TOKEN
  SWARM_API_TOKEN (optionnel, la plupart des produits Swarm sont ouverts)

Aucune dependance externe : urllib standard.
"""

import json
import math
import os
import time
import urllib.parse
import urllib.request
import urllib.error


class SatelliteConnector:
    """Classe de base d'un connecteur de donnees satellitaires reelles."""

    name = "base"
    label = "Connecteur de base"
    provider = ""
    docs_url = ""
    layers = ()
    required_env = ()
    base_url = ""

    def is_configured(self):
        return all(os.environ.get(k) for k in self.required_env)

    def missing_env(self):
        return [k for k in self.required_env if not os.environ.get(k)]

    def status(self):
        return {
            "name": self.name,
            "label": self.label,
            "provider": self.provider,
            "docs_url": self.docs_url,
            "layers": list(self.layers),
            "configured": self.is_configured(),
            "missing_env": self.missing_env(),
        }

    def _bbox_params(self, bbox):
        return {
            "lat_min": bbox["lat_min"], "lat_max": bbox["lat_max"],
            "lon_min": bbox["lon_min"], "lon_max": bbox["lon_max"],
        }

    def fetch(self, layer, bbox, time_range=None):
        raise NotImplementedError


class SentinelHubConnector(SatelliteConnector):
    """
    Copernicus Sentinel-2 via Sentinel Hub Process API.
    https://docs.sentinel-hub.com/api/latest/api/process/
    """

    name = "sentinel_hub"
    label = "Sentinel-2 (Copernicus) — multispectral / hyperspectral"
    provider = "Sentinel Hub (Copernicus)"
    docs_url = "https://docs.sentinel-hub.com/api/latest/api/process/"
    layers = ("multispectral",)
    required_env = ("SENTINEL_HUB_CLIENT_ID", "SENTINEL_HUB_CLIENT_SECRET")
    base_url = "https://services.sentinel-hub.com"

    def _auth_token(self):
        data = urllib.parse.urlencode({
            "grant_type": "client_credentials",
            "client_id": os.environ["SENTINEL_HUB_CLIENT_ID"],
            "client_secret": os.environ["SENTINEL_HUB_CLIENT_SECRET"],
        }).encode()
        req = urllib.request.Request(self.base_url + "/auth/realms/main/protocol/openid-connect/token",
                                     data=data, method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())["access_token"]

    def fetch(self, layer, bbox, time_range=None):
        """Recuperer une miniature multispectrale (NDVI + bandes) du site."""
        if not self.is_configured():
            raise RuntimeError(
                "Sentinel Hub non configure — definir : " + ", ".join(self.missing_env()))
        if layer != "multispectral":
            raise ValueError(f"capteur non pris en charge : {layer}")
        token = self._auth_token()
        time_range = time_range or ("2024-01-01T00:00:00Z", "2024-12-31T23:59:59Z")
        payload = {
            "input": {
                "bounds": {
                    "bbox": [bbox["lon_min"], bbox["lat_min"],
                             bbox["lon_max"], bbox["lat_max"]],
                    "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"},
                },
                "data": [{
                    "type": "sentinel-2-l2a",
                    "dataFilter": {"timeRange": {"from": time_range[0], "to": time_range[1]},
                                   "maxCloudCoverage": 20.0},
                }],
            },
            "output": {"width": 64, "height": 64, "responses": [
                {"identifier": "ndvi", "format": {"type": "application/json"}}]},
            "evalscript": """
                // VERSION=3
                function setup() {
                  return {input: ["B04", "B08", "B11", "SCL"], output: {
                    bands: 3, sampleType: "FLOAT32"}};
                }
                function evaluatePixel(s) {
                  let ndvi = (s.B08 - s.B04) / (s.B08 + s.B04);
                  // proxy oxydes de fer : ratio rouge/SWIR
                  let iron = s.B04 / (s.B11 + 1e-6);
                  // proxy alteration : SWIR / NIR
                  let alter = s.B11 / (s.B08 + 1e-6);
                  return [ndvi, iron, alter];
                }
            """,
        }
        req = urllib.request.Request(
            self.base_url + "/api/v1/process",
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {token}",
                     "Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())


class NasaEarthdataConnector(SatelliteConnector):
    """
    NASA Earthdata / Landsat 9 : multispectral + thermique.
    https://ladsweb.modaps.eosdis.nasa.gov/APIs/
    """

    name = "nasa_earthdata"
    label = "Landsat 9 (NASA Earthdata) — multispectral + thermique"
    provider = "NASA Earthdata"
    docs_url = "https://ladsweb.modaps.eosdis.nasa.gov/APIs/"
    layers = ("multispectral", "thermal")
    required_env = ("EARTHDATA_TOKEN",)
    base_url = "https://ladsweb.modaps.eosdis.nasa.gov"

    def fetch(self, layer, bbox, time_range=None):
        if not self.is_configured():
            raise RuntimeError(
                "NASA Earthdata non configure — definir : " + ", ".join(self.missing_env()))
        api = (f"{self.base_url}/api/v1/laads/spatial?bounding_box="
               f"{bbox['lat_min']},{bbox['lon_min']},{bbox['lat_max']},{bbox['lon_max']}")
        req = urllib.request.Request(api, headers={
            "Authorization": f"Bearer {os.environ['EARTHDATA_TOKEN']}"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())


class SwarmConnector(SatelliteConnector):
    """
    ESA Swarm : champ magnetique crustal.
    https://swarm-diss.eo.esa.int/
    """

    name = "esa_swarm"
    label = "ESA Swarm — magnetometrie crustale"
    provider = "ESA"
    docs_url = "https://swarm-diss.eo.esa.int/"
    layers = ("magnetic",)
    required_env = ()
    base_url = "https://swarm-diss.eo.esa.int"

    def fetch(self, layer, bbox, time_range=None):
        """Les produits Swarm (ex. MMA_SHA_2_) sont en acces libre."""
        product = "SW_OPER_MMA_SHA_2C_2F"
        url = (f"{self.base_url}/resto/api/collections/Swarm/search.json?"
               f"box={bbox['lon_min']},{bbox['lat_min']},"
               f"{bbox['lon_max']},{bbox['lat_max']}&productType={product}&maxRecords=10")
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())


class GraceGoceConnector(SatelliteConnector):
    """
    GRACE-FO / GOCE : gravimetrie (modeles de champ de gravite ICGEM).
    https://icgem.gfz-potsdam.de/
    """

    name = "grace_goce"
    label = "GRACE-FO / GOCE — gravimetrie (Bouguer)"
    provider = "NASA / GFZ ICGEM"
    docs_url = "https://icgem.gfz-potsdam.de/home"
    layers = ("gravity",)
    required_env = ()
    base_url = "http://icgem.gfz-potsdam.de"

    def fetch(self, layer, bbox, time_range=None):
        """Calcul de gravite via le service ICGEM (calculaton service)."""
        url = (f"{self.base_url}/icgem/getGravity?model=EIGEN_6C4&"
               f"latitude={bbox['lat_min']}:{bbox['lat_max']}:0.01&"
               f"longitude={bbox['lon_min']}:{bbox['lon_max']}:0.01&"
               f"gravity=anomaly_bouguer&format=gdf")
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.read().decode("utf-8", errors="replace")


CONNECTORS = {
    c.name: c for c in
    (SentinelHubConnector(), NasaEarthdataConnector(),
     SwarmConnector(), GraceGoceConnector())
}


def connectors_status():
    return [c.status() for c in CONNECTORS.values()]


def get_connector(name):
    return CONNECTORS.get(name)


# --------------------------------------------------------------------------
# Connexion reelle Copernicus Data Space (CDSE) / Sentinel Hub
#   token  : identity.dataspace.copernicus.eu (OpenID Connect)
#   proces : sh.dataspace.copernicus.eu/api/v1/process (Sentinel-2 L2A)
# Identifiants : SENTINEL_CLIENT_ID / SENTINEL_CLIENT_SECRET (env ou .env)
# --------------------------------------------------------------------------

CDSE_TOKEN_URL = ("https://identity.dataspace.copernicus.eu/auth/realms/"
                  "CDSE/protocol/openid-connect/token")
CDSE_PROCESS_URL = "https://sh.dataspace.copernicus.eu/api/v1/process"

SENTINEL2_EVALSCRIPT = """
    // VERSION=3
    function setup() {
      return {input: ["B02", "B03", "B04", "B08", "B11", "B12"],
              output: {bands: 4, sampleType: "FLOAT32"}};
    }
    function evaluatePixel(s) {
      let ndvi = (s.B08 - s.B04) / (s.B08 + s.B04 + 1e-9);
      // indice d'eau (eau libre / humidite de surface) : vert / NIR
      let ndwi = (s.B03 - s.B08) / (s.B03 + s.B08 + 1e-9);
      // proxy oxydes de fer : rouge / SWIR1 (B04/B11)
      let iron = s.B04 / (s.B11 + 1e-9);
      // proxy alteration hydrothermale : SWIR1 / SWIR2 (B11/B12)
      let alter = s.B11 / (s.B12 + 1e-9);
      return [ndvi, ndwi, iron, alter];
    }
"""

_TOKEN_CACHE = {"token": None, "expires": 0.0}


def _project_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_env(path=None):
    """Charge un fichier .env (cle=valeur) sans ecraser l'environnement.

    Renvoie la liste des cles effectivement chargees.
    """
    path = path or os.path.join(_project_root(), ".env")
    loaded = []
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError:
        return loaded
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def sentinel_credentials():
    """Identifiants CDSE (SENTINEL_CLIENT_ID/SECRET, fallback SENTINEL_HUB_*)."""
    client_id = (os.environ.get("SENTINEL_CLIENT_ID")
                 or os.environ.get("SENTINEL_HUB_CLIENT_ID"))
    client_secret = (os.environ.get("SENTINEL_CLIENT_SECRET")
                     or os.environ.get("SENTINEL_HUB_CLIENT_SECRET"))
    return client_id, client_secret


def sentinel_configured():
    client_id, client_secret = sentinel_credentials()
    return bool(client_id and client_secret)


def save_sentinel_credentials(client_id, client_secret, path=None):
    """Enregistre les identifiants dans le .env du projet et l'environment."""
    path = path or os.path.join(_project_root(), ".env")
    entries = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                entries[key.strip()] = value.strip()
    except OSError:
        pass
    entries["SENTINEL_CLIENT_ID"] = client_id
    entries["SENTINEL_CLIENT_SECRET"] = client_secret
    entries.pop("SENTINEL_HUB_CLIENT_ID", None)
    entries.pop("SENTINEL_HUB_CLIENT_SECRET", None)
    body = "".join(f"{k}={v}\n" for k, v in sorted(entries.items()))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)
    os.environ["SENTINEL_CLIENT_ID"] = client_id
    os.environ["SENTINEL_CLIENT_SECRET"] = client_secret
    sentinel_reset_token()
    return path


def sentinel_reset_token():
    _TOKEN_CACHE["token"] = None
    _TOKEN_CACHE["expires"] = 0.0


def sentinel_token(fetcher=None, now=None):
    """Token OpenID Connect CDSE (cache jusqu'a 30 s de son expiration)."""
    client_id, client_secret = sentinel_credentials()
    if not (client_id and client_secret):
        raise RuntimeError(
            "Copernicus/Sentinel Hub non configure — definir "
            "SENTINEL_CLIENT_ID et SENTINEL_CLIENT_SECRET (env ou .env)")
    if now is None:
        now = time.time()
    if _TOKEN_CACHE["token"] and now < _TOKEN_CACHE["expires"] - 30:
        return _TOKEN_CACHE["token"]
    if fetcher is None:
        fetcher = _request_cdse_token
    token, expires_in = fetcher(client_id, client_secret)
    _TOKEN_CACHE["token"] = token
    _TOKEN_CACHE["expires"] = now + float(expires_in or 600)
    return token


def _request_cdse_token(client_id, client_secret):
    data = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
    }).encode()
    req = urllib.request.Request(CDSE_TOKEN_URL, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read())
    return payload["access_token"], payload.get("expires_in", 600)


def sentinel2_process_payload(lat, lon, radius_km=10.0, time_range=None,
                              width=64):
    """Requete Process API Sentinel-2 L2A (NDVI, oxydes de fer, alteration)."""
    lat = float(lat)
    lon = float(lon)
    d_lat = float(radius_km) / 111.32
    d_lon = float(radius_km) / (111.32 * max(0.05, math.cos(lat * math.pi / 180)))
    bbox = [lon - d_lon, lat - d_lat, lon + d_lon, lat + d_lat]
    time_range = time_range or ("2024-01-01T00:00:00Z", "2024-12-31T23:59:59Z")
    return {
        "input": {
            "bounds": {
                "bbox": bbox,
                "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"},
            },
            "data": [{
                "type": "sentinel-2-l2a",
                "dataFilter": {
                    "timeRange": {"from": time_range[0], "to": time_range[1]},
                    "maxCloudCoverage": 20.0,
                },
            }],
        },
        "output": {"width": width, "height": width, "responses": [
            {"identifier": "default", "format": {"type": "application/json"}}]},
        "evalscript": SENTINEL2_EVALSCRIPT,
    }


def _normalize_sentinel2(raw, bbox, time_range, width=None):
    """Normalise la reponse Process API JSON en indices moyens ET valeurs
    par pixel (tableaux plats row-major, necessaires au Z-score v2.0)."""
    samples = raw
    if isinstance(raw, dict):
        samples = (raw.get("data") or raw.get("output")
                   or raw.get("default") or [])
    ndvi_vals, ndwi_vals, iron_vals, alter_vals = [], [], [], []
    if isinstance(samples, list):
        for s in samples:
            if isinstance(s, (list, tuple)) and len(s) >= 3:
                ndvi_vals.append(float(s[0]))
                # format v2.0 : [ndvi, ndwi, iron, alter] ; format v1.7 :
                # [ndvi, iron, alter] sans ndwi (valeur neutre 0.0)
                ndwi_vals.append(float(s[1]) if len(s) >= 4 else 0.0)
                iron_vals.append(float(s[2]) if len(s) >= 4 else float(s[1]))
                alter_vals.append(float(s[3]) if len(s) >= 4 else float(s[2]))
            elif isinstance(s, dict):
                for key, bucket in (("ndvi", ndvi_vals), ("ndwi", ndwi_vals),
                                    ("iron", iron_vals),
                                    ("alteration", alter_vals),
                                    ("alter", alter_vals)):
                    if key in s:
                        bucket.append(float(s[key]))
    n = len(ndvi_vals)
    if not n:
        raise ValueError("reponse Sentinel-2 vide ou non reconnue")
    grid_w = width if (width and n == width * width) else None
    return {
        "source": "Donn\u00e9es R\u00e9elles Sentinel-2 (Copernicus Data Space)",
        "ndvi_mean": round(sum(ndvi_vals) / n, 4),
        "ndwi_mean": round(sum(ndwi_vals) / n, 4),
        "iron_oxide_index_mean": round(sum(iron_vals) / n, 4),
        "alteration_index_mean": round(sum(alter_vals) / n, 4),
        "n_pixels": n,
        "bbox": [round(v, 6) for v in bbox],
        "time_range": list(time_range),
        "arrays": {"ndvi": ndvi_vals, "ndwi": ndwi_vals,
                   "iron": iron_vals, "alter": alter_vals},
        "width": grid_w,
    }


def fetch_sentinel2_indices(lat, lon, radius_km=10.0, time_range=None,
                            token_fetcher=None, process_fetcher=None,
                            width=64):
    """Vrais indices Sentinel-2 du site via la Process API CDSE.

    token_fetcher / process_fetcher injectables pour les tests hors ligne.
    """
    token = sentinel_token(fetcher=token_fetcher)
    payload = sentinel2_process_payload(lat, lon, radius_km, time_range, width)
    headers = {"Authorization": "Bearer " + token,
               "Content-Type": "application/json",
               "Accept": "application/json"}
    if process_fetcher is None:
        raw = _http_post_json(CDSE_PROCESS_URL, payload, headers)
    else:
        raw = process_fetcher(CDSE_PROCESS_URL, payload, headers)
    return _normalize_sentinel2(raw, payload["input"]["bounds"]["bbox"],
                                time_range or ("2024-01-01T00:00:00Z",
                                               "2024-12-31T23:59:59Z"),
                                width=width)


def _http_post_json(url, payload, headers=None, timeout=60):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers=headers or {},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
    try:
        return json.loads(body)
    except ValueError:
        return {"data": body}


def sentinel_status():
    client_id, _ = sentinel_credentials()
    return {
        "configured": sentinel_configured(),
        "client_id_hint": (client_id[:4] + "\u2026") if client_id else None,
        "token_url": CDSE_TOKEN_URL,
        "process_url": CDSE_PROCESS_URL,
        "env_keys": ["SENTINEL_CLIENT_ID", "SENTINEL_CLIENT_SECRET"],
        "data_source": "Donn\u00e9es R\u00e9elles Sentinel-2 (Copernicus Data Space)",
    }
