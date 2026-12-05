"""Accès PostGIS : Maisons, événements temps réel et statistiques territoriales."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any

from db_pool import get_cursor, write_audit
from schemas import EventCreate, HouseCreate, HouseUpdate
from security import AuthUser, assert_can_write_scope, build_scope_clauses, mask_pii_if_observer

UPDATABLE_COLUMNS = (
    "name", "address", "usage_type", "building_condition", "levels", "occupants",
    "owner_name", "phone", "water_status", "electricity_status", "sanitation_status",
    "tax_status", "alert_level", "notes",
)

HOUSE_SELECT_COLS = """
    h.id, h.district_id, h.commune_id, h.fokontany_id,
    h.osm_id, h.plus_code, h.name, h.commune, h.fokontany, h.address,
    h.lon, h.lat, h.area_m2, h.elevation_m, h.slope_deg, h.confidence,
    ST_AsGeoJSON(h.geom) AS geom_geojson,
    h.usage_type, h.building_condition, h.levels, h.occupants,
    h.owner_name, h.phone, h.water_status, h.electricity_status,
    h.sanitation_status, h.tax_status, h.alert_level, h.notes,
    h.data_source, h.verification_status, h.is_heuristic_default,
    h.verified_by, h.verified_at, u.username AS verified_by_username,
    h.lifecycle_status, h.archived_from, h.replaced_by_id, h.archived_reason, h.archived_at,
    (SELECT COUNT(*) FROM households hd WHERE hd.house_id = h.id AND hd.is_active = TRUE) AS households_count,
    (SELECT COUNT(*) FROM house_attachments ha WHERE ha.house_id = h.id) AS attachments_count,
    h.created_at, h.updated_at
