"""Accès PostGIS Phase 1 : Fiches officielles des Fokontany et contours GeoJSON."""

from __future__ import annotations

import json
from typing import Any

from db_pool import get_cursor, write_audit
from schemas import FokontanyUpdate
from security import AuthUser, assert_can_write_scope


def _fokontany_scope(user: AuthUser) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if user.role == "super_admin":
        return clauses, params
    if user.district_id is not None:
        clauses.append("c.district_id = %s")
        params.append(user.district_id)
    if user.role == "maire" and user.commune_id is not None:
        clauses.append("f.commune_id = %s")
        params.append(user.commune_id)
    elif user.role in ("chef_fokontany", "agent_terrain"):
        if user.fokontany_id is not None:
            clauses.append("f.id = %s")
            params.append(user.fokontany_id)
        elif user.commune_id is not None:
            clauses.append("f.commune_id = %s")
            params.append(user.commune_id)
    return clauses, params


def _serialize_fokontany(row: dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    if d.get("updated_at") is not None and not isinstance(d["updated_at"], str):
        d["updated_at"] = d["updated_at"].isoformat()
    d["houses_count"] = int(d.get("houses_count") or 0)
    d["verified_count"] = int(d.get("verified_count") or 0)
    d["households_count"] = int(d.get("households_count") or 0)
    d["occupants_total"] = int(d.get("occupants_total") or 0)
    d["alerts_count"] = int(d.get("alerts_count") or 0)
    return d


def list_fokontany(
    user: AuthUser, commune: str | None = None, search: str | None = None
) -> list[dict[str, Any]]:
    clauses, params = _fokontany_scope(user)
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    if search:
        like = f"%{search.strip()}%"
        clauses.append("(f.name ILIKE %s OR f.pcode ILIKE %s OR c.name ILIKE %s)")
        params.extend([like, like, like])
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    sql = f"""
        SELECT f.id, f.commune_id, c.district_id, c.name AS commune_name,
               f.code, f.pcode, f.name, f.is_official, f.source,
               f.chef_name, f.phone, f.office_address, f.population_officielle,
               f.updated_at,
               ST_X(ST_PointOnSurface(f.geom)) AS center_lon,
               ST_Y(ST_PointOnSurface(f.geom)) AS center_lat,
               COALESCE(hs.houses_count, 0) AS houses_count,
               COALESCE(hs.verified_count, 0) AS verified_count,
               COALESCE(hs.occupants_total, 0) AS occupants_total,
               COALESCE(hs.alerts_count, 0) AS alerts_count,
               COALESCE(hh.households_count, 0) AS households_count
        FROM fokontany f
        JOIN communes c ON c.id = f.commune_id
        LEFT JOIN (
            SELECT fokontany_id,
                   COUNT(*) AS houses_count,
                   SUM(CASE WHEN verification_status = 'verifie_terrain' THEN 1 ELSE 0 END) AS verified_count,
                   COALESCE(SUM(occupants), 0) AS occupants_total,
                   SUM(CASE WHEN alert_level = 'alerte' THEN 1 ELSE 0 END) AS alerts_count
            FROM houses
            WHERE lifecycle_status = 'actif'
            GROUP BY fokontany_id
        ) hs ON hs.fokontany_id = f.id
        LEFT JOIN (
            SELECT h.fokontany_id, COUNT(hd.id) AS households_count
            FROM households hd
            JOIN houses h ON h.id = hd.house_id
            WHERE hd.is_active = TRUE AND h.lifecycle_status = 'actif'
            GROUP BY h.fokontany_id
        ) hh ON hh.fokontany_id = f.id
        {where_sql}
        ORDER BY c.name ASC, f.name ASC
    """
    with get_cursor(commit=False) as cur:
        cur.execute(sql, params)
        return [_serialize_fokontany(r) for r in cur.fetchall()]


def get_fokontany(user: AuthUser, fokontany_id: int) -> dict[str, Any] | None:
    clauses, params = _fokontany_scope(user)
    clauses.append("f.id = %s")
    params.append(fokontany_id)
    where_sql = "WHERE " + " AND ".join(clauses)
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT f.id, f.commune_id, c.district_id, c.name AS commune_name,
                   f.code, f.pcode, f.name, f.is_official, f.source,
                   f.chef_name, f.phone, f.office_address, f.population_officielle,
                   f.updated_at,
                   ST_X(ST_PointOnSurface(f.geom)) AS center_lon,
                   ST_Y(ST_PointOnSurface(f.geom)) AS center_lat,
                   (SELECT COUNT(*) FROM houses h WHERE h.fokontany_id = f.id AND h.lifecycle_status = 'actif') AS houses_count,
                   (SELECT COUNT(*) FROM houses h WHERE h.fokontany_id = f.id AND h.lifecycle_status = 'actif' AND h.verification_status = 'verifie_terrain') AS verified_count,
                   (SELECT COALESCE(SUM(h.occupants), 0) FROM houses h WHERE h.fokontany_id = f.id AND h.lifecycle_status = 'actif') AS occupants_total,
                   (SELECT COUNT(*) FROM houses h WHERE h.fokontany_id = f.id AND h.lifecycle_status = 'actif' AND h.alert_level = 'alerte') AS alerts_count,
                   (SELECT COUNT(*) FROM households hd JOIN houses h ON h.id = hd.house_id WHERE h.fokontany_id = f.id AND h.lifecycle_status = 'actif' AND hd.is_active = TRUE) AS households_count
            FROM fokontany f
            JOIN communes c ON c.id = f.commune_id
            {where_sql}
            """,
            params,
        )
        row = cur.fetchone()
        return _serialize_fokontany(row) if row else None


def update_fokontany(
    user: AuthUser, fokontany_id: int, payload: FokontanyUpdate, ip_address: str = ""
) -> dict[str, Any] | None:
    data = payload.model_dump(exclude_unset=True)
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT f.id, f.commune_id, c.district_id, f.name,
                   f.chef_name, f.phone, f.office_address, f.population_officielle
            FROM fokontany f
            JOIN communes c ON c.id = f.commune_id
            WHERE f.id = %s
            FOR UPDATE OF f
            """,
            (fokontany_id,),
        )
        existing = cur.fetchone()
        if existing is None:
            return None
        assert_can_write_scope(user, existing["district_id"], existing["commune_id"], fokontany_id)

        sets, params, diff_before, diff_after = [], [], {}, {}
        for col in ("chef_name", "phone", "office_address", "population_officielle"):
            if col in data:
                val = data[col].strip() if isinstance(data[col], str) else data[col]
                if val != existing[col]:
                    diff_before[col], diff_after[col] = existing[col], val
                sets.append(f"{col} = %s")
                params.append(val)
        if not sets:
            return get_fokontany(user, fokontany_id)
        sets.append("updated_at = NOW()")
        params.append(fokontany_id)
        cur.execute(f"UPDATE fokontany SET {', '.join(sets)} WHERE id = %s", params)
        if diff_after:
            write_audit(cur, user, "UPDATE", "fokontany", str(fokontany_id), diff_before, diff_after, ip_address)
    return get_fokontany(user, fokontany_id)


