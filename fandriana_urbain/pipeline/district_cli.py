"""CLI unifié multi-districts pour initialiser n'importe quel district de Madagascar.

Exemples :
  python fandriana_urbain/pipeline/district_cli.py --district "Fandriana" --mode inspect
  python fandriana_urbain/pipeline/district_cli.py --district "Ihosy" --mode relief --output-dir ./tmp_ihosy
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from osgeo import gdal, ogr

gdal.UseExceptions()
ogr.UseExceptions()

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
GADM_ADM3_CANDIDATES = (
    REPO_ROOT / "data" / "raw" / "gadm" / "gadm41_MDG_3.json",
    REPO_ROOT / "fandriana_urbain" / "data" / "raw" / "gadm" / "gadm41_MDG_3.json",
)
GADM_ADM4_CANDIDATES = (
    REPO_ROOT / "fandriana_urbain" / "data" / "raw" / "gadm" / "gadm41_MDG_4.json",
)


def latlon_to_s2_l4_token(lat_deg: float, lon_deg: float) -> str:
    """Calcule l'identifiant S2 niveau 4 (Google Open Buildings v3) pour un point (lat, lon)."""
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    x = math.cos(lat) * math.cos(lon)
    y = math.cos(lat) * math.sin(lon)
    z = math.sin(lat)
    ax, ay, az = abs(x), abs(y), abs(z)
    if ax >= ay and ax >= az:
        face = 0 if x >= 0 else 3
        u, v = (y / x, z / x) if x >= 0 else (z / (-x), y / (-x))
    elif ay >= ax and ay >= az:
        face = 1 if y >= 0 else 4
        u, v = (-x / y, z / y) if y >= 0 else (z / (-y), -x / (-y))
    else:
        face = 2 if z >= 0 else 5
        u, v = (-x / z, -y / z) if z >= 0 else (y / (-z), x / (-z))

    def uv_to_st(val: float) -> float:
        return 0.5 * math.sqrt(1.0 + 3.0 * val) if val >= 0 else 1.0 - 0.5 * math.sqrt(1.0 - 3.0 * val)

    s, t = uv_to_st(u), uv_to_st(v)
    n = 1 << 30
    i, j = max(0, min(n - 1, int(s * n))), max(0, min(n - 1, int(t * n)))
    pos_to_orient = [1, 0, 0, 3]
    ij_to_pos = [
        {(0, 0): 0, (0, 1): 1, (1, 1): 2, (1, 0): 3},
        {(0, 0): 0, (1, 0): 1, (1, 1): 2, (0, 1): 3},
        {(1, 1): 0, (1, 0): 1, (0, 0): 2, (0, 1): 3},
        {(1, 1): 0, (0, 1): 1, (0, 0): 2, (1, 0): 3},
    ]
    orient = face & 1
    pos_bits = 0
    for lvl in range(4):
        shift = 29 - lvl
        p = ij_to_pos[orient][((i >> shift) & 1, (j >> shift) & 1)]
        pos_bits = (pos_bits << 2) | p
        orient ^= pos_to_orient[p]
    cell_id = (face << 61) | (pos_bits << (61 - 8)) | (1 << (60 - 8))
    return f"{cell_id:016x}".rstrip("0")


