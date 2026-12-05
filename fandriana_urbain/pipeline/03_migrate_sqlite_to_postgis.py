"""Migration non destructive : SQLite (fandriana.db) -> PostgreSQL + PostGIS.

- Conserve fandriana.db intact (lecture seule).
- Peuple districts, communes (13), fokontany (is_official=FALSE),
  houses (97 359 avec data_source, verification_status='non_verifie', is_heuristic_default=TRUE),
  house_events et comptes RBAC initiaux (Argon2id, mots de passe aléatoires 0600).
"""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import sys
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_values
from argon2 import PasswordHasher

PROJECT_DIR = Path(__file__).resolve().parent.parent
DB_SQLITE = PROJECT_DIR / "data" / "fandriana.db"
ENV_LOCAL = PROJECT_DIR / ".env.local"
ACCOUNTS_FILE = PROJECT_DIR / ".initial_accounts.txt"

ph = PasswordHasher()


def load_pg_dsn() -> str:
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"].replace("postgresql+psycopg2://", "postgresql://")
    if ENV_LOCAL.exists():
        for line in ENV_LOCAL.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATABASE_URL="):
                return line.split("=", 1)[1].strip().replace("postgresql+psycopg2://", "postgresql://")
    raise RuntimeError("DATABASE_URL introuvable")


def seed_territories(pg_cur) -> tuple[int, dict[str, int], dict[tuple[int, str], int]]:
    """Crée le district Fandriana, ses 13 communes et les fokontany associés."""
    communes_gj = PROJECT_DIR / "frontend" / "data" / "communes.geojson"
    fc = json.loads(communes_gj.read_text(encoding="utf-8"))

    # Géométrie du district = union des 13 communes
    pg_cur.execute("SELECT id FROM districts WHERE name = %s", ("Fandriana",))
    row = pg_cur.fetchone()
    if row:
        district_id = row[0]
    else:
        pg_cur.execute(
            """
            INSERT INTO districts (code, name, region_name)
            VALUES (%s, %s, %s)
            RETURNING id
            """,
            ("MDG.3.1.3", "Fandriana", "Amoron'i Mania"),
        )
        district_id = pg_cur.fetchone()[0]

    commune_map: dict[str, int] = {}
    for feat in fc.get("features", []):
        props = feat.get("properties", {})
        cname = str(props.get("NAME_4") or "").strip()
        ccode = str(props.get("GID_4") or cname)[:32]
        geom_json = json.dumps(feat["geometry"])
        pg_cur.execute(
            """
            INSERT INTO communes (district_id, code, name, geom)
            VALUES (%s, %s, %s, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)))
            ON CONFLICT (district_id, name) DO UPDATE
                SET geom = EXCLUDED.geom
            RETURNING id
            """,
            (district_id, ccode, cname, geom_json),
        )
        commune_map[cname] = pg_cur.fetchone()[0]

    # Mettre à jour l'emprise géométrique du district par union PostGIS
    pg_cur.execute(
        """
        UPDATE districts
        SET geom = (
            SELECT ST_Multi(ST_Union(geom)) FROM communes WHERE district_id = %s
        )
        WHERE id = %s
        """,
        (district_id, district_id),
    )

    # Extraire les couples distincts (commune, fokontany) depuis SQLite
    sq_conn = sqlite3.connect(f"file:{DB_SQLITE}?mode=ro", uri=True)
    pairs = sq_conn.execute("SELECT DISTINCT commune, fokontany FROM houses").fetchall()
    sq_conn.close()

    fkt_map: dict[tuple[int, str], int] = {}
    for cname, fname in pairs:
        cid = commune_map.get(cname)
        if cid is None:
            continue
        fcode = f"{cname[:4].upper()}-{len(fkt_map) + 1:03d}"[:32]
        pg_cur.execute(
            """
            INSERT INTO fokontany (commune_id, code, name, is_official)
            VALUES (%s, %s, %s, FALSE)
            ON CONFLICT (commune_id, name) DO UPDATE SET name = EXCLUDED.name
            RETURNING id
            """,
            (cid, fcode, fname),
        )
        fkt_map[(cid, fname)] = pg_cur.fetchone()[0]

    return district_id, commune_map, fkt_map


