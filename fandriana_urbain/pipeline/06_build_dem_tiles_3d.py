"""Génère les tuiles MNT 3D locales continues (sans couture ni 404, zooms 10..13) depuis fandriana_dem_30m.tif."""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import numpy as np
from osgeo import gdal, osr
from PIL import Image

gdal.UseExceptions()
osr.UseExceptions()

PROJECT_DIR = Path(__file__).resolve().parent.parent
DEM_30M = PROJECT_DIR / "data" / "processed" / "fandriana_dem_30m.tif"
OUT_DIR = PROJECT_DIR / "frontend" / "data" / "dem_tiles"
PAD_BOUNDS_WGS84 = (47.05, -20.68, 47.85, -19.92)


def encode_terrarium_rgb(elev: np.ndarray) -> np.ndarray:
    """Encode une matrice Float32 d'altitudes (m) en RGB Terrarium après rééchantillonnage."""
    v = np.clip(elev.astype(np.float64) + 32768.0, 0.0, 65535.996)
    r = np.floor(v / 256.0).astype(np.uint8)
    g = np.floor(v % 256.0).astype(np.uint8)
    b = np.floor((v - np.floor(v)) * 256.0).astype(np.uint8)
    return np.stack([r, g, b], axis=-1)


def _wgs84_bounds_to_3857(w: float, s: float, e: float, n: float) -> tuple[float, float, float, float]:
    src = osr.SpatialReference()
    src.ImportFromEPSG(4326)
    src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    dst = osr.SpatialReference()
    dst.ImportFromEPSG(3857)
    dst.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tx = osr.CoordinateTransformation(src, dst)
    x0, y0, _ = tx.TransformPoint(w, s)
    x1, y1, _ = tx.TransformPoint(e, n)
    return (x0, y0, x1, y1)


def build_dem_tiles(min_zoom: int = 10, max_zoom: int = 13) -> int:
    if not DEM_30M.exists():
        raise FileNotFoundError(f"MNT 30 m introuvable : {DEM_30M}")

    dem_3857 = PROJECT_DIR / "data" / "processed" / "_tmp_fandriana_dem_3857.tif"
    b3857 = _wgs84_bounds_to_3857(*PAD_BOUNDS_WGS84)

    gdal.Warp(
        str(dem_3857),
        str(DEM_30M),
        format="GTiff",
        dstSRS="EPSG:3857",
        outputBounds=b3857,
        xRes=30.0,
        yRes=30.0,
        resampleAlg="bilinear",
        srcNodata=-9999.0,
        dstNodata=-9999.0,
    )

    # Comblement global continu en une seule passe (zéro couture entre tuiles)
    ds = gdal.Open(str(dem_3857), gdal.GA_Update)
    band = ds.GetRasterBand(1)
    gdal.FillNodata(targetBand=band, maskBand=None, maxSearchDist=800, smoothingIterations=2)
    gt = ds.GetGeoTransform()
    w, h = ds.RasterXSize, ds.RasterYSize
    elev = band.ReadAsArray().astype(np.float32)
    valid = elev > -9000.0
    fallback = float(np.median(elev[valid])) if np.any(valid) else 1400.0
    if not np.all(valid):
        band.WriteArray(np.where(valid, elev, fallback).astype(np.float32))
    band.SetNoDataValue(-9999.0)
    ds = None

    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Grille uniforme couvrant strictement [47.18, -20.52, 47.72, -20.02] + marge à chaque zoom
    origin = 20037508.342789244
    world_m = 2.0 * origin
    cov_w, cov_s, cov_e, cov_n = _wgs84_bounds_to_3857(47.14, -20.56, 47.76, -19.98)
    src_ds = gdal.Open(str(dem_3857))
    count = 0

    for z in range(min_zoom, max_zoom + 1):
        n = 1 << z
        tile_m = world_m / n
        x_start = max(0, int(math.floor((cov_w + origin) / tile_m)))
        x_end = min(n - 1, int(math.floor((cov_e + origin) / tile_m)))
        y_start = max(0, int(math.floor((origin - cov_n) / tile_m)))
        y_end = min(n - 1, int(math.floor((origin - cov_s) / tile_m)))

        for tx in range(x_start, x_end + 1):
            tx_min = -origin + tx * tile_m
            tx_max = tx_min + tile_m
            tx_dir = OUT_DIR / str(z) / str(tx)
            tx_dir.mkdir(parents=True, exist_ok=True)
            for ty in range(y_start, y_end + 1):
                ty_max = origin - ty * tile_m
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
                tile_elev = mem.GetRasterBand(1).ReadAsArray().astype(np.float32)
                mem = None
                rgb = encode_terrarium_rgb(np.where(tile_elev > -9000.0, tile_elev, fallback))
                Image.fromarray(rgb, mode="RGB").save(tx_dir / f"{ty}.png", optimize=True)
                count += 1

    src_ds = None
    dem_3857.unlink(missing_ok=True)
    return count


if __name__ == "__main__":
    n_tiles = build_dem_tiles()
    print(f"[DEM 3D] {n_tiles} tuiles Terrarium continues générées dans {OUT_DIR}")