def resolve_district_metadata(district_name: str) -> dict:
    """Résout le périmètre, les communes, tuiles DEM et dalles Open Buildings pour un district."""
    adm4 = next((p for p in GADM_ADM4_CANDIDATES if p.exists()), None)
    adm3 = next((p for p in GADM_ADM3_CANDIDATES if p.exists()), None)
    if adm4 is None and adm3 is None:
        raise FileNotFoundError("Aucun fichier GADM Madagascar trouvé. Exécutez 01_fetch_data.py ou 01_fetch_fandriana.py.")

    communes = []
    region_name = ""
    min_x, min_y, max_x, max_y = 180.0, 90.0, -180.0, -90.0

    src_path = adm4 if adm4 is not None else adm3
    data = json.loads(src_path.read_text(encoding="utf-8"))
    for feat in data.get("features", []):
        props = feat.get("properties", {})
        if str(props.get("NAME_3", "")).lower() != district_name.lower():
            continue
        region_name = str(props.get("NAME_2") or "")
        if "NAME_4" in props:
            communes.append(str(props["NAME_4"]))
        geom = ogr.CreateGeometryFromJson(json.dumps(feat["geometry"]))
        gx0, gx1, gy0, gy1 = geom.GetEnvelope()
        min_x = min(min_x, gx0)
        max_x = max(max_x, gx1)
        min_y = min(min_y, gy0)
        max_y = max(max_y, gy1)

    if min_x > max_x:
        raise ValueError(f"District '{district_name}' introuvable dans GADM Madagascar.")

    # Dalles Copernicus 1°x1° requises
    dem_tiles = []
    for lat in range(math.floor(min_y), math.floor(max_y) + 1):
        for lon in range(math.floor(min_x), math.floor(max_x) + 1):
            ns = "N" if lat >= 0 else "S"
            ew = "E" if lon >= 0 else "W"
            dem_tiles.append(f"Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM.tif")

    # Dalles S2 Open Buildings v3
    s2_cells = sorted(
        {
            latlon_to_s2_l4_token(lat, lon)
            for lat in (min_y, (min_y + max_y) / 2, max_y)
            for lon in (min_x, (min_x + max_x) / 2, max_x)
        }
    )

    return {
        "district": district_name,
        "region": region_name,
        "communes_count": len(communes),
        "communes": sorted(communes),
        "bbox_wgs84": [round(min_x, 4), round(min_y, 4), round(max_x, 4), round(max_y, 4)],
        "copernicus_30m_tiles": dem_tiles,
        "open_buildings_s2_cells": s2_cells,
    }


def export_district_boundaries_gpkg(district_name: str, out_dir: Path) -> Path:
    """Extrait les limites du district et de ses communes dans un GeoPackage EPSG:32738."""
    adm4 = next((p for p in GADM_ADM4_CANDIDATES if p.exists()), None)
    if adm4 is None:
        raise FileNotFoundError("gadm41_MDG_4.json requis pour l'export des communes.")
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(c if c.isalnum() else "_" for c in district_name.lower())
    out_gpkg = out_dir / f"{safe_name}_admin.gpkg"
    if out_gpkg.exists():
        out_gpkg.unlink()

    gdal.VectorTranslate(
        str(out_gpkg),
        str(adm4),
        format="GPKG",
        layerName="communes",
        where=f"NAME_3 = '{district_name.replace(chr(39), chr(39)*2)}'",
        dstSRS="EPSG:32738",
    )
    return out_gpkg


def main() -> None:
    parser = argparse.ArgumentParser(description="CLI unifié SIG multi-districts (Madagascar)")
    parser.add_argument("--district", required=True, help="Nom du district (ex: Fandriana, Ihosy)")
    parser.add_argument(
        "--mode",
        choices=("inspect", "relief", "urban"),
        default="inspect",
        help="Mode d'exécution : inspect (plan SIG), relief (export limites), urban (pipeline complet)",
    )
    parser.add_argument("--output-dir", default=".", help="Répertoire de sortie pour le mode relief")
    args = parser.parse_args()

    meta = resolve_district_metadata(args.district)
    print(json.dumps(meta, indent=2, ensure_ascii=False))

    if args.mode == "relief":
        gpkg = export_district_boundaries_gpkg(args.district, Path(args.output_dir))
        print(f"[OK] Limites administratives exportées : {gpkg}")
    elif args.mode == "urban":
        print(
            "[INFO] Pour initialiser ce district dans PostGIS : téléchargez les dalles "
            f"{meta['copernicus_30m_tiles']} et {meta['open_buildings_s2_cells']} puis exécutez 02_build_urban_db.py + 03_migrate_sqlite_to_postgis.py."
        )


if __name__ == "__main__":
    main()