"""


def _serialize_house(row: dict[str, Any], user: AuthUser) -> dict[str, Any]:
    d = dict(row)
    geom_raw = d.pop("geom_geojson", None)
    if geom_raw is not None:
        d["geometry"] = json.loads(geom_raw) if isinstance(geom_raw, str) else geom_raw
    for dt_key in ("verified_at", "archived_at", "created_at", "updated_at"):
        if d.get(dt_key) is not None and not isinstance(d[dt_key], str):
            d[dt_key] = d[dt_key].isoformat()
    d["households_count"] = int(d.get("households_count") or 0)
    d["attachments_count"] = int(d.get("attachments_count") or 0)
    return mask_pii_if_observer(user, d)


def list_houses(
    user: AuthUser,
    search: str | None = None,
    commune: str | None = None,
    fokontany: str | None = None,
    alert_level: str | None = None,
    usage_type: str | None = None,
    verification_status: str | None = None,
    bbox: tuple[float, float, float, float] | None = None,
    limit: int | None = None,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "h")
    if not include_archived:
        clauses.append("h.lifecycle_status = 'actif'")
    if bbox is not None:
        w, s, e, n = bbox
        clauses.append("ST_Intersects(h.geom, ST_MakeEnvelope(%s, %s, %s, %s, 4326))")
        params.extend([w, s, e, n])
    if search:
        like = f"%{search.strip()}%"
        clauses.append(
            "(h.id ILIKE %s OR h.name ILIKE %s OR h.address ILIKE %s "
            "OR h.owner_name ILIKE %s OR h.fokontany ILIKE %s OR h.commune ILIKE %s)"
        )
        params.extend([like] * 6)
    for col, val in (
        ("h.commune", commune),
        ("h.fokontany", fokontany),
        ("h.alert_level", alert_level),
        ("h.usage_type", usage_type),
        ("h.verification_status", verification_status),
    ):
        if val:
            clauses.append(f"{col} = %s")
            params.append(val)

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    limit_sql = f"LIMIT {max(1, min(int(limit), 15000))}" if limit is not None else ""
    sql = f"""
        SELECT {HOUSE_SELECT_COLS}
        FROM houses h LEFT JOIN users u ON u.id = h.verified_by
        {where_sql} ORDER BY h.id ASC {limit_sql}
    """
    with get_cursor(commit=False) as cur:
        cur.execute(sql, params)
        return [_serialize_house(r, user) for r in cur.fetchall()]


def get_house(user: AuthUser, house_id: str) -> dict[str, Any] | None:
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.id = %s")
    params.append(house_id)
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"SELECT {HOUSE_SELECT_COLS} FROM houses h LEFT JOIN users u ON u.id = h.verified_by "
            f"WHERE {' AND '.join(clauses)}",
            params,
        )
        row = cur.fetchone()
        if row is None:
            return None
        cur.execute(
            "SELECT id, house_id, event_type, severity, description, reporter, created_by, created_at "
            "FROM house_events WHERE house_id = %s ORDER BY id DESC LIMIT 25",
            (house_id,),
        )
        events = []
        for ev in cur.fetchall():
            ed = dict(ev)
            if ed.get("created_at") and not isinstance(ed["created_at"], str):
                ed["created_at"] = ed["created_at"].isoformat()
            events.append(ed)
    house = _serialize_house(row, user)
    house["events"] = events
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


def create_house(user: AuthUser, payload: HouseCreate, ip_address: str = "") -> dict[str, Any]:
    geom_json = json.dumps(_build_square_footprint(payload.lon, payload.lat))
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT f.id, f.name, f.commune_id, c.name AS commune_name, c.district_id
            FROM fokontany f
            JOIN communes c ON c.id = f.commune_id
            WHERE f.is_official = TRUE AND f.geom IS NOT NULL
              AND ST_Contains(f.geom, ST_SetSRID(ST_Point(%s, %s), 4326))
            LIMIT 1
            """,
            (payload.lon, payload.lat),
        )
        spatial_fkt = cur.fetchone()
        if spatial_fkt is not None:
            district_id = spatial_fkt["district_id"]
            commune_id = spatial_fkt["commune_id"]
            commune_name = spatial_fkt["commune_name"]
            fokontany_id = spatial_fkt["id"]
            fokontany_name = spatial_fkt["name"]
        else:
            cur.execute("SELECT id AS commune_id, district_id, name AS commune_name FROM communes WHERE name = %s LIMIT 1", (payload.commune.strip(),))
            c_row = cur.fetchone()
            if c_row is None:
                cur.execute("SELECT id AS commune_id, district_id, name AS commune_name FROM communes ORDER BY id LIMIT 1")
                c_row = cur.fetchone()
            district_id, commune_id, commune_name = c_row["district_id"], c_row["commune_id"], c_row["commune_name"]

            cur.execute("SELECT id, name FROM fokontany WHERE commune_id = %s AND name = %s LIMIT 1", (commune_id, payload.fokontany.strip()))
            f_row = cur.fetchone()
            if f_row is None:
                cur.execute(
                    "INSERT INTO fokontany (commune_id, code, name, is_official) VALUES (%s, %s, %s, FALSE) "
                    "ON CONFLICT (commune_id, name) DO UPDATE SET name = EXCLUDED.name RETURNING id, name",
                    (commune_id, f"NEW-{commune_id}", payload.fokontany.strip()),
                )
                f_row = cur.fetchone()
            fokontany_id, fokontany_name = f_row["id"], f_row["name"]
        assert_can_write_scope(user, district_id, commune_id, fokontany_id)

        cur.execute("SELECT COALESCE(MAX(CAST(SUBSTRING(id FROM 5) AS INTEGER)), 0) AS max_num FROM houses WHERE id ~ '^FDR-[0-9]+$'")
        house_id = f"FDR-{int(cur.fetchone()['max_num']) + 1:05d}"
        ver_status = "verifie_terrain" if payload.verify_now else "non_verifie"
        is_heur = not payload.verify_now
        verified_by = user.id if payload.verify_now else None
        verified_at = datetime.now(timezone.utc) if payload.verify_now else None

        cur.execute(
            """
            INSERT INTO houses (
                id, district_id, commune_id, fokontany_id, osm_id, plus_code, name, commune, fokontany, address,
                lon, lat, area_m2, elevation_m, slope_deg, confidence, geom, geom_utm,
                usage_type, building_condition, levels, occupants, owner_name, phone,
                water_status, electricity_status, sanitation_status, tax_status, alert_level, notes,
                data_source, verification_status, is_heuristic_default, verified_by, verified_at
            ) VALUES (
                %s, %s, %s, %s, '', '', %s, %s, %s, %s, %s, %s, 81.0, 1400.0, 3.0, 1.0,
                ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), 32738),
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'field_gps', %s, %s, %s, %s
            )
            """,
            (
                house_id, district_id, commune_id, fokontany_id,
                payload.name.strip(), commune_name, fokontany_name, payload.address.strip(),
                payload.lon, payload.lat, geom_json, geom_json,
                payload.usage_type, payload.building_condition, payload.levels, payload.occupants,
                payload.owner_name.strip(), payload.phone.strip(), payload.water_status,
                payload.electricity_status, payload.sanitation_status, payload.tax_status,
                payload.alert_level, payload.notes.strip(), ver_status, is_heur, verified_by, verified_at,
            ),
        )
        cur.execute(
            "INSERT INTO house_events (house_id, event_type, severity, description, reporter, created_by) "
            "VALUES (%s, 'visite_terrain', 'normal', 'Enregistrement terrain initial de la maison.', %s, %s)",
            (house_id, user.full_name, user.id),
        )
        write_audit(cur, user, "CREATE", "house", house_id, None, {"commune": commune_name, "verification_status": ver_status}, ip_address)
    return get_house(user, house_id)  # type: ignore[return-value]


