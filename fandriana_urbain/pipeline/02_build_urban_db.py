"""Étape 2 : Construction du socle SIG 30 m et base SQLite des 13 communes de Fandriana.

Fusionne :
- Google Open Buildings v3 (tous les bâtiments détectés sur les 13 communes)
- OpenStreetMap (enrichissement noms, équipements, commerces, rues)
- Copernicus DEM 30 m (altitude et pente de chaque maison)
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
import sys
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr
from PIL import Image

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "backend"))
sys.path.insert(0, str(PROJECT_DIR / "pipeline"))

import database  # noqa: E402
from config import (  # noqa: E402
    CRS_UTM_38S,
    DB_PATH,
    DISTRICT_BBOX_WGS84,
    FRONTEND_DATA_DIR,
    PROCESSED_DIR,
    RAW_DIR,
    ensure_dirs,
)

gdal.UseExceptions()
ogr.UseExceptions()


def build_30m_terrain_and_tiles() -> tuple[Path, Path]:
    """Découpe le MNT Copernicus 30 m sur les 13 communes, calcule pente/ombrage et tuiles Web."""
    dem_raw = RAW_DIR / "Copernicus_DSM_COG_10_S21_00_E047_00_DEM.tif"
    dem_30m = PROCESSED_DIR / "fandriana_dem_30m.tif"
    hs_30m = PROCESSED_DIR / "fandriana_hillshade_30m.tif"
    slope_30m = PROCESSED_DIR / "fandriana_slope_30m.tif"

    tiles_dir = FRONTEND_DATA_DIR / "tiles"
    if dem_30m.exists() and slope_30m.exists() and tiles_dir.exists() and len(list(tiles_dir.rglob("*.png"))) >= 200:
        print("[SIG] MNT 30 m et 268 tuiles district déjà présents.")
        return dem_30m, slope_30m

    w, s, e, n = DISTRICT_BBOX_WGS84
    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    utm = osr.SpatialReference()
    utm.ImportFromEPSG(32738)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    utm.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tx = osr.CoordinateTransformation(wgs, utm)

    x1, y1, _ = tx.TransformPoint(w, s)
    x2, y2, _ = tx.TransformPoint(e, n)
    bounds_utm = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))

    print("[SIG] Découpage MNT Copernicus 30 m sur les 13 communes (EPSG:32738)...")
    gdal.Warp(
        str(dem_30m),
        str(dem_raw),
        format="GTiff",
        dstSRS=CRS_UTM_38S,
        xRes=30.0,
        yRes=30.0,
        outputBounds=bounds_utm,
        resampleAlg="bilinear",
        dstNodata=-9999.0,
        creationOptions=["COMPRESS=LZW", "TILED=YES"],
    )

    print("[SIG] Calcul ombrage et pente 30 m...")
    gdal.DEMProcessing(
        str(hs_30m),
        str(dem_30m),
        "hillshade",
        format="GTiff",
        zFactor=1.5,
        azimuth=315.0,
        altitude=42.0,
        computeEdges=True,
    )
    gdal.DEMProcessing(
        str(slope_30m),
        str(dem_30m),
        "slope",
        format="GTiff",
        computeEdges=True,
    )

    # Tuiles relief locales (zooms 10 à 13) couvrant tout le district
    dem_3857 = PROCESSED_DIR / "_tmp_fdr_dem_3857.tif"
    hs_3857 = PROCESSED_DIR / "_tmp_fdr_hs_3857.tif"
    rgba_3857 = PROCESSED_DIR / "_tmp_fdr_rgba_3857.tif"

    gdal.Warp(str(dem_3857), str(dem_30m), format="GTiff", dstSRS="EPSG:3857", xRes=45.0, yRes=45.0)
    d_ds = gdal.Open(str(dem_3857))
    gt = d_ds.GetGeoTransform()
    rw, rh = d_ds.RasterXSize, d_ds.RasterYSize
    xmin, ymax = gt[0], gt[3]
    xmax, ymin = xmin + rw * gt[1], ymax + rh * gt[5]

    gdal.Warp(
        str(hs_3857),
        str(hs_30m),
        format="GTiff",
        dstSRS="EPSG:3857",
        outputBounds=(xmin, ymin, xmax, ymax),
        width=rw,
        height=rh,
    )
    h_ds = gdal.Open(str(hs_3857))
    d_arr = d_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    h_arr = h_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    proj_wkt = d_ds.GetProjection()
    d_ds = None
    h_ds = None

    z_stops = np.array([1050.0, 1250.0, 1450.0, 1750.0], dtype=np.float32)
    rgb_stops = np.array(
        [
            [0.83, 0.89, 0.80],
            [0.91, 0.90, 0.82],
            [0.90, 0.83, 0.74],
            [0.82, 0.73, 0.66],
        ],
        dtype=np.float32,
    )
    z_clip = np.clip(d_arr, z_stops[0], z_stops[-1])
    rgb = np.zeros((rh, rw, 3), dtype=np.float32)
    for c in range(3):
        rgb[:, :, c] = np.interp(z_clip, z_stops, rgb_stops[:, c])
    shade = 0.58 + 0.45 * np.clip(h_arr / 255.0, 0.0, 1.0)
    shaded = np.clip(rgb * shade[:, :, None], 0.0, 1.0)

    rgba = np.zeros((rh, rw, 4), dtype=np.uint8)
    rgba[:, :, :3] = (shaded * 255).astype(np.uint8)
    rgba[:, :, 3] = np.where(d_arr > -9000.0, 255, 0)

    drv = gdal.GetDriverByName("GTiff")
    out_ds = drv.Create(str(rgba_3857), rw, rh, 4, gdal.GDT_Byte)
    out_ds.SetGeoTransform(gt)
    out_ds.SetProjection(proj_wkt)
    for b in range(4):
        out_ds.GetRasterBand(b + 1).WriteArray(rgba[:, :, b])
    out_ds = None

    tiles_dir = FRONTEND_DATA_DIR / "tiles"
    if tiles_dir.exists():
        shutil.rmtree(tiles_dir)
    tiles_dir.mkdir(parents=True, exist_ok=True)

    origin = 20037508.342789244
    world_m = 2.0 * origin
    src_ds = gdal.Open(str(rgba_3857))
    tile_count = 0
    for z in range(10, 14):
        n_tiles = 1 << z
        tile_m = world_m / n_tiles
        xs = max(0, int(math.floor((xmin + origin) / tile_m)))
        xe = min(n_tiles - 1, int(math.floor((xmax + origin) / tile_m)))
        ys = max(0, int(math.floor((origin - ymax) / tile_m)))
        ye = min(n_tiles - 1, int(math.floor((origin - ymin) / tile_m)))
        for tx_idx in range(xs, xe + 1):
            tx_min = -origin + tx_idx * tile_m
            tx_max = tx_min + tile_m
            xdir = tiles_dir / str(z) / str(tx_idx)
            xdir.mkdir(parents=True, exist_ok=True)
            for ty_idx in range(ys, ye + 1):
                ty_max = origin - ty_idx * tile_m
                ty_min = ty_max - tile_m
                mem = gdal.Warp(
                    "",
                    src_ds,
                    format="MEM",
                    outputBounds=(tx_min, ty_min, tx_max, ty_max),
                    width=256,
                    height=256,
                    resampleAlg="bilinear",
                )
                arr = np.stack([mem.GetRasterBand(i + 1).ReadAsArray() for i in range(4)], axis=-1)
                mem = None
                if np.any(arr[:, :, 3] > 0):
                    Image.fromarray(arr, mode="RGBA").save(xdir / f"{ty_idx}.png", optimize=True)
                    tile_count += 1
    src_ds = None
    for tmp in (dem_3857, hs_3857, rgba_3857):
        tmp.unlink(missing_ok=True)
    print(f"[SIG] {tile_count} tuiles relief 30 m générées pour le district.")
    return dem_30m, slope_30m


def copy_context_geojsons() -> list[tuple[str, float, float]]:
    """Prépare voirie, hydrographie et équipements dans frontend/data/ et extrait les localités."""
    osm_dir = RAW_DIR / "osm"
    mappings = [
        ("district_roads.geojson", "roads.geojson"),
        ("district_waterways.geojson", "waterways.geojson"),
        ("district_amenities.geojson", "amenities.geojson"),
    ]
    for src_name, dst_name in mappings:
        src = osm_dir / src_name
        fallback = osm_dir / dst_name
        chosen = src if (src.exists() and src.stat().st_size > 200) else fallback
        if chosen.exists():
            shutil.copy2(chosen, FRONTEND_DATA_DIR / dst_name)

    places: list[tuple[str, float, float]] = []
    amen_path = FRONTEND_DATA_DIR / "amenities.geojson"
    if amen_path.exists():
        data = json.loads(amen_path.read_text(encoding="utf-8"))
        for feat in data.get("features", []):
            p = feat.get("properties", {})
            if p.get("place") and p.get("name"):
                lon, lat = feat["geometry"]["coordinates"]
                places.append((str(p["name"]).strip(), float(lon), float(lat)))
    if not places:
        places.append(("Fandriana Centre", 47.383, -20.233))
    return places


def wkt_polygon_to_geojson(wkt: str) -> dict | None:
    """Convertit rapidement un WKT POLYGON/MULTIPOLYGON d'Open Buildings en dict GeoJSON."""
    start = wkt.find("((")
    end = wkt.rfind("))")
    if start < 0 or end <= start:
        return None
    inner = wkt[start + 2 : end]
    # Prendre uniquement l'anneau extérieur
    outer_str = inner.split("),")[0].lstrip("(")
    ring = []
    for pair in outer_str.split(","):
        parts = pair.strip().split()
        if len(parts) >= 2:
            x_str = parts[0].strip("()")
            y_str = parts[1].strip("()")
            ring.append([round(float(x_str), 6), round(float(y_str), 6)])
    if len(ring) < 4:
        return None
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def infer_usage(props: dict) -> str:
    bldg = str(props.get("building") or "").lower()
    amen = str(props.get("amenity") or "").lower()
    shop = str(props.get("shop") or "").lower()
    if amen in ("school", "hospital", "clinic", "townhall", "police", "place_of_worship", "community_centre"):
        return "equipement_public"
    if shop or bldg in ("commercial", "retail", "shop", "warehouse"):
        return "commerce"
    if bldg in ("construction",):
        return "en_construction"
    if bldg in ("ruins", "abandoned"):
        return "vacant"
    return "habitation"