def seed_initial_users(pg_cur, district_id: int, commune_map: dict[str, int], fkt_map: dict[tuple[int, str], int]) -> None:
    """Crée les comptes RBAC initiaux avec mots de passe aléatoires Argon2id (jamais en dur)."""
    pg_cur.execute("SELECT COUNT(*) FROM users")
    if pg_cur.fetchone()[0] > 0:
        print("[MIG] Utilisateurs RBAC déjà présents, conservation.")
        return

    fandriana_cid = commune_map.get("Fandriana")
    milamaina_cid = commune_map.get("Milamaina")
    milamaina_fkt_id = fkt_map.get((milamaina_cid, "Milamaina")) if milamaina_cid else None

    specs = [
        ("admin_district", "Administrateur District", "super_admin", district_id, None, None),
        ("chef_district", "Chef de District Fandriana", "chef_district", district_id, None, None),
        ("maire_fandriana", "Maire Commune Fandriana", "maire", district_id, fandriana_cid, None),
        ("agent_milamaina", "Agent Terrain Milamaina", "agent_terrain", district_id, milamaina_cid, milamaina_fkt_id),
        ("observateur", "Observateur Régional", "observateur", district_id, None, None),
    ]

    lines = ["# Comptes initiaux générés lors de la migration Phase 0 (changer après connexion)\n"]
    for username, full_name, role, did, cid, fid in specs:
        raw_pw = secrets.token_urlsafe(14)
        pw_hash = ph.hash(raw_pw)
        pg_cur.execute(
            """
            INSERT INTO users (username, full_name, password_hash, role, district_id, commune_id, fokontany_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (username, full_name, pw_hash, role, did, cid, fid),
        )
        lines.append(f"{username} ({role}) : {raw_pw}\n")

    ACCOUNTS_FILE.write_text("".join(lines), encoding="utf-8")
    os.chmod(ACCOUNTS_FILE, 0o600)
    print(f"[OK] 5 comptes RBAC Argon2id créés (identifiants enregistrés 0600 dans {ACCOUNTS_FILE.name}).")


def migrate_houses_and_events(
    pg_cur,
    district_id: int,
    commune_map: dict[str, int],
    fkt_map: dict[tuple[int, str], int],
) -> tuple[int, int]:
    """Migre toutes les maisons et événements de SQLite vers PostGIS sans perte."""
    pg_cur.execute("SELECT COUNT(*) FROM houses")
    existing = pg_cur.fetchone()[0]
    if existing > 0:
        print(f"[MIG] Table houses contient déjà {existing:,} lignes. Migration ignorée.")
        return existing, 0

    sq_conn = sqlite3.connect(f"file:{DB_SQLITE}?mode=ro", uri=True)
    sq_conn.row_factory = sqlite3.Row
    total_sq = sq_conn.execute("SELECT COUNT(*) FROM houses").fetchone()[0]

    print(f"[MIG] Migration de {total_sq:,} maisons SQLite -> PostGIS...")
    cur = sq_conn.execute("SELECT * FROM houses ORDER BY id ASC")

    batch_size = 5000
    migrated = 0
    insert_sql = """
        INSERT INTO houses (
            id, district_id, commune_id, fokontany_id,
            osm_id, plus_code, name, commune, fokontany, address,
            lon, lat, area_m2, elevation_m, slope_deg, confidence,
            geom, geom_utm,
            usage_type, building_condition, levels, occupants,
            owner_name, phone, water_status, electricity_status,
            sanitation_status, tax_status, alert_level, notes,
            data_source, verification_status, is_heuristic_default,
            verified_by, verified_at, created_at, updated_at
        ) VALUES %s
    """
    template = (
        "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
        "%s, %s, %s, %s, %s, %s, "
        "ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), "
        "ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), 32738), "
        "%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
        "%s, 'non_verifie', TRUE, NULL, NULL, %s, %s)"
    )

    while True:
        rows = cur.fetchmany(batch_size)
        if not rows:
            break
        values = []
        for r in rows:
            cid = commune_map[r["commune"]]
            fid = fkt_map.get((cid, r["fokontany"]))
            src = "osm" if r["osm_id"] else "open_buildings_v3"
            gjson = r["geometry_json"]
            values.append(
                (
                    r["id"],
                    district_id,
                    cid,
                    fid,
                    r["osm_id"],
                    r["plus_code"],
                    r["name"],
                    r["commune"],
                    r["fokontany"],
                    r["address"],
                    r["lon"],
                    r["lat"],
                    r["area_m2"],
                    r["elevation_m"],
                    r["slope_deg"],
                    r["confidence"],
                    gjson,
                    gjson,
                    r["usage_type"],
                    r["building_condition"],
                    r["levels"],
                    r["occupants"],
                    r["owner_name"],
                    r["phone"],
                    r["water_status"],
                    r["electricity_status"],
                    r["sanitation_status"],
                    r["tax_status"],
                    r["alert_level"],
                    r["notes"],
                    src,
                    r["created_at"],
                    r["updated_at"],
                )
            )
        execute_values(pg_cur, insert_sql, values, template=template, page_size=1000)
        migrated += len(values)
        print(f"[MIG] ... {migrated:,} / {total_sq:,}")

    # Migration des événements existants
    ev_rows = sq_conn.execute("SELECT * FROM house_events ORDER BY id ASC").fetchall()
    ev_values = [
        (r["house_id"], r["event_type"], r["severity"], r["description"], r["reporter"], r["created_at"])
        for r in ev_rows
    ]
    if ev_values:
        execute_values(
            pg_cur,
            "INSERT INTO house_events (house_id, event_type, severity, description, reporter, created_at) VALUES %s",
            ev_values,
            page_size=2000,
        )
    sq_conn.close()

    pg_cur.execute("SELECT COUNT(*) FROM houses")
    pg_count = pg_cur.fetchone()[0]
    if pg_count != total_sq:
        raise RuntimeError(f"Incohérence de migration : SQLite={total_sq}, PostGIS={pg_count}")

    pg_cur.execute(
        """
        INSERT INTO audit_logs (username, user_role, action, entity_type, entity_id, diff_after)
        VALUES ('migration_script', 'system', 'MIGRATE', 'houses', 'Fandriana', %s::jsonb)
        """,
        (json.dumps({"houses_migrated": pg_count, "events_migrated": len(ev_values), "verification_status": "non_verifie"}),),
    )
    print(f"[OK] Migration vérifiée : {pg_count:,} maisons et {len(ev_values):,} événements dans PostGIS.")
    return pg_count, len(ev_values)


def main() -> None:
    if not DB_SQLITE.exists():
        raise FileNotFoundError(f"Base SQLite introuvable : {DB_SQLITE}")
    dsn = load_pg_dsn()
    with psycopg2.connect(dsn) as conn:
        with conn.cursor() as cur:
            district_id, commune_map, fkt_map = seed_territories(cur)
            seed_initial_users(cur, district_id, commune_map, fkt_map)
            migrate_houses_and_events(cur, district_id, commune_map, fkt_map)
        conn.commit()


if __name__ == "__main__":
    main()
