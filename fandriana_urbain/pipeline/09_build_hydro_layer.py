"""Extraction hydrographie complète District Fandriana :
1. Tous les cours d'eau OSM (river, stream, canal, drain, ditch, weir, dam) + lacs/retenues OSM (natural=water)
2. Tous les plans d'eau et larges fleuves ESA WorldCover 10m (classe 80) et zones humides (classe 90)
3. Réseau d'écoulement (talwegs majeurs) dérivé du MNT Copernicus (fandriana_dem_30m.tif) pour les communes rurales sous-cartographiées.
"""

from __future__ import annotations

import heapq
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import requests
from osgeo import gdal, ogr, osr
from scipy.ndimage import gaussian_filter

gdal.UseExceptions()

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "pipeline"))
sys.path.insert(0, str(PROJECT_DIR / "backend"))

from config import DISTRICT_BBOX_WGS84, FRONTEND_DATA_DIR, PROCESSED_DIR, RAW_DIR, ensure_dirs  # noqa: E402
from db_pool import get_cursor, init_pool  # noqa: E402

OVERPASS_ENDPOINTS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)


def fetch_osm_full_hydro(bbox: tuple[float, float, float, float], dest_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Télécharge TOUTE l'hydrographie OSM (cours d'eau linéaires + plans d'eau/lacs polygonaux)."""
    cache_file = dest_dir / "district_hydro_full.json"
    if cache_file.exists() and cache_file.stat().st_size > 1000:
        payload = json.loads(cache_file.read_text(encoding="utf-8"))
        print(f"[OK] Hydrographie OSM complète en cache ({len(payload.get('elements', []))} éléments)")
    else:
        w, s, e, n = bbox
        bb = f"{s:.4f},{w:.4f},{n:.4f},{e:.4f}"
        ql = (
            f"[out:json][timeout:60];("
            f'way["waterway"]({bb});'
            f'way["natural"="water"]({bb});relation["natural"="water"]({bb});'
            f'way["landuse"="reservoir"]({bb});'
            f");out geom;"
        )
        payload = None
        headers = {"User-Agent": "GestionUrbaineFandriana/1.0"}
        for idx in range(6):
            ep = OVERPASS_ENDPOINTS[idx % len(OVERPASS_ENDPOINTS)]
            try:
                print(f"[DL] Overpass hydrographie complète -> {ep}")
                r = requests.post(ep, data={"data": ql}, headers=headers, timeout=60)
                r.raise_for_status()
                payload = r.json()
                break
            except Exception as exc:
                print(f"[WARN] Tentative {idx + 1} échouée : {exc}")
                time.sleep(2 * (idx + 1))
        if payload is None:
            raise RuntimeError("Impossible de télécharger l'hydrographie OSM.")
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    lines: list[dict[str, Any]] = []
    polygons: list[dict[str, Any]] = []
    for el in payload.get("elements", []):
        tags = el.get("tags", {})
        el_type = el.get("type")
        name = (tags.get("name") or "").strip()

        is_water_poly = (
            tags.get("natural") == "water"
            or tags.get("landuse") == "reservoir"
            or tags.get("waterway") == "riverbank"
        )
        if is_water_poly:
            rings: list[list[list[float]]] = []
            if el_type == "way":
                pts = [[pt["lon"], pt["lat"]] for pt in el.get("geometry", [])]
                if len(pts) >= 4:
                    if pts[0] != pts[-1]:
                        pts.append(pts[0])
                    rings.append(pts)
            elif el_type == "relation":
                for m in el.get("members", []):
                    if m.get("type") == "way" and m.get("role", "") in ("outer", ""):
                        pts = [[pt["lon"], pt["lat"]] for pt in m.get("geometry", [])]
                        if len(pts) >= 4:
                            if pts[0] != pts[-1]:
                                pts.append(pts[0])
                            rings.append(pts)
            if rings:
                wtype = "retenue_eau" if (tags.get("landuse") == "reservoir" or tags.get("water") == "reservoir") else "lac_osm"
                geom_obj = (
                    {"type": "Polygon", "coordinates": [rings[0]]}
                    if len(rings) == 1
                    else {"type": "MultiPolygon", "coordinates": [[rc] for rc in rings]}
                )
                polygons.append(
                    {
                        "type": "Feature",
                        "properties": {
                            "osm_id": f"{el_type}/{el.get('id')}",
                            "name": name,
                            "water_type": wtype,
                            "source": "OpenStreetMap",
                        },
                        "geometry": geom_obj,
                    }
                )
            continue

        ww = (tags.get("waterway") or "").strip()
        if ww and el_type == "way":
            coords = [[pt["lon"], pt["lat"]] for pt in el.get("geometry", [])]
            if len(coords) >= 2:
                lines.append(
                    {
                        "type": "Feature",
                        "properties": {
                            "osm_id": f"way/{el.get('id')}",
                            "name": name,
                            "waterway": ww,
                            "source": "OpenStreetMap",
                        },
                        "geometry": {"type": "LineString", "coordinates": coords},
                    }
                )

    print(f"[OK] OSM hydro : {len(lines)} tracés linéaires, {len(polygons)} plans d'eau/lacs")
    return lines, polygons


def extract_esa_water_polygons(
    wc_tif: Path, district_union: ogr.Geometry | None, to_utm: osr.CoordinateTransformation
) -> list[dict[str, Any]]:
    """Vectorise les plans d'eau permanents (classe 80) et zones humides (classe 90) ESA WorldCover 10m."""
    ds = gdal.Open(str(wc_tif))
    arr = ds.GetRasterBand(1).ReadAsArray()
    gt = ds.GetGeoTransform()
    srs = osr.SpatialReference()
    srs.ImportFromWkt(ds.GetProjection())
    mem_drv = gdal.GetDriverByName("MEM")
    vec_drv = ogr.GetDriverByName("MEM")

    feats: list[dict[str, Any]] = []
    specs = (
        (80, "fleuve_esa10m", "Plan d'eau / Fleuve (ESA 10m)", 5, 0.05),
        (90, "zone_humide", "Zone humide / Bas-fond (ESA 10m)", 20, 0.25),
    )
    counter = 0
    for cls_val, wtype, default_lbl, sieve_px, min_ha in specs:
        mask_ds = mem_drv.Create("", ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte)
        mask_ds.SetGeoTransform(gt)
        mask_ds.SetProjection(ds.GetProjection())
        mb = mask_ds.GetRasterBand(1)
        mb.WriteArray((arr == cls_val).astype(np.uint8))

        sieved_ds = mem_drv.Create("", ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte)
        sieved_ds.SetGeoTransform(gt)
        sieved_ds.SetProjection(ds.GetProjection())
        sb = sieved_ds.GetRasterBand(1)
        gdal.SieveFilter(mb, None, sb, sieve_px, 8)

        vec_ds = vec_drv.CreateDataSource("mem_w")
        layer = vec_ds.CreateLayer("w", srs=srs, geom_type=ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
        gdal.Polygonize(sb, sb, layer, 0)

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
            simp = geom.SimplifyPreserveTopology(0.00008)
            if simp is None or simp.IsEmpty():
                continue
            if not simp.IsValid():
                simp = simp.MakeValid()
            if simp.GetGeometryName() == "POLYGON":
                mp = ogr.Geometry(ogr.wkbMultiPolygon)
                mp.AddGeometry(simp)
                simp = mp
            elif simp.GetGeometryName() != "MULTIPOLYGON":
                continue
            utm_g = simp.Clone()
            utm_g.Transform(to_utm)
            area_ha = round(utm_g.GetArea() / 10000.0, 2)
            if area_ha < min_ha:
                continue
            counter += 1
            feats.append(
                {
                    "type": "Feature",
                    "properties": {
                        "code": f"ESA-W-{counter:04d}",
                        "name": f"{default_lbl} #{counter:03d}",
                        "water_type": wtype,
                        "source": "ESA WorldCover 10m (2021)",
                        "area_ha": area_ha,
                    },
                    "geometry": json.loads(simp.ExportToJson()),
                }
            )
    print(f"[OK] ESA eau permanente + zones humides : {len(feats)} polygones ({sum(x['properties']['area_ha'] for x in feats):.1f} ha)")
    return feats


def extract_dem_talwegs(dem_path: Path, district_union: ogr.Geometry | None, osm_lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dérive les talwegs principaux depuis le MNT Copernicus (~120 m) hors proximité immédiate OSM."""
    mem_ds = gdal.Warp(
        "",
        str(dem_path),
        format="MEM",
        xRes=0.0011,
        yRes=0.0011,
        resampleAlg="average",
        dstSRS="EPSG:4326",
    )
    elev = mem_ds.GetRasterBand(1).ReadAsArray().astype(np.float64)
    gt = mem_ds.GetGeoTransform()
    rows, cols = elev.shape
    elev = gaussian_filter(np.where(np.isfinite(elev) & (elev > -100), elev, 1500.0), sigma=0.7)

    # Priority-Flood (Barnes 2014) : remplissage minimal des cuvettes MNT
    filled = elev.copy()
    visited = np.zeros((rows, cols), dtype=bool)
    pq: list[tuple[float, int, int]] = []
    for r in range(rows):
        for c in (0, cols - 1):
            visited[r, c] = True
            heapq.heappush(pq, (float(filled[r, c]), r, c))
    for c in range(1, cols - 1):
        for r in (0, rows - 1):
            visited[r, c] = True
            heapq.heappush(pq, (float(filled[r, c]), r, c))

    nbrs = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
    order_cells: list[tuple[int, int]] = []
    eps = 1e-4
    while pq:
        z, r, c = heapq.heappop(pq)
        order_cells.append((r, c))
        for dr, dc in nbrs:
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols and not visited[nr, nc]:
                visited[nr, nc] = True
                nz = float(filled[nr, nc])
                if nz <= z:
                    nz = z + eps
                    filled[nr, nc] = nz
                heapq.heappush(pq, (nz, nr, nc))

    # Direction D8 + accumulation de flux en ordre décroissant d'altitude
    acc = np.ones((rows, cols), dtype=np.int32)
    next_r = np.full((rows, cols), -1, dtype=np.int16)
    next_c = np.full((rows, cols), -1, dtype=np.int16)
    inv_sqrt2 = 1.0 / np.sqrt(2.0)

    for r in range(1, rows - 1):
        for c in range(1, cols - 1):
            z0 = filled[r, c]
            best_drop = 0.0
            br, bc = -1, -1
            for dr, dc in nbrs:
                w = inv_sqrt2 if (dr != 0 and dc != 0) else 1.0
                drop = (z0 - filled[r + dr, c + dc]) * w
                if drop > best_drop:
                    best_drop = drop
                    br, bc = r + dr, c + dc
            if br >= 0:
                next_r[r, c] = br
                next_c[r, c] = bc

    for r, c in reversed(order_cells):
        nr, nc = int(next_r[r, c]), int(next_c[r, c])
        if nr >= 0:
            acc[nr, nc] += acc[r, c]

    # Seuil : >= 220 cellules (~3.2 km2 de bassin versant) -> talwegs structurants
    thresh = 220
    streams = acc >= thresh

    # Tracer les tronçons continus de talwegs sans redondance proche (< 0.0014° ~150m) des tracés OSM existants
    osm_buf = None
    if osm_lines:
        coll = ogr.Geometry(ogr.wkbMultiLineString)
        for lf in osm_lines:
            g = ogr.CreateGeometryFromJson(json.dumps(lf["geometry"]))
            if g:
                coll.AddGeometry(g)
        osm_buf = coll.Buffer(0.0014)

    def px_to_lonlat(rr: int, cc: int) -> list[float]:
        return [round(gt[0] + (cc + 0.5) * gt[1], 6), round(gt[3] + (rr + 0.5) * gt[5], 6)]

    used_seg: set[tuple[int, int]] = set()
    talwegs: list[dict[str, Any]] = []
    ys, xs = np.where(streams)
    # Partir des têtes de bassin (ordre croissant d'accumulation)
    head_order = np.argsort(acc[ys, xs])
    for idx in head_order:
        r, c = int(ys[idx]), int(xs[idx])
        if (r, c) in used_seg:
            continue
        pts = [px_to_lonlat(r, c)]
        cur_r, cur_c = r, c
        while True:
            used_seg.add((cur_r, cur_c))
            nr, nc = int(next_r[cur_r, cur_c]), int(next_c[cur_r, cur_c])
            if nr < 0 or not streams[nr, nc]:
                break
            pts.append(px_to_lonlat(nr, nc))
            if (nr, nc) in used_seg:
                break
            cur_r, cur_c = nr, nc
            if len(pts) > 80:
                break
        if len(pts) < 4:
            continue
        line = ogr.Geometry(ogr.wkbLineString)
        for lon, lat in pts:
            line.AddPoint(lon, lat)
        if district_union is not None and not line.Intersects(district_union):
            continue
        if osm_buf is not None and line.Within(osm_buf):
            continue
        simp = line.SimplifyPreserveTopology(0.00025)
        if simp is None or simp.GetPointCount() < 2:
            continue
        talwegs.append(
            {
                "type": "Feature",
                "properties": {
                    "osm_id": f"mnt/{len(talwegs) + 1}",
                    "name": "",
                    "waterway": "talweg_mnt",
                    "source": "Copernicus DEM 30m",
                },
                "geometry": json.loads(simp.ExportToJson()),
            }
        )

    print(f"[OK] Talwegs MNT extraits : {len(talwegs)} tronçons (hors tracés OSM existants)")
    return talwegs


def sync_to_postgis_and_geojson(
    osm_lines: list[dict[str, Any]],
    talweg_lines: list[dict[str, Any]],
    osm_polys: list[dict[str, Any]],
    esa_polys: list[dict[str, Any]],
    to_utm: osr.CoordinateTransformation,
) -> None:
    all_lines = osm_lines + talweg_lines
    (FRONTEND_DATA_DIR / "waterways.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": all_lines}, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"[OK] waterways.geojson mis à jour : {len(all_lines)} lignes ({len(osm_lines)} OSM + {len(talweg_lines)} MNT)")

    all_polys: list[dict[str, Any]] = list(esa_polys)
    for idx, feat in enumerate(osm_polys, start=1):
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
        all_polys.append(
            {
                "type": "Feature",
                "properties": {
                    "code": f"OSM-W-{idx:04d}",
                    "name": p.get("name") or f"Plan d'eau OSM #{idx:03d}",
                    "water_type": p.get("water_type", "lac_osm"),
                    "source": "OpenStreetMap",
                    "area_ha": area_ha,
                },
                "geometry": json.loads(geom.ExportToJson()),
            }
        )

    (FRONTEND_DATA_DIR / "water_bodies.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": all_polys}, ensure_ascii=False),
        encoding="utf-8",
    )

    init_pool()
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT id FROM districts WHERE name = 'Fandriana' LIMIT 1")
        did = int(cur.fetchone()["id"])
        cur.execute("DELETE FROM water_bodies")
        for feat in all_polys:
            p = feat["properties"]
            cur.execute(
                """
                WITH g AS (
                    SELECT ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)), 3)) AS geom
                ),
                pt AS (
                    SELECT geom, ST_PointOnSurface(geom) AS cpt FROM g WHERE NOT ST_IsEmpty(geom)
                )
                INSERT INTO water_bodies (
                    code, district_id, commune_id, fokontany_id, name, water_type, source, area_ha, lon, lat, geom, geom_utm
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
                    json.dumps(feat["geometry"]),
                    p["code"],
                    did,
                    p["name"],
                    p["water_type"],
                    p["source"],
                    float(p["area_ha"]),
                ),
            )
    print(f"[OK] {len(all_polys)} lacs / plans d'eau insérés dans PostGIS `water_bodies`.")


