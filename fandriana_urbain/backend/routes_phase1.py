"""Routes Phase 1 : Fiches Fokontany officielles, ménages (0..N), pièces jointes et workflow terrain."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

import pg_database as db
from attachments_repo import MAX_ATTACHMENT_BYTES
from deps import client_ip, get_current_user, verify_csrf
from realtime import hub
from schemas import (
    FokontanyUpdate,
    GeometryCorrectionRequest,
    HouseholdCreate,
    HouseholdUpdate,
    MergeDuplicatesRequest,
)
from security import AuthUser

router = APIRouter(prefix="/api", tags=["phase1"])


# ---------------------------------------------------------------------------
# Fiches Fokontany officielles (BNGRC / FTM / OCHA COD-AB)
# ---------------------------------------------------------------------------

@router.get("/fokontany")
def api_list_fokontany(
    commune: str | None = Query(default=None, max_length=80),
    search: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return db.list_fokontany(user, commune=commune, search=search)


@router.get("/fokontany.geojson")
def api_fokontany_geojson(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> JSONResponse:
    return JSONResponse(content=db.export_fokontany_geojson(user, commune=commune))


@router.get("/fokontany/{fokontany_id}")
def api_get_fokontany(
    fokontany_id: int,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    item = db.get_fokontany(user, fokontany_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Fokontany introuvable ou hors périmètre.")
    return item


@router.patch("/fokontany/{fokontany_id}")
def api_update_fokontany(
    fokontany_id: int,
    payload: FokontanyUpdate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    item = db.update_fokontany(user, fokontany_id, payload, ip_address=client_ip(request))
    if item is None:
        raise HTTPException(status_code=404, detail="Fokontany introuvable.")
    return item


# ---------------------------------------------------------------------------
# Ménages (0..N par bâtiment)
# ---------------------------------------------------------------------------

@router.get("/houses/{house_id}/households")
def api_list_households(
    house_id: str,
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = db.list_households(user, house_id)
    if rows is None:
        raise HTTPException(status_code=404, detail="Bâtiment introuvable ou hors périmètre.")
    return rows


@router.post("/houses/{house_id}/households", status_code=201)
async def api_create_household(
    house_id: str,
    payload: HouseholdCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    created = db.create_household(user, house_id, payload, ip_address=client_ip(request))
    if created is None:
        raise HTTPException(status_code=404, detail="Bâtiment introuvable.")
    house = db.get_house(user, house_id)
    stats = db.get_stats(user)
    await hub.broadcast("house_updated", {"house": house, "stats": stats})
    return created


@router.patch("/households/{household_id}")
async def api_update_household(
    household_id: int,
    payload: HouseholdUpdate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    updated = db.update_household(user, household_id, payload, ip_address=client_ip(request))
    if updated is None:
        raise HTTPException(status_code=404, detail="Ménage introuvable.")
    house = db.get_house(user, updated["house_id"])
    stats = db.get_stats(user)
    await hub.broadcast("house_updated", {"house": house, "stats": stats})
    return updated


@router.delete("/households/{household_id}")
async def api_archive_household(
    household_id: int,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    res = db.deactivate_household(user, household_id, ip_address=client_ip(request))
    if res is None:
        raise HTTPException(status_code=404, detail="Ménage introuvable.")
    house = db.get_house(user, res["house_id"])
    stats = db.get_stats(user)
    await hub.broadcast("house_updated", {"house": house, "stats": stats})
    return res


# ---------------------------------------------------------------------------
# Pièces jointes sécurisées (stockées hors racine web, magic-bytes, <= 5 Mio)
# ---------------------------------------------------------------------------

@router.get("/houses/{house_id}/attachments")
def api_list_attachments(
    house_id: str,
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = db.list_attachments(user, house_id)
    if rows is None:
        raise HTTPException(status_code=404, detail="Bâtiment introuvable ou hors périmètre.")
    return rows


@router.post("/houses/{house_id}/attachments", status_code=201)
async def api_upload_attachment(
    house_id: str,
    request: Request,
    file: UploadFile = File(...),
    category: str = Form("photo_facade"),
    caption: str = Form(""),
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    raw_bytes = await file.read(MAX_ATTACHMENT_BYTES + 1)
    if len(raw_bytes) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(status_code=413, detail="Taille maximale dépassée (5 Mio maximum).")
    created = db.save_attachment(
        user,
        house_id,
        category=category,
        original_filename=file.filename or "piece",
        caption=caption,
        raw_bytes=raw_bytes,
        ip_address=client_ip(request),
    )
    if created is None:
        raise HTTPException(status_code=404, detail="Bâtiment introuvable.")
    return created


@router.get("/attachments/{attachment_id}/file")
def api_download_attachment(
    attachment_id: int,
    user: AuthUser = Depends(get_current_user),
) -> FileResponse:
    res = db.get_attachment_file(user, attachment_id)
    if res is None:
        raise HTTPException(status_code=404, detail="Pièce jointe introuvable ou hors périmètre.")
    file_path, mime_type, original_name = res
    safe_hdr_name = re.sub(r'[^a-zA-Z0-9._ -]', "_", original_name)
    return FileResponse(
        path=str(file_path),
        media_type=mime_type,
        filename=safe_hdr_name,
        headers={"Content-Disposition": f'inline; filename="{safe_hdr_name}"'},
    )


@router.delete("/attachments/{attachment_id}")
def api_delete_attachment(
    attachment_id: int,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    res = db.delete_attachment(user, attachment_id, ip_address=client_ip(request))
    if res is None:
        raise HTTPException(status_code=404, detail="Pièce jointe introuvable.")
    return res


# ---------------------------------------------------------------------------
# Workflow non destructif : correction géométrique & fusion doublons
# ---------------------------------------------------------------------------

@router.post("/houses/{house_id}/correct-geometry")
async def api_correct_geometry(
    house_id: str,
    payload: GeometryCorrectionRequest,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    res = db.correct_house_geometry(user, house_id, payload, ip_address=client_ip(request))
    if res is None:
        raise HTTPException(status_code=404, detail="Bâtiment introuvable.")
    stats = db.get_stats(user)
    await hub.broadcast("house_created", {"house": res["new_house"], "stats": stats})
    return res


@router.post("/houses/{house_id}/merge")
async def api_merge_duplicates(
    house_id: str,
    payload: MergeDuplicatesRequest,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    res = db.merge_house_duplicates(user, house_id, payload, ip_address=client_ip(request))
    if res is None:
        raise HTTPException(status_code=404, detail="Bâtiment cible introuvable.")
    stats = db.get_stats(user)
    await hub.broadcast("house_updated", {"house": res["target_house"], "stats": stats})
    return res
