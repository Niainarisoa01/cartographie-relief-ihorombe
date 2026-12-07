"""Analytique spatiale Phase 2+ : zones isochrones/tampons et données graphiques (histogramme, donut, radar)."""

from __future__ import annotations

import json
from typing import Any

from db_pool import get_cursor
from security import AuthUser, build_scope_clauses


def get_accessibility_buffers_geojson(user: AuthUser, commune: str | None = None) -> dict[str, Any]:
    """Génère les zones tampons UTM (500 m eau potable, 5 km CSB/CHRD) en GeoJSON."""
    clauses, params = build_scope_clauses(user, "i")
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    base_where = (" AND " + " AND ".join(clauses)) if clauses else ""

    specs = (
        ("water_500m", "Points d'eau potable (< 500 m)", "i.infra_type = 'point_eau' AND i.status = 'operationnel'", 500.0),
        ("health_5km", "Santé CSB / CHRD (< 5 km)", "i.infra_type IN ('csb', 'chrd') AND i.status != 'ferme'", 5000.0),
    )
    features: list[dict[str, Any]] = []
    with get_cursor(commit=False) as cur:
        for zone_type, label, type_cond, dist_m in specs:
            cur.execute(
                f"""
                SELECT ST_AsGeoJSON(
                    ST_SimplifyPreserveTopology(
                        ST_Transform(ST_Union(ST_Buffer(i.geom_utm, %s)), 4326),
                        0.00025
                    )
                ) AS geom_json,
                COUNT(*) AS source_count
                FROM infrastructures i
                JOIN communes c ON c.id = i.commune_id
                WHERE {type_cond} {base_where}
                """,
                [dist_m] + params,
            )
            row = cur.fetchone()
            if row and row["geom_json"]:
                features.append(
                    {
                        "type": "Feature",
                        "properties": {
                            "zone_type": zone_type,
                            "label": label,
                            "radius_m": int(dist_m),
                            "source_count": int(row["source_count"] or 0),
                        },
                        "geometry": json.loads(row["geom_json"]),
                    }
                )
    return {"type": "FeatureCollection", "features": features}


