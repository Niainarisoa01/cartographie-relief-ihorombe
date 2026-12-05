"""Couche d'accès PostgreSQL + PostGIS avec RBAC territorial, audit immuable et export QGIS."""

from __future__ import annotations

import json
import math
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool
from osgeo import ogr, osr

from schemas import EventCreate, HouseCreate, HouseUpdate, UserCreate
from security import (
    AuthUser,
    assert_can_write_scope,
    build_scope_clauses,
    generate_session_tokens,
    hash_password,
    hash_session_token,
    mask_pii_if_observer,
    verify_password,
)

PROJECT_DIR = Path(__file__).resolve().parent.parent
ENV_LOCAL = PROJECT_DIR / ".env.local"

UPDATABLE_COLUMNS = (
    "name",
    "address",
    "usage_type",
    "building_condition",
    "levels",
    "occupants",
    "owner_name",
    "phone",
    "water_status",
    "electricity_status",
    "sanitation_status",
    "tax_status",
    "alert_level",
    "notes",
)

_POOL: ThreadedConnectionPool | None = None


def get_dsn() -> str:
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"].replace("postgresql+psycopg2://", "postgresql://")
    if ENV_LOCAL.exists():
        for line in ENV_LOCAL.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATABASE_URL="):
                return line.split("=", 1)[1].strip().replace("postgresql+psycopg2://", "postgresql://")
    raise RuntimeError("DATABASE_URL non configuré.")


def init_pool(dsn: str | None = None) -> ThreadedConnectionPool:
    global _POOL
    if _POOL is None:
        _POOL = ThreadedConnectionPool(1, 20, dsn or get_dsn())
    return _POOL


def close_pool() -> None:
    global _POOL
    if _POOL is not None:
        _POOL.closeall()
        _POOL = None


@contextmanager
def get_cursor(commit: bool = False) -> Iterator[RealDictCursor]:
    pool = init_pool()
    conn = pool.getconn()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        if commit:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


def _write_audit(
    cur: RealDictCursor,
    user: AuthUser | None,
    action: str,
    entity_type: str,
    entity_id: str,
    diff_before: dict[str, Any] | None,
    diff_after: dict[str, Any] | None,
    ip_address: str = "",
) -> None:
    cur.execute(
        """
        INSERT INTO audit_logs (
            user_id, username, user_role, action, entity_type, entity_id,
            diff_before, diff_after, ip_address
        ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
        """,
        (
            user.id if user else None,
            user.username if user else "system",
            user.role if user else "system",
            action,
            entity_type,
            entity_id,
            json.dumps(diff_before, default=str) if diff_before is not None else None,
            json.dumps(diff_after, default=str) if diff_after is not None else None,
            ip_address,
        ),
    )


# ---------------------------------------------------------------------------
# Authentification & Gestion des sessions
# ---------------------------------------------------------------------------

def authenticate_user(
    username: str, password: str, ip_address: str = "", user_agent: str = ""
) -> tuple[AuthUser, str] | None:
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT id, username, full_name, password_hash, role,
                   district_id, commune_id, fokontany_id, is_active
            FROM users
            WHERE username = %s
            """,
            (username.strip(),),
        )
        row = cur.fetchone()
        if not row or not row["is_active"] or not verify_password(row["password_hash"], password):
            _write_audit(
                cur,
                None,
                "LOGIN_FAILED",
                "user",
                username.strip()[:64],
                None,
                {"reason": "invalid_credentials"},
                ip_address,
            )
            return None

        raw_token, token_hash, csrf_token, expires_at = generate_session_tokens()
        cur.execute(
            """
            INSERT INTO user_sessions (token_hash, user_id, csrf_token, expires_at, ip_address, user_agent)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (token_hash, row["id"], csrf_token, expires_at, ip_address[:64], user_agent[:250]),
        )
        auth_user = AuthUser(
            id=row["id"],
            username=row["username"],
            full_name=row["full_name"],
            role=row["role"],
            district_id=row["district_id"],
            commune_id=row["commune_id"],
            fokontany_id=row["fokontany_id"],
            csrf_token=csrf_token,
        )
        _write_audit(cur, auth_user, "LOGIN", "user", str(row["id"]), None, {"role": row["role"]}, ip_address)
        return auth_user, raw_token


