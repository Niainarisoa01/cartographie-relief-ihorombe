"""Étape 1 : Acquisition automatisée des données ouvertes pour Ihorombe (Madagascar).

Sources :
- Limites administratives : GADM 4.1 (Madagascar niveaux 2 et 3)
- Modèle Numérique de Terrain (MNT) : Copernicus DEM GLO-90 (AWS Open Data)
- Couches thématiques (routes, rivières, localités, sommets, aires protégées) : OpenStreetMap (Overpass API)
- Dépendance front-end MapLibre GL JS (vendored en local dans web/vendor/)
"""

from __future__ import annotations

import json
import math
import time
import zipfile
from pathlib import Path

import requests

from config import (
    BUFFER_DEGREES,
    COPERNICUS_DEM_90M_BASE,
    GADM_ADM2_URL,
    GADM_ADM3_URL,
    MAPLIBRE_CSS_URL,
    MAPLIBRE_JS_URL,
    RAW_DIR,
    TARGET_REGION_NAME,
    WEB_VENDOR_DIR,
    ensure_directories,
)

HTTP_TIMEOUT = 120
OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)


def download_file(url: str, dest: Path, allow_404: bool = False) -> bool:
    """Télécharge un fichier par streaming si absent ou invalide."""
    if dest.exists() and dest.stat().st_size > 512:
        print(f"[OK] Déjà présent : {dest.name} ({dest.stat().st_size / 1e6:.2f} Mo)")
        return True

    print(f"[DL] Téléchargement : {url}")
    headers = {"User-Agent": "CartographieIhorombe/1.0"}
    with requests.get(url, stream=True, timeout=HTTP_TIMEOUT, headers=headers) as resp:
        if allow_404 and resp.status_code == 404:
            print(f"[INFO] Tuile absente (404) : {dest.name}")
            return False
        resp.raise_for_status()
        tmp_path = dest.with_suffix(dest.suffix + ".part")
        total = 0
        with tmp_path.open("wb") as handle:
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                if chunk:
                    handle.write(chunk)
                    total += len(chunk)
        tmp_path.replace(dest)
    print(f"[OK] Enregistré : {dest.name} ({total / 1e6:.2f} Mo)")
    return True


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> list[Path]:
    """Extrait une archive ZIP en vérifiant la sécurité des chemins (anti-ZipSlip)."""
    extracted: list[Path] = []
    dest_resolved = dest_dir.resolve()

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            member_name = Path(member.filename).name
            target_path = (dest_resolved / member_name).resolve()
            if not str(target_path).startswith(str(dest_resolved) + "/"):
                raise ValueError(f"Chemin ZIP non sécurisé détecté : {member.filename}")
            if target_path.exists() and target_path.stat().st_size == member.file_size:
                extracted.append(target_path)
                continue
            with zf.open(member, "r") as src, target_path.open("wb") as dst:
                dst.write(src.read())
            extracted.append(target_path)
    return extracted


def compute_geometry_bbox(geometry: dict) -> tuple[float, float, float, float]:
    """Calcule l'emprise (minx, miny, maxx, maxy) d'une géométrie GeoJSON."""
    xs: list[float] = []
    ys: list[float] = []

    def walk(coords: list) -> None:
        if not coords:
            return
        if isinstance(coords[0], (int, float)):
            xs.append(float(coords[0]))
            ys.append(float(coords[1]))
        else:
            for item in coords:
                walk(item)

    walk(geometry["coordinates"])
    return min(xs), min(ys), max(xs), max(ys)


def find_region_bbox(adm2_json: Path) -> tuple[float, float, float, float]:
    """Identifie la région d'Ihorombe dans GADM niveau 2 et retourne son emprise."""
    data = json.loads(adm2_json.read_text(encoding="utf-8"))
    for feat in data.get("features", []):
        props = feat.get("properties", {})
        name = str(props.get("NAME_2", ""))
        if TARGET_REGION_NAME.lower() in name.lower():
            bbox = compute_geometry_bbox(feat["geometry"])
            print(f"[INFO] Emprise GADM {name} : {bbox}")
            return bbox
    raise RuntimeError(f"Région '{TARGET_REGION_NAME}' introuvable dans {adm2_json}")


