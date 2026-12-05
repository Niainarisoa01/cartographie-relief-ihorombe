"""API FastAPI temps réel + serveur WebSIG pour Fandriana."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

import database
from realtime import hub
from schemas import EventCreate, HouseCreate, HouseUpdate

PROJECT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_DIR / "data" / "fandriana.db"
PROCESSED_DIR = PROJECT_DIR / "data" / "processed"
FRONTEND_DIR = PROJECT_DIR / "frontend"

app = FastAPI(
    title="Système de Gestion Urbaine par Maison — Fandriana",
    version="1.0.0",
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
    if request.url.path.startswith("/api/") and request.url.path != "/api/stream":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.on_event("startup")
def startup_event() -> None:
    database.init_schema(DB_PATH)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "city": "Fandriana"}


@app.get("/api/stats")
def api_stats(commune: str | None = Query(default=None, max_length=80)) -> dict[str, Any]:
    return database.get_stats(DB_PATH, commune=commune)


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


@app.get("/api/houses")
def api_list_houses(
    search: str | None = Query(default=None, max_length=80),
    commune: str | None = Query(default=None, max_length=80),
    fokontany: str | None = Query(default=None, max_length=80),
    alert_level: str | None = Query(default=None, max_length=24),
    usage_type: str | None = Query(default=None, max_length=32),
    bbox: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=200, ge=1, le=10000),
) -> list[dict[str, Any]]:
    return database.list_houses(
        DB_PATH,
        search=search,
        commune=commune,
        fokontany=fokontany,
        alert_level=alert_level,
        usage_type=usage_type,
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
    bbox: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=5000, ge=1, le=12000),
) -> JSONResponse:
    fc = database.export_houses_geojson(
        DB_PATH,
        search=search,
        commune=commune,
        fokontany=fokontany,
        alert_level=alert_level,
        usage_type=usage_type,
        bbox=_parse_bbox(bbox),
        limit=limit,
    )
    return JSONResponse(content=fc)


@app.get("/api/houses/{house_id}")
def api_get_house(house_id: str) -> dict[str, Any]:
    house = database.get_house(DB_PATH, house_id)
    if house is None:
        raise HTTPException(status_code=404, detail="Maison introuvable")
    return house


@app.post("/api/houses", status_code=201)
async def api_create_house(payload: HouseCreate) -> dict[str, Any]:
    house = database.create_house(DB_PATH, payload)
    stats = database.get_stats(DB_PATH)
    await hub.broadcast("house_created", {"house": house, "stats": stats})
    return house


@app.patch("/api/houses/{house_id}")
async def api_update_house(house_id: str, payload: HouseUpdate) -> dict[str, Any]:
    house = database.update_house(DB_PATH, house_id, payload)
    if house is None:
        raise HTTPException(status_code=404, detail="Maison introuvable")
    stats = database.get_stats(DB_PATH)
    await hub.broadcast("house_updated", {"house": house, "stats": stats})
    return house


@app.post("/api/houses/{house_id}/events", status_code=201)
async def api_add_event(house_id: str, payload: EventCreate) -> dict[str, Any]:
    res = database.add_house_event(DB_PATH, house_id, payload)
    if res is None:
        raise HTTPException(status_code=404, detail="Maison introuvable")
    event_row, house = res
    stats = database.get_stats(DB_PATH)
    await hub.broadcast(
        "house_event",
        {"event": event_row, "house": house, "stats": stats},
    )
    return {"event": event_row, "house": house}


@app.get("/api/events")
def api_list_events(limit: int = Query(default=40, ge=1, le=200)) -> list[dict[str, Any]]:
    return database.list_recent_events(DB_PATH, limit=limit)


@app.get("/api/stream")
async def api_stream(request: Request) -> StreamingResponse:
    q = hub.subscribe()

    async def event_generator():
        try:
            init_payload = json.dumps({"stats": database.get_stats(DB_PATH)}, ensure_ascii=False)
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
def api_export_geojson() -> Response:
    fc = database.export_houses_geojson(DB_PATH)
    return Response(
        content=json.dumps(fc, ensure_ascii=False, indent=2),
        media_type="application/geo+json",
        headers={
            "Content-Disposition": 'attachment; filename="fandriana_maisons_temps_reel.geojson"'
        },
    )


@app.get("/api/export/gpkg")
def api_export_gpkg(commune: str | None = Query(default=None, max_length=80)) -> FileResponse:
    out_gpkg = PROCESSED_DIR / "fandriana_maisons_export.gpkg"
    database.export_houses_geopackage(DB_PATH, out_gpkg, commune=commune)
    return FileResponse(
        path=str(out_gpkg),
        media_type="application/geopackage+sqlite3",
        filename="fandriana_maisons_temps_reel.gpkg",
    )


# Montage statique de l'interface WebSIG (en dernier pour ne pas masquer /api/)
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
