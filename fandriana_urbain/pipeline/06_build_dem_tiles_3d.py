"""Génère les tuiles MNT 3D locales (encodage Terrarium RGB sans artefacts, zooms 10..13)."""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import numpy as np
from osgeo import gdal
from PIL import Image

gdal.UseExceptions()

PROJECT_DIR = Path(__file__).resolve().parent.parent
DEM_30M = PROJECT_DIR / "data" / "processed" / "fandriana_dem_30m.tif"
OUT_DIR = PROJECT_DIR / "frontend" / "data" / "dem_tiles"


def encode_terrarium_rgb(elev: np.ndarray) -> np.ndarray:
    """Encode une matrice Float32 d'altitudes (m) en RGB Terrarium après rééchantillonnage."""
    v = np.clip(elev.astype(np.float64) + 32768.0, 0.0, 65535.996)
    r = np.floor(v / 256.0).astype(np.uint8)
    g = np.floor(v % 256.0).astype(np.uint8)
    b = np.floor((v - np.floor(v)) * 256.0).astype(np.uint8)
    return np.stack([r, g, b], axis=-1)


def build_dem_tiles(min_zoom: int = 10, max_zoom: int = 13) -> int:
    if not DEM_30M.exists():
        raise FileNotFoundError(f"MNT 30 m introuvable : {DEM_30M}")

    dem_3857 = PROJECT_DIR / "data" / "processed" / "_tmp_fandriana_dem_3857.tif"
    gdal.Warp(
        str(dem_3857),
        str(DEM_30M),
        format="GTiff",
        dstSRS="EPSG:3857",
        xRes=30.0,
        yRes=30.0,
        resampleAlg="bilinear",
        srcNodata=-9999.0,
        dstNodata=-9999.0,
    )

    # Combler doucement les bords hors polygone du district pour éviter toute falaise artificielle
    ds = gdal.Open(str(dem_3857), gdal.GA_Update)
    band = ds.GetRasterBand(1)
    gdal.FillNodata(targetBand=band, maskBand=None, maxSearchDist=400, smoothingIterations=2)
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

    xmin, ymax = gt[0], gt[3]
    xmax, ymin = xmin + w * gt[1], ymax + h * gt[5]
    origin = 20037508.342789244
    world_m = 2.0 * origin
    src_ds = gdal.Open(str(dem_3857))
    count = 0

    for z in range(min_zoom, max_zoom + 1):
        n = 1 << z
        tile_m = world_m / n
        x_start = max(0, int(math.floor((xmin + origin) / tile_m)))
        x_end = min(n - 1, int(math.floor((xmax + origin) / tile_m)))
        y_start = max(0, int(math.floor((origin - ymax) / tile_m)))
        y_end = min(n - 1, int(math.floor((origin - ymin) / tile_m)))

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
                    srcNodata=-9999.0,
                    dstNodata=-9999.0,
                )
                tile_elev = mem.GetRasterBand(1).ReadAsArray().astype(np.float32)
                t_valid = tile_elev > -9000.0
                if not np.all(t_valid):
                    if np.any(t_valid):
                        gdal.FillNodata(
                            targetBand=mem.GetRasterBand(1),
                            maskBand=None,
                            maxSearchDist=260,
                            smoothingIterations=1,
                        )
                        tile_elev = mem.GetRasterBand(1).ReadAsArray().astype(np.float32)
                    t_valid2 = tile_elev > -9000.0
                    tile_elev = np.where(t_valid2, tile_elev, fallback)
                mem = None
                rgb = encode_terrarium_rgb(tile_elev)
                Image.fromarray(rgb, mode="RGB").save(tx_dir / f"{ty}.png", optimize=True)
                count += 1

    src_ds = None
    dem_3857.unlink(missing_ok=True)
    return count


if __name__ == "__main__":
    n_tiles = build_dem_tiles()
    print(f"[DEM 3D] {n_tiles} tuiles Terrarium lissées générées dans {OUT_DIR}")