"""Recherche territoriale unifiée RBAC (Communes, Fokontany, Infrastructures, Projets PCD/PRD, Bâtiments)."""

from __future__ import annotations

import json
from typing import Any

from db_pool import get_cursor
from security import AuthUser, build_scope_clauses

VALID_KINDS = ("commune", "fokontany", "infrastructure", "project", "forest", "water", "house")


def _bbox_or_none(row: dict[str, Any]) -> list[float] | None:
    vals = (row.get("xmin"), row.get("ymin"), row.get("xmax"), row.get("ymax"))
    if any(v is None for v in vals):
        return None
    return [float(v) for v in vals]


def _search_communes(
    cur: Any, user: AuthUser, like: str, prefix: str, exact: str, limit: int
) -> list[dict[str, Any]]:
    clauses: list[str] = ["(c.name ILIKE %s OR COALESCE(c.code, '') ILIKE %s)"]
    params: list[Any] = [like, like]
    if user.role != "super_admin":
        if user.district_id is not None:
            clauses.append("c.district_id = %s")
            params.append(user.district_id)
        if user.role in ("maire", "chef_fokontany", "agent_terrain") and user.commune_id is not None:
            clauses.append("c.id = %s")
            params.append(user.commune_id)

    where_sql = "WHERE " + " AND ".join(clauses)
    cur.execute(
        f"""
        WITH matched AS (
            SELECT c.id, c.code, c.name, c.geom
            FROM communes c
            {where_sql}
            ORDER BY CASE WHEN LOWER(c.name) = %s THEN 0 WHEN c.name ILIKE %s THEN 1 ELSE 2 END, c.name ASC
            LIMIT %s
        )
        SELECT m.id, m.code, m.name,
               ST_X(ST_PointOnSurface(m.geom)) AS lon,
               ST_Y(ST_PointOnSurface(m.geom)) AS lat,
               ST_XMin(m.geom) AS xmin, ST_YMin(m.geom) AS ymin,
               ST_XMax(m.geom) AS xmax, ST_YMax(m.geom) AS ymax,
               (SELECT COUNT(*) FROM fokontany f WHERE f.commune_id = m.id) AS fkt_count,
               (SELECT COUNT(*) FROM houses h WHERE h.commune_id = m.id AND h.lifecycle_status = 'actif') AS houses_count
        FROM matched m
        """,
        params + [exact, prefix, limit],
    )
    out: list[dict[str, Any]] = []
    for r in cur.fetchall():
        fkt_n = int(r["fkt_count"] or 0)
        h_n = int(r["houses_count"] or 0)
        out.append(
            {
                "kind": "commune",
                "id": str(r["id"]),
                "label": r["name"],
                "subtitle": f"{fkt_n} Fokontany • {h_n:,} bâtis".replace(",", " "),
                "badge": "Commune",
                "commune": r["name"],
                "fokontany": "",
                "lon": float(r["lon"]) if r["lon"] is not None else None,
                "lat": float(r["lat"]) if r["lat"] is not None else None,
                "bbox": _bbox_or_none(r),
                "meta": {"code": r["code"], "fkt_count": fkt_n, "houses_count": h_n},
            }
        )
    return out