def fetch_copernicus_dem(bbox: tuple[float, float, float, float], dem_dir: Path) -> list[Path]:
    """Télécharge uniquement les tuiles Copernicus DEM 90m intersectant l'emprise."""
    dem_dir.mkdir(parents=True, exist_ok=True)
    minx, miny, maxx, maxy = bbox
    lat_min = math.floor(miny - BUFFER_DEGREES)
    lat_max = math.floor(maxy + BUFFER_DEGREES)
    lon_min = math.floor(minx - BUFFER_DEGREES)
    lon_max = math.floor(maxx + BUFFER_DEGREES)

    tiles: list[Path] = []
    for lat in range(lat_min, lat_max + 1):
        ns = "N" if lat >= 0 else "S"
        lat_str = f"{ns}{abs(lat):02d}_00"
        for lon in range(lon_min, lon_max + 1):
            ew = "E" if lon >= 0 else "W"
            lon_str = f"{ew}{abs(lon):03d}_00"
            tile_id = f"Copernicus_DSM_COG_30_{lat_str}_{lon_str}_DEM"
            url = f"{COPERNICUS_DEM_90M_BASE}/{tile_id}/{tile_id}.tif"
            dest = dem_dir / f"{tile_id}.tif"
            if download_file(url, dest, allow_404=True):
                tiles.append(dest)
    if not tiles:
        raise RuntimeError("Aucune tuile Copernicus DEM téléchargée.")
    return tiles


