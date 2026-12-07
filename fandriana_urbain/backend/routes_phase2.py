"""Routes API Phase 2 : Infrastructures, Économie/Fiscalité, Projets PCD/PRD et Risques BNGRC."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

import pg_database as db
from deps import client_ip, get_current_user, verify_csrf
from schemas_phase2 import (
    EconomicActivityCreate,
    FiscalRollUpsert,
    HazardZoneCreate,
    InfrastructureCreate,
    InfrastructureUpdate,
    MilestoneCreate,
    ProjectCreate,
    ProjectUpdate,
)
from security import AuthUser

router = APIRouter(prefix="/api", tags=["phase2"])


# ---------------------------------------------------------------------------
# 1. Infrastructures & Accessibilité spatiale
# ---------------------------------------------------------------------------

@router.get("/infrastructures")
def api_list_infrastructures(
    infra_type: str | None = Query(default=None, max_length=40),
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return db.list_infrastructures(user, infra_type=infra_type, commune=commune)


@router.get("/infrastructures.geojson")
def api_infrastructures_geojson(
    infra_type: str | None = Query(default=None, max_length=40),
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> JSONResponse:
    return JSONResponse(content=db.export_infrastructures_geojson(user, infra_type=infra_type, commune=commune))


@router.post("/infrastructures", status_code=201)
def api_create_infrastructure(
    payload: InfrastructureCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    return db.create_infrastructure(user, payload, ip_address=client_ip(request))


@router.patch("/infrastructures/{infra_id}")
def api_update_infrastructure(
    infra_id: int,
    payload: InfrastructureUpdate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    updated = db.update_infrastructure(user, infra_id, payload, ip_address=client_ip(request))
    if updated is None:
        raise HTTPException(status_code=404, detail="Infrastructure introuvable.")
    return updated


@router.get("/accessibility")
def api_accessibility(
    commune: str | None = Query(default=None, max_length=80),
    limit: int = Query(default=60, ge=1, le=350),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return db.get_fokontany_accessibility(user, commune=commune, limit=limit)


@router.get("/accessibility/zones.geojson")
def api_accessibility_zones(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> JSONResponse:
    return JSONResponse(content=db.get_accessibility_buffers_geojson(user, commune=commune))


@router.get("/analytics/charts")
def api_charts_analytics(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return db.get_charts_analytics(user, commune=commune)


@router.get("/forests.geojson")
def api_forests_geojson(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> JSONResponse:
    return JSONResponse(content=db.get_forests_geojson(user, commune=commune))


@router.get("/forests/stats")
def api_forests_stats(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return db.get_forests_stats(user, commune=commune)


@router.get("/water-bodies.geojson")
def api_water_bodies_geojson(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> JSONResponse:
    return JSONResponse(content=db.get_water_bodies_geojson(user, commune=commune))


@router.get("/water-bodies/stats")
def api_water_bodies_stats(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return db.get_water_bodies_stats(user, commune=commune)


# ---------------------------------------------------------------------------
# 2. Économie locale & Fiscalité communale (IFPB/IFT restreinte)
# ---------------------------------------------------------------------------

@router.get("/economy/activities")
def api_list_activities(
    commune: str | None = Query(default=None, max_length=80),
    activity_type: str | None = Query(default=None, max_length=32),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return db.list_activities(user, commune=commune, activity_type=activity_type)


@router.post("/economy/activities", status_code=201)
def api_create_activity(
    payload: EconomicActivityCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    return db.create_activity(user, payload, ip_address=client_ip(request))


@router.get("/fiscal/rolls")
def api_list_fiscal_rolls(
    tax_year: int | None = Query(default=None, ge=2020, le=2100),
    commune: str | None = Query(default=None, max_length=80),
    recovery_status: str | None = Query(default=None, max_length=24),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return db.list_fiscal_rolls(user, tax_year=tax_year, commune=commune, recovery_status=recovery_status)


@router.post("/fiscal/rolls", status_code=201)
def api_upsert_fiscal_roll(
    payload: FiscalRollUpsert,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    row = db.upsert_fiscal_roll(user, payload, ip_address=client_ip(request))
    if row is None:
        raise HTTPException(status_code=404, detail="Bâtiment introuvable.")
    return row


# ---------------------------------------------------------------------------
# 3. Projets de développement (PCD/PRD) & Arbitrage déficitaire
# ---------------------------------------------------------------------------

@router.get("/projects")
def api_list_projects(
    commune: str | None = Query(default=None, max_length=80),
    sector: str | None = Query(default=None, max_length=32),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return db.list_projects(user, commune=commune, sector=sector)


@router.get("/projects.geojson")
def api_projects_geojson(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> JSONResponse:
    rows = db.list_projects(user, commune=commune)
    features = []
    for r in rows:
        geom = r.pop("geometry", None)
        if geom:
            features.append({"type": "Feature", "id": r["id"], "properties": r, "geometry": geom})
    return JSONResponse(content={"type": "FeatureCollection", "features": features})


@router.post("/projects", status_code=201)
def api_create_project(
    payload: ProjectCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    return db.create_project(user, payload, ip_address=client_ip(request))


@router.patch("/projects/{project_id}")
def api_update_project(
    project_id: int,
    payload: ProjectUpdate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    updated = db.update_project(user, project_id, payload, ip_address=client_ip(request))
    if updated is None:
        raise HTTPException(status_code=404, detail="Projet introuvable.")
    return updated


@router.post("/projects/{project_id}/milestones", status_code=201)
def api_add_milestone(
    project_id: int,
    payload: MilestoneCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    m = db.add_milestone(user, project_id, payload, ip_address=client_ip(request))
    if m is None:
        raise HTTPException(status_code=404, detail="Projet introuvable.")
    return m


@router.get("/projects/arbitrage")
def api_investment_arbitrage(
    limit: int = Query(default=25, ge=1, le=100),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return db.get_deficit_investment_arbitrage(user, limit=limit)


# ---------------------------------------------------------------------------
# 4. Risques Naturels & Résilience BNGRC
# ---------------------------------------------------------------------------

@router.get("/risks/hazards")
def api_list_hazards(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return db.list_hazard_zones(user, commune=commune)


@router.get("/risks/hazards.geojson")
def api_hazards_geojson(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> JSONResponse:
    rows = db.list_hazard_zones(user, commune=commune)
    features = []
    for r in rows:
        geom = r.pop("geometry", None)
        if geom:
            features.append({"type": "Feature", "id": r["id"], "properties": r, "geometry": geom})
    return JSONResponse(content={"type": "FeatureCollection", "features": features})


@router.post("/risks/hazards", status_code=201)
def api_create_hazard(
    payload: HazardZoneCreate,
    request: Request,
    user: AuthUser = Depends(verify_csrf),
) -> dict[str, Any]:
    return db.create_hazard_zone(user, payload, ip_address=client_ip(request))


@router.get("/risks/contingency")
def api_contingency_summary(
    commune: str | None = Query(default=None, max_length=80),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return db.get_resilience_contingency_summary(user, commune=commune)


# ---------------------------------------------------------------------------
# 5. Recherche territoriale unifiée (Communes, Fokontany, Infras, Projets, Bâtis)
# ---------------------------------------------------------------------------

@router.get("/search")
def api_territorial_search(
    q: str = Query(default="", max_length=120),
    kind: str | None = Query(default=None, max_length=24),
    commune: str | None = Query(default=None, max_length=80),
    limit: int = Query(default=20, ge=1, le=50),
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    return db.search_territorial(user, query=q, kind=kind, commune=commune, limit=limit)


@router.get("/search/boundary.geojson")
def api_search_boundary_geojson(
    kind: str = Query(..., pattern="^(fokontany|commune|forest|water)$"),
    id: int = Query(..., ge=1),
    user: AuthUser = Depends(get_current_user),
) -> JSONResponse:
    return JSONResponse(content=db.get_admin_boundary_geojson(user, kind=kind, entity_id=id))