def _search_fokontany(
    cur: Any, user: AuthUser, commune: str | None, like: str, prefix: str, exact: str, limit: int
) -> list[dict[str, Any]]:
    clauses: list[str] = [
        "(f.name ILIKE %s OR COALESCE(f.pcode, '') ILIKE %s OR COALESCE(f.code, '') ILIKE %s OR c.name ILIKE %s)"
    ]
    params: list[Any] = [like, like, like, like]
    if user.role != "super_admin":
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
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)

    where_sql = "WHERE " + " AND ".join(clauses)
    cur.execute(
        f"""
        WITH matched AS (
            SELECT f.id, f.name, f.pcode, f.is_official, f.chef_name, f.geom, c.name AS commune_name
            FROM fokontany f
            JOIN communes c ON c.id = f.commune_id
            {where_sql}
            ORDER BY CASE WHEN LOWER(f.name) = %s THEN 0 WHEN f.name ILIKE %s THEN 1 ELSE 2 END,
                     f.is_official DESC, f.name ASC
            LIMIT %s
        )
        SELECT m.id, m.name, m.pcode, m.is_official, m.chef_name, m.commune_name,
               CASE WHEN m.geom IS NOT NULL THEN ST_X(ST_PointOnSurface(m.geom)) ELSE NULL END AS lon,
               CASE WHEN m.geom IS NOT NULL THEN ST_Y(ST_PointOnSurface(m.geom)) ELSE NULL END AS lat,
               CASE WHEN m.geom IS NOT NULL THEN ST_XMin(m.geom) ELSE NULL END AS xmin,
               CASE WHEN m.geom IS NOT NULL THEN ST_YMin(m.geom) ELSE NULL END AS ymin,
               CASE WHEN m.geom IS NOT NULL THEN ST_XMax(m.geom) ELSE NULL END AS xmax,
               CASE WHEN m.geom IS NOT NULL THEN ST_YMax(m.geom) ELSE NULL END AS ymax,
               (SELECT COUNT(*) FROM houses h WHERE h.fokontany_id = m.id AND h.lifecycle_status = 'actif') AS houses_count
        FROM matched m
        """,
        params + [exact, prefix, limit],
    )
    out: list[dict[str, Any]] = []
    for r in cur.fetchall():
        h_n = int(r["houses_count"] or 0)
        chef = f" • Chef: {r['chef_name']}" if r.get("chef_name") else ""
        pcode_txt = f" [{r['pcode']}]" if r.get("pcode") else ""
        out.append(
            {
                "kind": "fokontany",
                "id": str(r["id"]),
                "label": r["name"],
                "subtitle": f"Commune {r['commune_name']}{pcode_txt} • {h_n:,} bâtis{chef}".replace(",", " "),
                "badge": "Fokontany",
                "commune": r["commune_name"],
                "fokontany": r["name"],
                "lon": float(r["lon"]) if r["lon"] is not None else None,
                "lat": float(r["lat"]) if r["lat"] is not None else None,
                "bbox": _bbox_or_none(r),
                "meta": {"pcode": r["pcode"] or "", "is_official": bool(r["is_official"]), "houses_count": h_n},
            }
        )
    return out


def _search_infrastructures(
    cur: Any, user: AuthUser, commune: str | None, like: str, prefix: str, exact: str, limit: int
) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "i")
    clauses.append(
        "(i.name ILIKE %s OR i.code ILIKE %s OR i.infra_type ILIKE %s OR c.name ILIKE %s OR COALESCE(f.name, '') ILIKE %s)"
    )
    params.extend([like, like, like, like, like])
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)

    where_sql = "WHERE " + " AND ".join(clauses)
    cur.execute(
        f"""
        SELECT i.id, i.code, i.infra_type, i.name, i.status, i.lon, i.lat,
               c.name AS commune_name, COALESCE(f.name, '') AS fokontany_name
        FROM infrastructures i
        JOIN communes c ON c.id = i.commune_id
        LEFT JOIN fokontany f ON f.id = i.fokontany_id
        {where_sql}
        ORDER BY CASE WHEN LOWER(i.name) = %s THEN 0 WHEN i.name ILIKE %s THEN 1 ELSE 2 END, i.name ASC
        LIMIT %s
        """,
        params + [exact, prefix, limit],
    )
    out: list[dict[str, Any]] = []
    for r in cur.fetchall():
        loc = f"{r['commune_name']}" + (f" / {r['fokontany_name']}" if r["fokontany_name"] else "")
        out.append(
            {
                "kind": "infrastructure",
                "id": str(r["id"]),
                "label": r["name"],
                "subtitle": f"{loc} • {r['code']} • {r['status']}",
                "badge": r["infra_type"].upper(),
                "commune": r["commune_name"],
                "fokontany": r["fokontany_name"],
                "lon": float(r["lon"]) if r["lon"] is not None else None,
                "lat": float(r["lat"]) if r["lat"] is not None else None,
                "bbox": None,
                "meta": {"code": r["code"], "infra_type": r["infra_type"], "status": r["status"]},
            }
        )
    return out