def export_fokontany_geojson(user: AuthUser, commune: str | None = None) -> dict[str, Any]:
    clauses, params = _fokontany_scope(user)
    clauses.append("f.geom IS NOT NULL")
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    where_sql = "WHERE " + " AND ".join(clauses)
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT f.id, f.name, f.pcode, f.is_official, f.source, c.name AS commune_name,
                   ST_X(ST_PointOnSurface(f.geom)) AS center_lon,
                   ST_Y(ST_PointOnSurface(f.geom)) AS center_lat,
                   COALESCE(hs.houses_count, 0) AS houses_count,
                   COALESCE(hs.verified_count, 0) AS verified_count,
                   COALESCE(hs.alerts_count, 0) AS alerts_count,
                   COALESCE(hs.high_slope_count, 0) AS high_slope_count,
                   ST_AsGeoJSON(ST_SimplifyPreserveTopology(f.geom, 0.0002)) AS geom_json
            FROM fokontany f
            JOIN communes c ON c.id = f.commune_id
            LEFT JOIN (
                SELECT fokontany_id,
                       COUNT(*) AS houses_count,
                       SUM(CASE WHEN verification_status = 'verifie_terrain' THEN 1 ELSE 0 END) AS verified_count,
                       SUM(CASE WHEN alert_level = 'alerte' THEN 1 ELSE 0 END) AS alerts_count,
                       SUM(CASE WHEN slope_deg >= 16.0 THEN 1 ELSE 0 END) AS high_slope_count
                FROM houses
                WHERE lifecycle_status = 'actif'
                GROUP BY fokontany_id
            ) hs ON hs.fokontany_id = f.id
            {where_sql}
            ORDER BY c.name, f.name
            """,
            params,
        )
        features = []
        for r in cur.fetchall():
            if not r["geom_json"]:
                continue
            hc = int(r["houses_count"] or 0)
            vc = int(r["verified_count"] or 0)
            features.append(
                {
                    "type": "Feature",
                    "id": r["id"],
                    "properties": {
                        "id": r["id"],
                        "name": r["name"],
                        "pcode": r["pcode"],
                        "commune": r["commune_name"],
                        "is_official": r["is_official"],
                        "source": r["source"],
                        "center_lon": float(r["center_lon"]) if r["center_lon"] is not None else None,
                        "center_lat": float(r["center_lat"]) if r["center_lat"] is not None else None,
                        "houses_count": hc,
                        "verified_count": vc,
                        "alerts_count": int(r["alerts_count"] or 0),
                        "high_slope_count": int(r["high_slope_count"] or 0),
                        "verified_pct": round(100.0 * vc / hc, 1) if hc > 0 else 0.0,
                    },
                    "geometry": json.loads(r["geom_json"]),
                }
            )
    return {"type": "FeatureCollection", "features": features}
