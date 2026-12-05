"""Modules 3 & 4 Phase 2 : Projets PCD/PRD + arbitrage territorial & Risques naturels BNGRC."""

from __future__ import annotations

import json
from typing import Any

from db_pool import get_cursor, write_audit
from schemas_phase2 import HazardZoneCreate, MilestoneCreate, ProjectCreate, ProjectUpdate
from security import AuthUser, assert_can_write_scope, build_scope_clauses
from spatial_utils import resolve_admin_by_point


def _serialize_geom_row(row: dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    g = d.pop("geom_geojson", None)
    if g is not None:
        d["geometry"] = json.loads(g) if isinstance(g, str) else g
    for k in ("created_at", "updated_at", "target_date"):
        if d.get(k) is not None and not isinstance(d[k], str):
            d[k] = d[k].isoformat()
    return d


def list_projects(user: AuthUser, commune: str | None = None, sector: str | None = None) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "p")
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    if sector:
        clauses.append("p.sector = %s")
        params.append(sector)
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT p.*, COALESCE(c.name, 'District') AS commune_name, COALESCE(f.name, '') AS fokontany_name,
                   ST_AsGeoJSON(p.geom) AS geom_geojson,
                   (SELECT COUNT(*) FROM project_milestones m WHERE m.project_id = p.id) AS milestones_count
            FROM development_projects p
            LEFT JOIN communes c ON c.id = p.commune_id
            LEFT JOIN fokontany f ON f.id = p.fokontany_id
            {where_sql}
            ORDER BY p.id DESC
            """,
            params,
        )
        return [_serialize_geom_row(r) for r in cur.fetchall()]


def create_project(user: AuthUser, payload: ProjectCreate, ip_address: str = "") -> dict[str, Any]:
    with get_cursor(commit=True) as cur:
        did, cid, fid, cname, _ = resolve_admin_by_point(cur, payload.lon, payload.lat, payload.commune)
        assert_can_write_scope(user, did, cid, fid)
        cur.execute("SELECT COALESCE(MAX(id), 0) + 1 AS nxt FROM development_projects")
        code = f"{payload.plan_level}-{int(cur.fetchone()['nxt']):04d}"
        cur.execute(
            """
            INSERT INTO development_projects (
                code, district_id, commune_id, fokontany_id, plan_level, sector, title, description,
                donor, contractor, budget_ar, disbursed_ar, physical_progress_pct,
                financial_progress_pct, status, geometry_kind, lon, lat, geom, created_by
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                ST_SetSRID(ST_Point(%s, %s), 4326), %s
            )
            RETURNING id
            """,
            (
                code, did, cid, fid, payload.plan_level, payload.sector, payload.title.strip(),
                payload.description.strip(), payload.donor.strip(), payload.contractor.strip(),
                payload.budget_ar, payload.disbursed_ar, payload.physical_progress_pct,
                payload.financial_progress_pct, payload.status, payload.geometry_kind,
                payload.lon, payload.lat, payload.lon, payload.lat, user.id,
            ),
        )
        pid = int(cur.fetchone()["id"])
        write_audit(cur, user, "CREATE", "development_project", code, None, {"title": payload.title.strip(), "commune": cname}, ip_address)
    return [p for p in list_projects(user) if p["id"] == pid][0]


def update_project(user: AuthUser, project_id: int, payload: ProjectUpdate, ip_address: str = "") -> dict[str, Any] | None:
    data = payload.model_dump(exclude_unset=True)
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM development_projects WHERE id = %s FOR UPDATE", (project_id,))
        existing = cur.fetchone()
        if existing is None:
            return None
        assert_can_write_scope(user, existing["district_id"], existing["commune_id"], existing["fokontany_id"])
        sets, params, diff_after = [], [], {}
        for col in ("status", "physical_progress_pct", "financial_progress_pct", "disbursed_ar", "contractor"):
            if col in data:
                sets.append(f"{col} = %s")
                params.append(data[col])
                diff_after[col] = data[col]
        if sets:
            sets.append("updated_at = NOW()")
            params.append(project_id)
            cur.execute(f"UPDATE development_projects SET {', '.join(sets)} WHERE id = %s", params)
            write_audit(cur, user, "UPDATE", "development_project", existing["code"], None, diff_after, ip_address)
    return [p for p in list_projects(user) if p["id"] == project_id][0]


def add_milestone(user: AuthUser, project_id: int, payload: MilestoneCreate, ip_address: str = "") -> dict[str, Any] | None:
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT id, code, district_id, commune_id, fokontany_id FROM development_projects WHERE id = %s FOR UPDATE", (project_id,))
        proj = cur.fetchone()
        if proj is None:
            return None
        assert_can_write_scope(user, proj["district_id"], proj["commune_id"], proj["fokontany_id"])
        cur.execute(
            "INSERT INTO project_milestones (project_id, title, target_date, status, progress_pct, notes, created_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING *",
            (project_id, payload.title.strip(), payload.target_date, payload.status, payload.progress_pct, payload.notes.strip(), user.id),
        )
        m = _serialize_geom_row(cur.fetchone())
        write_audit(cur, user, "ADD_MILESTONE", "development_project", proj["code"], None, {"milestone": payload.title.strip()}, ip_address)
        return m


def get_deficit_investment_arbitrage(user: AuthUser, limit: int = 25) -> list[dict[str, Any]]:
    """Classe les Fokontany déficitaires (eau/risque/alertes) croisés avec les projets PCD/PRD existants."""
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.lifecycle_status = 'actif'")
    where_sql = "WHERE " + " AND ".join(clauses)
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT h.commune, h.fokontany_id, h.fokontany,
                   COUNT(*) AS houses_count,
                   SUM(CASE WHEN h.water_status = 'aucun' THEN 1 ELSE 0 END) AS no_water_count,
                   SUM(CASE WHEN h.slope_deg >= 16.0 THEN 1 ELSE 0 END) AS risk_slope_count,
                   SUM(CASE WHEN h.alert_level = 'alerte' THEN 1 ELSE 0 END) AS alerts_count,
                   COALESCE(pr.projects_count, 0) AS active_projects_count,
                   ROUND(
                       (100.0 * SUM(CASE WHEN h.water_status = 'aucun' THEN 1 ELSE 0 END) / GREATEST(COUNT(*), 1))
                       + (100.0 * SUM(CASE WHEN h.slope_deg >= 16.0 THEN 1 ELSE 0 END) / GREATEST(COUNT(*), 1))
                       + (25.0 * SUM(CASE WHEN h.alert_level = 'alerte' THEN 1 ELSE 0 END))
                       - (20.0 * COALESCE(pr.projects_count, 0))
                   , 1) AS priority_score
            FROM houses h
            LEFT JOIN (
                SELECT fokontany_id, COUNT(*) AS projects_count
                FROM development_projects
                WHERE status IN ('planifie', 'en_cours')
                GROUP BY fokontany_id
            ) pr ON pr.fokontany_id = h.fokontany_id
            {where_sql}
            GROUP BY h.commune, h.fokontany_id, h.fokontany, pr.projects_count
            HAVING COUNT(*) >= 10
            ORDER BY priority_score DESC
            LIMIT %s
            """,
            params + [max(1, min(int(limit), 100))],
        )
        return [
            {
                "commune": r["commune"],
                "fokontany_id": r["fokontany_id"],
                "fokontany": r["fokontany"],
                "houses_count": int(r["houses_count"]),
                "no_water_count": int(r["no_water_count"]),
                "risk_slope_count": int(r["risk_slope_count"]),
                "alerts_count": int(r["alerts_count"]),
                "active_projects_count": int(r["active_projects_count"]),
                "priority_score": float(r["priority_score"] or 0.0),
            }
            for r in cur.fetchall()
        ]


