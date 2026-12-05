"""Étape 1 : Acquisition complète des données pour les 13 communes du District de Fandriana.

Sources :
- Limites officielles des 13 communes : GADM 4.1 niveau 4 (NAME_3 = 'Fandriana')
- Empreintes exhaustives de tous les bâtiments : Google Open Buildings v3 (dalle S2 21f)
- Attributs nommés, voirie, hydrographie, équipements : OpenStreetMap (Overpass API)
- Modèle Numérique de Terrain 30 m : Copernicus DEM GLO-30
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import time
import zipfile
import zlib
from pathlib import Path

import requests
from osgeo import ogr

from config import (
    COPERNICUS_30M_TILE_URL,
    DISTRICT_BBOX_WGS84,
    FRONTEND_DATA_DIR,
    FRONTEND_VENDOR_DIR,
    GADM_ADM4_URL,
    OPEN_BUILDINGS_21F_URL,
    PROJECT_DIR,
    RAW_DIR,
    ensure_dirs,
)

HTTP_TIMEOUT = 120
OVERPASS_ENDPOINTS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)


def download_file(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 1024:
        print(f"[OK] Déjà présent : {dest.name} ({dest.stat().st_size / 1e6:.2f} Mo)")
        return
    print(f"[DL] Téléchargement : {url}")
    headers = {"User-Agent": "GestionUrbaineFandriana/1.0"}
    with requests.get(url, stream=True, timeout=HTTP_TIMEOUT, headers=headers) as resp:
        resp.raise_for_status()
        tmp = dest.with_suffix(dest.suffix + ".part")
        with tmp.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=256 * 1024):
                if chunk:
                    f.write(chunk)
        tmp.replace(dest)
    print(f"[OK] Enregistré : {dest.name}")


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            name = Path(member.filename).name
            target = (dest_resolved / name).resolve()
            if not str(target).startswith(str(dest_resolved) + "/"):
                raise ValueError(f"Chemin non sécurisé : {member.filename}")
            if target.exists() and target.stat().st_size == member.file_size:
                continue
            with zf.open(member) as src, target.open("wb") as dst:
                dst.write(src.read())


def extract_fandriana_communes() -> tuple[list[tuple[str, ogr.Geometry]], tuple[float, float, float, float]]:
    """Extrait les 13 communes du District de Fandriana et retourne leurs géométries + emprise."""
    adm4_path = RAW_DIR / "gadm" / "gadm41_MDG_4.json"
    data = json.loads(adm4_path.read_text(encoding="utf-8"))

    commune_feats = [
        feat
        for feat in data.get("features", [])
        if str(feat.get("properties", {}).get("NAME_3", "")).lower() == "fandriana"
    ]
    if not commune_feats:
        raise RuntimeError("District de Fandriana introuvable dans GADM 4.")

    fc = {"type": "FeatureCollection", "features": commune_feats}
    out_communes = FRONTEND_DATA_DIR / "communes.geojson"
    out_communes.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")

    communes: list[tuple[str, ogr.Geometry]] = []
    min_x, min_y, max_x, max_y = 180.0, 90.0, -180.0, -90.0
    for feat in commune_feats:
        cname = str(feat["properties"]["NAME_4"]).strip()
        geom = ogr.CreateGeometryFromJson(json.dumps(feat["geometry"]))
        if not geom.IsValid():
            geom = geom.MakeValid()
        communes.append((cname, geom))
        gx0, gx1, gy0, gy1 = geom.GetEnvelope()
        min_x = min(min_x, gx0)
        max_x = max(max_x, gx1)
        min_y = min(min_y, gy0)
        max_y = max(max_y, gy1)

    print(f"[OK] {len(communes)} communes extraites : {', '.join(c[0] for c in communes)}")
    return communes, (min_x, min_y, max_x, max_y)


def stream_open_buildings_for_district(
    communes: list[tuple[str, ogr.Geometry]],
    bbox: tuple[float, float, float, float],
    dest_csv: Path,
) -> None:
    """Streame la dalle Google Open Buildings v3 (21f) et extrait tous les bâtiments du district."""
    if dest_csv.exists() and dest_csv.stat().st_size > 100_000:
        print(f"[OK] Open Buildings Fandriana déjà extrait : {dest_csv.name}")
        return

    min_x, min_y, max_x, max_y = bbox
    commune_boxes = []
    for cname, g in communes:
        gx0, gx1, gy0, gy1 = g.GetEnvelope()
        commune_boxes.append((cname, g, gx0, gx1, gy0, gy1))

    print("[DL] Streaming Google Open Buildings v3 (21f_buildings.csv.gz) pour les 13 communes...")
    headers = {"User-Agent": "GestionUrbaineFandriana/1.0"}
    decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
    leftover = ""
    header_seen = False
    kept = 0
    scanned = 0

    tmp_csv = dest_csv.with_suffix(".csv.part")
    with (
        requests.get(OPEN_BUILDINGS_21F_URL, stream=True, timeout=300, headers=headers) as resp,
        tmp_csv.open("w", encoding="utf-8", newline="") as out_f,
    ):
        resp.raise_for_status()
        writer = csv.writer(out_f)
        writer.writerow(["commune", "latitude", "longitude", "area_in_meters", "confidence", "wkt", "plus_code"])

        for chunk in resp.iter_content(chunk_size=512 * 1024):
            if not chunk:
                continue
            text = leftover + decomp.decompress(chunk).decode("utf-8", errors="ignore")
            lines = text.splitlines()
            if not text.endswith("\n"):
                leftover = lines.pop() if lines else ""
            else:
                leftover = ""

            for line in lines:
                if not header_seen:
                    header_seen = True
                    continue
                scanned += 1
                # Pré-filtrage ultra-rapide sur lat/lon avant parsing CSV complet
                comma1 = line.find(",")
                comma2 = line.find(",", comma1 + 1)
                if comma1 <= 0 or comma2 <= comma1:
                    continue
                try:
                    lat = float(line[:comma1])
                    if not (min_y <= lat <= max_y):
                        continue
                    lon = float(line[comma1 + 1 : comma2])
                    if not (min_x <= lon <= max_x):
                        continue
                except ValueError:
                    continue

                row = next(csv.reader([line]))
                if len(row) < 6:
                    continue
                conf = float(row[3])
                if conf < 0.65:
                    continue

                pt = ogr.Geometry(ogr.wkbPoint)
                pt.AddPoint(lon, lat)
                commune_name = None
                for cname, cgeom, gx0, gx1, gy0, gy1 in commune_boxes:
                    if gx0 <= lon <= gx1 and gy0 <= lat <= gy1 and cgeom.Contains(pt):
                        commune_name = cname
                        break
                if commune_name is None:
                    continue

                writer.writerow([commune_name, row[0], row[1], row[2], row[3], row[4], row[5]])
                kept += 1

            if scanned % 1_000_000 == 0 and scanned > 0:
                print(f"[INFO] Open Buildings analysés : {scanned:,} | conservés Fandriana : {kept:,}")

        # Dernière ligne éventuelle
        if leftover.strip() and header_seen:
            row = next(csv.reader([leftover]))
            if len(row) >= 6:
                lat, lon, conf = float(row[0]), float(row[1]), float(row[3])
                if min_y <= lat <= max_y and min_x <= lon <= max_x and conf >= 0.65:
                    pt = ogr.Geometry(ogr.wkbPoint)
                    pt.AddPoint(lon, lat)
                    for cname, cgeom in communes:
                        if cgeom.Contains(pt):
                            writer.writerow([cname, row[0], row[1], row[2], row[3], row[4], row[5]])
                            kept += 1
                            break

    tmp_csv.replace(dest_csv)
    print(f"[OK] Extraction terminée : {kept:,} bâtiments détectés sur les 13 communes (sur {scanned:,} analysés).")


def overpass_elements_to_geojson(elements: list[dict], geom_mode: str) -> dict:
    features = []
    for el in elements:
        tags = el.get("tags", {})
        el_type = el.get("type")
        props = {
            "osm_id": f"{el_type}/{el.get('id')}",
            "name": tags.get("name", ""),
            "building": tags.get("building", ""),
            "amenity": tags.get("amenity", ""),
            "shop": tags.get("shop", ""),
            "highway": tags.get("highway", ""),
            "waterway": tags.get("waterway", ""),
            "place": tags.get("place", ""),
            "addr_street": tags.get("addr:street", ""),
            "addr_quarter": tags.get("addr:suburb", tags.get("addr:quarter", "")),
            "levels": tags.get("building:levels", ""),
        }
        if geom_mode == "point":
            lon = el.get("lon") or (el.get("center") or {}).get("lon")
            lat = el.get("lat") or (el.get("center") or {}).get("lat")
            if lon is not None and lat is not None:
                features.append(
                    {
                        "type": "Feature",
                        "properties": props,
                        "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    }
                )
        elif geom_mode == "line" and el_type == "way":
            coords = [[pt["lon"], pt["lat"]] for pt in el.get("geometry", [])]
            if len(coords) >= 2:
                features.append(
                    {
                        "type": "Feature",
                        "properties": props,
                        "geometry": {"type": "LineString", "coordinates": coords},
                    }
                )
    return {"type": "FeatureCollection", "features": features}


def fetch_osm_district_context(bbox: tuple[float, float, float, float], osm_dir: Path) -> None:
    """Télécharge voirie principale, hydrographie et équipements sur les 13 communes."""
    osm_dir.mkdir(parents=True, exist_ok=True)
    w, s, e, n = bbox
    bb = f"{s:.4f},{w:.4f},{n:.4f},{e:.4f}"

    queries = [
        (
            "district_roads.geojson",
            "line",
            f'[out:json][timeout:60];way["highway"~"^(primary|secondary|tertiary|unclassified|residential)$"]({bb});out geom;',
        ),
        (
            "district_waterways.geojson",
            "line",
            f'[out:json][timeout:60];way["waterway"~"^(river|stream)$"]({bb});out geom;',
        ),
        (
            "district_amenities.geojson",
            "point",
            f'[out:json][timeout:60];(node["amenity"]({bb});node["place"]({bb}););out body;',
        ),
    ]

    headers = {"User-Agent": "GestionUrbaineFandriana/1.0"}
    for fname, mode, ql in queries:
        dest = osm_dir / fname
        if dest.exists() and dest.stat().st_size > 100:
            print(f"[OK] OSM district déjà présent : {fname}")
            continue
        payload = None
        last_err: Exception | None = None
        for attempt in range(6):
            ep = OVERPASS_ENDPOINTS[attempt % len(OVERPASS_ENDPOINTS)]
            try:
                print(f"[DL] Overpass district -> {fname} (tentative {attempt + 1})")
                resp = requests.post(ep, data={"data": ql}, headers=headers, timeout=HTTP_TIMEOUT)
                if resp.status_code in (429, 502, 503, 504):
                    raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
                resp.raise_for_status()
                payload = resp.json()
                break
            except Exception as err:
                last_err = err
                time.sleep(3 * (attempt + 1))
        if payload is None:
            print(f"[WARN] Overpass indisponible pour {fname} ({last_err}), conservation du jeu précédent.")
            continue
        fc = overpass_elements_to_geojson(payload.get("elements", []), mode)
        dest.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
        print(f"[OK] {fname} : {len(fc['features'])} entité(s)")
        time.sleep(1.5)


def copy_local_maplibre() -> None:
    parent_vendor = PROJECT_DIR.parent / "web" / "vendor"
    for fname in ("maplibre-gl.js", "maplibre-gl.css"):
        src = parent_vendor / fname
        dst = FRONTEND_VENDOR_DIR / fname
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)


def main() -> None:
    ensure_dirs()
    adm4_zip = RAW_DIR / "gadm41_MDG_4.json.zip"
    download_file(GADM_ADM4_URL, adm4_zip)
    gadm_dir = RAW_DIR / "gadm"
    gadm_dir.mkdir(parents=True, exist_ok=True)
    safe_extract_zip(adm4_zip, gadm_dir)

    download_file(COPERNICUS_30M_TILE_URL, RAW_DIR / "Copernicus_DSM_COG_10_S21_00_E047_00_DEM.tif")
    communes, bbox = extract_fandriana_communes()
    stream_open_buildings_for_district(communes, bbox, RAW_DIR / "open_buildings_fandriana.csv")
    fetch_osm_district_context(bbox, RAW_DIR / "osm")
    copy_local_maplibre()


if __name__ == "__main__":
    main()
