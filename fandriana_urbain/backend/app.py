"""API FastAPI sécurisée (PostGIS, Argon2id, Sessions HttpOnly, CSRF, RBAC territorial, Audit)."""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

import pg_database as db
from realtime import hub
from schemas import EventCreate, HouseCreate, HouseUpdate, LoginRequest, UserCreate
from security import (
    ADMIN_ROLES,
    AUDIT_VIEW_ROLES,
    COOKIE_SECURE,
    SESSION_COOKIE_NAME,
    AuthUser,
)

PROJECT_DIR = Path(__file__).resolve().parent.parent
PROCESSED_DIR = PROJECT_DIR / "data" / "processed"
FRONTEND_DIR = PROJECT_DIR / "frontend"

# Limitation simple des tentatives de connexion par IP (anti brute-force)
_LOGIN_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
LOGIN_MAX_ATTEMPTS = 15
LOGIN_WINDOW_SEC = 60.0

app = FastAPI(
    title="SIG-District — Gestion Territoriale Sécurisée (Madagascar)",
    version="2.0.0",
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response: Response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "worker-src 'self' blob:; "
        "style-src 'self'; "
        "img-src 'self' data: blob:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "frame-ancestors 'none';"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(self)"
    if request.url.path.startswith("/api/") and request.url.path != "/api/stream":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.on_event("startup")
def startup_event() -> None:
    db.init_pool()


@app.on_event("shutdown")
def shutdown_event() -> None:
    db.close_pool()


def _client_ip(request: Request) -> str:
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


def _user_profile_dict(user: AuthUser) -> dict[str, Any]:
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


def _parse_bbox(bbox: str | None) -> tuple[float, float, float, float] | None:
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


# ---------------------------------------------------------------------------
# Santé & Authentification
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "backend": "postgis", "phase": "0"}


@app.post("/api/auth/login")
def api_login(payload: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    ip = _client_ip(request)
    now = time.monotonic()
    recent = [t for t in _LOGIN_ATTEMPTS[ip] if now - t < LOGIN_WINDOW_SEC]
    _LOGIN_ATTEMPTS[ip] = recent
    if len(recent) >= LOGIN_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Trop de tentatives de connexion. Réessayez dans 1 minute.",
        )
    _LOGIN_ATTEMPTS[ip].append(now)

    res = db.authenticate_user(
        payload.username,
        payload.password,
        ip_address=ip,
        user_agent=request.headers.get("User-Agent", ""),
    )
    if res is None:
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
    return {"user": _user_profile_dict(auth_user)}


@app.post("/api/auth/logout")
def api_logout(
    request: Request,
    response: Response,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, str]:
    raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    db.revoke_session(raw_token, user=user, ip_address=_client_ip(request))
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"status": "logged_out"}


