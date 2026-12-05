"""Étape 4 : Export strict sur la région d'Ihorombe pour le visualiseur Web 3D/2D 100 % local.

Génère uniquement les données à l'intérieur du polygone d'Ihorombe :
- Couches GeoJSON WGS84 découpées strictement sur Ihorombe
- Tuiles raster XYZ du relief hypsométrique + ombrage (fond transparent hors région)
- Tuiles 3D Terrarium locales issues du MNT Copernicus (relief 3D 100 % hors ligne)
- Étiquettes toponymiques (districts, localités d'Ihorombe, grands reliefs)
"""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr
from PIL import Image

from config import CRS_WGS84, PROCESSED_DIR, WEB_DATA_DIR, ensure_directories

gdal.UseExceptions()
ogr.UseExceptions()

HYPSO_STOPS = [
    (150.0, (0.34, 0.54, 0.35)),
    (400.0, (0.50, 0.67, 0.42)),
    (650.0, (0.76, 0.78, 0.50)),
    (900.0, (0.90, 0.78, 0.52)),
    (1200.0, (0.82, 0.58, 0.36)),
    (1550.0, (0.66, 0.39, 0.28)),
    (1950.0, (0.58, 0.44, 0.42)),
    (2400.0, (0.91, 0.89, 0.87)),
]


def get_ihorombe_geom_utm(gpkg_path: Path) -> ogr.Geometry:
    """Retourne la géométrie de la région d'Ihorombe (EPSG:32738)."""
    ds = ogr.Open(str(gpkg_path))
    layer = ds.GetLayerByName("ihorombe_region")
    feat = layer.GetNextFeature()
    geom = feat.GetGeometryRef().Clone()
    if not geom.IsValid():
        geom = geom.MakeValid()
    ds = None
    return geom


def clip_layer_to_geojson(
    gpkg_path: Path,
    layer_name: str,
    out_path: Path,
    region_geom: ogr.Geometry,
    where_clause: str | None = None,
    simplify_tol_m: float | None = None,
) -> int:
    """Découpe une couche du GeoPackage sur le polygone Ihorombe et l'exporte en GeoJSON WGS84."""
    if out_path.exists():
        out_path.unlink()

    ds = ogr.Open(str(gpkg_path))
    src_layer = ds.GetLayerByName(layer_name)
    if src_layer is None:
        ds = None
        out_path.write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
        return 0

    if where_clause:
        src_layer.SetAttributeFilter(where_clause)

    utm_srs = osr.SpatialReference()
    utm_srs.ImportFromEPSG(32738)
    wgs_srs = osr.SpatialReference()
    wgs_srs.ImportFromEPSG(4326)
    utm_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    wgs_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tx = osr.CoordinateTransformation(utm_srs, wgs_srs)

    mem_drv = ogr.GetDriverByName("MEM")
    mem_ds = mem_drv.CreateDataSource("clipped")
    out_layer = mem_ds.CreateLayer(layer_name, wgs_srs, src_layer.GetGeomType())

    src_defn = src_layer.GetLayerDefn()
    for i in range(src_defn.GetFieldCount()):
        out_layer.CreateField(src_defn.GetFieldDefn(i))

    count = 0
    for feat in src_layer:
        geom = feat.GetGeometryRef()
        if geom is None or not geom.Intersects(region_geom):
            continue
        clipped = geom.Intersection(region_geom)
        if clipped is None or clipped.IsEmpty():
            continue
        if simplify_tol_m and clipped.GetGeometryType() in (
            ogr.wkbLineString,
            ogr.wkbMultiLineString,
            ogr.wkbPolygon,
            ogr.wkbMultiPolygon,
        ):
            clipped = clipped.SimplifyPreserveTopology(simplify_tol_m)
        clipped.Transform(tx)

        out_feat = ogr.Feature(out_layer.GetLayerDefn())
        for i in range(src_defn.GetFieldCount()):
            out_feat.SetField(i, feat.GetField(i))
        out_feat.SetGeometry(clipped)
        out_layer.CreateFeature(out_feat)
        count += 1

    gdal.VectorTranslate(
        str(out_path),
        mem_ds,
        format="GeoJSON",
        layerCreationOptions=["COORDINATE_PRECISION=5"],
    )
    mem_ds = None
    ds = None
    return count