def get_charts_analytics(user: AuthUser, commune: str | None = None) -> dict[str, Any]:
    """Agrège histogramme pentes, donut usages, barres territoriales et radar 6 axes."""
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.lifecycle_status = 'actif'")
    if commune:
        clauses.append("h.commune = %s")
        params.append(commune)
    where_sql = "WHERE " + " AND ".join(clauses)

    with get_cursor(commit=False) as cur:
        # 1. Histogramme des pentes
        cur.execute(
            f"""
            SELECT
                SUM(CASE WHEN h.slope_deg < 5.0 THEN 1 ELSE 0 END) AS flat_0_5,
                SUM(CASE WHEN h.slope_deg >= 5.0 AND h.slope_deg < 16.0 THEN 1 ELSE 0 END) AS mod_5_16,
                SUM(CASE WHEN h.slope_deg >= 16.0 AND h.slope_deg < 25.0 THEN 1 ELSE 0 END) AS steep_16_25,
                SUM(CASE WHEN h.slope_deg >= 25.0 THEN 1 ELSE 0 END) AS crit_25_plus,
                COUNT(*) AS total,
                SUM(CASE WHEN h.verification_status = 'verifie_terrain' THEN 1 ELSE 0 END) AS verified_cnt,
                SUM(CASE WHEN h.alert_level = 'normal' THEN 1 ELSE 0 END) AS normal_cnt
            FROM houses h {where_sql}
            """,
            params,
        )
        agg = cur.fetchone()
        total = max(1, int(agg["total"] or 0))
        slope_histogram = [
            {"label": "0 – 5° (Faible)", "count": int(agg["flat_0_5"] or 0), "tone": "ok"},
            {"label": "5 – 16° (Modérée)", "count": int(agg["mod_5_16"] or 0), "tone": "info"},
            {"label": "16 – 25° (Forte)", "count": int(agg["steep_16_25"] or 0), "tone": "warn"},
            {"label": ">= 25° (Critique)", "count": int(agg["crit_25_plus"] or 0), "tone": "danger"},
        ]

        # 2. Répartition des usages (Donut)
        cur.execute(
            f"""
            SELECT h.usage_type, COUNT(*) AS cnt
            FROM houses h {where_sql}
            GROUP BY h.usage_type
            ORDER BY cnt DESC
            """,
            params,
        )
        usage_breakdown = [{"usage_type": r["usage_type"], "count": int(r["cnt"])} for r in cur.fetchall()]

        # 3. Barres comparatives (Fokontany si commune sélectionnée, sinon Communes)
        group_col = "h.fokontany" if commune else "h.commune"
        cur.execute(
            f"""
            SELECT {group_col} AS label,
                   COUNT(*) AS total,
                   SUM(CASE WHEN h.verification_status = 'verifie_terrain' THEN 1 ELSE 0 END) AS verified,
                   SUM(CASE WHEN h.slope_deg >= 16.0 THEN 1 ELSE 0 END) AS high_slope,
                   SUM(CASE WHEN h.alert_level != 'normal' THEN 1 ELSE 0 END) AS alerts
            FROM houses h {where_sql}
            GROUP BY {group_col}
            ORDER BY total DESC
            LIMIT 13
            """,
            params,
        )
        bar_rows = [
            {
                "label": r["label"],
                "total": int(r["total"]),
                "verified": int(r["verified"]),
                "high_slope": int(r["high_slope"]),
                "alerts": int(r["alerts"]),
            }
            for r in cur.fetchall()
        ]

        # 4. Scores Radar 6 axes (0..100%)
        cur.execute(
            f"""
            WITH sh AS (SELECT h.geom_utm FROM houses h {where_sql})
            SELECT
                ROUND(100.0 * SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM infrastructures i WHERE i.infra_type = 'point_eau' AND i.status = 'operationnel'
                      AND ST_DWithin(sh.geom_utm, i.geom_utm, 500.0)
                ) THEN 1 ELSE 0 END) / GREATEST(COUNT(*), 1), 1) AS water_pct,
                ROUND(100.0 * SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM infrastructures i WHERE i.infra_type IN ('csb', 'chrd') AND i.status != 'ferme'
                      AND ST_DWithin(sh.geom_utm, i.geom_utm, 5000.0)
                ) THEN 1 ELSE 0 END) / GREATEST(COUNT(*), 1), 1) AS health_pct,
                ROUND(100.0 * SUM(CASE WHEN EXISTS (
                    SELECT 1 FROM infrastructures i WHERE i.infra_type IN ('epp', 'ceg', 'lycee') AND i.status != 'ferme'
                      AND ST_DWithin(sh.geom_utm, i.geom_utm, 2000.0)
                ) THEN 1 ELSE 0 END) / GREATEST(COUNT(*), 1), 1) AS school_pct
            FROM sh
            """,
            params,
        )
        acc = cur.fetchone()

    resilience_cnt = int(agg["flat_0_5"] or 0) + int(agg["mod_5_16"] or 0)
    radar_scores = [
        {"axis": "Vérifiés", "pct": round(100.0 * int(agg["verified_cnt"] or 0) / total, 1)},
        {"axis": "Eau <500m", "pct": float(acc["water_pct"] or 0.0)},
        {"axis": "CSB <5km", "pct": float(acc["health_pct"] or 0.0)},
        {"axis": "EPP <2km", "pct": float(acc["school_pct"] or 0.0)},
        {"axis": "Hors pente", "pct": round(100.0 * resilience_cnt / total, 1)},
        {"axis": "Normal", "pct": round(100.0 * int(agg["normal_cnt"] or 0) / total, 1)},
    ]

    return {
        "scope": commune or "District complet",
        "total_houses": int(agg["total"] or 0),
        "slope_histogram": slope_histogram,
        "usage_breakdown": usage_breakdown,
        "territorial_bars": bar_rows,
        "radar_scores": radar_scores,
    }