def overpass_to_geojson(elements: list[dict], geom_mode: str, fclass_tag: str) -> dict:
    """Convertit les éléments Overpass JSON en FeatureCollection GeoJSON."""
    features = []
    for el in elements:
        tags = el.get("tags", {})
        props = {
            "osm_id": el.get("id"),
            "name": tags.get("name", ""),
            "ref": tags.get("ref", ""),
            "fclass": tags.get(fclass_tag, ""),
            "ele": tags.get("ele", ""),
        }
        el_type = el.get("type")

        if geom_mode == "point" and el_type == "node":
            lon, lat = el.get("lon"), el.get("lat")
            if lon is not None and lat is not None:
                features.append(
                    {
                        "type": "Feature",
                        "properties": props,
                        "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    }
                )
        elif geom_mode == "line" and el_type == "way":
            geom = el.get("geometry", [])
            coords = [[pt["lon"], pt["lat"]] for pt in geom]
            if len(coords) >= 2:
                features.append(
                    {
                        "type": "Feature",
                        "properties": props,
                        "geometry": {"type": "LineString", "coordinates": coords},
                    }
                )
        elif geom_mode == "polygon":
            if el_type == "way":
                geom = el.get("geometry", [])
                coords = [[pt["lon"], pt["lat"]] for pt in geom]
                if len(coords) >= 4:
                    if coords[0] != coords[-1]:
                        coords.append(coords[0])
                    features.append(
                        {
                            "type": "Feature",
                            "properties": props,
                            "geometry": {"type": "Polygon", "coordinates": [coords]},
                        }
                    )
            elif el_type == "relation":
                outer_rings = []
                for m in el.get("members", []):
                    if m.get("type") == "way" and m.get("role", "outer") == "outer":
                        geom = m.get("geometry", [])
                        coords = [[pt["lon"], pt["lat"]] for pt in geom]
                        if len(coords) >= 4:
                            if coords[0] != coords[-1]:
                                coords.append(coords[0])
                            outer_rings.append([coords])
                if outer_rings:
                    features.append(
                        {
                            "type": "Feature",
                            "properties": props,
                            "geometry": {"type": "MultiPolygon", "coordinates": outer_rings},
                        }
                    )

    return {"type": "FeatureCollection", "features": features}


def fetch_osm_overpass(bbox: tuple[float, float, float, float], osm_dir: Path) -> None:
    """Télécharge les couches OSM d'Ihorombe via Overpass API et les sauvegarde en GeoJSON."""
    osm_dir.mkdir(parents=True, exist_ok=True)
    minx, miny, maxx, maxy = bbox
    s = miny - BUFFER_DEGREES
    w = minx - BUFFER_DEGREES
    n = maxy + BUFFER_DEGREES
    e = maxx + BUFFER_DEGREES
    bb = f"{s:.4f},{w:.4f},{n:.4f},{e:.4f}"

    queries = [
        (
            "roads.geojson",
            "line",
            "highway",
            f'[out:json][timeout:90];way["highway"~"^(trunk|trunk_link|primary|primary_link|secondary|secondary_link|tertiary)$"]({bb});out geom;',
        ),
        (
            "waterways.geojson",
            "line",
            "waterway",
            f'[out:json][timeout:60];way["waterway"="river"]({bb});out geom;',
        ),
        (
            "water_bodies.geojson",
            "polygon",
            "natural",
            f'[out:json][timeout:60];way["natural"="water"]["name"]({bb});out geom;',
        ),
        (
            "places.geojson",
            "point",
            "place",
            f'[out:json][timeout:60];node["place"~"^(city|town|village|suburb)$"]({bb});out body;',
        ),
        (
            "peaks.geojson",
            "point",
            "natural",
            f'[out:json][timeout:60];node["natural"="peak"]({bb});out body;',
        ),
        (
            "protected_areas.geojson",
            "polygon",
            "boundary",
            f'[out:json][timeout:60];(way["boundary"="protected_area"]({bb});relation["boundary"="protected_area"]({bb});way["leisure"="nature_reserve"]({bb});relation["leisure"="nature_reserve"]({bb}););out geom;',
        ),
    ]

    headers = {"User-Agent": "CartographieIhorombe/1.0"}
    for fname, geom_mode, fclass_tag, ql in queries:
        dest = osm_dir / fname
        if dest.exists() and dest.stat().st_size > 100:
            print(f"[OK] OSM déjà présent : {fname}")
            continue

        payload = None
        last_err: Exception | None = None
        for attempt in range(4):
            endpoint = OVERPASS_ENDPOINTS[attempt % len(OVERPASS_ENDPOINTS)]
            try:
                print(f"[DL] Overpass OSM -> {fname} (tentative {attempt + 1})")
                resp = requests.post(
                    endpoint,
                    data={"data": ql},
                    headers=headers,
                    timeout=HTTP_TIMEOUT,
                )
                if resp.status_code in (429, 502, 503, 504):
                    raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
                resp.raise_for_status()
                payload = resp.json()
                break
            except Exception as err:
                last_err = err
                wait_s = 3 * (attempt + 1)
                print(f"[WARN] Overpass indisponible ({err}), nouvel essai dans {wait_s}s...")
                time.sleep(wait_s)

        if payload is None:
            raise RuntimeError(f"Échec Overpass pour {fname}: {last_err}")

        fc = overpass_to_geojson(payload.get("elements", []), geom_mode, fclass_tag)
        dest.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
        print(f"[OK] {fname} : {len(fc['features'])} entité(s)")
        time.sleep(2.0)


def main() -> None:
    ensure_directories()

    # Nettoyer l'éventuel artefact HTML de Geofabrik
    old_geofabrik = RAW_DIR / "madagascar-latest-free.shp.zip"
    if old_geofabrik.exists() and old_geofabrik.stat().st_size < 1_000_000:
        old_geofabrik.unlink()

    # 1. Limites administratives GADM 4.1
    adm2_zip = RAW_DIR / "gadm41_MDG_2.json.zip"
    adm3_zip = RAW_DIR / "gadm41_MDG_3.json.zip"
    download_file(GADM_ADM2_URL, adm2_zip)
    download_file(GADM_ADM3_URL, adm3_zip)

    gadm_dir = RAW_DIR / "gadm"
    gadm_dir.mkdir(parents=True, exist_ok=True)
    safe_extract_zip(adm2_zip, gadm_dir)
    safe_extract_zip(adm3_zip, gadm_dir)

    adm2_json = gadm_dir / "gadm41_MDG_2.json"
    bbox = find_region_bbox(adm2_json)

    # 2. Copernicus DEM 90m
    dem_tiles = fetch_copernicus_dem(bbox, RAW_DIR / "dem")
    print(f"[OK] {len(dem_tiles)} tuile(s) MNT prête(s).")

    # 3. Données OpenStreetMap via Overpass API
    fetch_osm_overpass(bbox, RAW_DIR / "osm")

    # 4. Dépendances front-end locales (MapLibre GL JS)
    download_file(MAPLIBRE_JS_URL, WEB_VENDOR_DIR / "maplibre-gl.js")
    download_file(MAPLIBRE_CSS_URL, WEB_VENDOR_DIR / "maplibre-gl.css")


if __name__ == "__main__":
    main()
