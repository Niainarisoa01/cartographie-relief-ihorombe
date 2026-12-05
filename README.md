# Cartographie du Relief — Région d'Ihorombe (Madagascar)

Projet de cartographie **100 % par programmation** (Python, GDAL/OGR, NumPy, PyCairo, MapLibre GL JS), sans utilisation de QGIS dans la chaîne de production, tout en générant des sorties **2D et 3D standard réintégrables dans QGIS** (`.gpkg`, `.tif`, `.2dm`, `.obj`, `.stl`, `.sld`, `.qgs`).

## Chiffres clés (Copernicus DEM GLO-90, `EPSG:32738`)

- **Superficie** : `26 113,5 km²`
- **Altitude** : min. `185 m` | max. `2 615 m` | moyenne `822 m` (médiane `794 m`)
- **Districts** :
  - **Ihosy** : `17 173,5 km²` (`185 – 1 572 m`, moy. `809 m`)
  - **Iakora** : `4 648,9 km²` (`546 – 1 721 m`, moy. `890 m`)
  - **Ivohibe** : `4 291,4 km²` (`283 – 2 615 m`, moy. `797 m`)

## Architecture du projet

```text
CARTOGRAPHIE/
├── run_all.py                      # Lance l'intégralité du pipeline (étapes 1 à 5)
├── requirements.txt                # Dépendances Python
├── src/
│   ├── config.py                   # Chemins, CRS (EPSG:32738 / EPSG:4326), URLs
│   ├── 01_fetch_data.py            # GADM 4.1, Copernicus DEM 90 m, OSM Overpass, MapLibre
│   ├── 02_process_relief.py        # MNT, ombrage multidirectionnel, pentes, courbes, stats, .gpkg, .sld, .qgs
│   ├── 03_render_static_map.py     # Planche A3 haute résolution (PDF, SVG, PNG 300 DPI) via PyCairo
│   ├── 04_export_web_and_styles.py # Export strict Ihorombe + tuiles relief & MNT 3D locales (100% hors-ligne)
│   ├── 05_export_qgis_3d.py        # Exports 3D pour QGIS (.gpkg 3D XYZ, .2dm MDAL, .obj, .stl, .tif)
│   └── serve_web.py                # Serveur HTTP local sécurisé (127.0.0.1:8765, CSP stricte)
├── data/
│   └── processed/                  # Styles SLD, stats.json, projet .qgs (+ .gpkg/.tif générés)
├── output/                         # Cartes A3 (.pdf, .svg, .png) et modèles 3D (output/3d/)
└── web/                            # Visualiseur Web 3D/2D 100 % local (sans Internet)
```

## Installation & Exécution

```bash
# 1. Créer l'environnement et installer les dépendances
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt

# 2. Exécuter toute la chaîne (téléchargement -> traitement -> cartes A3 -> Web 3D -> exports 3D QGIS)
.venv/bin/python run_all.py

# 3. Lancer le visualiseur Web 3D / 2D 100 % local (fonctionne hors-ligne)
.venv/bin/python src/serve_web.py
# Ouvrir ensuite http://127.0.0.1:8765/
```

## Réintégration 2D & 3D dans QGIS (optionnelle)

1. Glissez-déposez `data/processed/ihorombe_dem_strict.tif`, `data/processed/ihorombe_relief_hypso_strict.tif` et `data/processed/ihorombe_relief_3d.gpkg` (couches `PointZ`, `LineStringZ`, `PolygonZ`) ou `output/3d/ihorombe_relief_3d.2dm` (*Mesh Layer*).
2. Ouvrez **Vue > Nouvelle vue cartographique 3D** (`Ctrl+Alt+M`), puis sélectionnez `ihorombe_dem_strict` comme terrain MNT (exagération `1.5`–`2.0`).