@app.get("/api/auth/me")
def api_me(user: AuthUser = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": _user_profile_dict(user)}


# ---------------------------------------------------------------------------
# Utilisateurs & Audit immuable
# ---------------------------------------------------------------------------

@app.get("/api/users")
def api_list_users(user: AuthUser = Depends(get_current_user)) -> list[dict[str, Any]]:
    if user.role not in ADMIN_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Privilèges insuffisants.")
    return db.list_users(user)


@app.post("/api/users", status_code=201)
def api_create_user(
    payload: UserCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    if user.role not in ADMIN_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Privilèges insuffisants.")
    if user.role != "super_admin" and payload.role == "super_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Création super_admin interdite.")
    return db.create_user(user, payload, ip_address=_client_ip(request))


@app.get("/api/audit-logs")
def api_audit_logs(
    limit: int = Query(default=80, ge=1, le=300),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    if user.role not in AUDIT_VIEW_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Accès réservé aux responsables.")
    return db.list_audit_logs(user, limit=limit)


# ---------------------------------------------------------------------------
# Maisons, Stats, Événements & Temps réel (protégés RBAC)
# ---------------------------------------------------------------------------

@app.get("/api/stats")
def api_stats(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return db.get_stats(user, commune=commune)


@app.get("/api/houses")
def api_list_houses(
    search: str | None = Query(default=None, max_length=80),
    commune: str | None = Query(default=None, max_length=80),
    fokontany: str | None = Query(default=None, max_length=80),
    alert_level: str | None = Query(default=None, max_length=24),
    usage_type: str | None = Query(default=None, max_length=32),
    verification_status: str | None = Query(default=None, max_length=32),
    bbox: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=200, ge=1, le=10000),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return db.list_houses(
        user,
        search=search,
        commune=commune,
        fokontany=fokontany,
        alert_level=alert_level,
        usage_type=usage_type,
        verification_status=verification_status,
        bbox=_parse_bbox(bbox),
        limit=limit,
    )


@app.get("/api/houses.geojson")
def api_houses_geojson(
    search: str | None = Query(default=None, max_length=80),
    commune: str | None = Query(default=None, max_length=80),
    fokontany: str | None = Query(default=None, max_length=80),
    alert_level: str | None = Query(default=None, max_length=24),
    usage_type: str | None = Query(default=None, max_length=32),
    verification_status: str | None = Query(default=None, max_length=32),
    bbox: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=5000, ge=1, le=12000),
    user: AuthUser = Depends(get_current_user),
) -> JSONResponse:
    fc = db.export_houses_geojson(
        user,
        search=search,
        commune=commune,
        fokontany=fokontany,
        alert_level=alert_level,
        usage_type=usage_type,
        verification_status=verification_status,
        bbox=_parse_bbox(bbox),
        limit=limit,
    )
    return JSONResponse(content=fc)


@app.get("/api/houses/{house_id}")
def api_get_house(house_id: str, user: AuthUser = Depends(get_current_user)) -> dict[str, Any]:
    house = db.get_house(user, house_id)
    if house is None:
        raise HTTPException(status_code=404, detail="Maison introuvable ou hors périmètre.")
    return house


@app.post("/api/houses", status_code=201)
async def api_create_house(
    payload: HouseCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    house = db.create_house(user, payload, ip_address=_client_ip(request))
    stats = db.get_stats(user)
    await hub.broadcast("house_created", {"house": house, "stats": stats})
    return house


@app.patch("/api/houses/{house_id}")
async def api_update_house(
    house_id: str,
    payload: HouseUpdate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    house = db.update_house(user, house_id, payload, ip_address=_client_ip(request))
    if house is None:
        raise HTTPException(status_code=404, detail="Maison introuvable.")
    stats = db.get_stats(user)
    await hub.broadcast("house_updated", {"house": house, "stats": stats})
    return house


@app.post("/api/houses/{house_id}/events", status_code=201)
async def api_add_event(
    house_id: str,
    payload: EventCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    res = db.add_house_event(user, house_id, payload, ip_address=_client_ip(request))
    if res is None:
        raise HTTPException(status_code=404, detail="Maison introuvable.")
    event_row, house = res
    stats = db.get_stats(user)
    await hub.broadcast("house_event", {"event": event_row, "house": house, "stats": stats})
    return {"event": event_row, "house": house}


@app.get("/api/events")
def api_list_events(
    limit: int = Query(default=40, ge=1, le=200),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return db.list_recent_events(user, limit=limit)


@app.get("/api/stream")
async def api_stream(
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> StreamingResponse:
    q = hub.subscribe()

    async def event_generator():
        try:
            init_payload = json.dumps({"stats": db.get_stats(user)}, ensure_ascii=False)
            yield f"event: connected\ndata: {init_payload}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield msg
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            hub.unsubscribe(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/export/geojson")
def api_export_geojson(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> Response:
    fc = db.export_houses_geojson(user, commune=commune)
    return Response(
        content=json.dumps(fc, ensure_ascii=False, indent=2),
        media_type="application/geo+json",
        headers={
            "Content-Disposition": 'attachment; filename="fandriana_maisons_postgis.geojson"'
        },
    )


@app.get("/api/export/gpkg")
def api_export_gpkg(
    request: Request,
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> FileResponse:
    import re

    safe_user = re.sub(r"[^a-zA-Z0-9_-]", "_", user.username)
    out_gpkg = (PROCESSED_DIR / f"fandriana_export_{safe_user}.gpkg").resolve()
    if out_gpkg.parent != PROCESSED_DIR.resolve():
        raise HTTPException(status_code=400, detail="Chemin d'export invalide.")
    db.export_houses_geopackage(user, out_gpkg, commune=commune, ip_address=_client_ip(request))
    return FileResponse(
        path=str(out_gpkg),
        media_type="application/geopackage+sqlite3",
        filename="fandriana_maisons_postgis.gpkg",
    )


app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
