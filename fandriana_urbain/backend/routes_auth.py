"""Routes d'authentification, gestion des utilisateurs et journal d'audit."""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

import pg_database as db
from deps import client_ip, get_current_user, user_profile_dict, verify_csrf
from schemas import LoginRequest, UserCreate
from security import ADMIN_ROLES, AUDIT_VIEW_ROLES, COOKIE_SECURE, SESSION_COOKIE_NAME, AuthUser

router = APIRouter(prefix="/api", tags=["auth"])

# Limitation simple des tentatives de connexion par IP (anti brute-force)
_LOGIN_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
LOGIN_MAX_ATTEMPTS = 15
LOGIN_WINDOW_SEC = 60.0


@router.post("/auth/login")
def api_login(payload: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    ip = client_ip(request)
    now = time.monotonic()
    recent = [t for t in _LOGIN_ATTEMPTS[ip] if now - t < LOGIN_WINDOW_SEC]
    _LOGIN_ATTEMPTS[ip] = recent
    if len(recent) >= LOGIN_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Trop de tentatives de connexion. Réessayez dans 1 minute.",
        )

    res = db.authenticate_user(
        payload.username,
        payload.password,
        ip_address=ip,
        user_agent=request.headers.get("User-Agent", ""),
    )
    if res is None:
        _LOGIN_ATTEMPTS[ip].append(now)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Identifiant ou mot de passe incorrect.",
        )

    auth_user, raw_token = res
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        path="/",
        max_age=12 * 3600,
    )
    return {"user": user_profile_dict(auth_user)}


@router.post("/auth/logout")
def api_logout(
    request: Request,
    response: Response,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, str]:
    raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    db.revoke_session(raw_token, user=user, ip_address=client_ip(request))
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"status": "logged_out"}


@router.get("/auth/me")
def api_me(user: AuthUser = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": user_profile_dict(user)}


@router.get("/users")
def api_list_users(user: AuthUser = Depends(get_current_user)) -> list[dict[str, Any]]:
    if user.role not in ADMIN_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Privilèges insuffisants.")
    return db.list_users(user)


@router.post("/users", status_code=201)
def api_create_user(
    payload: UserCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    if user.role not in ADMIN_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Privilèges insuffisants.")
    if user.role != "super_admin" and payload.role == "super_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Création super_admin interdite.",
        )
    return db.create_user(user, payload, ip_address=client_ip(request))


@router.get("/audit-logs")
def api_audit_logs(
    limit: int = Query(default=80, ge=1, le=300),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    if user.role not in AUDIT_VIEW_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès réservé aux responsables.",
        )
    return db.list_audit_logs(user, limit=limit)