def get_forests_geojson(user: AuthUser, commune: str | None = None) -> dict[str, Any]:
    """Exporte les massifs forestiers (ESA WorldCover 10m + OSM) dans le périmètre RBAC."""
    clauses, params = build_scope_clauses(user, "fz")
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT fz.id, fz.code, fz.name, fz.forest_type, fz.source, fz.area_ha,
                   fz.lon, fz.lat,
                   COALESCE(c.name, '') AS commune_name,
                   COALESCE(f.name, '') AS fokontany_name,
                   ST_AsGeoJSON(fz.geom) AS geom_json
            FROM forest_zones fz
            LEFT JOIN communes c ON c.id = fz.commune_id
            LEFT JOIN fokontany f ON f.id = fz.fokontany_id
            {where_sql}
            ORDER BY fz.area_ha DESC
            """,
            params,
        )
        features = []
        for r in cur.fetchall():
            if not r["geom_json"]:
                continue
            features.append(
                {
                    "type": "Feature",
                    "id": int(r["id"]),
                    "properties": {
                        "id": int(r["id"]),
                        "code": r["code"],
                        "name": r["name"],
                        "forest_type": r["forest_type"],
                        "source": r["source"],
                        "area_ha": round(float(r["area_ha"] or 0.0), 2),
                        "commune": r["commune_name"],
                        "fokontany": r["fokontany_name"],
                        "lon": float(r["lon"]),
                        "lat": float(r["lat"]),
                    },
                    "geometry": json.loads(r["geom_json"]),
                }
            )
    return {"type": "FeatureCollection", "features": features}


def get_forests_stats(user: AuthUser, commune: str | None = None) -> dict[str, Any]:
    """Statistiques forestières agrégées (surface en ha, nombre de massifs, répartition par type)."""
    clauses, params = build_scope_clauses(user, "fz")
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT COUNT(*) AS count_zones,
                   COALESCE(ROUND(SUM(fz.area_ha)::numeric, 1), 0) AS total_ha
            FROM forest_zones fz
            LEFT JOIN communes c ON c.id = fz.commune_id
            {where_sql}
            """,
            params,
        )
        tot = cur.fetchone()
        cur.execute(
            f"""
            SELECT fz.forest_type, COUNT(*) AS cnt,
                   COALESCE(ROUND(SUM(fz.area_ha)::numeric, 1), 0) AS area_ha
            FROM forest_zones fz
            LEFT JOIN communes c ON c.id = fz.commune_id
            {where_sql}
            GROUP BY fz.forest_type
            ORDER BY area_ha DESC
            """,
            params,
        )
        by_type = [
            {"forest_type": r["forest_type"], "count": int(r["cnt"]), "area_ha": float(r["area_ha"] or 0.0)}
            for r in cur.fetchall()
        ]
    return {
        "scope": commune or "District complet",
        "count_zones": int(tot["count_zones"] or 0),
        "total_ha": float(tot["total_ha"] or 0.0),
        "by_type": by_type,
    }


def get_water_bodies_geojson(user: AuthUser, commune: str | None = None) -> dict[str, Any]:
    """Exporte les lacs, retenues et larges fleuves (OSM + ESA WorldCover 10m) dans le périmètre RBAC."""
    clauses, params = build_scope_clauses(user, "wb")
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT wb.id, wb.code, wb.name, wb.water_type, wb.source, wb.area_ha,
                   wb.lon, wb.lat,
                   COALESCE(c.name, '') AS commune_name,
                   COALESCE(f.name, '') AS fokontany_name,
                   ST_AsGeoJSON(wb.geom) AS geom_json
            FROM water_bodies wb
            LEFT JOIN communes c ON c.id = wb.commune_id
            LEFT JOIN fokontany f ON f.id = wb.fokontany_id
            {where_sql}
            ORDER BY wb.area_ha DESC
            """,
            params,
        )
        features = []
        for r in cur.fetchall():
            if not r["geom_json"]:
                continue
            features.append(
                {
                    "type": "Feature",
                    "id": int(r["id"]),
                    "properties": {
                        "id": int(r["id"]),
                        "code": r["code"],
                        "name": r["name"],
                        "water_type": r["water_type"],
                        "source": r["source"],
                        "area_ha": round(float(r["area_ha"] or 0.0), 2),
                        "commune": r["commune_name"],
                        "fokontany": r["fokontany_name"],
                        "lon": float(r["lon"]),
                        "lat": float(r["lat"]),
                    },
                    "geometry": json.loads(r["geom_json"]),
                }
            )
    return {"type": "FeatureCollection", "features": features}


def get_water_bodies_stats(user: AuthUser, commune: str | None = None) -> dict[str, Any]:
    """Statistiques agrégées des plans d'eau et larges fleuves (surface en ha, répartition)."""
    clauses, params = build_scope_clauses(user, "wb")
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT COUNT(*) AS count_bodies,
                   COALESCE(ROUND(SUM(wb.area_ha)::numeric, 1), 0) AS total_ha
            FROM water_bodies wb
            LEFT JOIN communes c ON c.id = wb.commune_id
            {where_sql}
            """,
            params,
        )
        tot = cur.fetchone()
        cur.execute(
            f"""
            SELECT wb.water_type, COUNT(*) AS cnt,
                   COALESCE(ROUND(SUM(wb.area_ha)::numeric, 1), 0) AS area_ha
            FROM water_bodies wb
            LEFT JOIN communes c ON c.id = wb.commune_id
            {where_sql}
            GROUP BY wb.water_type
            ORDER BY area_ha DESC
            """,
            params,
        )
        by_type = [
            {"water_type": r["water_type"], "count": int(r["cnt"]), "area_ha": float(r["area_ha"] or 0.0)}
            for r in cur.fetchall()
        ]
    return {
        "scope": commune or "District complet",
        "count_bodies": int(tot["count_bodies"] or 0),
        "total_ha": float(tot["total_ha"] or 0.0),
        "by_type": by_type,
    }