def export_geojson_layers(gpkg_path: Path, region_geom: ogr.Geometry) -> None:
    """Exporte uniquement les couches découpées sur Ihorombe en GeoJSON WGS84."""
    # Couches de limites directement depuis le GPKG
    for layer_name, out_name in (
        ("ihorombe_region", "ihorombe_region.geojson"),
        ("ihorombe_districts", "ihorombe_districts.geojson"),
    ):
        out_path = WEB_DATA_DIR / out_name
        if out_path.exists():
            out_path.unlink()
        gdal.VectorTranslate(
            str(out_path),
            str(gpkg_path),
            format="GeoJSON",
            layers=[layer_name],
            dstSRS=CRS_WGS84,
            simplifyTolerance=0.0004,
            layerCreationOptions=["COORDINATE_PRECISION=5"],
        )
        print(f"[WEB] Export GeoJSON -> {out_name}")

    # Couches thématiques découpées strictement au polygone Ihorombe
    clip_specs = [
        ("contours", "contours.geojson", "CAST(elev_m AS INTEGER) % 200 = 0", 110.0),
        ("roads", "roads.geojson", None, 35.0),
        ("waterways", "waterways.geojson", "fclass IN ('river', 'canal')", 45.0),
        ("places", "places.geojson", None, None),
        ("peaks", "peaks.geojson", None, None),
    ]
    for layer_name, out_name, where_clause, tol_m in clip_specs:
        n = clip_layer_to_geojson(
            gpkg_path,
            layer_name,
            WEB_DATA_DIR / out_name,
            region_geom,
            where_clause=where_clause,
            simplify_tol_m=tol_m,
        )
        print(f"[WEB] Export GeoJSON strict Ihorombe -> {out_name} ({n} entités)")


