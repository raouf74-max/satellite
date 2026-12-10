# GeoDetect — Plateforme de détection de vides et corps métalliques sous le sol

Plateforme web complète de prospection géophysique **et de télédétection par
satellite** : radar géologique **GPR**, **magnétométrie** au sol, **4 couches
satellitaires** (multispectral, thermique, magnétisme crustal, gravimétrie),
**tomographie du sous-sol** (GPR + EMI + inversion gravimag, 0.5–100 m),
**tomographie orbitale 100 % satellite** (SAR bande L/P, inertie thermique
jour/nuit, gravimagnétique — 1–100 m, sans équipement au sol),
**données réelles gratuites sans clé API**, **carte satellite interactive
(Leaflet + Esri World Imagery)** avec convertisseur de coordonnées, profil
topographique réel, filtres spectraux et exports terrain (KML / GPX / CSV /
rapport imprimable).

> ⚠️ **v2.0 — moteur de détection honnête** : le moteur orbital n'invente plus
> aucune cible (fin des données aléatoires) et n'analyse que de vraies valeurs
> mesurées (Z-score). Les autres modules de démonstration (couches
> satellitaires v1.2, simulation GPR locale) restent physiquement simulés et
> clairement identifiés comme tels.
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

### Terrain et exploration souterraine (v1.3)
- **Convertisseur intelligent de coordonnées** : saisie directe en décimal
  (`36.7205`), DMS (`36°43'14.1"N 3°10'34.3"E`) ou **UTM** (`31N 621663 4064456`,
  WGS84, formules de Snyder) avec conversion, affichage des trois formats et
  centrage automatique de la carte. API : `POST /api/geo/convert`.
- **Outils de mesure sur la carte** : axe de prospection (2 clics) avec
  distance géodésique (haversine) et **profil d'élévation réel** en temps réel
  (Open-Meteo / Copernicus DEM, 40 points, D+/D−) ; surface et périmètre
  (3 clics et plus, projection locale équirectangulaire). API :
  `GET /api/profile?lat1&lon1&lat2&lon2`.
- **Tomographie du sous-sol (pénétration profonde)** : coupe verticale 2D
  combinant **GPR** (réflexivité diélectrique), **induction électromagnétique**
  (conductivité apparente) et **inversion gravimagnétique** (contraste de
  densité + dipôle magnétique). Profondeur de scan **0.5 à 100 m**, 5 natures
  de sol (sable sec/humide, sol humide, argile, roche calcaire) avec
  permittivité, conductivité, atténuation et vitesse réalistes ; antenne
  100–900 MHz (auto ou manuelle) et modèle de pénétration par méthode.
  Les cibles sont extraites par segmentation puis **classées automatiquement** :
  métal ferreux, métal non ferreux, cavité/vide, structure maçonnée/rocheuse,
  nappe d'eau — avec profondeur, taille, **volume estimé** et **confiance (%)**
  issue de la marge de classification, de la couverture méthodes et du rapport
  signal/bruit. Les cibles sont géolocalisées le long de l'axe mesuré et
  affichées sur la carte. API : `POST /api/tomography`.
- **Filtres spectraux (fausses couleurs)** sur les tuiles satellite :
  NDVI (végétation), oxydes de fer, altération hydrothermale, faux coloré IR ;
  sous-couches NDVI / oxydes de fer / altération superposables en overlay.
