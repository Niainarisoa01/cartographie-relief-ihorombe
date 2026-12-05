"""Point d'entrée FastAPI sécurisé (PostGIS, Sessions HttpOnly, CSRF, RBAC territorial)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

import pg_database as db
from routes_auth import router as auth_router
from routes_houses import router as houses_router
from routes_phase1 import router as phase1_router
from routes_phase2 import router as phase2_router
from routes_tiles import router as tiles_router

PROJECT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_DIR / "frontend"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_pool()
    try:
        yield
    finally:
        db.close_pool()


app = FastAPI(
    title="SIG-District — Gestion Territoriale Sécurisée (Madagascar)",
    version="2.0.0",
    lifespan=lifespan,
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
    elif request.url.path in ("/", "/index.html") or request.url.path.endswith((".js", ".css")) or "/dem_tiles/" in request.url.path:
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "backend": "postgis", "phase": "0"}


app.include_router(auth_router)
app.include_router(houses_router)
app.include_router(phase1_router)
app.include_router(phase2_router)
app.include_router(tiles_router)
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
