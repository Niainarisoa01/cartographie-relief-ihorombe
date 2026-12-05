"""Dépendances FastAPI partagées : authentification, CSRF, IP et parsing BBOX."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import Depends, HTTPException, Request, status

import pg_database as db
from security import SESSION_COOKIE_NAME, AuthUser


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def get_current_user(request: Request) -> AuthUser:
    raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    user = db.get_session_user(raw_token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentification requise ou session expirée.",
        )
    return user


def verify_csrf(request: Request, user: AuthUser = Depends(get_current_user)) -> AuthUser:
    header_csrf = request.headers.get("X-CSRF-Token", "")
    if not header_csrf or not secrets.compare_digest(header_csrf, user.csrf_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Jeton CSRF manquant ou invalide.",
        )
    return user


def user_profile_dict(user: AuthUser) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role,
        "district_id": user.district_id,
        "commune_id": user.commune_id,
        "fokontany_id": user.fokontany_id,
        "csrf_token": user.csrf_token,
    }


def parse_bbox(bbox: str | None) -> tuple[float, float, float, float] | None:
    if not bbox:
        return None
    parts = [p.strip() for p in bbox.split(",")]
    if len(parts) != 4:
        raise HTTPException(status_code=400, detail="Format bbox invalide (attendu: w,s,e,n)")
    try:
        w, s, e, n = (float(x) for x in parts)
    except ValueError as err:
        raise HTTPException(status_code=400, detail="Valeurs bbox invalides") from err
    return (min(w, e), min(s, n), max(w, e), max(s, n))