- **Exports terrain** : **KML** (Google Earth), **GPX** (GPS mobile) et
  **CSV** (SIG/tableur) incluant zones prometteuses, détections géolocalisées,
  axe de prospection et cibles de tomographie ; **rapport d'analyse complet
  imprimable** (HTML → PDF via le bouton d'impression).
  API : `GET /api/satellite/{id}/export?format=kml|gpx|csv&survey_id&tomo_id`,
  `GET /api/satellite/{id}/report.html`.

### Exploration souterraine par satellite (v1.4)
- **Pénétration souterraine 100 % orbitale** (aucun GPR au sol) : coupe
  tomographique verticale le long d'un axe tracé sur la carte, combinant
  trois familles de capteurs spatiaux :
  - **SAR basse fréquence** — bande **L** (1.27 GHz, ALOS-2 PALSAR / NISAR,
    référence 4 m) et bande **P** (0.435 GHz, ESA BIOMASS, référence 10 m) :
    rétrodiffusion de volume, double-bounce métal, pénétration des sols secs ;
  - **Inertie thermique orbitale** — différentiel thermique **jour/nuit**
    (Landsat TIRS / ECOSTRESS) : les cavités (faible inertie) s'échauffent
    plus le jour et se refroidissent plus la nuit ;
  - **Inversion gravimagnétique satellitaire** — contrastes de densité
    (GRACE-FO / GOCE) et dipôles profonds (Swarm + champ crustal WMM-2025).
- **Profondeur de pénétration réglable de 1 à 100 m** et **4 types de terrain**
  (sable sec, sol aride, roche sédimentaire, argile) fixant le **coefficient
  d'atténuation des ondes orbitales** (dB/m) qui pilote automatiquement la
  profondeur utile de chaque méthode. API : `POST /api/orbital`.
- **Classification orbitale automatique** des anomalies : métal ferreux,
  métal non ferreux, cavité/vide, structure archéologique/rocheuse enfouie,
  aquifère — avec profondeur, dimensions, volume et **confiance (%)** ;
  valeurs mesurées par cible (SAR dB, ΔT jour–nuit K, contraste de densité,
  anomalie magnétique nT) et champ magnétique local réel (WMM-2025).
- **Intégration complète** : convertisseur de coordonnées, axe de scan orbital
  + profil d'élévation réel, filtres spectraux et exports/rapport incluent les
  cibles satellites (`cible_orbitale` dans le CSV, section « Tomographie
  orbitale » dans le rapport imprimable).
  API : `GET /api/satellite/{id}/export?...&orb_id`, `GET /api/orbital/{id}`.

### Modes de prospection ciblée (v1.5)
- **Sélecteur « Mode de Ciblage Physique »** sur la coupe orbitale :
  1. **Exploration générale** (pondérations équilibrées) ;
  2. **Coffres métalliques (Fer / Cuivre)** — SAR et dipôle magnétique
     surpondérés, distribution des cibles orientée métal ;
  3. **Cavités, Puits & Silos** — **inertie thermique jour/nuit prioritaire**
     (isolation de l'air, capacité de l'eau) et gravimag maintenu.
- **Discrimination physique ferreux / non-ferreux** : canal magnétique
  **dipolaire indépendant** (le fer ferromagnétique donne une anomalie
  > 150 nT, le cuivre/bronze conducteur n'en donne pas) + **réponse
  polarimétrique/EM** (forte pour les conducteurs sans dipôle) ;
  chaque cible métallique est libellée « Coffre métallique — Dominance Fer »,
  « Coffre métallique — Dominance Cuivre » ou masse/conducteur selon la
  signature mesurée.
- **Indice de régularité géométrique (%)** par cible : remplissage de
  l'enveloppe + allongement distinguent un **objet manufacturé**
  (boîte/coffre, angles droits, forme rectangulaire) d'une **roche naturelle
  irrégulière** ; forme qualifiée rectangulaire / circulaire / irrégulière.
- **Crop marks NDVI/NDWI** : pour les cibles peu profondes (dans la portée
  thermique), anomalies de végétation (stress au-dessus d'un vide) et
  d'humidité (nappe) en **motifs circulaires (puits)** ou **rectangulaires
  (silos/chambres)**, affichées dans la signature détaillée.
- **Tableau des signatures** : nature estimée, géométrie %, profondeur, SAR,
  ΔT jour–nuit, dipôle mag., polarimétrie EM et signature détaillée (forme +
  crop marks) ; exportés dans le CSV, KML et le rapport imprimable.
  API : `POST /api/orbital` accepte `"mode"` ; `/api/config` liste
  `prospection_modes`.

### Interface et ergonomie (v1.6)
- **Carte satellite plein format** : la carte Leaflet interactive est
  déplacée dans le **grand espace central** (premier onglet
  « Carte satellite », ~58 % de la hauteur d'écran) au lieu de la barre
  latérale ; le sélecteur de couches est **replié en icône compacte** pour
  ne plus masquer l'image.
- **Coordonnées GPS en direct** sous le curseur de la souris (badge
  Latitude/Longitude en haut à droite de la carte) et à chaque clic :
  navigation et choix du point sans quitter l'application.
- **Changement de lieu = reset automatique** : nouvelle saisie (décimal,
  DMS, UTM), clic carte ou déplacement du marqueur → recentrage immédiat
  avec marqueur + cercle du rayon, **vidage du cache et des anciens
  résultats**, puis relance automatique des calculs réels (WMM-2025,
  Open-Meteo thermique/élévation, Bouguer, couches satellitaires).

### Mode VIP — Orbital Intelligence & Time Machine (v1.6)
- **Onglet « ★ VIP Orbital Intelligence »** : comparaison de **deux dates
  (avant / après)** sur le site — déformation du sol type InSAR en
  millimètres, détection d'**excavations récentes**, remblais,
  affaissements et instabilités, cartographie couleur
  (bleu = soulèvement/apport, rouge = affaissement/excavation) avec
  cercles géolocalisés, cohérence interférométrique et confiance par zone.
- **AI Geo-Advisor** : diagnostic stratégique rédigé (moteur embarqué
  à base de règles) — niveau de risque faible/modéré/élevé, résumé de
  l'intervalle et 3 recommandations opérationnelles.
- Note d'honnêteté : la chaîne est une **modélisation déterministe type
  InSAR** ; la chaîne Sentinel-1 rîlle se connecte via COMET-LiCS / ASF
  (connecteurs déjà prévus côté backend).
  API : `POST /api/vip/compare`, `GET /api/vip/{id}`.

### AI Super-Resolution & Tactical Field Commander (v1.8)
- **AI Super-Resolution 4x** (bouton « ✨ Activer Super-Résolution 4x ») :
  pan-sharpening de la coupe orbitale — sur-échantillonnage bilinéaire
  + masque flou (unsharp mask) + fusion des **gradients physiques**
  (SAR, thermique jour/nuit, gravimag) et du **gradient d'élévation
  réelle** (Copernicus DEM) comme canal panchromatique ; comparateur
  **avant / après** avec curseur de balayage et gain de netteté mesuré.
  API : `POST /api/commander/superres`.
- **Fenêtre optimale de scan orbital** (bouton « 🧊 Fenêtre optimale ») :
  analyse des **conditions physiques réelles** (humidité du sol 0–7 cm,
  précipitations 72 h, prévisions 24 h, amplitude thermique jour/nuit,
  Open-Meteo) → **Indice de Pénétrabilité Orbitale (0–100 %)**, verdict
  (idéal / correct / médiocre / déconseillé) et **meilleur jour des
  7 jours à venir** ; un sol sec et une forte amplitude thermique
  maximisent la pénétration SAR (constante diélectrique basse).
  API : `GET /api/commander/scan_window?lat&lon&terrain`.
- **Grille tactique de vérification terrain** : pour chaque cible majeure,
  **5 waypoints GPS** (centre exact + encadrement Nord/Sud/Est/Ouest à 5 m),
  tracés sur la carte satellite (croix jaune + marqueurs W) et inclus
  automatiquement dans les exports **KML (Google Earth) / GPX (GPS mobile) /
  CSV**.
- **Fiches d'alerte automatiques** : dès qu'une **cavité/vide** ou un
  **objet métallique** est détecté (toute forme : régulière, circulaire,
  irrégulière), une fiche d'alerte s'affiche (niveau élevé/moyen/
  à confirmer) avec **recommandations techniques d'intervention**
  (induction pulsée, rayons de sécurité, quadrillage EMI…).
- **Rapport PDF avec images intégrées** (bouton « 📄 Exporter le
  Rapport Complet (PDF avec Images) », jsPDF + html2canvas) : coordonnées
  (décimal / DMS / UTM), date/heure, sources de données (Sentinel / NASA /
  NOAA / Open-Meteo), fiche d'alerte, tableau des anomalies (nature,
  morphologie, profondeur, dimensions, volume, confiance) et
  recommandations, puis **pages images** : carte satellite avec marqueurs
  + grille tactique, coupe tomographique 2D, **vue 3D du sous-sol** et
  graphiques des signatures physiques, plus la table des waypoints.

### Connexion réelle Copernicus / Sentinel Hub (v1.7)

- **Chargeur `.env` intégré** : au démarrage, `server.py` lit automatiquement
  un fichier `.env` à la racine du projet (s'il existe) contenant
  `SENTINEL_CLIENT_ID` et `SENTINEL_CLIENT_SECRET`, puis les variables
  d'environnement système (le `.env` ne surcharge pas l'environnement déjà
  défini). Le `.env` est **ignoré par git** (`.gitignore`).
- **Panneau « 🔑 Configuration API Satellite »** dans la barre latérale :
  saisir ou modifier le Client ID / Client Secret depuis le navigateur
  (POST `/api/sentinel/config`), écrit dans `.env` sans dupliquer les clés ;
  état visible via `GET /api/sentinel/status`. Identifiants gratuits sur
  [dataspace.copernicus.eu](https://dataspace.copernicus.eu/) (Créer un
  compte > Settings > OAuth clients).
- **Sentinel-2 L2A réel** via l'API officielle Copernicus Data Space :
  jeton OAuth2 `identity.dataspace.copernicus.eu` puis requête
  Process API `sh.dataspace.copernicus.eu/api/v1/process` (bandes
  B02, B03, B04, B08, B11, B12) → **vrais indices NDVI, oxydes de fer
  et altération minérale** calculés au niveau du pixel.
- **Badge « 🛰️ Source : Données Réelles Sentinel »** affiché dès que la
  connexion est active, avec les moyennes NDVI / oxydes / altération.
- **Dégradation gracieuse** : identifiants invalides ou réseau indisponible
  → erreur capturée et affichée, les couches simulées restent utilisables.
  Aucune dépendance ajoutée : `urllib` de la bibliothèque standard.

### Carte satellite pleine largeur en bas de page (v1.7)
- La carte Leaflet interactive quitte le panneau d'analyse et devient une
  **section dédiée tout en bas de la page, pleine largeur** (hauteur
  62 % d'écran, minimum 500 px) : la partie haute reste épurée pour les
  panneaux d'analyse, graphiques et résultats.
- **Coordonnées GPS en direct** sous le curseur et au clic, sélecteur de
  couches **replié en icône compacte**, boutons d'axe / surface / filtres
  spectraux regroupés dans la barre au-dessus de la carte.

### Visualisation 3D du sous-sol (v1.7)
- **Onglet « 🧊 Visualisation 3D du Sous-Sol »** (Three.js) : cube
  géologique du terrain scanné (latitude, longitude, profondeur en mètres)
  avec **surface topographique** verte, **couches géologiques
  semi-transparentes** et cadre volumétrique.
- **Cibles modélisées en 3D** à leur position et profondeur exactes :
  boîte/coffre pour les métaux et structures maçonnées, sphère pour les
  cavités, cylindre horizontal pour les aquifères.
- **Rotation libre à la souris, zoom molette, étirement vertical réglable**
  et **info-bulle au survol** (nature, profondeur, dimensions, volume,
  confiance %, géométrie). Après un scan orbital, cliquer l'onglet 3D.

### Interface
- **Tableau de bord** : radargramme interactif, carte magnétique en plan,
  vue satellite multi-couches (composite + 4 couches + sous-couches spectrales),
  profil topographique, coupe tomographique, vérité terrain activable,
  table des détections avec niveaux de confiance et score satellite.
- **Rapports** : JSON (API), CSV, KML, GPX et rapport HTML imprimable.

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

### Carte fluide, plein écran, recherche & étiquettes 3D (v1.9)
- **Fluidité maximale** : Leaflet initialisé avec `preferCanvas`,
  animations de zoom/fade/marqueurs, `zoomSnap 0.25` et tuiles
  Esri/OSM avec `updateWhenIdle: false` + `keepBuffer: 4`
  (pan et zoom parfaitement fluides).
- **⛶ Plein écran** de la carte en un clic (recalcul automatique du canvas).
- **Recherche rapide** : ville ou lieu (Nominatim / OpenStreetMap) ou
  coordonnées (décimal / DMS / UTM via le convertisseur) → recentrage
  immédiat avec marqueur + rayon d'étude.
- **🧊 Vue 3D** : étiquettes flottantes sur chaque cible (nature + profondeur),
  projetées en temps réel pendant la rotation.
- Bouton PDF renommé « 📄 Exporter Rapport PDF (avec Images) ».

### Moteur de détection scientifique honnête (v2.0)
- **Zéro cible aléatoire** : le générateur de cibles fictives basé sur le
  `seed` est supprimé du moteur orbital. Le paramètre reste accepté pour
  compatibilité mais est strictement ignoré.
- **Masque eau / mer obligatoire** : élévation réelle moyenne ≤ 0 m
  (Copernicus DEM) ou NDWI Sentinel-2 moyen > 0.15 ⇒ prospection bloquée
  avec le message « Zone aquatique / Mer détectée : prospection souterraine
  impossible ».
- **Détection réelle par anomalie statistique (Z-score)** : analyse des
  vraies valeurs mesurées autour du point (relief résiduel après retrait du
  plan moyen, et NDVI / NDWI / oxydes de fer / altération Sentinel-2 par
  pixel si clés CDSE actives). Une anomalie n'est déclarée que si un pixel
  présente |Z| > 2.8 **et** confiance ≥ 75 % (bonus de concordance
  multi-canaux). Terrain homogène ⇒ « 0 anomalie détectée — Terrain
  naturel homogène ».
- **Carte de synthèse honnête** : la « coupe » devient une carte des
  anomalies Z-score vue de dessus (x = distance sur l'axe, y = distance
  perpendiculaire) ; la profondeur n'est **pas** estimée (non déterminable
  par statistique de surface) et le volume est laissé indéterminé.
- **Carte grande taille** : hauteur `75vh` (min. 700 px), bouton
  « ⛶ Plein écran » directement sur la carte, `invalidateSize()` après
  chaque changement d'onglet/taille.
- **Rapport PDF** : constat explicite (anomalies détaillées ou terrain
  homogène), avertissement « SCAN BLOQUÉ » pour les zones aquatiques,
  colonne Z-score max.
- **Sentinel-2 v2.0** : l'evalscript CDSE renvoie désormais 4 indices par
  pixel (NDVI, **NDWI**, oxydes de fer, altération) avec tableaux par pixel
  pour le calcul statistique ; sans clés ou en cas d'erreur, l'analyse
  continue sur le relief réel uniquement et le dit explicitement.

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
5. Convertir des coordonnées (décimal / DMS / UTM) dans le panneau
   **Convertisseur** ; mesurer un **axe** ou une **surface** sur la carte
   (profil d'élévation réel affiché dans l'onglet *Topographie*) ; appliquer
   des **filtres spectraux** ; scanner le sous-sol dans l'onglet
   *Sous-sol (tomographie)*.
6. Explorer les onglets *Radar GPR*, *Carte magnétique*, *Satellite & fusion*,
   *Topographie*, *Sous-sol*, *Détections* ; exporter en
   **KML / GPX / CSV** et imprimer le **rapport HTML/PDF**.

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
| GET  | `/api/config` | types de sol, terrains orbitaux, bandes SAR, modes de ciblage + paramètres par défaut |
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
| GET  | `/api/satellite/{id}/export` | export `?format=kml\|gpx\|csv&survey_id&tomo_id&orb_id&vip_id` (Google Earth, GPS, SIG) |
| GET  | `/api/satellite/{id}/report.html` | rapport d'analyse imprimable (PDF via impression, `?vip_id` inclus) |
| GET/POST | `/api/geo/convert` | conversion décimal / DMS / UTM (`{"text": "31N 621663 4064456"}`) |
| GET  | `/api/profile` | profil d'élévation réel `?lat1&lon1&lat2&lon2&n` (Copernicus DEM) |
| POST | `/api/tomography` | tomographie sous-sol `{lat, lon, length_m, max_depth_m, soil, freq_mhz, axis?}` |
| GET  | `/api/tomography/{id}` | tomographie enregistrée (sans grille) |
| POST | `/api/orbital` | tomographie ORBITALE `{lat, lon, length_m, max_depth_m (1–100), terrain, band (L/P), mode?, axis?}` |
| GET  | `/api/orbital/{id}` | tomographie orbitale enregistrée (sans grille) |
| POST | `/api/vip/compare` | VIP avant/après `{lat, lon, date_before, date_after, radius_km, seed?}` → déformation InSAR, zones, diagnostic |
| GET  | `/api/vip/{id}` | analyse VIP enregistrée (sans grille) |
| GET  | `/api/commander/scan_window` | fenêtre optimale de scan orbital (indice de pénétrabilité 0-100 %, Open-Meteo réel) |
| POST | `/api/commander/superres` | AI Super-Resolution 4x d'une coupe orbitale (`{orb_id, factor?}`) |
| GET  | `/api/sentinel/status` | état de la connexion Copernicus / Sentinel Hub |
| POST | `/api/sentinel/config` | enregistre Client ID / Secret (`.env`) et active Sentinel-2 réel — **local uniquement** : refusé (403) si le serveur est lié à une interface publique ; sur un déploiement distant, utilisez les variables d'environnement `SENTINEL_CLIENT_ID` / `SENTINEL_CLIENT_SECRET` |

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
│   ├── tomography.py   tomographie sous-sol (GPR + EMI + gravimag), sols,
│   │                   pénétration, classification des cibles
│   ├── commander.py    AI Super-Resolution 4x, fenêtre de scan orbitale,
│   │                   grille tactique 5 waypoints, fiches d'alerte
│   ├── orbital.py      tomographie orbitale 100 % satellite (SAR L/P ALOS-2
│                   PALSAR/NISAR/BIOMASS, thermique jour/nuit TIRS/ECOSTRESS,
│                   gravimag GRACE-FO/GOCE/Swarm), atténuation par terrain
├── vip.py          mode VIP : InSAR avant/après, excavations, AI Geo-Advisor
├── geo.py          conversions décimal / DMS / UTM (WGS84, Snyder)
│   ├── exports.py      KML / GPX / CSV + rapport HTML imprimable
│   ├── realdata.py     données réelles ouvertes (Open-Meteo, NASA POWER,
│   │                   Bouguer réel, profil topographique)
│   ├── wmm.py          modèle WMM-2025 local (coefficients NOAA officiels)
│   └── connectors.py   connecteurs API réelles (Sentinel Hub CDSE réel,
│                       Earthdata, Swarm, GRACE/GOCE, chargeur .env)
├── frontend/
│   ├── index.html      tableau de bord (GPS, carte, convertisseur, onglets)
│   ├── app.js          logique UI + rendu canvas (carte, profil, tomographie)
│   └── style.css
└── tests/
    ├── test_geodetect.py
    ├── test_satellite.py
    ├── test_realdata.py
    ├── test_geo.py
    ├── test_tomography.py
    ├── test_orbital.py
    ├── test_exports.py
    ├── test_vip.py
    ├── test_sentinel.py
    └── test_commander.py
```
