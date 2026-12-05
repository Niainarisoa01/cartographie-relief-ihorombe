"""Configuration du système SIG et de gestion urbaine — District de Fandriana (13 communes)."""

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
DB_PATH = DATA_DIR / "fandriana.db"
FRONTEND_DIR = PROJECT_DIR / "frontend"
FRONTEND_VENDOR_DIR = FRONTEND_DIR / "vendor"
FRONTEND_DATA_DIR = FRONTEND_DIR / "data"

CRS_WGS84 = "EPSG:4326"
CRS_UTM_38S = "EPSG:32738"

# Emprise complète du District de Fandriana (13 communes)
DISTRICT_BBOX_WGS84 = (47.155, -20.550, 47.730, -20.020)

GADM_ADM4_URL = "https://geodata.ucdavis.edu/gadm/gadm4.1/json/gadm41_MDG_4.json.zip"
COPERNICUS_30M_TILE_URL = (
    "https://copernicus-dem-30m.s3.amazonaws.com/"
    "Copernicus_DSM_COG_10_S21_00_E047_00_DEM/"
    "Copernicus_DSM_COG_10_S21_00_E047_00_DEM.tif"
)
OPEN_BUILDINGS_21F_URL = (
    "https://storage.googleapis.com/open-buildings-data/v3/polygons_s2_level_4_gzip/21f_buildings.csv.gz"
)


def ensure_dirs() -> None:
    """Crée les dossiers du projet Fandriana."""
    for p in (RAW_DIR, PROCESSED_DIR, FRONTEND_DIR, FRONTEND_VENDOR_DIR, FRONTEND_DATA_DIR):
        p.mkdir(parents=True, exist_ok=True)
