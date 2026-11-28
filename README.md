# GeoDetect — Plateforme de détection de vides et corps métalliques sous le sol

Plateforme web complète de prospection géophysique : elle simule deux méthodes
complémentaires (radar géologique **GPR** et **magnétométrie**), applique de vrais
algorithmes de détection, fusionne les résultats et produit un rapport.

> ⚠️ Les données sont **synthétiques** (simulation physique). La plateforme illustre
> la chaîne complète : acquisition → traitement → détection → fusion → rapport.
> Pour un usage terrain réel, il faudrait remplacer le module de simulation par
> l'import de données d'instruments (GSSI, Sensors & Software, cesvi magna…).

## Fonctionnalités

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
cd geodetect
python3 backend/server.py --port 8000
```

Puis ouvrir http://127.0.0.1:8000

1. Régler les paramètres (sol, dimensions, nombre d'objets, part de vides,
   antenne, bruit, graine) et cliquer **1. Lancer la prospection**.
2. Cliquer **2. Analyser & détecter**.
3. Explorer les onglets *Radar GPR*, *Carte magnétique*, *Détections*,
   ajuster le seuil et télécharger le **rapport CSV**.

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

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Structure

```
geodetect/
├── backend/
│   ├── server.py       serveur HTTP + API REST
│   ├── simulation.py   modèle de sous-sol, GPR, magnétométrie
│   └── detection.py    migration GPR, détection magnétique, fusion
├── frontend/
│   ├── index.html      tableau de bord
│   ├── app.js          logique UI + rendu canvas
│   └── style.css
└── tests/
    └── test_geodetect.py
```
