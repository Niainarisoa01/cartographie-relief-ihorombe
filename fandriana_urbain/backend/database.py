"""Couche d'accès SQLite paramétrée (multi-communes, index spatial) et export QGIS."""

from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from osgeo import ogr, osr

from schemas import EventCreate, HouseCreate, HouseUpdate

UPDATABLE_COLUMNS = (
    "name",
    "commune",
    "fokontany",
    "address",
    "usage_type",
    "building_condition",
    "levels",
    "occupants",
    "owner_name",
    "phone",
    "water_status",
    "electricity_status",
    "sanitation_status",
    "tax_status",
    "alert_level",
    "notes",
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_conn(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_schema(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS houses (
                id TEXT PRIMARY KEY,
                osm_id TEXT DEFAULT '',
                plus_code TEXT DEFAULT '',
                name TEXT DEFAULT '',
                commune TEXT NOT NULL DEFAULT 'Fandriana',
                fokontany TEXT NOT NULL DEFAULT 'Centre Fandriana',
                address TEXT DEFAULT '',
                lon REAL NOT NULL,
                lat REAL NOT NULL,
                area_m2 REAL NOT NULL DEFAULT 64.0,
                elevation_m REAL NOT NULL DEFAULT 1400.0,
                slope_deg REAL NOT NULL DEFAULT 4.0,
                confidence REAL NOT NULL DEFAULT 1.0,
                geometry_json TEXT NOT NULL,
                usage_type TEXT NOT NULL DEFAULT 'habitation',
                building_condition TEXT NOT NULL DEFAULT 'bon',
                levels INTEGER NOT NULL DEFAULT 1,
                occupants INTEGER NOT NULL DEFAULT 4,
                owner_name TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                water_status TEXT NOT NULL DEFAULT 'borne_puits',
                electricity_status TEXT NOT NULL DEFAULT 'jirama',
                sanitation_status TEXT NOT NULL DEFAULT 'basique',
                tax_status TEXT NOT NULL DEFAULT 'a_jour',
                alert_level TEXT NOT NULL DEFAULT 'normal',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_houses_commune ON houses(commune);
            CREATE INDEX IF NOT EXISTS idx_houses_fokontany ON houses(fokontany);
            CREATE INDEX IF NOT EXISTS idx_houses_alert ON houses(alert_level);
            CREATE INDEX IF NOT EXISTS idx_houses_lon_lat ON houses(lon, lat);

            CREATE TABLE IF NOT EXISTS house_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                house_id TEXT NOT NULL REFERENCES houses(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,
                severity TEXT NOT NULL,
                description TEXT NOT NULL,
                reporter TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_events_created ON house_events(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_events_house ON house_events(house_id);
            """
        )


def _row_to_house(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["geometry"] = json.loads(d.pop("geometry_json"))
    return d


def list_houses(
    db_path: Path,
    search: str | None = None,
    commune: str | None = None,
    fokontany: str | None = None,
    alert_level: str | None = None,
    usage_type: str | None = None,
    bbox: tuple[float, float, float, float] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if bbox is not None:
        w, s, e, n = bbox
        clauses.append("lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?")
        params.extend([w, e, s, n])
    if search:
        like = f"%{search.strip()}%"
        clauses.append(
            "(id LIKE ? OR name LIKE ? OR address LIKE ? OR owner_name LIKE ? OR fokontany LIKE ? OR commune LIKE ?)"
        )
        params.extend([like, like, like, like, like, like])
    if commune:
        clauses.append("commune = ?")
        params.append(commune)
    if fokontany:
        clauses.append("fokontany = ?")
        params.append(fokontany)
    if alert_level:
        clauses.append("alert_level = ?")
        params.append(alert_level)
    if usage_type:
        clauses.append("usage_type = ?")
        params.append(usage_type)

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    limit_sql = f"LIMIT {max(1, min(int(limit), 15000))}" if limit is not None else ""
    sql = f"SELECT * FROM houses {where_sql} ORDER BY id ASC {limit_sql}"
    with get_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_house(r) for r in rows]


def get_house(db_path: Path, house_id: str) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM houses WHERE id = ?", (house_id,)).fetchone()
        if row is None:
            return None
        events = conn.execute(
            "SELECT * FROM house_events WHERE house_id = ? ORDER BY id DESC LIMIT 25",
            (house_id,),
        ).fetchall()
    house = _row_to_house(row)
    house["events"] = [dict(e) for e in events]
    return house


def _build_square_footprint(lon: float, lat: float, half_m: float = 4.5) -> dict[str, Any]:
    dlat = half_m / 111320.0
    dlon = half_m / (111320.0 * max(0.2, math.cos(math.radians(lat))))
    ring = [
        [round(lon - dlon, 6), round(lat - dlat, 6)],
        [round(lon + dlon, 6), round(lat - dlat, 6)],
        [round(lon + dlon, 6), round(lat + dlat, 6)],
        [round(lon - dlon, 6), round(lat + dlat, 6)],
        [round(lon - dlon, 6), round(lat - dlat, 6)],
    ]
    return {"type": "Polygon", "coordinates": [ring]}


def create_house(db_path: Path, payload: HouseCreate) -> dict[str, Any]:
    now = utc_now_iso()
    geom = _build_square_footprint(payload.lon, payload.lat)
    with get_conn(db_path) as conn:
        max_row = conn.execute(
            "SELECT MAX(CAST(SUBSTR(id, 5) AS INTEGER)) AS max_num FROM houses WHERE id LIKE 'FDR-%'"
        ).fetchone()
        next_num = (max_row["max_num"] or 0) + 1
        house_id = f"FDR-{next_num:05d}"

        conn.execute(
            """
            INSERT INTO houses (
                id, osm_id, plus_code, name, commune, fokontany, address, lon, lat,
                area_m2, elevation_m, slope_deg, confidence, geometry_json,
                usage_type, building_condition, levels, occupants,
                owner_name, phone, water_status, electricity_status,
                sanitation_status, tax_status, alert_level, notes,
                created_at, updated_at
            ) VALUES (?, '', '', ?, ?, ?, ?, ?, ?, 81.0, 1400.0, 3.0, 1.0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                house_id,
                payload.name.strip(),
                payload.commune.strip(),
                payload.fokontany.strip(),
                payload.address.strip(),
                payload.lon,
                payload.lat,
                json.dumps(geom),
                payload.usage_type,
                payload.building_condition,
                payload.levels,
                payload.occupants,
                payload.owner_name.strip(),
                payload.phone.strip(),
                payload.water_status,
                payload.electricity_status,
                payload.sanitation_status,
                payload.tax_status,
                payload.alert_level,
                payload.notes.strip(),
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO house_events (house_id, event_type, severity, description, reporter, created_at)
            VALUES (?, 'visite_terrain', 'normal', 'Enregistrement initial de la maison sur le système communal.', 'Système SIG', ?)
            """,
            (house_id, now),
        )
    return get_house(db_path, house_id)  # type: ignore[return-value]


def update_house(db_path: Path, house_id: str, payload: HouseUpdate) -> dict[str, Any] | None:
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return get_house(db_path, house_id)

    sets: list[str] = []
    params: list[Any] = []
    for col in UPDATABLE_COLUMNS:
        if col in data:
            val = data[col]
            if isinstance(val, str):
                val = val.strip()
            sets.append(f"{col} = ?")
            params.append(val)

    if not sets:
        return get_house(db_path, house_id)

    now = utc_now_iso()
    sets.append("updated_at = ?")
    params.append(now)
    params.append(house_id)

    with get_conn(db_path) as conn:
        cur = conn.execute(f"UPDATE houses SET {', '.join(sets)} WHERE id = ?", params)
        if cur.rowcount == 0:
            return None
    return get_house(db_path, house_id)


def add_house_event(
    db_path: Path, house_id: str, payload: EventCreate
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    now = utc_now_iso()
    with get_conn(db_path) as conn:
        exists = conn.execute("SELECT id FROM houses WHERE id = ?", (house_id,)).fetchone()
        if exists is None:
            return None

        cur = conn.execute(
            """
            INSERT INTO house_events (house_id, event_type, severity, description, reporter, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                house_id,
                payload.event_type,
                payload.severity,
                payload.description.strip(),
                payload.reporter.strip(),
                now,
            ),
        )
        event_id = cur.lastrowid

        if payload.update_house_alert:
            new_alert = "normal" if payload.event_type == "resolu" else payload.severity
            conn.execute(
                "UPDATE houses SET alert_level = ?, updated_at = ? WHERE id = ?",
                (new_alert, now, house_id),
            )

        ev_row = conn.execute("SELECT * FROM house_events WHERE id = ?", (event_id,)).fetchone()
    house = get_house(db_path, house_id)
    return (dict(ev_row), house)  # type: ignore[return-value]


def list_recent_events(db_path: Path, limit: int = 40) -> list[dict[str, Any]]:
    safe_limit = max(1, min(int(limit), 200))
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT e.*, h.commune, h.fokontany, h.address, h.lon, h.lat
            FROM house_events e
            JOIN houses h ON h.id = e.house_id
            ORDER BY e.id DESC
            LIMIT ?
            """,
            (safe_limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_stats(db_path: Path, commune: str | None = None) -> dict[str, Any]:
    where_sql = "WHERE commune = ?" if commune else ""
    params = (commune,) if commune else ()
    with get_conn(db_path) as conn:
        tot = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total_houses,
                COALESCE(SUM(occupants), 0) AS total_occupants,
                COALESCE(SUM(area_m2), 0.0) AS total_built_m2,
                SUM(CASE WHEN slope_deg >= 16.0 THEN 1 ELSE 0 END) AS high_slope_houses,
                SUM(CASE WHEN alert_level = 'alerte' THEN 1 ELSE 0 END) AS active_alerts,
                SUM(CASE WHEN alert_level = 'vigilance' THEN 1 ELSE 0 END) AS vigilance_count,
                SUM(CASE WHEN water_status = 'jirama' THEN 1 ELSE 0 END) AS water_jirama,
                SUM(CASE WHEN water_status = 'aucun' THEN 1 ELSE 0 END) AS water_none,
                SUM(CASE WHEN electricity_status != 'aucun' THEN 1 ELSE 0 END) AS elec_covered,
                SUM(CASE WHEN tax_status = 'a_jour' THEN 1 ELSE 0 END) AS tax_ok,
                SUM(CASE WHEN tax_status = 'en_retard' THEN 1 ELSE 0 END) AS tax_late
            FROM houses {where_sql}
            """,
            params,
        ).fetchone()

        commune_rows = conn.execute(
            """
            SELECT commune, COUNT(*) AS count, COALESCE(SUM(occupants), 0) AS occupants,
                   SUM(CASE WHEN alert_level != 'normal' THEN 1 ELSE 0 END) AS alerts,
                   AVG(lon) AS center_lon, AVG(lat) AS center_lat
            FROM houses
            GROUP BY commune
            ORDER BY count DESC
            """
        ).fetchall()

        fokontany_rows = conn.execute(
            f"""
            SELECT fokontany, COUNT(*) AS count, COALESCE(SUM(occupants), 0) AS occupants,
                   SUM(CASE WHEN alert_level != 'normal' THEN 1 ELSE 0 END) AS alerts
            FROM houses {where_sql}
            GROUP BY fokontany
            ORDER BY count DESC
            LIMIT 60
            """,
            params,
        ).fetchall()

    return {
        "total_houses": int(tot["total_houses"] or 0),
        "total_occupants": int(tot["total_occupants"] or 0),
        "total_built_m2": round(float(tot["total_built_m2"] or 0.0), 1),
        "high_slope_houses": int(tot["high_slope_houses"] or 0),
        "active_alerts": int(tot["active_alerts"] or 0),
        "vigilance_count": int(tot["vigilance_count"] or 0),
        "water_jirama": int(tot["water_jirama"] or 0),
        "water_none": int(tot["water_none"] or 0),
        "elec_covered": int(tot["elec_covered"] or 0),
        "tax_ok": int(tot["tax_ok"] or 0),
        "tax_late": int(tot["tax_late"] or 0),
        "communes": [dict(r) for r in commune_rows],
        "fokontany": [dict(r) for r in fokontany_rows],
    }


def export_houses_geojson(
    db_path: Path,
    search: str | None = None,
    commune: str | None = None,
    fokontany: str | None = None,
    alert_level: str | None = None,
    usage_type: str | None = None,
    bbox: tuple[float, float, float, float] | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    houses = list_houses(
        db_path,
        search=search,
        commune=commune,
        fokontany=fokontany,
        alert_level=alert_level,
        usage_type=usage_type,
        bbox=bbox,
        limit=limit,
    )
    features = []
    for h in houses:
        geom = h.pop("geometry")
        features.append({"type": "Feature", "id": h["id"], "properties": h, "geometry": geom})
    return {"type": "FeatureCollection", "features": features}


def export_houses_geopackage(
    db_path: Path, out_gpkg: Path, commune: str | None = None
) -> Path:
    """Exporte la situation complète des maisons vers un GeoPackage QGIS (EPSG:32738)."""
    if out_gpkg.exists():
        out_gpkg.unlink()

    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    utm = osr.SpatialReference()
    utm.ImportFromEPSG(32738)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    utm.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tx = osr.CoordinateTransformation(wgs, utm)

    drv = ogr.GetDriverByName("GPKG")
    ds = drv.CreateDataSource(str(out_gpkg))
    layer = ds.CreateLayer("maisons_fandriana", utm, ogr.wkbMultiPolygon)

    str_fields = (
        ("id", 24),
        ("plus_code", 24),
        ("name", 120),
        ("commune", 80),
        ("fokontany", 80),
        ("address", 160),
        ("usage_type", 32),
        ("building_condition", 32),
        ("water_status", 24),
        ("electricity_status", 24),
        ("sanitation_status", 24),
        ("tax_status", 24),
        ("alert_level", 24),
        ("owner_name", 120),
        ("updated_at", 32),
    )
    for fname, width in str_fields:
        fd = ogr.FieldDefn(fname, ogr.OFTString)
        fd.SetWidth(width)
        layer.CreateField(fd)
    layer.CreateField(ogr.FieldDefn("occupants", ogr.OFTInteger))
    layer.CreateField(ogr.FieldDefn("levels", ogr.OFTInteger))
    layer.CreateField(ogr.FieldDefn("area_m2", ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn("elevation_m", ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn("slope_deg", ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn("confidence", ogr.OFTReal))

    for h in list_houses(db_path, commune=commune):
        geom = ogr.CreateGeometryFromJson(json.dumps(h["geometry"]))
        if geom is None:
            continue
        geom.Transform(tx)
        if ogr.GT_Flatten(geom.GetGeometryType()) == ogr.wkbPolygon:
            multi = ogr.Geometry(ogr.wkbMultiPolygon)
            multi.AddGeometry(geom)
            geom = multi

        feat = ogr.Feature(layer.GetLayerDefn())
        for fname, _ in str_fields:
            feat.SetField(fname, str(h.get(fname) or ""))
        feat.SetField("occupants", int(h["occupants"]))
        feat.SetField("levels", int(h["levels"]))
        feat.SetField("area_m2", float(h["area_m2"]))
        feat.SetField("elevation_m", float(h["elevation_m"]))
        feat.SetField("slope_deg", float(h["slope_deg"]))
        feat.SetField("confidence", float(h.get("confidence") or 1.0))
        feat.SetGeometry(geom)
        layer.CreateFeature(feat)

    ds = None
    return out_gpkg
