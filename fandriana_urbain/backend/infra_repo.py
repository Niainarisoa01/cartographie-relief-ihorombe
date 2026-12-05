"""Module 1 Phase 2 : Infrastructures, services publics et indicateurs d'accessibilité spatiale."""

from __future__ import annotations

import json
from typing import Any

from db_pool import get_cursor, write_audit
from schemas_phase2 import InfrastructureCreate, InfrastructureUpdate
from security import AuthUser, assert_can_write_scope, build_scope_clauses
from spatial_utils import resolve_admin_by_point


def _serialize_infra(row: dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    geom_raw = d.pop("geom_geojson", None)
    if geom_raw is not None:
        d["geometry"] = json.loads(geom_raw) if isinstance(geom_raw, str) else geom_raw
    for k in ("created_at", "updated_at"):
        if d.get(k) is not None and not isinstance(d[k], str):
            d[k] = d[k].isoformat()
    return d


def list_infrastructures(
    user: AuthUser,
    infra_type: str | None = None,
    commune: str | None = None,
    limit: int = 1000,
) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "i")
    if infra_type:
        clauses.append("i.infra_type = %s")
        params.append(infra_type)
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(int(limit), 3000)))
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT i.id, i.code, i.district_id, i.commune_id, i.fokontany_id, i.house_id,
                   i.infra_type, i.name, i.status, i.seasonal_access, i.capacity,
                   i.manager_name, i.notes, i.source, i.lon, i.lat,
                   c.name AS commune_name, COALESCE(f.name, '') AS fokontany_name,
                   ST_AsGeoJSON(i.geom) AS geom_geojson, i.created_at, i.updated_at
            FROM infrastructures i
            JOIN communes c ON c.id = i.commune_id
            LEFT JOIN fokontany f ON f.id = i.fokontany_id
            {where_sql}
            ORDER BY i.id DESC
            LIMIT %s
            """,
            params,
        )
        return [_serialize_infra(r) for r in cur.fetchall()]


def export_infrastructures_geojson(
    user: AuthUser, infra_type: str | None = None, commune: str | None = None
) -> dict[str, Any]:
    rows = list_infrastructures(user, infra_type=infra_type, commune=commune, limit=2500)
    features = []
    for r in rows:
        geom = r.pop("geometry", None)
        if geom:
            features.append({"type": "Feature", "id": r["id"], "properties": r, "geometry": geom})
    return {"type": "FeatureCollection", "features": features}


def create_infrastructure(
    user: AuthUser, payload: InfrastructureCreate, ip_address: str = ""
) -> dict[str, Any]:
    with get_cursor(commit=True) as cur:
        did, cid, fid, cname, fname = resolve_admin_by_point(cur, payload.lon, payload.lat, payload.commune)
        assert_can_write_scope(user, did, cid, fid)

        cur.execute("SELECT COALESCE(MAX(id), 0) + 1 AS nxt FROM infrastructures")
        nxt = int(cur.fetchone()["nxt"])
        code = f"INF-{nxt:05d}"

        cur.execute(
            """
            INSERT INTO infrastructures (
                code, district_id, commune_id, fokontany_id, infra_type, name, status,
                seasonal_access, capacity, manager_name, notes, source, lon, lat,
                geom, geom_utm, created_by
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'terrain', %s, %s,
                ST_SetSRID(ST_Point(%s, %s), 4326),
                ST_Transform(ST_SetSRID(ST_Point(%s, %s), 4326), 32738),
                %s
            )
            RETURNING id
            """,
            (
                code, did, cid, fid, payload.infra_type, payload.name.strip(),
                payload.status, payload.seasonal_access, payload.capacity,
                payload.manager_name.strip(), payload.notes.strip(),
                payload.lon, payload.lat, payload.lon, payload.lat, payload.lon, payload.lat, user.id,
            ),
        )
        new_id = int(cur.fetchone()["id"])
        write_audit(
            cur, user, "CREATE", "infrastructure", code,
            None, {"infra_type": payload.infra_type, "name": payload.name.strip(), "commune": cname}, ip_address,
        )
    items = list_infrastructures(user, limit=2500)
    for it in items:
        if it["id"] == new_id:
            return it
    return {"id": new_id, "code": code, "commune_name": cname, "fokontany_name": fname}


def update_infrastructure(
    user: AuthUser, infra_id: int, payload: InfrastructureUpdate, ip_address: str = ""
) -> dict[str, Any] | None:
    data = payload.model_dump(exclude_unset=True)
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM infrastructures WHERE id = %s FOR UPDATE", (infra_id,))
        existing = cur.fetchone()
        if existing is None:
            return None
        assert_can_write_scope(user, existing["district_id"], existing["commune_id"], existing["fokontany_id"])
        sets, params, diff_before, diff_after = [], [], {}, {}
        for col in ("name", "status", "seasonal_access", "capacity", "manager_name", "notes"):
            if col in data:
                val = data[col].strip() if isinstance(data[col], str) else data[col]
                if val != existing[col]:
                    diff_before[col], diff_after[col] = existing[col], val
                sets.append(f"{col} = %s")
                params.append(val)
        if sets:
            sets.append("updated_at = NOW()")
            params.append(infra_id)
            cur.execute(f"UPDATE infrastructures SET {', '.join(sets)} WHERE id = %s", params)
            if diff_after:
                write_audit(cur, user, "UPDATE", "infrastructure", existing["code"], diff_before, diff_after, ip_address)
    for it in list_infrastructures(user, limit=2500):
        if it["id"] == infra_id:
            return it
    return None


def get_fokontany_accessibility(
    user: AuthUser, commune: str | None = None, limit: int = 60
) -> dict[str, Any]:
    """Calcule via PostGIS UTM les taux d'accès à < 500 m eau, < 5 km CSB/CHRD et < 2 km école."""
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.lifecycle_status = 'actif'")
    if commune:
        clauses.append("h.commune = %s")
        params.append(commune)
    where_sql = "WHERE " + " AND ".join(clauses)
    safe_limit = max(1, min(int(limit), 350))

    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            WITH scoped_houses AS (
                SELECT h.id, h.commune, h.fokontany_id, h.fokontany, h.geom_utm
                FROM houses h
                {where_sql}
            ),
            flags AS (
                SELECT sh.commune, sh.fokontany_id, sh.fokontany,
                    EXISTS (
                        SELECT 1 FROM infrastructures i
                        WHERE i.infra_type = 'point_eau' AND i.status = 'operationnel'
                          AND ST_DWithin(sh.geom_utm, i.geom_utm, 500.0)
                    ) AS has_water_500m,
                    EXISTS (
                        SELECT 1 FROM infrastructures i
                        WHERE i.infra_type IN ('csb', 'chrd') AND i.status != 'ferme'
                          AND ST_DWithin(sh.geom_utm, i.geom_utm, 5000.0)
                    ) AS has_health_5km,
                    EXISTS (
                        SELECT 1 FROM infrastructures i
                        WHERE i.infra_type IN ('epp', 'ceg', 'lycee') AND i.status != 'ferme'
                          AND ST_DWithin(sh.geom_utm, i.geom_utm, 2000.0)
                    ) AS has_school_2km
                FROM scoped_houses sh
            )
            SELECT f.commune, f.fokontany_id, f.fokontany,
                   COUNT(*) AS houses_count,
                   ROUND(100.0 * SUM(CASE WHEN f.has_water_500m THEN 1 ELSE 0 END) / GREATEST(COUNT(*), 1), 1) AS pct_water_500m,
                   ROUND(100.0 * SUM(CASE WHEN f.has_health_5km THEN 1 ELSE 0 END) / GREATEST(COUNT(*), 1), 1) AS pct_health_5km,
                   ROUND(100.0 * SUM(CASE WHEN f.has_school_2km THEN 1 ELSE 0 END) / GREATEST(COUNT(*), 1), 1) AS pct_school_2km
            FROM flags f
            GROUP BY f.commune, f.fokontany_id, f.fokontany
            ORDER BY houses_count DESC
            LIMIT %s
            """,
            params + [safe_limit],
        )
        rows = [
            {
                "commune": r["commune"],
                "fokontany_id": r["fokontany_id"],
                "fokontany": r["fokontany"],
                "houses_count": int(r["houses_count"]),
                "pct_water_500m": float(r["pct_water_500m"] or 0.0),
                "pct_health_5km": float(r["pct_health_5km"] or 0.0),
                "pct_school_2km": float(r["pct_school_2km"] or 0.0),
            }
            for r in cur.fetchall()
        ]

        ic_clauses, ic_params = build_scope_clauses(user, "i")
        if commune:
            ic_clauses.append("c.name = %s")
            ic_params.append(commune)
        ic_where = ("WHERE " + " AND ".join(ic_clauses)) if ic_clauses else ""
        cur.execute(
            f"""
            SELECT i.infra_type, COUNT(*) AS cnt
            FROM infrastructures i
            JOIN communes c ON c.id = i.commune_id
            {ic_where}
            GROUP BY i.infra_type
            ORDER BY cnt DESC
            """,
            ic_params,
        )
        by_type = {r["infra_type"]: int(r["cnt"]) for r in cur.fetchall()}

    return {"by_type": by_type, "fokontany_accessibility": rows}