def export_labels_json(gpkg_path: Path, region_geom: ogr.Geometry) -> None:
    """Exporte uniquement les étiquettes situées à l'intérieur d'Ihorombe."""
    ds = ogr.Open(str(gpkg_path))
    utm_srs = osr.SpatialReference()
    utm_srs.ImportFromEPSG(32738)
    wgs_srs = osr.SpatialReference()
    wgs_srs.ImportFromEPSG(4326)
    utm_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    wgs_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tx = osr.CoordinateTransformation(utm_srs, wgs_srs)

    labels = {
        "districts": [],
        "places": [],
        "landmarks": [
            {"name": "Plateau de l'Horombe", "lon": 45.78, "lat": -22.52, "kind": "relief"},
            {"name": "Massif de l'Isalo", "lon": 45.28, "lat": -22.42, "kind": "relief"},
            {"name": "Andringitra / Pic Boby (2 615 m)", "lon": 46.885, "lat": -22.21, "kind": "peak"},
        ],
    }

    dist_layer = ds.GetLayerByName("ihorombe_districts")
    for feat in dist_layer:
        name = str(feat.GetField("NAME_3") or "")
        pt = feat.GetGeometryRef().PointOnSurface()
        lon, lat, _ = tx.TransformPoint(pt.GetX(), pt.GetY())
        prefix = "District d'" if name[:1].upper() in "AEIOUY" else "District de "
        labels["districts"].append(
            {"name": f"{prefix}{name}", "lon": round(lon, 5), "lat": round(lat, 5)}
        )

    places_layer = ds.GetLayerByName("places")
    if places_layer is not None:
        seen = set()
        for feat in places_layer:
            geom = feat.GetGeometryRef()
            if geom is None or not region_geom.Contains(geom):
                continue
            name = str(feat.GetField("name") or "").strip()
            fclass = str(feat.GetField("fclass") or "")
            if not name or fclass not in ("city", "town"):
                continue
            key = name.lower()
            if key in seen:
                continue
            seen.add(key)
            lon, lat, _ = tx.TransformPoint(geom.GetX(), geom.GetY())
            labels["places"].append(
                {
                    "name": name,
                    "fclass": fclass,
                    "is_chef_lieu": key in ("ihosy", "ivohibe", "iakora"),
                    "lon": round(lon, 5),
                    "lat": round(lat, 5),
                }
            )

    ds = None
    (WEB_DATA_DIR / "labels.json").write_text(
        json.dumps(labels, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("[WEB] Étiquettes strictes exportées -> labels.json")


def encode_terrarium_rgb(elev: np.ndarray) -> np.ndarray:
    """Encode une matrice d'altitudes (m) au format RGB Terrarium pour MapLibre 3D local."""
    v = np.clip(elev + 32768.0, 0.0, 65535.996)
    r = np.floor(v / 256.0).astype(np.uint8)
    g = np.floor(v % 256.0).astype(np.uint8)
    b = np.floor((v - np.floor(v)) * 256.0).astype(np.uint8)
    return np.stack([r, g, b], axis=-1)


def slice_xyz_tiles(src_tif: Path, out_dir: Path, bands: int, max_zoom: int, is_rgba: bool) -> int:
    """Découpe un GeoTIFF EPSG:3857 en tuiles XYZ 256x256."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    src_ds = gdal.Open(str(src_tif))
    gt = src_ds.GetGeoTransform()
    w, h = src_ds.RasterXSize, src_ds.RasterYSize
    xmin = gt[0]
    ymax = gt[3]
    xmax = xmin + w * gt[1]
    ymin = ymax + h * gt[5]

    origin = 20037508.342789244
    world_m = 2.0 * origin
    tile_count = 0

    for z in range(6, max_zoom + 1):
        n = 1 << z
        tile_m = world_m / n
        x_start = max(0, int(math.floor((xmin + origin) / tile_m)))
        x_end = min(n - 1, int(math.floor((xmax + origin) / tile_m)))
        y_start = max(0, int(math.floor((origin - ymax) / tile_m)))
        y_end = min(n - 1, int(math.floor((origin - ymin) / tile_m)))

        for tx in range(x_start, x_end + 1):
            tx_min = -origin + tx * tile_m
            tx_max = tx_min + tile_m
            tile_x_dir = out_dir / str(z) / str(tx)
            tile_x_dir.mkdir(parents=True, exist_ok=True)
            for ty in range(y_start, y_end + 1):
                ty_max = origin - ty * tile_m
                ty_min = ty_max - tile_m
                mem_tile = gdal.Warp(
                    "",
                    src_ds,
                    format="MEM",
                    outputBounds=(tx_min, ty_min, tx_max, ty_max),
                    width=256,
                    height=256,
                    resampleAlg="bilinear",
                )
                arr = np.stack(
                    [mem_tile.GetRasterBand(i + 1).ReadAsArray() for i in range(bands)],
                    axis=-1,
                )
                mem_tile = None
                if is_rgba:
                    if np.any(arr[:, :, 3] > 0):
                        Image.fromarray(arr, mode="RGBA").save(
                            tile_x_dir / f"{ty}.png", optimize=True
                        )
                        tile_count += 1
                else:
                    Image.fromarray(arr, mode="RGB").save(
                        tile_x_dir / f"{ty}.png", optimize=True
                    )
                    tile_count += 1

    src_ds = None
    return tile_count


def export_web_relief_and_dem_tiles(gpkg_path: Path) -> None:
    """Génère les tuiles relief hypsométrique et les tuiles MNT 3D locales (strictement Ihorombe)."""
    dem_strict = PROCESSED_DIR / "ihorombe_dem_strict.tif"
    hs_utm = PROCESSED_DIR / "ihorombe_hillshade.tif"

    dem_3857 = PROCESSED_DIR / "_tmp_dem_3857.tif"
    hs_3857 = PROCESSED_DIR / "_tmp_hs_3857.tif"
    rgba_3857 = PROCESSED_DIR / "_tmp_relief_rgba_3857.tif"
    terr_3857 = PROCESSED_DIR / "_tmp_terrarium_3857.tif"

    print("[WEB] Préparation du raster strict Ihorombe en EPSG:3857...")
    gdal.Warp(
        str(dem_3857),
        str(dem_strict),
        format="GTiff",
        dstSRS="EPSG:3857",
        xRes=90.0,
        yRes=90.0,
        resampleAlg="bilinear",
        dstNodata=-9999.0,
    )
    dem_ds = gdal.Open(str(dem_3857))
    gt = dem_ds.GetGeoTransform()
    w, h = dem_ds.RasterXSize, dem_ds.RasterYSize
    xmin = gt[0]
    ymax = gt[3]
    xmax = xmin + w * gt[1]
    ymin = ymax + h * gt[5]

    gdal.Warp(
        str(hs_3857),
        str(hs_utm),
        format="GTiff",
        dstSRS="EPSG:3857",
        outputBounds=(xmin, ymin, xmax, ymax),
        width=w,
        height=h,
        resampleAlg="bilinear",
    )
    hs_ds = gdal.Open(str(hs_3857))

    # Masque strict de la région d'Ihorombe
    mem_drv = gdal.GetDriverByName("MEM")
    mask_ds = mem_drv.Create("", w, h, 1, gdal.GDT_Byte)
    mask_ds.SetGeoTransform(gt)
    mask_ds.SetProjection(dem_ds.GetProjection())
    reg_3857 = gdal.VectorTranslate(
        "",
        str(gpkg_path),
        format="MEM",
        layers=["ihorombe_region"],
        dstSRS="EPSG:3857",
    )
    gdal.RasterizeLayer(mask_ds, [1], reg_3857.GetLayer(0), burn_values=[1])
    inside = mask_ds.GetRasterBand(1).ReadAsArray() > 0

    dem_arr = dem_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    hs_arr = hs_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    proj_wkt = dem_ds.GetProjection()

    dem_ds = None
    hs_ds = None
    mask_ds = None
    reg_3857 = None

    stops_z = np.array([s[0] for s in HYPSO_STOPS], dtype=np.float32)
    stops_rgb = np.array([s[1] for s in HYPSO_STOPS], dtype=np.float32)
    valid = inside & (dem_arr > -9000.0)
    z_clipped = np.clip(np.where(valid, dem_arr, stops_z[0]), stops_z[0], stops_z[-1])

    rgb = np.zeros((h, w, 3), dtype=np.float32)
    for c in range(3):
        rgb[:, :, c] = np.interp(z_clipped, stops_z, stops_rgb[:, c])

    hs_norm = np.clip(hs_arr / 255.0, 0.0, 1.0)
    shaded = np.clip(rgb * (0.40 + 0.68 * hs_norm)[:, :, None], 0.0, 1.0)
    highlight = np.clip((hs_norm - 0.72) * 0.45, 0.0, 0.14)
    shaded = np.clip(shaded + highlight[:, :, None], 0.0, 1.0)

    # Transparence complète hors d'Ihorombe (seule la région d'Ihorombe est affichée)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, :3] = (shaded * 255).astype(np.uint8)
    rgba[:, :, 3] = np.where(valid, 255, 0)

    gtiff_drv = gdal.GetDriverByName("GTiff")
    out_ds = gtiff_drv.Create(
        str(rgba_3857), w, h, 4, gdal.GDT_Byte, options=["COMPRESS=LZW", "TILED=YES"]
    )
    out_ds.SetGeoTransform(gt)
    out_ds.SetProjection(proj_wkt)
    for band_idx in range(4):
        out_ds.GetRasterBand(band_idx + 1).WriteArray(rgba[:, :, band_idx])
    out_ds = None

    # Encodage Terrarium RGB local pour la 3D 100 % hors ligne
    elev_for_3d = np.where(valid, dem_arr, 150.0)
    terr_rgb = encode_terrarium_rgb(elev_for_3d)
    terr_ds = gtiff_drv.Create(
        str(terr_3857), w, h, 3, gdal.GDT_Byte, options=["COMPRESS=LZW", "TILED=YES"]
    )
    terr_ds.SetGeoTransform(gt)
    terr_ds.SetProjection(proj_wkt)
    for band_idx in range(3):
        terr_ds.GetRasterBand(band_idx + 1).WriteArray(terr_rgb[:, :, band_idx])
    terr_ds = None

    n_relief = slice_xyz_tiles(rgba_3857, WEB_DATA_DIR / "tiles", bands=4, max_zoom=10, is_rgba=True)
    n_dem = slice_xyz_tiles(terr_3857, WEB_DATA_DIR / "dem_tiles", bands=3, max_zoom=10, is_rgba=False)
    print(f"[WEB] {n_relief} tuiles relief + {n_dem} tuiles MNT 3D locales générées.")

    for tmp in (dem_3857, hs_3857, rgba_3857, terr_3857):
        tmp.unlink(missing_ok=True)
    shutil.copy2(PROCESSED_DIR / "stats.json", WEB_DATA_DIR / "stats.json")


def main() -> None:
    ensure_directories()
    gpkg_path = PROCESSED_DIR / "ihorombe_relief.gpkg"
    region_geom = get_ihorombe_geom_utm(gpkg_path)
    export_geojson_layers(gpkg_path, region_geom)
    export_labels_json(gpkg_path, region_geom)
    export_web_relief_and_dem_tiles(gpkg_path)


if __name__ == "__main__":
    main()
