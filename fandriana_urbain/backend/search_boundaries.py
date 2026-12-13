"""Limites GeoJSON (Fokontany, Commune, massif forestier, plan d'eau) filtrées par le périmètre RBAC."""

from __future__ import annotations

import json
from typing import Any

from db_pool import get_cursor
from security import AuthUser, build_scope_clauses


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