def get_session_user(raw_token: str) -> AuthUser | None:
    if not raw_token:
        return None
    token_hash = hash_session_token(raw_token)
    with get_cursor(commit=False) as cur:
        cur.execute(
            """
            SELECT u.id, u.username, u.full_name, u.role,
                   u.district_id, u.commune_id, u.fokontany_id, u.is_active,
                   s.csrf_token, s.expires_at, s.revoked_at
            FROM user_sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = %s
            """,
            (token_hash,),
        )
        row = cur.fetchone()
        if not row or not row["is_active"] or row["revoked_at"] is not None:
            return None
        if row["expires_at"] <= datetime.now(timezone.utc):
            return None
        return AuthUser(
            id=row["id"],
            username=row["username"],
            full_name=row["full_name"],
            role=row["role"],
            district_id=row["district_id"],
            commune_id=row["commune_id"],
            fokontany_id=row["fokontany_id"],
            csrf_token=row["csrf_token"],
        )


def revoke_session(raw_token: str, user: AuthUser | None = None, ip_address: str = "") -> None:
    if not raw_token:
        return
    token_hash = hash_session_token(raw_token)
    with get_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE user_sessions SET revoked_at = NOW() WHERE token_hash = %s AND revoked_at IS NULL",
            (token_hash,),
        )
        if user:
            _write_audit(cur, user, "LOGOUT", "user", str(user.id), None, None, ip_address)


def list_users(user: AuthUser) -> list[dict[str, Any]]:
    with get_cursor(commit=False) as cur:
        if user.role == "super_admin":
            cur.execute(
                """
                SELECT u.id, u.username, u.full_name, u.role, u.district_id, u.commune_id,
                       u.fokontany_id, u.is_active, u.created_at,
                       c.name AS commune_name, f.name AS fokontany_name
                FROM users u
                LEFT JOIN communes c ON c.id = u.commune_id
                LEFT JOIN fokontany f ON f.id = u.fokontany_id
                ORDER BY u.id ASC
                """
            )
        else:
            cur.execute(
                """
                SELECT u.id, u.username, u.full_name, u.role, u.district_id, u.commune_id,
                       u.fokontany_id, u.is_active, u.created_at,
                       c.name AS commune_name, f.name AS fokontany_name
                FROM users u
                LEFT JOIN communes c ON c.id = u.commune_id
                LEFT JOIN fokontany f ON f.id = u.fokontany_id
                WHERE u.district_id = %s
                ORDER BY u.id ASC
                """,
                (user.district_id,),
            )
        return [dict(r) for r in cur.fetchall()]