def update_house(user: AuthUser, house_id: str, payload: HouseUpdate, ip_address: str = "") -> dict[str, Any] | None:
    data = payload.model_dump(exclude_unset=True)
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM houses WHERE id = %s FOR UPDATE", (house_id,))
        existing = cur.fetchone()
        if existing is None:
            return None
        assert_can_write_scope(user, existing["district_id"], existing["commune_id"], existing["fokontany_id"])

        sets, params, diff_before, diff_after = [], [], {}, {}
        for col in UPDATABLE_COLUMNS:
            if col in data:
                val = data[col].strip() if isinstance(data[col], str) else data[col]
                if val != existing[col]:
                    diff_before[col], diff_after[col] = existing[col], val
                sets.append(f"{col} = %s")
                params.append(val)

        if data.get("verify_now") or data.get("verification_status") == "verifie_terrain":
            sets.extend(["verification_status = 'verifie_terrain'", "is_heuristic_default = FALSE", "verified_by = %s", "verified_at = NOW()"])
            params.append(user.id)
            diff_before["verification_status"], diff_after["verification_status"] = existing["verification_status"], "verifie_terrain"
        elif data.get("verification_status") in ("non_verifie", "en_verification"):
            sets.append("verification_status = %s")
            params.append(data["verification_status"])
            diff_before["verification_status"], diff_after["verification_status"] = existing["verification_status"], data["verification_status"]

        if not sets:
            return get_house(user, house_id)
        sets.append("updated_at = NOW()")
        params.append(house_id)
        cur.execute(f"UPDATE houses SET {', '.join(sets)} WHERE id = %s", params)
        if diff_after:
            write_audit(cur, user, "UPDATE", "house", house_id, diff_before, diff_after, ip_address)
    return get_house(user, house_id)


def add_house_event(user: AuthUser, house_id: str, payload: EventCreate, ip_address: str = "") -> tuple[dict[str, Any], dict[str, Any]] | None:
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM houses WHERE id = %s FOR UPDATE", (house_id,))
        existing = cur.fetchone()
        if existing is None:
            return None
        assert_can_write_scope(user, existing["district_id"], existing["commune_id"], existing["fokontany_id"])
        cur.execute(
            "INSERT INTO house_events (house_id, event_type, severity, description, reporter, created_by) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "RETURNING id, house_id, event_type, severity, description, reporter, created_by, created_at",
            (house_id, payload.event_type, payload.severity, payload.description.strip(), payload.reporter.strip(), user.id),
        )
        ev_row = dict(cur.fetchone())
        if ev_row.get("created_at") and not isinstance(ev_row["created_at"], str):
            ev_row["created_at"] = ev_row["created_at"].isoformat()
        if payload.update_house_alert:
            new_alert = "normal" if payload.event_type == "resolu" else payload.severity
            cur.execute("UPDATE houses SET alert_level = %s, updated_at = NOW() WHERE id = %s", (new_alert, house_id))
        write_audit(cur, user, "EVENT", "house", house_id, {"alert_level": existing["alert_level"]}, {"event_type": payload.event_type, "severity": payload.severity}, ip_address)
    return ev_row, get_house(user, house_id)  # type: ignore[return-value]


