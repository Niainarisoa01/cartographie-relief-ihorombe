# Système de Gestion Urbaine par Maison — Fandriana (Madagascar)

Plateforme WebSIG temps réel de suivi **maison par maison** pour l'ensemble du **District de Fandriana (13 communes, 97 359 bâtiments détectés par satellite + enrichissement OSM)**, Région Amoron'i Mania.

## Architecture

```text
fandriana_urbain/
├── run_server.py                 # Lance FastAPI + WebSIG temps réel sur http://127.0.0.1:8085/
├── pipeline/
│   ├── config.py                 # Paramètres géographiques des 13 communes (EPSG:32738)
│   ├── 01_fetch_fandriana.py     # Acquisition GADM 4, Copernicus DEM 30 m, Google Open Buildings v3, OSM
│   └── 02_build_urban_db.py      # Calculs Z/pente 30 m, ID FDR-00001..97359, SQLite WAL + tuiles 30 m
├── backend/
│   ├── database.py               # Accès SQLite (WAL + index spatial lon/lat) & export GeoPackage/GeoJSON
│   ├── schemas.py                # Validation stricte Pydantic v2
│   ├── realtime.py               # Diffusion temps réel via Server-Sent Events (SSE)
│   └── app.py                    # API REST (/api/houses, /api/events, /api/stream, /api/export/*)
├── frontend/                     # Interface WebSIG temps réel (chargement dynamique par emprise, MapLibre local)
└── data/
    ├── fandriana.db              # Base SQLite des 97 359 maisons et événements
    └── processed/                # MNT 30 m, pente 30 m, ombrage 30 m
```

## Lancement

```bash
# Depuis /home/niaina/CONTRIBUTION_2026/CARTOGRAPHIE :
.venv/bin/python fandriana_urbain/run_server.py
# Puis ouvrir http://127.0.0.1:8085/ (ou préciser --port)
```