def main() -> None:
    ensure_dirs()
    communes_fc = json.loads((FRONTEND_DATA_DIR / "communes.geojson").read_text(encoding="utf-8"))
    district_union: ogr.Geometry | None = None
    for cf in communes_fc.get("features", []):
        cg = ogr.CreateGeometryFromJson(json.dumps(cf["geometry"]))
        if not cg.IsValid():
            cg = cg.MakeValid()
        district_union = cg.Clone() if district_union is None else district_union.Union(cg)

    src_srs = osr.SpatialReference()
    src_srs.ImportFromEPSG(4326)
    utm_srs = osr.SpatialReference()
    utm_srs.ImportFromEPSG(32738)
    src_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    utm_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    to_utm = osr.CoordinateTransformation(src_srs, utm_srs)

    osm_lines, osm_polys = fetch_osm_full_hydro(DISTRICT_BBOX_WGS84, RAW_DIR / "osm")
    esa_polys = extract_esa_water_polygons(RAW_DIR / "worldcover_fandriana_10m.tif", district_union, to_utm)
    talwegs = extract_dem_talwegs(PROCESSED_DIR / "fandriana_dem_30m.tif", district_union, osm_lines)
    sync_to_postgis_and_geojson(osm_lines, talwegs, osm_polys, esa_polys, to_utm)


if __name__ == "__main__":
    main()