def _search_projects(
    cur: Any, user: AuthUser, commune: str | None, like: str, prefix: str, exact: str, limit: int
) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "p")
    clauses.append(
        "(p.title ILIKE %s OR p.code ILIKE %s OR p.sector ILIKE %s OR COALESCE(p.donor, '') ILIKE %s OR COALESCE(c.name, '') ILIKE %s)"
    )
    params.extend([like, like, like, like, like])
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)

    where_sql = "WHERE " + " AND ".join(clauses)
    cur.execute(
        f"""
        SELECT p.id, p.code, p.plan_level, p.sector, p.title, p.status, p.lon, p.lat,
               COALESCE(c.name, 'District') AS commune_name, COALESCE(f.name, '') AS fokontany_name
        FROM development_projects p
        LEFT JOIN communes c ON c.id = p.commune_id
        LEFT JOIN fokontany f ON f.id = p.fokontany_id
        {where_sql}
        ORDER BY CASE WHEN LOWER(p.title) = %s THEN 0 WHEN p.title ILIKE %s THEN 1 ELSE 2 END, p.id DESC
        LIMIT %s
        """,
        params + [exact, prefix, limit],
    )
    out: list[dict[str, Any]] = []
    for r in cur.fetchall():
        out.append(
            {
                "kind": "project",
                "id": str(r["id"]),
                "label": r["title"],
                "subtitle": f"{r['code']} • {r['commune_name']} • {r['sector']} ({r['status']})",
                "badge": r["plan_level"],
                "commune": r["commune_name"],
                "fokontany": r["fokontany_name"],
                "lon": float(r["lon"]) if r["lon"] is not None else None,
                "lat": float(r["lat"]) if r["lat"] is not None else None,
                "bbox": None,
                "meta": {"code": r["code"], "sector": r["sector"], "status": r["status"]},
            }
        )
    return out


def _search_houses(
    cur: Any, user: AuthUser, commune: str | None, like: str, prefix: str, exact: str, limit: int
) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.lifecycle_status = 'actif'")
    if user.role == "observateur":
        clauses.append(
            "(h.id ILIKE %s OR h.name ILIKE %s OR COALESCE(h.address, '') ILIKE %s OR h.fokontany ILIKE %s OR h.commune ILIKE %s)"
        )
        params.extend([like, like, like, like, like])
    else:
        clauses.append(
            "(h.id ILIKE %s OR h.name ILIKE %s OR COALESCE(h.address, '') ILIKE %s "
            "OR COALESCE(h.owner_name, '') ILIKE %s OR h.fokontany ILIKE %s OR h.commune ILIKE %s)"
        )
        params.extend([like, like, like, like, like, like])

    if commune:
        clauses.append("h.commune = %s")
        params.append(commune)

    where_sql = "WHERE " + " AND ".join(clauses)
    cur.execute(
        f"""
        SELECT h.id, h.name, h.commune, h.fokontany, h.address, h.alert_level, h.lon, h.lat
        FROM houses h
        {where_sql}
        ORDER BY CASE WHEN LOWER(h.id) = %s THEN 0 WHEN h.id ILIKE %s OR h.name ILIKE %s THEN 1 ELSE 2 END, h.id ASC
        LIMIT %s
        """,
        params + [exact, prefix, prefix, limit],
    )
    out: list[dict[str, Any]] = []
    for r in cur.fetchall():
        title = r["name"] or r["id"]
        addr = f" • {r['address']}" if r.get("address") else ""
        out.append(
            {
                "kind": "house",
                "id": r["id"],
                "label": title,
                "subtitle": f"{r['id']} • {r['fokontany']} ({r['commune']}){addr}",
                "badge": "Bâtiment",
                "commune": r["commune"],
                "fokontany": r["fokontany"],
                "lon": float(r["lon"]),
                "lat": float(r["lat"]),
                "bbox": None,
                "meta": {"alert_level": r["alert_level"]},
            }
        )
    return out