def create_user(actor: AuthUser, payload: UserCreate, ip_address: str = "") -> dict[str, Any]:
    pw_hash = hash_password(payload.password)
    did = payload.district_id or actor.district_id
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO users (username, full_name, password_hash, role, district_id, commune_id, fokontany_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id, username, full_name, role, district_id, commune_id, fokontany_id, is_active, created_at
            """,
            (
                payload.username.strip(),
                payload.full_name.strip(),
                pw_hash,
                payload.role,
                did,
                payload.commune_id,
                payload.fokontany_id,
            ),
        )
        created = dict(cur.fetchone())
        _write_audit(
            cur,
            actor,
            "CREATE",
            "user",
            str(created["id"]),
            None,
            {"username": created["username"], "role": created["role"]},
            ip_address,
        )
        return created


# ---------------------------------------------------------------------------
# Maisons (PostGIS + RBAC + Qualité + Audit)
# ---------------------------------------------------------------------------

def _serialize_house(row: dict[str, Any], user: AuthUser) -> dict[str, Any]:
    d = dict(row)
    geom_raw = d.pop("geom_geojson", None)
    if geom_raw is not None:
        d["geometry"] = json.loads(geom_raw) if isinstance(geom_raw, str) else geom_raw
    for dt_key in ("verified_at", "created_at", "updated_at"):
        if d.get(dt_key) is not None and not isinstance(d[dt_key], str):
            d[dt_key] = d[dt_key].isoformat()
    return mask_pii_if_observer(user, d)


HOUSE_SELECT_COLS = """
    h.id, h.district_id, h.commune_id, h.fokontany_id,
    h.osm_id, h.plus_code, h.name, h.commune, h.fokontany, h.address,
    h.lon, h.lat, h.area_m2, h.elevation_m, h.slope_deg, h.confidence,
    ST_AsGeoJSON(h.geom) AS geom_geojson,
    h.usage_type, h.building_condition, h.levels, h.occupants,
    h.owner_name, h.phone, h.water_status, h.electricity_status,
    h.sanitation_status, h.tax_status, h.alert_level, h.notes,
    h.data_source, h.verification_status, h.is_heuristic_default,
    h.verified_by, h.verified_at,
    u.username AS verified_by_username,
    h.created_at, h.updated_at
"""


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
) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "h")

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
        params.extend([like, like, like, like, like, like])
    if commune:
        clauses.append("h.commune = %s")
        params.append(commune)
    if fokontany:
        clauses.append("h.fokontany = %s")
        params.append(fokontany)
    if alert_level:
        clauses.append("h.alert_level = %s")
        params.append(alert_level)
    if usage_type:
        clauses.append("h.usage_type = %s")
        params.append(usage_type)
    if verification_status:
        clauses.append("h.verification_status = %s")
        params.append(verification_status)

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    limit_sql = ""
    if limit is not None:
        safe_lim = max(1, min(int(limit), 15000))
        limit_sql = f"LIMIT {safe_lim}"

    sql = f"""
        SELECT {HOUSE_SELECT_COLS}
        FROM houses h
        LEFT JOIN users u ON u.id = h.verified_by
        {where_sql}
        ORDER BY h.id ASC
        {limit_sql}
    """
    with get_cursor(commit=False) as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    return [_serialize_house(r, user) for r in rows]


def get_house(user: AuthUser, house_id: str) -> dict[str, Any] | None:
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.id = %s")
    params.append(house_id)
    where_sql = "WHERE " + " AND ".join(clauses)

    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT {HOUSE_SELECT_COLS}
            FROM houses h
            LEFT JOIN users u ON u.id = h.verified_by
            {where_sql}
            """,
            params,
        )
        row = cur.fetchone()
        if row is None:
            return None
        cur.execute(
            """
            SELECT id, house_id, event_type, severity, description, reporter, created_by, created_at
            FROM house_events
            WHERE house_id = %s
            ORDER BY id DESC
            LIMIT 25
            """,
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
            SELECT c.id AS commune_id, c.district_id, c.name AS commune_name
            FROM communes c
            WHERE c.name = %s
            LIMIT 1
            """,
            (payload.commune.strip(),),
        )
        c_row = cur.fetchone()
        if c_row is None:
            cur.execute("SELECT id AS commune_id, district_id, name AS commune_name FROM communes ORDER BY id LIMIT 1")
            c_row = cur.fetchone()

        district_id = c_row["district_id"]
        commune_id = c_row["commune_id"]
        commune_name = c_row["commune_name"]

        cur.execute(
            "SELECT id, name FROM fokontany WHERE commune_id = %s AND name = %s LIMIT 1",
            (commune_id, payload.fokontany.strip()),
        )
        f_row = cur.fetchone()
        if f_row is None:
            cur.execute(
                """
                INSERT INTO fokontany (commune_id, code, name, is_official)
                VALUES (%s, %s, %s, FALSE)
                ON CONFLICT (commune_id, name) DO UPDATE SET name = EXCLUDED.name
                RETURNING id, name
                """,
                (commune_id, f"NEW-{commune_id}", payload.fokontany.strip()),
            )
            f_row = cur.fetchone()
        fokontany_id = f_row["id"]
        fokontany_name = f_row["name"]

        assert_can_write_scope(user, district_id, commune_id, fokontany_id)

        cur.execute(
            "SELECT COALESCE(MAX(CAST(SUBSTRING(id FROM 5) AS INTEGER)), 0) AS max_num FROM houses WHERE id ~ '^FDR-[0-9]+$'"
        )
        next_num = int(cur.fetchone()["max_num"]) + 1
        house_id = f"FDR-{next_num:05d}"

        ver_status = "verifie_terrain" if payload.verify_now else "non_verifie"
        is_heur = not payload.verify_now
        verified_by = user.id if payload.verify_now else None
        verified_at = datetime.now(timezone.utc) if payload.verify_now else None

        cur.execute(
            """
            INSERT INTO houses (
                id, district_id, commune_id, fokontany_id,
                osm_id, plus_code, name, commune, fokontany, address,
                lon, lat, area_m2, elevation_m, slope_deg, confidence,
                geom, geom_utm,
                usage_type, building_condition, levels, occupants,
                owner_name, phone, water_status, electricity_status,
                sanitation_status, tax_status, alert_level, notes,
                data_source, verification_status, is_heuristic_default,
                verified_by, verified_at
            ) VALUES (
                %s, %s, %s, %s,
                '', '', %s, %s, %s, %s,
                %s, %s, 81.0, 1400.0, 3.0, 1.0,
                ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326),
                ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), 32738),
                %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s,
                'field_gps', %s, %s, %s, %s
            )
            """,
            (
                house_id,
                district_id,
                commune_id,
                fokontany_id,
                payload.name.strip(),
                commune_name,
                fokontany_name,
                payload.address.strip(),
                payload.lon,
                payload.lat,
                geom_json,
                geom_json,
                payload.usage_type,
                payload.building_condition,
                payload.levels,
                payload.occupants,
                payload.owner_name.strip(),
                payload.phone.strip(),
                payload.water_status,
                payload.electricity_status,
                payload.sanitation_status,
                payload.tax_status,
                payload.alert_level,
                payload.notes.strip(),
                ver_status,
                is_heur,
                verified_by,
                verified_at,
            ),
        )
        cur.execute(
            """
            INSERT INTO house_events (house_id, event_type, severity, description, reporter, created_by)
            VALUES (%s, 'visite_terrain', 'normal', 'Enregistrement terrain initial de la maison.', %s, %s)
            """,
            (house_id, user.full_name, user.id),
        )
        _write_audit(
            cur,
            user,
            "CREATE",
            "house",
            house_id,
            None,
            {"commune": commune_name, "fokontany": fokontany_name, "verification_status": ver_status},
            ip_address,
        )

    return get_house(user, house_id)  # type: ignore[return-value]


def update_house(
    user: AuthUser, house_id: str, payload: HouseUpdate, ip_address: str = ""
) -> dict[str, Any] | None:
    data = payload.model_dump(exclude_unset=True)

    with get_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM houses WHERE id = %s FOR UPDATE", (house_id,))
        existing = cur.fetchone()
        if existing is None:
            return None

        assert_can_write_scope(
            user, existing["district_id"], existing["commune_id"], existing["fokontany_id"]
        )

        sets: list[str] = []
        params: list[Any] = []
        diff_before: dict[str, Any] = {}
        diff_after: dict[str, Any] = {}

        for col in UPDATABLE_COLUMNS:
            if col in data:
                val = data[col].strip() if isinstance(data[col], str) else data[col]
                if val != existing[col]:
                    diff_before[col] = existing[col]
                    diff_after[col] = val
                sets.append(f"{col} = %s")
                params.append(val)

        if data.get("verify_now") or data.get("verification_status") == "verifie_terrain":
            sets.extend(
                [
                    "verification_status = 'verifie_terrain'",
                    "is_heuristic_default = FALSE",
                    "verified_by = %s",
                    "verified_at = NOW()",
                ]
            )
            params.append(user.id)
            diff_before["verification_status"] = existing["verification_status"]
            diff_after["verification_status"] = "verifie_terrain"
        elif data.get("verification_status") in ("non_verifie", "en_verification"):
            vs = data["verification_status"]
            sets.append("verification_status = %s")
            params.append(vs)
            diff_before["verification_status"] = existing["verification_status"]
            diff_after["verification_status"] = vs

        if not sets:
            return get_house(user, house_id)

        sets.append("updated_at = NOW()")
        params.append(house_id)
        cur.execute(f"UPDATE houses SET {', '.join(sets)} WHERE id = %s", params)

        if diff_after:
            _write_audit(cur, user, "UPDATE", "house", house_id, diff_before, diff_after, ip_address)

    return get_house(user, house_id)


def add_house_event(
    user: AuthUser, house_id: str, payload: EventCreate, ip_address: str = ""
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM houses WHERE id = %s FOR UPDATE", (house_id,))
        existing = cur.fetchone()
        if existing is None:
            return None

        assert_can_write_scope(
            user, existing["district_id"], existing["commune_id"], existing["fokontany_id"]
        )

        cur.execute(
            """
            INSERT INTO house_events (house_id, event_type, severity, description, reporter, created_by)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id, house_id, event_type, severity, description, reporter, created_by, created_at
            """,
            (
                house_id,
                payload.event_type,
                payload.severity,
                payload.description.strip(),
                payload.reporter.strip(),
                user.id,
            ),
        )
        ev_row = dict(cur.fetchone())
        if ev_row.get("created_at") and not isinstance(ev_row["created_at"], str):
            ev_row["created_at"] = ev_row["created_at"].isoformat()

        if payload.update_house_alert:
            new_alert = "normal" if payload.event_type == "resolu" else payload.severity
            cur.execute(
                "UPDATE houses SET alert_level = %s, updated_at = NOW() WHERE id = %s",
                (new_alert, house_id),
            )

        _write_audit(
            cur,
            user,
            "EVENT",
            "house",
            house_id,
            {"alert_level": existing["alert_level"]},
            {"event_type": payload.event_type, "severity": payload.severity},
            ip_address,
        )

    house = get_house(user, house_id)
    return ev_row, house  # type: ignore[return-value]


def list_recent_events(user: AuthUser, limit: int = 40) -> list[dict[str, Any]]:
    safe_limit = max(1, min(int(limit), 200))
    clauses, params = build_scope_clauses(user, "h")
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(safe_limit)
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT e.id, e.house_id, e.event_type, e.severity, e.description, e.reporter,
                   e.created_at, h.commune, h.fokontany, h.address, h.lon, h.lat
            FROM house_events e
            JOIN houses h ON h.id = e.house_id
            {where_sql}
            ORDER BY e.id DESC
            LIMIT %s
            """,
            params,
        )
        res = []
        for r in cur.fetchall():
            d = dict(r)
            if d.get("created_at") and not isinstance(d["created_at"], str):
                d["created_at"] = d["created_at"].isoformat()
            res.append(d)
        return res


