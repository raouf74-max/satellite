# GeoDetect — Plateforme de détection de vides et corps métalliques sous le sol

Plateforme web complète de prospection géophysique **et de télédétection par
satellite** : radar géologique **GPR**, **magnétométrie** au sol, **4 couches
satellitaires** (multispectral, thermique, magnétisme crustal, gravimétrie),
**données réelles gratuites sans clé API** et **carte satellite interactive
(Leaflet + Esri World Imagery)** avec fusion multi-capteurs et score de
corrélation global.

> ⚠️ Les données sont **synthétiques** (simulation physique). La plateforme illustre
> la chaîne complète : acquisition → traitement → détection → fusion → rapport.
> Des connecteurs prêts à l'emploi vers les API réelles sont fournis
> (`backend/connectors.py`) : Sentinel Hub / Copernicus, NASA Earthdata / Landsat,
> ESA Swarm, GRACE-FO / GOCE (ICGEM). Tant que les variables d'environnement ne
> sont pas définies, la plateforme utilise la simulation.

## Fonctionnalités

### Prospection locale
- **Simulation physique** : stratigraphie (5 types de sol), hyperboles de diffraction,
  coefficients de réflexion de Fresnel, ondelette de Ricker (200/400/900 MHz),
  atténuation géométrique, trainée d'ondes des métaux, écho double des vides,
  nappe phréatique, bruit gaussien réglable.
- **Détection GPR** : migration par diffraction (diffraction stack) → image migrée,
  maxima locaux, suppression des non-maxima, classification
  vide / métal par signature d'écho (métal = multiples de même polarité ;
  vide = écho inversé du fond de cavité).
- **Détection magnétique** : seuil statistique (MAD), pics dipolaires,
  profondeur par demi-largeur à mi-hauteur, moment magnétique.
- **Fusion locale** : un objet vu par GPR + magnétométrie est un
  « corps métallique confirmé » (confiance renforcée) ; un vide ne donne
  pas d'anomalie magnétique.

### Télédétection satellite (v1.2)
- **Carte satellite interactive** : Leaflet.js avec fond haute résolution
  **Esri World Imagery** (+ OpenStreetMap en fond alternatif), zoom/déplacement,
  clic pour placer la zone d'étude, marqueur déplaçable, cercle du rayon
  synchronisé avec les champs Latitude/Longitude.
- **Overlays géophysiques sur l'image satellite réelle** : chaque couche
  (composite de promesse, multispectral, thermique, magnétique, gravimétrie)
  est projetée en transparence sur la carte via un contrôle de couches Leaflet,
  avec les détections locales (marqueurs colorés par type) et les zones
  prometteuses.
- **Données réelles gratuites, sans clé API** :
  - *Élévation réelle* : Open-Meteo Elevation (Copernicus DEM GLO-90),
  - *Anomalie de Bouguer réelle* : calculée à partir de l'élévation réelle
    (air libre 0.3086 mGal/m − plaque 2.67 g/cm³ 0.1119 mGal/m + correction
    de terrain approchée),
  - *Température du sol mesurée* : Open-Meteo Archive (ERA5, 0–7 cm,
    30 derniers jours) ; secours NASA POWER (climatologie TS),
  - *Champ magnétique terrestre principal réel* : modèle **WMM-2025**
    (coefficients officiels NOAA/NCEI intégrés, calcul local exact — D, I,
    F, H, X, Y, Z), validé contre les valeurs de test officielles NOAA
    (12 points, <0.02° et <1 nT).
  Les valeurs mesurées s'affichent sous la carte et sous la vue satellite.
- **4 couches satellitaires** (déterministes par coordonnées) :
  - *Multispectral / hyperspectral* : NDVI, oxydes de fer, altération hydrothermale
    + score d'anomalie spectrale (style Sentinel-2 / Landsat 9 / PRISMA),
  - *Thermique IR* : enrichie de la température du sol mesurée (ERA5),
  - *Magnétisme crustal* : enrichi du champ principal WMM-2025 réel,
  - *Gravimétrie* : **remplacée par l'anomalie de Bouguer réelle** dès que
    l'élévation Copernicus est disponible.
- **Tableau de bord de fusion (multi-layer overlay)** : carte de promesse
  (somme pondérée des couches normalisées), top 5 des zones prometteuses avec
  coordonnées GPS, superposition des détections locales projetées, et
  **score de corrélation global /100** (cohérence locale × intensité régionale).
- **Connecteurs API réelles** : chaque connecteur encapsule endpoint,
  authentification et construction de requête ; activation par variables
  d'environnement (`SENTINEL_HUB_CLIENT_ID`, `SENTINEL_HUB_CLIENT_SECRET`,
  `EARTHDATA_TOKEN`). État consultable sur `/api/satellite/connectors`.

