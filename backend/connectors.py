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
import os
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