def list_audit_logs(user: AuthUser, limit: int = 80) -> list[dict[str, Any]]:
    safe_limit = max(1, min(int(limit), 300))
    with get_cursor(commit=False) as cur:
        cur.execute(
            """
            SELECT id, user_id, username, user_role, action, entity_type, entity_id,
                   diff_before, diff_after, ip_address, created_at
            FROM audit_logs
            ORDER BY id DESC
            LIMIT %s
            """,
            (safe_limit,),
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
    scope_where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    filt_clauses = list(clauses)
    filt_params = list(params)
    if commune:
        filt_clauses.append("h.commune = %s")
        filt_params.append(commune)
    filt_where = ("WHERE " + " AND ".join(filt_clauses)) if filt_clauses else ""

    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT
                COUNT(*) AS total_houses,
                COALESCE(SUM(h.occupants), 0) AS total_occupants,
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
            f"""
            SELECT h.commune, COUNT(*) AS count, COALESCE(SUM(h.occupants), 0) AS occupants,
                   SUM(CASE WHEN h.alert_level != 'normal' THEN 1 ELSE 0 END) AS alerts,
                   AVG(h.lon) AS center_lon, AVG(h.lat) AS center_lat
            FROM houses h {scope_where}
            GROUP BY h.commune
            ORDER BY count DESC
            """,
            params,
        )
        commune_rows = [dict(r) for r in cur.fetchall()]

        cur.execute(
            f"""
            SELECT h.fokontany, COUNT(*) AS count, COALESCE(SUM(h.occupants), 0) AS occupants,
                   SUM(CASE WHEN h.alert_level != 'normal' THEN 1 ELSE 0 END) AS alerts
            FROM houses h {filt_where}
            GROUP BY h.fokontany
            ORDER BY count DESC
            LIMIT 60
            """,
            filt_params,
        )
        fokontany_rows = [dict(r) for r in cur.fetchall()]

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
        "communes": commune_rows,
        "fokontany": fokontany_rows,
    }