### Interface
- **Tableau de bord** : radargramme interactif, carte magnétique en plan,
  vue satellite multi-couches (composite + 4 couches), vérité terrain activable,
  table des détections avec niveaux de confiance et score satellite.
- **Rapports** : JSON (API) et CSV téléchargeable.

- **Simulation physique** : stratigraphie (5 types de sol), hyperboles de diffraction,
  coefficients de réflexion de Fresnel, ondelette de Ricker (200/400/900 MHz),
  atténuation géométrique, trainée d'ondes des métaux, écho double des vides,
  nappe phréatique, bruit gaussien réglable.
- **Détection GPR** : migration par diffraction (diffraction stack) → image migrée,
  maxima locaux, suppression des non-maxima, classification
  vide / métal par signature d'écho (métal = multiples de même polarité ;
  vide = écho inversé du fond de cavité).
- **Détection magnétique** : seuil statistique (MAD), pics dipolaires,
  profondeur par demi-largeur à mi-hauteur, moment magnétique.
- **Fusion multi-méthodes** : un objet vu par les deux méthodes est un
  « corps métallique confirmé » (confiance renforcée) ; un vide ne donne
  pas d'anomalie magnétique.
- **Tableau de bord** : radargramme interactif, carte magnétique en plan,
  vérité terrain activable, table des détections avec niveaux de confiance.
- **Rapports** : JSON (API) et CSV téléchargeable.

## Démarrage

Aucune dépendance : Python 3.8+ standard uniquement.

```bash
python3 backend/server.py --port 8000
```

Puis ouvrir http://127.0.0.1:8000

1. Régler les paramètres (sol, dimensions, nombre d'objets, part de vides,
   antenne, bruit, graine) et cliquer **1. Lancer la prospection**.
2. Cliquer **2. Analyser & détecter**.
3. Définir la **zone d'étude satellite** : cliquez sur la carte du monde ou
   saisissez latitude / longitude / rayon, puis cliquer
   **3. Acquérir les couches satellite**.
4. Cliquer **4. Fusionner multi-capteurs** : carte de promesse, zones
   prometteuses et score de corrélation global.
5. Explorer les onglets *Radar GPR*, *Carte magnétique*, *Satellite & fusion*,
   *Détections* ; télécharger le **rapport CSV**.

### Connecteurs API réelles (optionnel)

```bash
export SENTINEL_HUB_CLIENT_ID=...
export SENTINEL_HUB_CLIENT_SECRET=...
export EARTHDATA_TOKEN=...
python3 backend/server.py --port 8000
```

État : `GET /api/satellite/connectors` — chaque connecteur indique s'il est
configuré et les variables manquantes. Les connecteurs ESA Swarm et ICGEM
(GRACE/GOCE) sont en accès libre et déjà actifs.

## API REST

| Méthode | Route | Description |
|---|---|---|
| GET  | `/api/config` | types de sol + paramètres par défaut |
| POST | `/api/survey` | crée une prospection (corps JSON = paramètres) |
| GET  | `/api/survey/{id}` | données complètes (radargramme, grille magnétique) |
| POST | `/api/survey/{id}/detect` | lance la détection (`{"detection_threshold": 0.9}`) |
| GET  | `/api/survey/{id}/report` | rapport JSON |
| GET  | `/api/survey/{id}/report.csv` | rapport CSV |
| GET  | `/api/surveys` | liste des prospections en mémoire |
| GET  | `/api/satellite/connectors` | état des connecteurs API réelles |
| GET  | `/api/real/all?lat&lon&radius_km` | valeurs réelles : élévation, Bouguer, thermique ERA5, WMM-2025 |
| POST | `/api/satellite` | couches satellite `{lat, lon, radius_km, seed?, use_real?}` |
| GET  | `/api/satellite/{id}` | données des 4 couches |
| POST | `/api/satellite/{id}/fusion` | fusion `{survey_id, top_zones?}` → score global, zones, détections géolocalisées |

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Structure

```
├── backend/
│   ├── server.py       serveur HTTP + API REST
│   ├── simulation.py   modèle de sous-sol, GPR, magnétométrie
│   ├── detection.py    migration GPR, détection magnétique, fusion locale
│   ├── satellite.py    4 couches satellitaires simulées par coordonnées
│   ├── fusion.py       fusion multi-capteurs + score de corrélation
│   ├── realdata.py     données réelles ouvertes (Open-Meteo, NASA POWER,
│   │                   Bouguer réel)
│   ├── wmm.py          modèle WMM-2025 local (coefficients NOAA officiels)
│   └── connectors.py   connecteurs API réelles (Sentinel Hub, Earthdata,
│                       Swarm, GRACE/GOCE)
├── frontend/
│   ├── index.html      tableau de bord (GPS + carte interactive)
│   ├── app.js          logique UI + rendu canvas
│   └── style.css
└── tests/
    ├── test_geodetect.py
    ├── test_satellite.py
    └── test_realdata.py
```
