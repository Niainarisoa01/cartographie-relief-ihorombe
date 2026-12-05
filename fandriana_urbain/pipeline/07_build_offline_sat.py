"""Construit un pack satellite MBTiles 100 % hors-ligne pour le District de Fandriana.

Contenu par défaut :
  - Tout le District de Fandriana (13 communes) aux zooms 10..15 (~3 300 tuiles)
  - Centre urbain de Fandriana + chefs-lieux des 12 autres communes en HD (zooms 16..17)
"""

from __future__ import annotations

import argparse
import math
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "backend"))

from db_pool import get_cursor, init_pool  # noqa: E402

SAT_MBTILES = PROJECT_DIR / "data" / "sat_fandriana.mbtiles"
TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"

# Emprise complète du District de Fandriana
DISTRICT_BBOX = (47.18, -20.52, 47.72, -20.02)
# Centre urbain élargi de Fandriana (HD z16..17)
FANDRIANA_URBAN_BBOX = (47.365, -20.255, 47.405, -20.215)


def deg2tile(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def tiles_in_bbox(bbox: tuple[float, float, float, float], z: int) -> list[tuple[int, int, int]]:
    w, s, e, n = bbox
    x0, y0 = deg2tile(w, n, z)
    x1, y1 = deg2tile(e, s, z)
    return [(z, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def init_mbtiles(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("CREATE TABLE IF NOT EXISTS metadata (name TEXT, value TEXT);")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS tile_index ON tiles (zoom_level, tile_column, tile_row);"
    )
    meta = [
        ("name", "Fandriana Satellite Offline Pack"),
        ("format", "jpg"),
        ("type", "baselayer"),
        ("version", "1.0"),
        ("bounds", "47.18,-20.52,47.72,-20.02"),
        ("minzoom", "10"),
        ("maxzoom", "17"),
    ]
    conn.execute("DELETE FROM metadata;")
    conn.executemany("INSERT INTO metadata (name, value) VALUES (?, ?);", meta)
    conn.commit()
    return conn


def get_urban_bboxes() -> list[tuple[float, float, float, float]]:
    bboxes = [FANDRIANA_URBAN_BBOX]
    try:
        init_pool()
        with get_cursor(commit=False) as cur:
            cur.execute(
                "SELECT name, ST_X(ST_PointOnSurface(geom)) AS lon, ST_Y(ST_PointOnSurface(geom)) AS lat "
                "FROM communes WHERE geom IS NOT NULL AND name != 'Fandriana'"
            )
            for r in cur.fetchall():
                lon, lat = float(r["lon"]), float(r["lat"])
                bboxes.append((lon - 0.008, lat - 0.008, lon + 0.008, lat + 0.008))
    except Exception:
        pass
    return bboxes


def _download_one(session: requests.Session, z: int, x: int, y: int) -> tuple[int, int, int, bytes] | None:
    url = TILE_URL.format(z=z, x=x, y=y)
    for attempt in range(3):
        try:
            r = session.get(url, timeout=12)
            if r.status_code == 200 and r.content[:2] == b"\xff\xd8":
                return (z, x, y, r.content)
        except requests.RequestException:
            time.sleep(0.3 * (attempt + 1))
    return None


def build_offline_sat_pack(max_district_zoom: int = 15, hd_zoom: int = 17) -> dict[str, int]:
    conn = init_mbtiles(SAT_MBTILES)
    existing = set(
        conn.execute("SELECT zoom_level, tile_column, tile_row FROM tiles").fetchall()
    )

    wanted: set[tuple[int, int, int]] = set()
    for z in range(10, max_district_zoom + 1):
        wanted.update(tiles_in_bbox(DISTRICT_BBOX, z))

    if hd_zoom > max_district_zoom:
        for ub in get_urban_bboxes():
            for z in range(max_district_zoom + 1, hd_zoom + 1):
                wanted.update(tiles_in_bbox(ub, z))

    todo = []
    for z, x, y in sorted(wanted):
        tms_y = (1 << z) - 1 - y
        if (z, x, tms_y) not in existing:
            todo.append((z, x, y))

    print(f"[SAT] Total cible : {len(wanted)} tuiles | À télécharger : {len(todo)}")
    downloaded = 0
    if todo:
        session = requests.Session()
        session.headers["User-Agent"] = "SIG-District-Fandriana/2.0 (offline-cache-builder)"
        batch: list[tuple[int, int, int, bytes]] = []
        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = [pool.submit(_download_one, session, z, x, y) for z, x, y in todo]
            for fut in as_completed(futs):
                res = fut.result()
                if res is not None:
                    z, x, y, data = res
                    tms_y = (1 << z) - 1 - y
                    batch.append((z, x, tms_y, data))
                    downloaded += 1
                    if len(batch) >= 150:
                        conn.executemany(
                            "INSERT OR IGNORE INTO tiles (zoom_level, tile_column, tile_row, tile_data) VALUES (?, ?, ?, ?)",
                            batch,
                        )
                        conn.commit()
                        batch.clear()
                        if downloaded % 450 == 0:
                            print(f"[SAT] {downloaded}/{len(todo)} tuiles enregistrées...")
        if batch:
            conn.executemany(
                "INSERT OR IGNORE INTO tiles (zoom_level, tile_column, tile_row, tile_data) VALUES (?, ?, ?, ?)",
                batch,
            )
            conn.commit()
    total_db = int(conn.execute("SELECT COUNT(*) FROM tiles").fetchone()[0])
    conn.close()
    size_mb = round(SAT_MBTILES.stat().st_size / (1024 * 1024), 2)
    print(f"[SAT] Pack MBTiles prêt : {total_db} tuiles ({size_mb} Mo) -> {SAT_MBTILES}")
    return {"wanted": len(wanted), "downloaded": downloaded, "total_in_mbtiles": total_db}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Construire le pack satellite hors-ligne MBTiles")
    parser.add_argument("--max-district-zoom", type=int, default=15)
    parser.add_argument("--hd-zoom", type=int, default=17)
    args = parser.parse_args()
    build_offline_sat_pack(args.max_district_zoom, args.hd_zoom)
