"""Import officiel des limites Fokontany (BNGRC/FTM/OCHA COD-AB) et jointure spatiale PostGIS.

Usage :
  python fandriana_urbain/pipeline/04_import_fokontany.py --district "Fandriana"
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
import zipfile
from pathlib import Path
from typing import Any

from psycopg2.extras import RealDictCursor

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "backend"))

from db_pool import get_cursor, init_pool, write_audit  # noqa: E402
from security import AuthUser  # noqa: E402

COD_AB_DIR = PROJECT_DIR / "data" / "raw" / "cod_ab"
DEFAULT_GEOJSON = COD_AB_DIR / "mdg_admin4.geojson"
DEFAULT_ZIP = COD_AB_DIR / "mdg_admin_boundaries.geojson.zip"


def _norm(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return "".join(ch for ch in ascii_str.lower() if ch.isalnum())


def _ensure_geojson(path: Path) -> Path:
    if path.exists():
        return path
    if DEFAULT_ZIP.exists():
        with zipfile.ZipFile(DEFAULT_ZIP, "r") as zf:
            zf.extract("mdg_admin4.geojson", path.parent)
        return path
    raise FileNotFoundError(
        f"Fichier ADM4 introuvable : {path}. Télécharger d'abord mdg_admin_boundaries.geojson.zip."
    )


def _match_commune_id(
    cur: RealDictCursor,
    district_id: int,
    adm3_name: str,
    geom_json: str,
    communes_by_norm: dict[str, int],
) -> int | None:
    key = _norm(adm3_name)
    if key in communes_by_norm:
        return communes_by_norm[key]
    for c_norm, cid in communes_by_norm.items():
        if key.endswith(c_norm) or c_norm.endswith(key):
            return cid
    cur.execute(
        """
        SELECT id
        FROM communes
        WHERE district_id = %s AND geom IS NOT NULL
          AND ST_Intersects(geom, ST_MakeValid(ST_GeomFromGeoJSON(%s)))
        ORDER BY ST_Area(ST_Intersection(geom, ST_MakeValid(ST_GeomFromGeoJSON(%s)))) DESC
        LIMIT 1
        """,
        (district_id, geom_json, geom_json),
    )
    row = cur.fetchone()
    return int(row["id"]) if row else None


def import_official_fokontany(
    district_name: str = "Fandriana",
    geojson_path: Path = DEFAULT_GEOJSON,
) -> dict[str, Any]:
    src_path = _ensure_geojson(geojson_path)
    data = json.loads(src_path.read_text(encoding="utf-8"))
    target_norm = _norm(district_name)

    features = [
        f
        for f in data.get("features", [])
        if _norm(str(f.get("properties", {}).get("adm2_name", ""))) == target_norm
    ]
    if not features:
        raise RuntimeError(f"Aucun Fokontany trouvé pour le district '{district_name}' dans {src_path}.")

    init_pool()
    imported = 0
    reassigned_houses = 0
    fallback_houses = 0

    with get_cursor(commit=True) as cur:
        cur.execute("SELECT id, name FROM districts WHERE LOWER(name) = LOWER(%s) LIMIT 1", (district_name,))
        d_row = cur.fetchone()
        if d_row is None:
            raise RuntimeError(f"District '{district_name}' absent de la base PostGIS.")
        district_id = int(d_row["id"])

        cur.execute("SELECT id, name FROM communes WHERE district_id = %s", (district_id,))
        communes = cur.fetchall()
        communes_by_norm = {_norm(r["name"]): int(r["id"]) for r in communes}

        for feat in features:
            props = feat.get("properties") or {}
            geom = feat.get("geometry")
            if not geom:
                continue
            geom_json = json.dumps(geom)
            adm4_name = str(props.get("adm4_name") or "").strip()
            adm4_pcode = str(props.get("adm4_pcode") or "").strip()
            adm3_name = str(props.get("adm3_name") or "").strip()
            if not adm4_name:
                continue

            commune_id = _match_commune_id(cur, district_id, adm3_name, geom_json, communes_by_norm)
            if commune_id is None:
                continue

            cur.execute(
                """
                INSERT INTO fokontany (commune_id, code, pcode, name, is_official, source, geom, updated_at)
                VALUES (
                    %s, %s, %s, %s, TRUE, 'BNGRC/FTM/OCHA-COD-AB',
                    ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)), 3)),
                    NOW()
                )
                ON CONFLICT (commune_id, name) DO UPDATE SET
                    code = EXCLUDED.code,
                    pcode = EXCLUDED.pcode,
                    is_official = TRUE,
                    source = EXCLUDED.source,
                    geom = EXCLUDED.geom,
                    updated_at = NOW()
                """,
                (commune_id, adm4_pcode or adm4_name[:32], adm4_pcode, adm4_name, geom_json),
            )
            imported += 1

        # 1) Jointure spatiale exacte PostGIS ST_Contains sur le centroïde de surface de chaque bâtiment
        cur.execute(
            """
            WITH matched AS (
                SELECT DISTINCT ON (h.id)
                    h.id AS house_id,
                    f.id AS new_fkt_id,
                    f.name AS new_fkt_name,
                    f.commune_id AS new_commune_id,
                    c.name AS new_commune_name
                FROM houses h
                JOIN fokontany f
                  ON f.is_official = TRUE
                 AND f.geom IS NOT NULL
                 AND ST_Contains(f.geom, ST_PointOnSurface(h.geom))
                JOIN communes c ON c.id = f.commune_id
                WHERE h.district_id = %s AND h.lifecycle_status = 'actif'
                ORDER BY h.id, (f.commune_id = h.commune_id) DESC, f.id
            )
            UPDATE houses h
            SET fokontany_id = m.new_fkt_id,
                fokontany = m.new_fkt_name,
                commune_id = m.new_commune_id,
                commune = m.new_commune_name
            FROM matched m
            WHERE h.id = m.house_id
            """,
            (district_id,),
        )
        reassigned_houses = cur.rowcount

        # 2) Bâtiments restants (bordure de polygone ou lisière) -> Fokontany officiel le plus proche dans la commune
        cur.execute(
            """
            WITH remaining AS (
                SELECT h.id AS house_id,
                       (
                           SELECT f.id
                           FROM fokontany f
                           WHERE f.is_official = TRUE
                             AND f.geom IS NOT NULL
                             AND f.commune_id = h.commune_id
                           ORDER BY ST_Distance(f.geom, ST_PointOnSurface(h.geom)) ASC
                           LIMIT 1
                       ) AS nearest_fkt_id
                FROM houses h
                LEFT JOIN fokontany cur_f ON cur_f.id = h.fokontany_id
                WHERE h.district_id = %s
                  AND h.lifecycle_status = 'actif'
                  AND (
                      cur_f.id IS NULL
                      OR cur_f.geom IS NULL
                      OR NOT ST_Contains(cur_f.geom, ST_PointOnSurface(h.geom))
                  )
            )
            UPDATE houses h
            SET fokontany_id = f.id,
                fokontany = f.name
            FROM remaining r
            JOIN fokontany f ON f.id = r.nearest_fkt_id
            WHERE h.id = r.house_id AND r.nearest_fkt_id IS NOT NULL
            """,
            (district_id,),
        )
        fallback_houses = cur.rowcount

        # 3) Rattacher les utilisateurs liés aux anciens fokontany non officiels avant nettoyage
        cur.execute(
            """
            UPDATE users u
            SET fokontany_id = (
                SELECT f2.id
                FROM fokontany f2
                WHERE f2.commune_id = u.commune_id AND f2.is_official = TRUE
                ORDER BY (LOWER(f2.name) = LOWER(old_f.name)) DESC, f2.id
                LIMIT 1
            )
            FROM fokontany old_f
            WHERE u.fokontany_id = old_f.id AND old_f.is_official = FALSE
            """
        )

        # 4) Supprimer les anciens fokontany heuristiques sans géométrie désormais obsolètes
        cur.execute(
            """
            DELETE FROM fokontany f
            USING communes c
            WHERE f.commune_id = c.id
              AND c.district_id = %s
              AND f.is_official = FALSE
              AND NOT EXISTS (SELECT 1 FROM houses h WHERE h.fokontany_id = f.id)
              AND NOT EXISTS (SELECT 1 FROM users u WHERE u.fokontany_id = f.id)
            """,
            (district_id,),
        )
        pruned_old = cur.rowcount

        system_actor = AuthUser(0, "pipeline_cli", "Pipeline CLI", "super_admin", district_id, None, None, "")
        summary = {
            "district": district_name,
            "official_fokontany_imported": imported,
            "houses_matched_st_contains": reassigned_houses,
            "houses_matched_nearest_boundary": fallback_houses,
            "old_heuristic_fokontany_pruned": pruned_old,
        }
        write_audit(cur, system_actor, "IMPORT_FOKONTANY", "fokontany", district_name, None, summary, "127.0.0.1")

    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import officiel Fokontany + jointure spatiale PostGIS")
    parser.add_argument("--district", default="Fandriana")
    parser.add_argument("--geojson", type=Path, default=DEFAULT_GEOJSON)
    args = parser.parse_args()
    result = import_official_fokontany(args.district, args.geojson)
    print(json.dumps(result, ensure_ascii=False, indent=2))
