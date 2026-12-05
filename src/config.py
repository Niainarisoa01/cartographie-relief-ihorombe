"""Configuration centralisée du pipeline cartographique de la région d'Ihorombe (Madagascar)."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
STYLES_DIR = PROCESSED_DIR / "styles"
OUTPUT_DIR = BASE_DIR / "output"
WEB_DIR = BASE_DIR / "web"
WEB_DATA_DIR = WEB_DIR / "data"
WEB_VENDOR_DIR = WEB_DIR / "vendor"

# Systèmes de coordonnées de référence (CRS)
CRS_WGS84 = "EPSG:4326"
CRS_UTM_38S = "EPSG:32738"  # WGS 84 / UTM zone 38S (couvre Ihorombe : 42°E - 48°E)

# Cible géographique
TARGET_REGION_NAME = "Ihorombe"
BUFFER_DEGREES = 0.18  # Marge autour de la région pour le contexte du relief

# Paramètres MNT et courbes de niveau
DEM_PIXEL_SIZE_M = 90.0
CONTOUR_INTERVAL_M = 100.0
CONTOUR_MAJOR_M = 500.0

# Sources de données ouvertes
GADM_ADM1_URL = "https://geodata.ucdavis.edu/gadm/gadm4.1/json/gadm41_MDG_1.json.zip"
GADM_ADM2_URL = "https://geodata.ucdavis.edu/gadm/gadm4.1/json/gadm41_MDG_2.json.zip"
GADM_ADM3_URL = "https://geodata.ucdavis.edu/gadm/gadm4.1/json/gadm41_MDG_3.json.zip"
GEOFABRIK_MDG_URL = "https://download.geofabrik.de/africa/madagascar-latest-free.shp.zip"
COPERNICUS_DEM_90M_BASE = "https://copernicus-dem-90m.s3.amazonaws.com"

# Dépendances front-end locales (first-party vendored)
MAPLIBRE_VERSION = "4.7.1"
MAPLIBRE_JS_URL = f"https://unpkg.com/maplibre-gl@{MAPLIBRE_VERSION}/dist/maplibre-gl.js"
MAPLIBRE_CSS_URL = f"https://unpkg.com/maplibre-gl@{MAPLIBRE_VERSION}/dist/maplibre-gl.css"


def ensure_directories() -> None:
    """Crée l'arborescence de dossiers requise pour le pipeline."""
    for directory in (
        RAW_DIR,
        PROCESSED_DIR,
        STYLES_DIR,
        OUTPUT_DIR,
        WEB_DIR,
        WEB_DATA_DIR,
        WEB_VENDOR_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)