def _search_forests(
    cur: Any, user: AuthUser, commune: str | None, like: str, prefix: str, exact: str, limit: int
) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "fz")
    clauses.append(
        "(fz.name ILIKE %s OR fz.code ILIKE %s OR fz.forest_type ILIKE %s OR fz.source ILIKE %s "
        "OR COALESCE(c.name, '') ILIKE %s OR COALESCE(f.name, '') ILIKE %s)"
    )
    params.extend([like, like, like, like, like, like])
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)

    where_sql = "WHERE " + " AND ".join(clauses)
    cur.execute(
        f"""
        SELECT fz.id, fz.code, fz.name, fz.forest_type, fz.source, fz.area_ha, fz.lon, fz.lat,
               COALESCE(c.name, 'District') AS commune_name, COALESCE(f.name, '') AS fokontany_name,
               ST_XMin(fz.geom) AS xmin, ST_YMin(fz.geom) AS ymin,
               ST_XMax(fz.geom) AS xmax, ST_YMax(fz.geom) AS ymax
        FROM forest_zones fz
        LEFT JOIN communes c ON c.id = fz.commune_id
        LEFT JOIN fokontany f ON f.id = fz.fokontany_id
        {where_sql}
        ORDER BY CASE WHEN LOWER(fz.name) = %s THEN 0 WHEN fz.name ILIKE %s THEN 1 ELSE 2 END,
                 fz.area_ha DESC
        LIMIT %s
        """,
        params + [exact, prefix, limit],
    )
    out: list[dict[str, Any]] = []
    for r in cur.fetchall():
        loc = r["commune_name"] + (f" / {r['fokontany_name']}" if r["fokontany_name"] else "")
        out.append(
            {
                "kind": "forest",
                "id": str(r["id"]),
                "label": r["name"],
                "subtitle": f"{loc} • {float(r['area_ha']):.1f} ha • {r['source']}",
                "badge": "Forêt",
                "commune": r["commune_name"],
                "fokontany": r["fokontany_name"],
                "lon": float(r["lon"]),
                "lat": float(r["lat"]),
                "bbox": _bbox_or_none(r),
                "meta": {"code": r["code"], "forest_type": r["forest_type"], "area_ha": float(r["area_ha"])},
            }
        )
    return out


def _search_water_bodies(
    cur: Any, user: AuthUser, commune: str | None, like: str, prefix: str, exact: str, limit: int
) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "wb")
    clauses.append(
        "(wb.name ILIKE %s OR wb.code ILIKE %s OR wb.water_type ILIKE %s OR wb.source ILIKE %s "
        "OR COALESCE(c.name, '') ILIKE %s OR COALESCE(f.name, '') ILIKE %s)"
    )
    params.extend([like, like, like, like, like, like])
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)

    where_sql = "WHERE " + " AND ".join(clauses)
    cur.execute(
        f"""
        SELECT wb.id, wb.code, wb.name, wb.water_type, wb.source, wb.area_ha, wb.lon, wb.lat,
               COALESCE(c.name, 'District') AS commune_name, COALESCE(f.name, '') AS fokontany_name,
               ST_XMin(wb.geom) AS xmin, ST_YMin(wb.geom) AS ymin,
               ST_XMax(wb.geom) AS xmax, ST_YMax(wb.geom) AS ymax
        FROM water_bodies wb
        LEFT JOIN communes c ON c.id = wb.commune_id
        LEFT JOIN fokontany f ON f.id = wb.fokontany_id
        {where_sql}
        ORDER BY CASE WHEN LOWER(wb.name) = %s THEN 0 WHEN wb.name ILIKE %s THEN 1 ELSE 2 END,
                 wb.area_ha DESC
        LIMIT %s
        """,
        params + [exact, prefix, limit],
    )
    out: list[dict[str, Any]] = []
    for r in cur.fetchall():
        loc = r["commune_name"] + (f" / {r['fokontany_name']}" if r["fokontany_name"] else "")
        out.append(
            {
                "kind": "water",
                "id": str(r["id"]),
                "label": r["name"],
                "subtitle": f"{loc} • {float(r['area_ha']):.1f} ha • {r['source']}",
                "badge": "Eau",
                "commune": r["commune_name"],
                "fokontany": r["fokontany_name"],
                "lon": float(r["lon"]),
                "lat": float(r["lat"]),
                "bbox": _bbox_or_none(r),
                "meta": {"code": r["code"], "water_type": r["water_type"], "area_ha": float(r["area_ha"])},
            }
        )
    return out


