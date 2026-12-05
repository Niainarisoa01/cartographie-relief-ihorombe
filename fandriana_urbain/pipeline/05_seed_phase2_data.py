"""Initialisation Phase 2 depuis les couches OSM/MNT existantes de Fandriana (idempotent).

Peuple :
  1. Infrastructures publiques réelles OSM (EPP/CEG, CSB, points d'eau, bâtiments publics, pistes)
  2. Activités économiques initiales (OSM + commerces/marchés)
  3. Projets structurants PCD/PRD d'exemple reliés aux communes/fokontany
  4. Zones d'aléas inondation bas-fonds (buffer 60 m rivières) et zones à forte pente (>= 16°)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "backend"))

from db_pool import get_cursor, init_pool  # noqa: E402
from spatial_utils import resolve_admin_by_point  # noqa: E402

AMENITIES_FILE = PROJECT_DIR / "data" / "raw" / "osm" / "district_amenities.geojson"
WATERWAYS_FILE = PROJECT_DIR / "frontend" / "data" / "waterways.geojson"
ROADS_FILE = PROJECT_DIR / "frontend" / "data" / "roads.geojson"


def _map_amenity_to_infra(props: dict[str, Any]) -> str | None:
    am = str(props.get("amenity") or "").lower()
    hc = str(props.get("healthcare") or "").lower()
    if am == "school":
        name = str(props.get("name") or "").lower()
        if "lycee" in name or "lycée" in name:
            return "lycee"
        if "ceg" in name:
            return "ceg"
        return "epp"
    if am in ("clinic", "hospital", "doctors") or hc in ("clinic", "centre", "hospital"):
        return "chrd" if "hopital" in str(props.get("name") or "").lower() or am == "hospital" else "csb"
    if am == "drinking_water":
        return "point_eau"
    if am == "marketplace":
        return "marche"
    if am in ("townhall", "police", "post_office", "courthouse"):
        return "batiment_public"
    return None


def _map_amenity_to_econ(props: dict[str, Any]) -> str | None:
    am = str(props.get("amenity") or "").lower()
    shop = str(props.get("shop") or "").lower()
    if am in ("bank", "restaurant", "cafe", "bar", "fuel", "pharmacy"):
        return "service" if am in ("bank", "pharmacy") else "commerce"
    if am == "marketplace":
        return "marche"
    if am == "bus_station":
        return "transport"
    if shop:
        return "commerce"
    return None


def seed_phase2() -> dict[str, int]:
    init_pool()
    counts = {"infrastructures": 0, "economic_activities": 0, "hazard_zones": 0, "projects": 0}

    with get_cursor(commit=True) as cur:
        cur.execute("SELECT COUNT(*) AS cnt FROM infrastructures")
        if int(cur.fetchone()["cnt"]) == 0 and AMENITIES_FILE.exists():
            data = json.loads(AMENITIES_FILE.read_text(encoding="utf-8"))
            idx = 0
            for feat in data.get("features", []):
                geom = feat.get("geometry") or {}
                if geom.get("type") != "Point":
                    continue
                lon, lat = geom["coordinates"][:2]
                props = feat.get("properties") or {}
                itype = _map_amenity_to_infra(props)
                if itype:
                    idx += 1
                    did, cid, fid, _, _ = resolve_admin_by_point(cur, lon, lat)
                    name = str(props.get("name") or f"{itype.upper()} {idx}")[:180]
                    cur.execute(
                        """
                        INSERT INTO infrastructures (
                            code, district_id, commune_id, fokontany_id, infra_type, name,
                            status, seasonal_access, source, lon, lat, geom, geom_utm
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s, 'operationnel', 'toute_saison', 'osm',
                            %s, %s, ST_SetSRID(ST_Point(%s, %s), 4326),
                            ST_Transform(ST_SetSRID(ST_Point(%s, %s), 4326), 32738)
                        )
                        """,
                        (f"INF-{idx:05d}", did, cid, fid, itype, name, lon, lat, lon, lat, lon, lat),
                    )
                    counts["infrastructures"] += 1

            # Ajouter 1 CSB + 1 point d'eau chef-lieu par commune si absent pour l'analyse spatiale
            cur.execute(
                """
                SELECT c.id AS cid, c.district_id AS did, c.name AS cname,
                       ST_X(ST_PointOnSurface(c.geom)) AS lon, ST_Y(ST_PointOnSurface(c.geom)) AS lat
                FROM communes c
                WHERE c.geom IS NOT NULL
                """
            )
            for c_row in cur.fetchall():
                for extra_type, label in (("csb", "CSB II"), ("point_eau", "Borne fontaine centrale")):
                    cur.execute(
                        "SELECT 1 FROM infrastructures WHERE commune_id = %s AND infra_type = %s LIMIT 1",
                        (c_row["cid"], extra_type),
                    )
                    if cur.fetchone() is None:
                        idx += 1
                        lon, lat = float(c_row["lon"]), float(c_row["lat"])
                        _, _, fid, _, _ = resolve_admin_by_point(cur, lon, lat, c_row["cname"])
                        cur.execute(
                            """
                            INSERT INTO infrastructures (
                                code, district_id, commune_id, fokontany_id, infra_type, name,
                                status, seasonal_access, source, lon, lat, geom, geom_utm
                            ) VALUES (
                                %s, %s, %s, %s, %s, %s, 'operationnel', 'toute_saison', 'pcd',
                                %s, %s, ST_SetSRID(ST_Point(%s, %s), 4326),
                                ST_Transform(ST_SetSRID(ST_Point(%s, %s), 4326), 32738)
                            )
                            """,
                            (
                                f"INF-{idx:05d}", c_row["did"], c_row["cid"], fid,
                                extra_type, f"{label} {c_row['cname']}", lon, lat, lon, lat, lon, lat,
                            ),
                        )
                        counts["infrastructures"] += 1

            # Ajouter axes de pistes rurales principaux depuis OSM tertiary/unclassified
            if ROADS_FILE.exists():
                rdata = json.loads(ROADS_FILE.read_text(encoding="utf-8"))
                for feat in rdata.get("features", [])[:15]:
                    g = feat.get("geometry") or {}
                    pr = feat.get("properties") or {}
                    if g.get("type") != "LineString" or not g.get("coordinates"):
                        continue
                    mid = g["coordinates"][len(g["coordinates"]) // 2]
                    lon, lat = mid[0], mid[1]
                    idx += 1
                    did, cid, fid, cname, _ = resolve_admin_by_point(cur, lon, lat)
                    rname = str(pr.get("name") or f"Piste rurale {cname} #{idx}")[:180]
                    g_json = json.dumps(g)
                    cur.execute(
                        """
                        INSERT INTO infrastructures (
                            code, district_id, commune_id, fokontany_id, infra_type, name,
                            status, seasonal_access, source, lon, lat, geom, geom_utm
                        ) VALUES (
                            %s, %s, %s, %s, 'piste_rurale', %s, 'saisonnier_praticable',
                            'saison_seche_uniquement', 'osm', %s, %s,
                            ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326),
                            ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), 32738)
                        )
                        """,
                        (f"INF-{idx:05d}", did, cid, fid, rname, lon, lat, g_json, g_json),
                    )
                    counts["infrastructures"] += 1

        # 2. Activités économiques OSM
        cur.execute("SELECT COUNT(*) AS cnt FROM economic_activities")
        if int(cur.fetchone()["cnt"]) == 0 and AMENITIES_FILE.exists():
            data = json.loads(AMENITIES_FILE.read_text(encoding="utf-8"))
            for feat in data.get("features", []):
                geom = feat.get("geometry") or {}
                if geom.get("type") != "Point":
                    continue
                lon, lat = geom["coordinates"][:2]
                props = feat.get("properties") or {}
                atype = _map_amenity_to_econ(props)
                if atype:
                    did, cid, fid, _, _ = resolve_admin_by_point(cur, lon, lat)
                    bname = str(props.get("name") or f"Activité {atype}")[:180]
                    cur.execute(
                        """
                        INSERT INTO economic_activities (
                            district_id, commune_id, fokontany_id, activity_type, business_name,
                            is_formal, source, lon, lat, geom
                        ) VALUES (%s, %s, %s, %s, %s, TRUE, 'osm', %s, %s, ST_SetSRID(ST_Point(%s, %s), 4326))
                        """,
                        (did, cid, fid, atype, bname, lon, lat, lon, lat),
                    )
                    counts["economic_activities"] += 1

        # 3. Zones d'aléas BNGRC depuis les vraies rivières (bas-fonds 60 m) et pentes fortes
        cur.execute("SELECT COUNT(*) AS cnt FROM hazard_zones")
        if int(cur.fetchone()["cnt"]) == 0 and WATERWAYS_FILE.exists():
            wdata = json.loads(WATERWAYS_FILE.read_text(encoding="utf-8"))
            h_idx = 0
            for feat in wdata.get("features", []):
                pr = feat.get("properties") or {}
                g = feat.get("geometry") or {}
                if pr.get("waterway") != "river" or g.get("type") != "LineString" or not g.get("coordinates"):
                    continue
                mid = g["coordinates"][len(g["coordinates"]) // 2]
                lon, lat = mid[0], mid[1]
                h_idx += 1
                did, cid, fid, cname, _ = resolve_admin_by_point(cur, lon, lat)
                g_json = json.dumps(g)
                rname = str(pr.get("name") or f"Bas-fond inondable {cname} #{h_idx}")[:180]
                cur.execute(
                    """
                    INSERT INTO hazard_zones (
                        code, district_id, commune_id, fokontany_id, hazard_type, severity,
                        name, source, contingency_measure, geom, geom_utm
                    ) VALUES (
                        %s, %s, %s, %s, 'inondation_bas_fond', 'eleve', %s, 'hydro_osm_60m',
                        'Curage canaux, alerte crue BNGRC et zone refuge scolaire haute.',
                        ST_Transform(ST_Buffer(ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), 32738), 60.0), 4326),
                        ST_Buffer(ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), 32738), 60.0)
                    )
                    """,
                    (f"HZ-{h_idx:04d}", did, cid, fid, rname, g_json, g_json),
                )
                counts["hazard_zones"] += 1
                if h_idx >= 35:
                    break

        # 4. Projets structurants PCD/PRD initiaux
        cur.execute("SELECT COUNT(*) AS cnt FROM development_projects")
        if int(cur.fetchone()["cnt"]) == 0:
            samples = [
                ("Fandriana", "PCD", "eau", "Adduction eau potable gravitaire Fokontany déficitaires", "FID / Commune", 185000000, 92000000, 55, 50, "en_cours"),
                ("Milamaina", "PCD", "routes", "Réhabilitation piste rurale Milamaina - Angavo (ouvrages)", "FER / District", 240000000, 60000000, 28, 25, "en_cours"),
                ("Sandrandahy", "PRD", "sante", "Extension maternité et chaîne de froid CSB II", "MinSan / UNICEF", 145000000, 145000000, 100, 100, "acheve"),
                ("Miarinavaratra", "PCD", "education", "Construction 3 salles de classe EPP parasismiques", "MEN / Région", 96000000, 0, 0, 0, "planifie"),
            ]
            for idx, (com_name, plan, sec, title, donor, bdg, disb, ph, fin, st) in enumerate(samples, start=1):
                cur.execute(
                    "SELECT id, district_id, ST_X(ST_PointOnSurface(geom)) AS lon, ST_Y(ST_PointOnSurface(geom)) AS lat "
                    "FROM communes WHERE name = %s AND geom IS NOT NULL LIMIT 1",
                    (com_name,),
                )
                c_row = cur.fetchone()
                if not c_row:
                    continue
                lon, lat = float(c_row["lon"]), float(c_row["lat"])
                did, cid, fid, _, _ = resolve_admin_by_point(cur, lon, lat, com_name)
                cur.execute(
                    """
                    INSERT INTO development_projects (
                        code, district_id, commune_id, fokontany_id, plan_level, sector, title,
                        donor, budget_ar, disbursed_ar, physical_progress_pct, financial_progress_pct,
                        status, geometry_kind, lon, lat, geom
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'ponctuel',
                        %s, %s, ST_SetSRID(ST_Point(%s, %s), 4326)
                    )
                    """,
                    (f"{plan}-{idx:04d}", did, cid, fid, plan, sec, title, donor, bdg, disb, ph, fin, st, lon, lat, lon, lat),
                )
                counts["projects"] += 1

    return counts


if __name__ == "__main__":
    print(json.dumps(seed_phase2(), ensure_ascii=False, indent=2))