def build_osm_enrichment_index() -> dict[tuple[int, int], list[tuple[float, float, dict]]]:
    """Index spatial léger (grille ~50 m) des bâtiments OSM pour enrichir Open Buildings."""
    bldg_path = RAW_DIR / "osm" / "buildings.geojson"
    grid: dict[tuple[int, int], list[tuple[float, float, dict]]] = {}
    if not bldg_path.exists():
        return grid

    data = json.loads(bldg_path.read_text(encoding="utf-8"))
    for feat in data.get("features", []):
        props = feat.get("properties", {})
        usage = infer_usage(props)
        if not props.get("name") and not props.get("addr_street") and usage == "habitation":
            continue
        geom = feat.get("geometry", {})
        coords = geom.get("coordinates")
        if not coords:
            continue
        ring = coords[0] if geom.get("type") == "Polygon" else coords[0][0]
        lon = sum(p[0] for p in ring) / len(ring)
        lat = sum(p[1] for p in ring) / len(ring)
        key = (int(round(lon * 2000)), int(round(lat * 2000)))
        grid.setdefault(key, []).append((lon, lat, props))
    return grid


def seed_district_houses(
    dem_30m: Path,
    slope_30m: Path,
    places: list[tuple[str, float, float]],
    reset: bool,
) -> None:
    """Importe tous les bâtiments Google Open Buildings v3 + OSM des 13 communes."""
    if DB_PATH.exists() and not reset:
        with database.get_conn(DB_PATH) as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM houses").fetchone()[0]
        if cnt > 20000:
            print(f"[DB] Base district existante conservée ({cnt:,} maisons). Utilisez --reset pour reconstruire.")
            return

    if DB_PATH.exists():
        DB_PATH.unlink()

    database.init_schema(DB_PATH)

    # Charger MNT et Pente en RAM pour échantillonnage vectorisé instantané
    dem_ds = gdal.Open(str(dem_30m))
    dem_arr = dem_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    gt = dem_ds.GetGeoTransform()
    rw, rh = dem_ds.RasterXSize, dem_ds.RasterYSize
    dem_ds = None

    slope_ds = gdal.Open(str(slope_30m))
    slope_arr = slope_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    slope_ds = None

    x0, px_w, _, y0, _, px_h = gt

    # Lire tous les bâtiments Open Buildings extraits pour les 13 communes
    ob_csv = RAW_DIR / "open_buildings_fandriana.csv"
    records = []
    with ob_csv.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            geom_dict = wkt_polygon_to_geojson(row["wkt"])
            if geom_dict is None:
                continue
            records.append(
                (
                    row["commune"].strip(),
                    float(row["latitude"]),
                    float(row["longitude"]),
                    round(float(row["area_in_meters"]), 1),
                    round(float(row["confidence"]), 3),
                    geom_dict,
                    row["plus_code"].strip(),
                )
            )

    n_bldg = len(records)
    print(f"[DB] Préparation vectorisée de {n_bldg:,} bâtiments...")

    # Transformation batch WGS84 -> UTM 38S
    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    utm = osr.SpatialReference()
    utm.ImportFromEPSG(32738)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    utm.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tx = osr.CoordinateTransformation(wgs, utm)

    pts_wgs = [(r[2], r[1], 0.0) for r in records]
    pts_utm = tx.TransformPoints(pts_wgs)
    ux = np.array([p[0] for p in pts_utm], dtype=np.float64)
    uy = np.array([p[1] for p in pts_utm], dtype=np.float64)

    cols = np.clip(np.round((ux - x0) / px_w).astype(np.int32), 0, rw - 1)
    rows = np.clip(np.round((uy - y0) / px_h).astype(np.int32), 0, rh - 1)
    elevs = dem_arr[rows, cols]
    slopes = slope_arr[rows, cols]

    # Localité / Fokontany le plus proche (calcul matriciel rapide)
    place_names = [p[0] for p in places]
    place_lons = np.array([p[1] for p in places], dtype=np.float64)
    place_lats = np.array([p[2] for p in places], dtype=np.float64)

    lons_arr = np.array([r[2] for r in records], dtype=np.float64)
    lats_arr = np.array([r[1] for r in records], dtype=np.float64)

    # Calcul par blocs pour éviter un pic mémoire
    nearest_place_idx = np.empty(n_bldg, dtype=np.int32)
    chunk_sz = 10000
    for s_idx in range(0, n_bldg, chunk_sz):
        e_idx = min(n_bldg, s_idx + chunk_sz)
        dlon = lons_arr[s_idx:e_idx, None] - place_lons[None, :]
        dlat = lats_arr[s_idx:e_idx, None] - place_lats[None, :]
        nearest_place_idx[s_idx:e_idx] = np.argmin(dlon * dlon + dlat * dlat, axis=1)

    osm_grid = build_osm_enrichment_index()
    now = database.utc_now_iso()

    db_rows = []
    event_rows = []

    for idx, rec in enumerate(records):
        commune, lat, lon, area_m2, conf, geom_dict, plus_code = rec
        house_id = f"FDR-{idx + 1:05d}"
        elev_m = round(float(elevs[idx]), 1) if elevs[idx] > -9000.0 else 1400.0
        slope_deg = round(float(slopes[idx]), 1) if slopes[idx] >= 0.0 else 4.0

        fokontany = place_names[int(nearest_place_idx[idx])]
        osm_id = ""
        name = ""
        address = ""
        usage = "habitation"
        levels = 1

        # Enrichissement OSM si bâtiment nommé/typé proche (< ~30 m)
        gx, gy = int(round(lon * 2000)), int(round(lat * 2000))
        best_props = None
        best_d2 = 0.0003 ** 2
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for olon, olat, oprops in osm_grid.get((gx + dx, gy + dy), ()):
                    d2 = (olon - lon) ** 2 + (olat - lat) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_props = oprops

        if best_props:
            osm_id = str(best_props.get("osm_id") or "")
            name = str(best_props.get("name") or "")
            address = str(best_props.get("addr_street") or "")
            usage = infer_usage(best_props)
            if best_props.get("addr_quarter"):
                fokontany = str(best_props["addr_quarter"]).strip()
            try:
                levels = max(1, min(15, int(float(best_props.get("levels") or 1))))
            except ValueError:
                levels = 1

        if slope_deg >= 16.0:
            cond = "risque"
            alert = "vigilance"
            event_rows.append(
                (
                    house_id,
                    "risque_pente_inondation",
                    "vigilance",
                    f"Pente élevée ({slope_deg}°) détectée sur MNT 30 m ({commune}).",
                    "Analyse MNT 30 m",
                    now,
                )
            )
        else:
            cond = "bon"
            alert = "normal"

        is_urban_center = commune.lower() == "fandriana"
        water = "jirama" if is_urban_center else "borne_puits"
        elec = "jirama" if is_urban_center else "solaire"
        tax = "exonere" if usage == "equipement_public" else "a_jour"
        occ = 0 if usage in ("vacant", "en_construction", "equipement_public") else 4

        db_rows.append(
            (
                house_id,
                osm_id,
                plus_code,
                name,
                commune,
                fokontany,
                address,
                round(lon, 6),
                round(lat, 6),
                area_m2,
                elev_m,
                slope_deg,
                conf,
                json.dumps(geom_dict),
                usage,
                cond,
                levels,
                occ,
                "",
                "",
                water,
                elec,
                "basique",
                tax,
                alert,
                "",
                now,
                now,
            )
        )

    print(f"[DB] Insertion en masse de {len(db_rows):,} maisons dans SQLite...")
    with database.get_conn(DB_PATH) as conn:
        conn.executemany(
            """
            INSERT INTO houses (
                id, osm_id, plus_code, name, commune, fokontany, address, lon, lat,
                area_m2, elevation_m, slope_deg, confidence, geometry_json,
                usage_type, building_condition, levels, occupants,
                owner_name, phone, water_status, electricity_status,
                sanitation_status, tax_status, alert_level, notes,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            db_rows,
        )
        if event_rows:
            conn.executemany(
                """
                INSERT INTO house_events (house_id, event_type, severity, description, reporter, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                event_rows,
            )

    print(f"[OK] Base prête : {len(db_rows):,} maisons sur les 13 communes ({len(event_rows):,} vigilances pente).")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="Reconstruit la base SQLite.")
    args = parser.parse_args()

    ensure_dirs()
    dem_30m, slope_30m = build_30m_terrain_and_tiles()
    places = copy_context_geojsons()
    seed_district_houses(dem_30m, slope_30m, places, reset=args.reset)


if __name__ == "__main__":
    main()
