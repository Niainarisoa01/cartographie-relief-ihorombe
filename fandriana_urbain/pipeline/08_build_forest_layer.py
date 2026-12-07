"""Extraction et vectorisation du couvert forestier (ESA WorldCover 10 m + OSM) sur le District de Fandriana."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import requests
from osgeo import gdal, ogr, osr

gdal.UseExceptions()

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "pipeline"))
sys.path.insert(0, str(PROJECT_DIR / "backend"))

from config import DISTRICT_BBOX_WGS84, FRONTEND_DATA_DIR, PROCESSED_DIR, RAW_DIR, ensure_dirs  # noqa: E402
from db_pool import get_cursor, init_pool  # noqa: E402

WORLDCOVER_COG_URL = (
    "/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/"
    "v200/2021/map/ESA_WorldCover_10m_2021_v200_S21E045_Map.tif"
)
OVERPASS_ENDPOINTS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)


def fetch_osm_forests(bbox: tuple[float, float, float, float], dest_path: Path) -> dict[str, Any]:
    """Télécharge les polygones forestiers / boisements / aires protégées depuis Overpass."""
    if dest_path.exists() and dest_path.stat().st_size > 200:
        print(f"[OK] Forêts OSM déjà en cache : {dest_path.name}")
        return json.loads(dest_path.read_text(encoding="utf-8"))

    w, s, e, n = bbox
    bb = f"{s:.4f},{w:.4f},{n:.4f},{e:.4f}"
    ql = (
        f"[out:json][timeout:60];("
        f'way["landuse"="forest"]({bb});relation["landuse"="forest"]({bb});'
        f'way["natural"="wood"]({bb});relation["natural"="wood"]({bb});'
        f'way["boundary"="protected_area"]({bb});relation["boundary"="protected_area"]({bb});'
        f");out geom;"
    )
    payload = None
    headers = {"User-Agent": "GestionUrbaineFandriana/1.0"}
    for idx in range(6):
        ep = OVERPASS_ENDPOINTS[idx % len(OVERPASS_ENDPOINTS)]
        try:
            print(f"[DL] Overpass forêts -> {ep}")
            r = requests.post(ep, data={"data": ql}, headers=headers, timeout=60)
            r.raise_for_status()
            payload = r.json()
            break
        except Exception as exc:
            print(f"[WARN] Overpass tentative {idx + 1} échouée : {exc}")
            time.sleep(2 * (idx + 1))

    features: list[dict[str, Any]] = []
    if payload:
        for el in payload.get("elements", []):
            tags = el.get("tags", {})
            el_type = el.get("type")
            ring_coords: list[list[list[float]]] = []
            if el_type == "way":
                pts = [[pt["lon"], pt["lat"]] for pt in el.get("geometry", [])]
                if len(pts) >= 4:
                    if pts[0] != pts[-1]:
                        pts.append(pts[0])
                    ring_coords.append(pts)
            elif el_type == "relation":
                for m in el.get("members", []):
                    if m.get("type") == "way" and m.get("role", "") in ("outer", ""):
                        pts = [[pt["lon"], pt["lat"]] for pt in m.get("geometry", [])]
                        if len(pts) >= 4:
                            if pts[0] != pts[-1]:
                                pts.append(pts[0])
                            ring_coords.append(pts)
            if not ring_coords:
                continue

            if tags.get("boundary") == "protected_area":
                ftype = "aire_protegee"
            elif tags.get("landuse") == "forest":
                ftype = "foret_osm"
            else:
                ftype = "boisement_osm"

            geom_obj = (
                {"type": "Polygon", "coordinates": [ring_coords[0]]}
                if len(ring_coords) == 1
                else {"type": "MultiPolygon", "coordinates": [[rc] for rc in ring_coords]}
            )
            features.append(
                {
                    "type": "Feature",
                    "properties": {
                        "osm_id": f"{el_type}/{el.get('id')}",
                        "name": (tags.get("name") or "").strip(),
                        "forest_type": ftype,
                        "source": "OpenStreetMap",
                    },
                    "geometry": geom_obj,
                }
            )

    fc = {"type": "FeatureCollection", "features": features}
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
    print(f"[OK] Forêts OSM enregistrées : {len(features)} entités")
    return fc


def crop_worldcover_fandriana(bbox: tuple[float, float, float, float], dest_tif: Path) -> Path:
    """Extrait la fenêtre District Fandriana depuis ESA WorldCover 10 m via /vsicurl/."""
    if dest_tif.exists() and dest_tif.stat().st_size > 10_000:
        print(f"[OK] WorldCover 10m déjà en cache : {dest_tif.name}")
        return dest_tif

    w, s, e, n = bbox
    tmp = dest_tif.with_suffix(".tif.part")
    cmd = [
        "gdalwarp",
        "-of", "GTiff",
        "-te", str(w), str(s), str(e), str(n),
        "-t_srs", "EPSG:4326",
        "-co", "COMPRESS=LZW",
        "-overwrite",
        WORLDCOVER_COG_URL,
        str(tmp),
    ]
    print("[DL] Découpe ESA WorldCover 2021 10m sur l'emprise Fandriana...")
    subprocess.run(cmd, check=True)
    tmp.replace(dest_tif)
    print(f"[OK] WorldCover Fandriana : {dest_tif.stat().st_size / 1e6:.2f} Mo")
    return dest_tif


def extract_esa_forest_polygons(
    wc_tif: Path,
    communes_path: Path,
    min_pixels: int = 120,
) -> list[dict[str, Any]]:
    """Extrait et filtre (Sieve >= 1.2 ha) les polygones de couvert arboré (classe 10 ESA WorldCover)."""
    ds = gdal.Open(str(wc_tif))
    band = ds.GetRasterBand(1)
    arr = band.ReadAsArray()
    gt = ds.GetGeoTransform()
    srs = osr.SpatialReference()
    srs.ImportFromWkt(ds.GetProjection())

    mem_drv = gdal.GetDriverByName("MEM")
    mask_ds = mem_drv.Create("", ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte)
    mask_ds.SetGeoTransform(gt)
    mask_ds.SetProjection(ds.GetProjection())
    mask_band = mask_ds.GetRasterBand(1)
    mask_arr = (arr == 10).astype(np.uint8)
    mask_band.WriteArray(mask_arr)

    sieved_ds = mem_drv.Create("", ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte)
    sieved_ds.SetGeoTransform(gt)
    sieved_ds.SetProjection(ds.GetProjection())
    sieved_band = sieved_ds.GetRasterBand(1)
    gdal.SieveFilter(mask_band, None, sieved_band, min_pixels, 8)

    vec_drv = ogr.GetDriverByName("Memory")
    vec_ds = vec_drv.CreateDataSource("mem_forest")
    layer = vec_ds.CreateLayer("forest", srs=srs, geom_type=ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
    gdal.Polygonize(sieved_band, sieved_band, layer, 0)

    communes_fc = json.loads(communes_path.read_text(encoding="utf-8"))
    commune_geoms: list[tuple[str, ogr.Geometry]] = []
    district_union: ogr.Geometry | None = None
    for feat in communes_fc.get("features", []):
        cname = str(feat["properties"].get("NAME_4", "")).strip()
        cg = ogr.CreateGeometryFromJson(json.dumps(feat["geometry"]))
        if not cg.IsValid():
            cg = cg.MakeValid()
        commune_geoms.append((cname, cg))
        district_union = cg.Clone() if district_union is None else district_union.Union(cg)

    src_srs = osr.SpatialReference()
    src_srs.ImportFromEPSG(4326)
    utm_srs = osr.SpatialReference()
    utm_srs.ImportFromEPSG(32738)
    src_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    utm_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    to_utm = osr.CoordinateTransformation(src_srs, utm_srs)

    feats: list[dict[str, Any]] = []
    idx = 0
    for f in layer:
        if f.GetField("val") != 1:
            continue
        geom = f.GetGeometryRef()
        if geom is None or geom.IsEmpty():
            continue
        if not geom.IsValid():
            geom = geom.MakeValid()
        if district_union is not None:
            if not geom.Intersects(district_union):
                continue
            geom = geom.Intersection(district_union)
            if geom is None or geom.IsEmpty():
                continue

        simp = geom.SimplifyPreserveTopology(0.00018)
        if simp is None or simp.IsEmpty():
            continue
        if not simp.IsValid():
            simp = simp.MakeValid()

        gtype = simp.GetGeometryName()
        if gtype == "POLYGON":
            mp = ogr.Geometry(ogr.wkbMultiPolygon)
            mp.AddGeometry(simp)
            simp = mp
        elif gtype == "GEOMETRYCOLLECTION":
            mp = ogr.Geometry(ogr.wkbMultiPolygon)
            for k in range(simp.GetGeometryCount()):
                sub = simp.GetGeometryRef(k)
                if sub.GetGeometryName() in ("POLYGON", "MULTIPOLYGON"):
                    if sub.GetGeometryName() == "POLYGON":
                        mp.AddGeometry(sub)
                    else:
                        for j in range(sub.GetGeometryCount()):
                            mp.AddGeometry(sub.GetGeometryRef(j))
            simp = mp
        elif gtype != "MULTIPOLYGON":
            continue

        if simp.IsEmpty() or simp.GetGeometryCount() == 0:
            continue

        utm_g = simp.Clone()
        utm_g.Transform(to_utm)
        area_ha = round(utm_g.GetArea() / 10000.0, 2)
        if area_ha < 1.0:
            continue

        idx += 1
        feats.append(
            {
                "type": "Feature",
                "properties": {
                    "code": f"ESA-F-{idx:04d}",
                    "name": f"Massif arboré {idx:04d}",
                    "forest_type": "foret_dense_esa10m",
                    "source": "ESA WorldCover 10m (2021)",
                    "area_ha": area_ha,
                },
                "geometry": json.loads(simp.ExportToJson()),
            }
        )
    print(f"[OK] ESA WorldCover 10m vectorisé : {len(feats)} massifs (>= 1 ha), {sum(x['properties']['area_ha'] for x in feats):,.1f} ha total")
    return feats


def sync_forests_to_postgis_and_geojson(
    esa_features: list[dict[str, Any]],
    osm_fc: dict[str, Any],
    out_geojson: Path,
) -> None:
    """Charge toutes les entités forestières dans PostGIS `forest_zones` et exporte frontend/data/forests.geojson."""
    src_srs = osr.SpatialReference()
    src_srs.ImportFromEPSG(4326)
    utm_srs = osr.SpatialReference()
    utm_srs.ImportFromEPSG(32738)
    src_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    utm_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    to_utm = osr.CoordinateTransformation(src_srs, utm_srs)

    combined: list[dict[str, Any]] = list(esa_features)
    for idx, feat in enumerate(osm_fc.get("features", []), start=1):
        geom = ogr.CreateGeometryFromJson(json.dumps(feat["geometry"]))
        if geom is None or geom.IsEmpty():
            continue
        if not geom.IsValid():
            geom = geom.MakeValid()
        if geom.GetGeometryName() == "POLYGON":
            mp = ogr.Geometry(ogr.wkbMultiPolygon)
            mp.AddGeometry(geom)
            geom = mp
        elif geom.GetGeometryName() != "MULTIPOLYGON":
            continue
        utm_g = geom.Clone()
        utm_g.Transform(to_utm)
        area_ha = round(utm_g.GetArea() / 10000.0, 2)
        p = feat["properties"]
        combined.append(
            {
                "type": "Feature",
                "properties": {
                    "code": f"OSM-F-{idx:04d}",
                    "name": p.get("name") or f"Boisement OSM {idx:04d}",
                    "forest_type": p.get("forest_type", "boisement_osm"),
                    "source": "OpenStreetMap",
                    "area_ha": area_ha,
                },
                "geometry": json.loads(geom.ExportToJson()),
            }
        )

    out_geojson.write_text(json.dumps({"type": "FeatureCollection", "features": combined}, ensure_ascii=False), encoding="utf-8")
    print(f"[OK] Export GeoJSON : {out_geojson.name} ({out_geojson.stat().st_size / 1e6:.2f} Mo, {len(combined)} entités)")

    init_pool()
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT id FROM districts WHERE name = 'Fandriana' LIMIT 1")
        did = int(cur.fetchone()["id"])
        cur.execute("DELETE FROM forest_zones")
        for feat in combined:
            p = feat["properties"]
            geom_str = json.dumps(feat["geometry"])
            cur.execute(
                """
                WITH g AS (
                    SELECT ST_Multi(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))) AS geom
                ),
                pt AS (
                    SELECT geom, ST_PointOnSurface(geom) AS cpt FROM g
                )
                INSERT INTO forest_zones (
                    code, district_id, commune_id, fokontany_id, name, forest_type, source, area_ha, lon, lat, geom, geom_utm
                )
                SELECT
                    %s,
                    %s,
                    (SELECT c.id FROM communes c WHERE c.geom IS NOT NULL AND ST_Intersects(c.geom, pt.cpt) LIMIT 1),
                    (SELECT f.id FROM fokontany f WHERE f.is_official = TRUE AND f.geom IS NOT NULL AND ST_Intersects(f.geom, pt.cpt) LIMIT 1),
                    %s, %s, %s, %s,
                    ST_X(pt.cpt), ST_Y(pt.cpt),
                    pt.geom,
                    ST_Multi(ST_Transform(pt.geom, 32738))
                FROM pt
                """,
                (
                    geom_str,
                    p["code"],
                    did,
                    p["name"],
                    p["forest_type"],
                    p["source"],
                    float(p["area_ha"]),
                ),
            )
    print(f"[OK] {len(combined)} zones forestières insérées dans PostGIS `forest_zones`.")


def main() -> None:
    ensure_dirs()
    osm_fc = fetch_osm_forests(DISTRICT_BBOX_WGS84, RAW_DIR / "osm" / "district_forests.geojson")
    wc_tif = crop_worldcover_fandriana(DISTRICT_BBOX_WGS84, RAW_DIR / "worldcover_fandriana_10m.tif")
    esa_feats = extract_esa_forest_polygons(wc_tif, FRONTEND_DATA_DIR / "communes.geojson", min_pixels=120)
    sync_forests_to_postgis_and_geojson(esa_feats, osm_fc, FRONTEND_DATA_DIR / "forests.geojson")


if __name__ == "__main__":
    main()
