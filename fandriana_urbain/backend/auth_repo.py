"""Accès PostGIS : Authentification, sessions, utilisateurs et audit immuable."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from db_pool import get_cursor, write_audit
from schemas import UserCreate
from security import (
    AUDIT_VIEW_ROLES,
    AuthUser,
    generate_session_tokens,
    hash_password,
    hash_session_token,
    verify_password,
)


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
            write_audit(
                cur, None, "LOGIN_FAILED", "user", username.strip()[:64],
                None, {"reason": "invalid_credentials"}, ip_address,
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
        write_audit(cur, auth_user, "LOGIN", "user", str(row["id"]), None, {"role": row["role"]}, ip_address)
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
            write_audit(cur, user, "LOGOUT", "user", str(user.id), None, None, ip_address)


def list_users(user: AuthUser) -> list[dict[str, Any]]:
    with get_cursor(commit=False) as cur:
        where_sql = "" if user.role == "super_admin" else "WHERE u.district_id = %s"
        params = () if user.role == "super_admin" else (user.district_id,)
        cur.execute(
            f"""
            SELECT u.id, u.username, u.full_name, u.role, u.district_id, u.commune_id,
                   u.fokontany_id, u.is_active, u.created_at,
                   c.name AS commune_name, f.name AS fokontany_name
            FROM users u
            LEFT JOIN communes c ON c.id = u.commune_id
            LEFT JOIN fokontany f ON f.id = u.fokontany_id
            {where_sql}
            ORDER BY u.id ASC
            """,
            params,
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
        write_audit(
            cur, actor, "CREATE", "user", str(created["id"]),
            None, {"username": created["username"], "role": created["role"]}, ip_address,
        )
        return created


def list_audit_logs(user: AuthUser, limit: int = 80) -> list[dict[str, Any]]:
    if user.role not in AUDIT_VIEW_ROLES:
        return []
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
