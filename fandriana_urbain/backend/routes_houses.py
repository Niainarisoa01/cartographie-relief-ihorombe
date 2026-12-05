"""Routes métiers : maisons, statistiques, événements, SSE et exports SIG."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

import pg_database as db
from deps import client_ip, get_current_user, parse_bbox, verify_csrf
from realtime import hub
from schemas import EventCreate, HouseCreate, HouseUpdate
from security import AuthUser

router = APIRouter(prefix="/api", tags=["houses"])

PROCESSED_DIR = Path(__file__).resolve().parent.parent / "data" / "processed"


@router.get("/stats")
def api_stats(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return db.get_stats(user, commune=commune)


@router.get("/houses")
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
        bbox=parse_bbox(bbox),
        limit=limit,
    )


@router.get("/houses.geojson")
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
        bbox=parse_bbox(bbox),
        limit=limit,
    )
    return JSONResponse(content=fc)


@router.get("/houses/{house_id}")
def api_get_house(house_id: str, user: AuthUser = Depends(get_current_user)) -> dict[str, Any]:
    house = db.get_house(user, house_id)
    if house is None:
        raise HTTPException(status_code=404, detail="Maison introuvable ou hors périmètre.")
    return house


@router.post("/houses", status_code=201)
async def api_create_house(
    payload: HouseCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    house = db.create_house(user, payload, ip_address=client_ip(request))
    stats = db.get_stats(user)
    await hub.broadcast("house_created", {"house": house, "stats": stats})
    return house


@router.patch("/houses/{house_id}")
async def api_update_house(
    house_id: str,
    payload: HouseUpdate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    house = db.update_house(user, house_id, payload, ip_address=client_ip(request))
    if house is None:
        raise HTTPException(status_code=404, detail="Maison introuvable.")
    stats = db.get_stats(user)
    await hub.broadcast("house_updated", {"house": house, "stats": stats})
    return house


@router.post("/houses/{house_id}/events", status_code=201)
async def api_add_event(
    house_id: str,
    payload: EventCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    res = db.add_house_event(user, house_id, payload, ip_address=client_ip(request))
    if res is None:
        raise HTTPException(status_code=404, detail="Maison introuvable.")
    event_row, house = res
    stats = db.get_stats(user)
    await hub.broadcast("house_event", {"event": event_row, "house": house, "stats": stats})
    return {"event": event_row, "house": house}


@router.get("/events")
def api_list_events(
    limit: int = Query(default=40, ge=1, le=200),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return db.list_recent_events(user, limit=limit)


@router.get("/stream")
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


@router.get("/export/geojson")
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


@router.get("/export/gpkg")
def api_export_gpkg(
    request: Request,
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> FileResponse:
    safe_user = re.sub(r"[^a-zA-Z0-9_-]", "_", user.username)
    out_gpkg = (PROCESSED_DIR / f"fandriana_export_{safe_user}.gpkg").resolve()
    if out_gpkg.parent != PROCESSED_DIR.resolve():
        raise HTTPException(status_code=400, detail="Chemin d'export invalide.")
    db.export_houses_geopackage(user, out_gpkg, commune=commune, ip_address=client_ip(request))
    return FileResponse(
        path=str(out_gpkg),
        media_type="application/geopackage+sqlite3",
        filename="fandriana_maisons_postgis.gpkg",
    )