def export_houses_geojson(
    user: AuthUser,
    search: str | None = None,
    commune: str | None = None,
    fokontany: str | None = None,
    alert_level: str | None = None,
    usage_type: str | None = None,
    verification_status: str | None = None,
    bbox: tuple[float, float, float, float] | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    houses = list_houses(
        user,
        search=search,
        commune=commune,
        fokontany=fokontany,
        alert_level=alert_level,
        usage_type=usage_type,
        verification_status=verification_status,
        bbox=bbox,
        limit=limit,
    )
    features = []
    for h in houses:
        geom = h.pop("geometry")
        features.append({"type": "Feature", "id": h["id"], "properties": h, "geometry": geom})
    return {"type": "FeatureCollection", "features": features}


def export_houses_geopackage(
    user: AuthUser, out_gpkg: Path, commune: str | None = None, ip_address: str = ""
) -> Path:
    """Exporte en GeoPackage QGIS (EPSG:32738) dans le respect du périmètre RBAC."""
    out_gpkg.parent.mkdir(parents=True, exist_ok=True)
    if out_gpkg.exists():
        out_gpkg.unlink()

    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    utm = osr.SpatialReference()
    utm.ImportFromEPSG(32738)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    utm.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tx = osr.CoordinateTransformation(wgs, utm)

    drv = ogr.GetDriverByName("GPKG")
    ds = drv.CreateDataSource(str(out_gpkg))
    layer = ds.CreateLayer("maisons_fandriana", utm, ogr.wkbMultiPolygon)

    str_fields = (
        ("id", 24),
        ("plus_code", 24),
        ("name", 120),
        ("commune", 80),
        ("fokontany", 80),
        ("address", 160),
        ("usage_type", 32),
        ("building_condition", 32),
        ("water_status", 24),
        ("electricity_status", 24),
        ("sanitation_status", 24),
        ("tax_status", 24),
        ("alert_level", 24),
        ("data_source", 32),
        ("verification_status", 32),
        ("verified_by_username", 64),
        ("verified_at", 32),
        ("updated_at", 32),
    )
    for fname, width in str_fields:
        fd = ogr.FieldDefn(fname, ogr.OFTString)
        fd.SetWidth(width)
        layer.CreateField(fd)
    layer.CreateField(ogr.FieldDefn("occupants", ogr.OFTInteger))
    layer.CreateField(ogr.FieldDefn("levels", ogr.OFTInteger))
    layer.CreateField(ogr.FieldDefn("area_m2", ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn("elevation_m", ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn("slope_deg", ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn("confidence", ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn("is_heuristic_default", ogr.OFTInteger))

    houses = list_houses(user, commune=commune)
    for h in houses:
        geom = ogr.CreateGeometryFromJson(json.dumps(h["geometry"]))
        if geom is None:
            continue
        geom.Transform(tx)
        if ogr.GT_Flatten(geom.GetGeometryType()) == ogr.wkbPolygon:
            multi = ogr.Geometry(ogr.wkbMultiPolygon)
            multi.AddGeometry(geom)
            geom = multi

        feat = ogr.Feature(layer.GetLayerDefn())
        for fname, _ in str_fields:
            feat.SetField(fname, str(h.get(fname) or ""))
        feat.SetField("occupants", int(h["occupants"]))
        feat.SetField("levels", int(h["levels"]))
        feat.SetField("area_m2", float(h["area_m2"]))
        feat.SetField("elevation_m", float(h["elevation_m"]))
        feat.SetField("slope_deg", float(h["slope_deg"]))
        feat.SetField("confidence", float(h.get("confidence") or 1.0))
        feat.SetField("is_heuristic_default", 1 if h.get("is_heuristic_default") else 0)
        feat.SetGeometry(geom)
        layer.CreateFeature(feat)

    ds = None
    with get_cursor(commit=True) as cur:
        _write_audit(
            cur,
            user,
            "EXPORT_GPKG",
            "houses",
            commune or "ALL",
            None,
            {"exported_count": len(houses)},
            ip_address,
        )
    return out_gpkg