def list_recent_events(user: AuthUser, limit: int = 40) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.lifecycle_status = 'actif'")
    where_sql = "WHERE " + " AND ".join(clauses)
    params.append(max(1, min(int(limit), 200)))
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"SELECT e.id, e.house_id, e.event_type, e.severity, e.description, e.reporter, e.created_at, "
            f"h.commune, h.fokontany, h.address, h.lon, h.lat FROM house_events e "
            f"JOIN houses h ON h.id = e.house_id {where_sql} ORDER BY e.id DESC LIMIT %s",
            params,
        )
        out = []
        for r in cur.fetchall():
            d = dict(r)
            if d.get("created_at") and not isinstance(d["created_at"], str):
                d["created_at"] = d["created_at"].isoformat()
            out.append(d)
        return out


def get_stats(user: AuthUser, commune: str | None = None) -> dict[str, Any]:
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.lifecycle_status = 'actif'")
    scope_where = "WHERE " + " AND ".join(clauses)
    filt_clauses = list(clauses) + (["h.commune = %s"] if commune else [])
    filt_params = list(params) + ([commune] if commune else [])
    filt_where = ("WHERE " + " AND ".join(filt_clauses)) if filt_clauses else ""

    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT COUNT(*) AS total_houses, COALESCE(SUM(h.occupants), 0) AS total_occupants,
                   COALESCE(SUM(h.area_m2), 0.0) AS total_built_m2,
                   SUM(CASE WHEN h.slope_deg >= 16.0 THEN 1 ELSE 0 END) AS high_slope_houses,
                   SUM(CASE WHEN h.alert_level = 'alerte' THEN 1 ELSE 0 END) AS active_alerts,
                   SUM(CASE WHEN h.alert_level = 'vigilance' THEN 1 ELSE 0 END) AS vigilance_count,
                   SUM(CASE WHEN h.verification_status = 'verifie_terrain' THEN 1 ELSE 0 END) AS verified_count,
                   SUM(CASE WHEN h.verification_status = 'non_verifie' THEN 1 ELSE 0 END) AS unverified_count,
                   SUM(CASE WHEN h.water_status = 'jirama' THEN 1 ELSE 0 END) AS water_jirama,
                   SUM(CASE WHEN h.tax_status = 'en_retard' THEN 1 ELSE 0 END) AS tax_late
            FROM houses h {filt_where}
            """,
            filt_params,
        )
        tot = cur.fetchone()
        cur.execute(
            f"SELECT h.commune, COUNT(*) AS count, COALESCE(SUM(h.occupants), 0) AS occupants, "
            f"SUM(CASE WHEN h.alert_level != 'normal' THEN 1 ELSE 0 END) AS alerts, "
            f"AVG(h.lon) AS center_lon, AVG(h.lat) AS center_lat "
            f"FROM houses h {scope_where} GROUP BY h.commune ORDER BY count DESC",
            params,
        )
        communes = [dict(r) for r in cur.fetchall()]
        cur.execute(
            f"SELECT h.fokontany, COUNT(*) AS count, COALESCE(SUM(h.occupants), 0) AS occupants, "
            f"SUM(CASE WHEN h.alert_level != 'normal' THEN 1 ELSE 0 END) AS alerts "
            f"FROM houses h {filt_where} GROUP BY h.fokontany ORDER BY count DESC LIMIT 60",
            filt_params,
        )
        fokontany = [dict(r) for r in cur.fetchall()]

    return {
        "total_houses": int(tot["total_houses"] or 0),
        "total_occupants": int(tot["total_occupants"] or 0),
        "total_built_m2": round(float(tot["total_built_m2"] or 0.0), 1),
        "high_slope_houses": int(tot["high_slope_houses"] or 0),
        "active_alerts": int(tot["active_alerts"] or 0),
        "vigilance_count": int(tot["vigilance_count"] or 0),
        "verified_count": int(tot["verified_count"] or 0),
        "unverified_count": int(tot["unverified_count"] or 0),
        "water_jirama": int(tot["water_jirama"] or 0),
        "tax_late": int(tot["tax_late"] or 0),
        "communes": communes,
        "fokontany": fokontany,
    }