def search_territorial(
    user: AuthUser,
    query: str,
    kind: str | None = None,
    commune: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Recherche globale scindée par type d'entité dans le périmètre RBAC de l'utilisateur."""
    q = (query or "").strip()
    if not q:
        return {"query": "", "results": []}

    like = f"%{q}%"
    prefix = f"{q}%"
    exact = q.lower()
    cap = max(1, min(int(limit), 50))
    selected_kind = kind if kind in VALID_KINDS else None

    results: list[dict[str, Any]] = []
    with get_cursor(commit=False) as cur:
        if selected_kind in (None, "commune"):
            results.extend(_search_communes(cur, user, like, prefix, exact, cap if selected_kind else 4))
        if selected_kind in (None, "fokontany"):
            results.extend(_search_fokontany(cur, user, commune, like, prefix, exact, cap if selected_kind else 8))
        if selected_kind in (None, "infrastructure"):
            results.extend(_search_infrastructures(cur, user, commune, like, prefix, exact, cap if selected_kind else 5))
        if selected_kind in (None, "project"):
            results.extend(_search_projects(cur, user, commune, like, prefix, exact, cap if selected_kind else 4))
        if selected_kind in (None, "forest"):
            results.extend(_search_forests(cur, user, commune, like, prefix, exact, cap if selected_kind else 4))
        if selected_kind in (None, "water"):
            results.extend(_search_water_bodies(cur, user, commune, like, prefix, exact, cap if selected_kind else 4))
        if selected_kind in (None, "house"):
            results.extend(_search_houses(cur, user, commune, like, prefix, exact, cap if selected_kind else 6))

    return {"query": q, "results": results[:cap]}


def get_admin_boundary_geojson(user: AuthUser, kind: str, entity_id: int) -> dict[str, Any]:
    """Retourne le polygone de limite d'un Fokontany, Commune, massif forestier ou plan d'eau (RBAC)."""
    if kind not in ("fokontany", "commune", "forest", "water"):
        return {"type": "FeatureCollection", "features": []}

    with get_cursor(commit=False) as cur:
        if kind == "water":
            clauses, params = build_scope_clauses(user, "wb")
            clauses.append("wb.id = %s")
            params.append(entity_id)
            cur.execute(
                f"""
                SELECT wb.id, wb.code, wb.name, wb.water_type, wb.area_ha,
                       COALESCE(c.name, 'District') AS commune_name,
                       ST_AsGeoJSON(wb.geom) AS geom_json
                FROM water_bodies wb
                LEFT JOIN communes c ON c.id = wb.commune_id
                WHERE {' AND '.join(clauses)}
                LIMIT 1
                """,
                params,
            )
            row = cur.fetchone()
            if not row or not row["geom_json"]:
                return {"type": "FeatureCollection", "features": []}
            return {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "id": int(row["id"]),
                        "properties": {
                            "kind": "water",
                            "id": int(row["id"]),
                            "code": row["code"],
                            "name": row["name"],
                            "commune": row["commune_name"],
                            "area_ha": float(row["area_ha"] or 0.0),
                        },
                        "geometry": json.loads(row["geom_json"]),
                    }
                ],
            }
        if kind == "forest":
            clauses, params = build_scope_clauses(user, "fz")
            clauses.append("fz.id = %s")
            params.append(entity_id)
            cur.execute(
                f"""
                SELECT fz.id, fz.code, fz.name, fz.forest_type, fz.area_ha,
                       COALESCE(c.name, 'District') AS commune_name,
                       ST_AsGeoJSON(fz.geom) AS geom_json
                FROM forest_zones fz
                LEFT JOIN communes c ON c.id = fz.commune_id
                WHERE {' AND '.join(clauses)}
                LIMIT 1
                """,
                params,
            )
            row = cur.fetchone()
            if not row or not row["geom_json"]:
                return {"type": "FeatureCollection", "features": []}
            return {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "id": int(row["id"]),
                        "properties": {
                            "kind": "forest",
                            "id": int(row["id"]),
                            "code": row["code"],
                            "name": row["name"],
                            "commune": row["commune_name"],
                            "area_ha": float(row["area_ha"] or 0.0),
                        },
                        "geometry": json.loads(row["geom_json"]),
                    }
                ],
            }
        if kind == "fokontany":
            clauses = ["f.id = %s"]
            params: list[Any] = [entity_id]
            if user.role != "super_admin":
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

            cur.execute(
                f"""
                SELECT f.id, f.name, f.pcode, f.is_official, c.name AS commune_name,
                       ST_AsGeoJSON(
                           COALESCE(
                               f.geom,
                               (SELECT ST_Buffer(ST_ConvexHull(ST_Collect(h.geom)), 0.0012)
                                FROM houses h
                                WHERE h.fokontany_id = f.id AND h.lifecycle_status = 'actif' AND h.geom IS NOT NULL)
                           )
                       ) AS geom_json
                FROM fokontany f
                JOIN communes c ON c.id = f.commune_id
                WHERE {' AND '.join(clauses)}
                LIMIT 1
                """,
                params,
            )
            row = cur.fetchone()
            if not row or not row["geom_json"]:
                return {"type": "FeatureCollection", "features": []}
            return {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "id": int(row["id"]),
                        "properties": {
                            "kind": "fokontany",
                            "id": int(row["id"]),
                            "name": row["name"],
                            "commune": row["commune_name"],
                            "pcode": row["pcode"] or "",
                            "is_official": bool(row["is_official"]),
                        },
                        "geometry": json.loads(row["geom_json"]),
                    }
                ],
            }

        # kind == "commune"
        clauses = ["c.id = %s"]
        params = [entity_id]
        if user.role != "super_admin":
            if user.district_id is not None:
                clauses.append("c.district_id = %s")
                params.append(user.district_id)
            if user.role in ("maire", "chef_fokontany", "agent_terrain") and user.commune_id is not None:
                clauses.append("c.id = %s")
                params.append(user.commune_id)

        cur.execute(
            f"""
            SELECT c.id, c.code, c.name,
                   ST_AsGeoJSON(
                       COALESCE(
                           c.geom,
                           (SELECT ST_Union(f.geom) FROM fokontany f WHERE f.commune_id = c.id AND f.geom IS NOT NULL)
                       )
                   ) AS geom_json
            FROM communes c
            WHERE {' AND '.join(clauses)}
            LIMIT 1
            """,
            params,
        )
        row = cur.fetchone()
        if not row or not row["geom_json"]:
            return {"type": "FeatureCollection", "features": []}
        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": int(row["id"]),
                    "properties": {
                        "kind": "commune",
                        "id": int(row["id"]),
                        "name": row["name"],
                        "commune": row["name"],
                        "code": row["code"] or "",
                    },
                    "geometry": json.loads(row["geom_json"]),
                }
            ],
        }
