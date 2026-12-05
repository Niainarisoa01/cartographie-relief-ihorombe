"""Module de sécurité : Argon2id, sessions HttpOnly, CSRF et RBAC territorial."""

from __future__ import annotations

import hashlib
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, status

ph = PasswordHasher()

SESSION_TTL_HOURS = int(os.getenv("SESSION_TTL_HOURS", "12"))
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
SESSION_COOKIE_NAME = "__Host-sig_session" if COOKIE_SECURE else "sig_session"

WRITE_ROLES = {"super_admin", "chef_district", "maire", "chef_fokontany", "agent_terrain"}
ADMIN_ROLES = {"super_admin", "chef_district"}
AUDIT_VIEW_ROLES = {"super_admin", "chef_district", "maire"}


@dataclass(frozen=True)
class AuthUser:
    id: int
    username: str
    full_name: str
    role: str
    district_id: int | None
    commune_id: int | None
    fokontany_id: int | None
    csrf_token: str


def hash_password(raw_password: str) -> str:
    return ph.hash(raw_password)


def verify_password(password_hash: str, raw_password: str) -> bool:
    try:
        return ph.verify(password_hash, raw_password)
    except VerifyMismatchError:
        return False


def generate_session_tokens() -> tuple[str, str, str, datetime]:
    """Retourne (raw_cookie_token, sha256_token_hash, csrf_token, expires_at)."""
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    csrf_token = secrets.token_hex(24)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=SESSION_TTL_HOURS)
    return raw_token, token_hash, csrf_token, expires_at


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def build_scope_clauses(user: AuthUser, table_alias: str = "h") -> tuple[list[str], list[Any]]:
    """Construit les filtres SQL stricts selon le périmètre territorial de l'utilisateur."""
    clauses: list[str] = []
    params: list[Any] = []
    prefix = f"{table_alias}." if table_alias else ""

    if user.role == "super_admin":
        return clauses, params

    if user.district_id is not None:
        clauses.append(f"{prefix}district_id = %s")
        params.append(user.district_id)

    if user.role == "maire" and user.commune_id is not None:
        clauses.append(f"{prefix}commune_id = %s")
        params.append(user.commune_id)
    elif user.role in ("chef_fokontany", "agent_terrain"):
        if user.fokontany_id is not None:
            clauses.append(f"{prefix}fokontany_id = %s")
            params.append(user.fokontany_id)
        elif user.commune_id is not None:
            clauses.append(f"{prefix}commune_id = %s")
            params.append(user.commune_id)
    return clauses, params


def assert_can_write_scope(
    user: AuthUser,
    district_id: int,
    commune_id: int,
    fokontany_id: int | None,
) -> None:
    """Vérifie que l'utilisateur a le droit d'écrire sur cette entité territoriale."""
    if user.role not in WRITE_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès en lecture seule (rôle observateur).",
        )
    if user.role == "super_admin":
        return
    if user.district_id is not None and district_id != user.district_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hors périmètre de votre district.",
        )
    if user.role == "maire" and user.commune_id is not None and commune_id != user.commune_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hors périmètre de votre commune.",
        )
    if user.role in ("chef_fokontany", "agent_terrain"):
        if user.fokontany_id is not None and fokontany_id != user.fokontany_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Hors périmètre de votre fokontany.",
            )
        if user.commune_id is not None and commune_id != user.commune_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Hors périmètre de votre commune.",
            )


def mask_pii_if_observer(user: AuthUser, house_dict: dict[str, Any]) -> dict[str, Any]:
    """Masque les PII (nom propriétaire, téléphone) pour le rôle observateur."""
    if user.role == "observateur":
        if house_dict.get("owner_name"):
            house_dict["owner_name"] = "*** (protégé)"
        if house_dict.get("phone"):
            house_dict["phone"] = "***"
    return house_dict