def list_hazard_zones(user: AuthUser, commune: str | None = None) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "hz")
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT hz.id, hz.code, hz.hazard_type, hz.severity, hz.name, hz.source,
                   hz.contingency_measure, COALESCE(c.name, 'District') AS commune_name,
                   COALESCE(f.name, '') AS fokontany_name, ST_AsGeoJSON(hz.geom) AS geom_geojson, hz.created_at
            FROM hazard_zones hz
            LEFT JOIN communes c ON c.id = hz.commune_id
            LEFT JOIN fokontany f ON f.id = hz.fokontany_id
            {where_sql}
            ORDER BY hz.id DESC
            """,
            params,
        )
        return [_serialize_geom_row(r) for r in cur.fetchall()]


def create_hazard_zone(user: AuthUser, payload: HazardZoneCreate, ip_address: str = "") -> dict[str, Any]:
    with get_cursor(commit=True) as cur:
        did, cid, fid, cname, _ = resolve_admin_by_point(cur, payload.lon, payload.lat)
        assert_can_write_scope(user, did, cid, fid)
        cur.execute("SELECT COALESCE(MAX(id), 0) + 1 AS nxt FROM hazard_zones")
        code = f"HZ-{int(cur.fetchone()['nxt']):04d}"
        cur.execute(
            """
            INSERT INTO hazard_zones (
                code, district_id, commune_id, fokontany_id, hazard_type, severity,
                name, source, contingency_measure, geom, geom_utm, created_by
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, 'terrain_bngrc', %s,
                ST_Transform(ST_Buffer(ST_Transform(ST_SetSRID(ST_Point(%s, %s), 4326), 32738), %s), 4326),
                ST_Buffer(ST_Transform(ST_SetSRID(ST_Point(%s, %s), 4326), 32738), %s),
                %s
            )
            RETURNING id
            """,
            (
                code, did, cid, fid, payload.hazard_type, payload.severity, payload.name.strip(),
                payload.contingency_measure.strip(),
                payload.lon, payload.lat, payload.radius_m,
                payload.lon, payload.lat, payload.radius_m, user.id,
            ),
        )
        hid = int(cur.fetchone()["id"])
        write_audit(cur, user, "CREATE", "hazard_zone", code, None, {"hazard_type": payload.hazard_type, "commune": cname}, ip_address)
    return [z for z in list_hazard_zones(user) if z["id"] == hid][0]


def get_resilience_contingency_summary(user: AuthUser, commune: str | None = None) -> dict[str, Any]:
    """Croise maisons x pente 30m (>=16°, >=25°) x zones inondables/lavaka pour le plan BNGRC."""
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.lifecycle_status = 'actif'")
    if commune:
        clauses.append("h.commune = %s")
        params.append(commune)
    where_sql = "WHERE " + " AND ".join(clauses)

    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            WITH flagged AS (
                SELECT h.id, h.commune, h.fokontany, h.slope_deg, h.occupants,
                       EXISTS (
                           SELECT 1 FROM hazard_zones hz
                           WHERE hz.hazard_type = 'inondation_bas_fond'
                             AND ST_Intersects(h.geom_utm, hz.geom_utm)
                       ) AS in_flood_zone,
                       EXISTS (
                           SELECT 1 FROM hazard_zones hz
                           WHERE hz.hazard_type IN ('lavaka_erosion', 'glissement_pente')
                             AND ST_Intersects(h.geom_utm, hz.geom_utm)
                       ) AS in_erosion_zone
                FROM houses h
                {where_sql}
            )
            SELECT COUNT(*) AS total_houses,
                   SUM(CASE WHEN slope_deg >= 16.0 THEN 1 ELSE 0 END) AS slope_16plus,
                   SUM(CASE WHEN slope_deg >= 25.0 THEN 1 ELSE 0 END) AS slope_25plus,
                   SUM(CASE WHEN in_flood_zone THEN 1 ELSE 0 END) AS flood_exposed,
                   SUM(CASE WHEN in_erosion_zone THEN 1 ELSE 0 END) AS erosion_exposed,
                   SUM(CASE WHEN slope_deg >= 16.0 OR in_flood_zone OR in_erosion_zone THEN occupants ELSE 0 END) AS exposed_population
            FROM flagged
            """,
            params,
        )
        tot = cur.fetchone()
        cur.execute(
            f"""
            SELECT h.commune,
                   COUNT(*) AS houses_count,
                   SUM(CASE WHEN h.slope_deg >= 16.0 THEN 1 ELSE 0 END) AS slope_16plus,
                   SUM(CASE WHEN h.slope_deg >= 25.0 THEN 1 ELSE 0 END) AS slope_25plus,
                   SUM(CASE WHEN EXISTS (SELECT 1 FROM hazard_zones hz WHERE hz.hazard_type = 'inondation_bas_fond' AND ST_Intersects(h.geom_utm, hz.geom_utm)) THEN 1 ELSE 0 END) AS flood_exposed
            FROM houses h
            {where_sql}
            GROUP BY h.commune
            ORDER BY slope_16plus DESC
            """,
            params,
        )
        by_commune = [dict(r) for r in cur.fetchall()]

    return {
        "totals": {
            "total_houses": int(tot["total_houses"] or 0),
            "slope_16plus": int(tot["slope_16plus"] or 0),
            "slope_25plus": int(tot["slope_25plus"] or 0),
            "flood_exposed": int(tot["flood_exposed"] or 0),
            "erosion_exposed": int(tot["erosion_exposed"] or 0),
            "exposed_population": int(tot["exposed_population"] or 0),
        },
        "by_commune": [
            {
                "commune": r["commune"],
                "houses_count": int(r["houses_count"]),
                "slope_16plus": int(r["slope_16plus"]),
                "slope_25plus": int(r["slope_25plus"]),
                "flood_exposed": int(r["flood_exposed"]),
            }
            for r in by_commune
        ],
    }
