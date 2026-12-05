"""Schémas Pydantic v2 Phase 2 (Infrastructures, Économie/Fiscalité, Projets PCD/PRD, Risques BNGRC)."""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

InfraType = Literal[
    "epp", "ceg", "lycee", "csb", "chrd",
    "point_eau", "marche", "batiment_public",
    "piste_rurale", "ouvrage_hydroagricole",
]
InfraStatus = Literal[
    "operationnel", "degrade", "en_panne", "ferme", "saisonnier_praticable", "saisonnier_coupe"
]
SeasonalAccess = Literal["toute_saison", "saison_seche_uniquement", "coupe", "non_applicable"]

ActivityType = Literal[
    "commerce", "artisanat", "marche", "service", "collecte_agricole", "transport", "autre"
]
ActivityStatus = Literal["actif", "suspendu", "ferme"]

TaxType = Literal["IFPB", "IFT"]
RecoveryStatus = Literal["paye", "partiel", "en_retard", "exonere"]

PlanLevel = Literal["PCD", "PRD", "PIC"]
ProjectSector = Literal[
    "education", "sante", "eau", "routes", "agriculture", "energie", "gouvernance"
]
ProjectStatus = Literal["planifie", "en_cours", "suspendu", "acheve"]
GeometryKind = Literal["ponctuel", "lineaire", "zonal"]
MilestoneStatus = Literal["a_faire", "en_cours", "valide", "en_retard"]

HazardType = Literal["inondation_bas_fond", "lavaka_erosion", "glissement_pente", "cyclone_vent"]
HazardSeverity = Literal["modere", "eleve", "critique"]


class InfrastructureCreate(BaseModel):
    infra_type: InfraType
    name: str = Field(min_length=2, max_length=180)
    lon: float = Field(ge=43.0, le=51.0)
    lat: float = Field(ge=-26.0, le=-11.5)
    status: InfraStatus = "operationnel"
    seasonal_access: SeasonalAccess = "toute_saison"
    capacity: int = Field(default=0, ge=0, le=100000)
    manager_name: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=500)
    commune: Optional[str] = Field(default=None, max_length=120)


class InfrastructureUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=180)
    status: Optional[InfraStatus] = None
    seasonal_access: Optional[SeasonalAccess] = None
    capacity: Optional[int] = Field(default=None, ge=0, le=100000)
    manager_name: Optional[str] = Field(default=None, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=500)


class EconomicActivityCreate(BaseModel):
    activity_type: ActivityType
    business_name: str = Field(min_length=2, max_length=180)
    lon: float = Field(ge=43.0, le=51.0)
    lat: float = Field(ge=-26.0, le=-11.5)
    house_id: Optional[str] = Field(default=None, max_length=32)
    operator_name: str = Field(default="", max_length=160)
    phone: str = Field(default="", max_length=40)
    patent_ref: str = Field(default="", max_length=64)
    employees_count: int = Field(default=1, ge=0, le=2000)
    daily_market_fee_ar: int = Field(default=0, ge=0, le=5000000)
    is_formal: bool = False


class FiscalRollUpsert(BaseModel):
    house_id: str = Field(min_length=4, max_length=32)
    tax_year: int = Field(ge=2020, le=2100)
    tax_type: TaxType
    taxpayer_name: str = Field(default="", max_length=160)
    assessed_amount_ar: int = Field(ge=0, le=500000000)
    paid_amount_ar: int = Field(default=0, ge=0, le=500000000)
    recovery_status: RecoveryStatus = "en_retard"
    exemption_reason: str = Field(default="", max_length=200)
    receipt_ref: str = Field(default="", max_length=64)
    due_date: Optional[date] = None


class ProjectCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    plan_level: PlanLevel = "PCD"
    sector: ProjectSector
    lon: float = Field(ge=43.0, le=51.0)
    lat: float = Field(ge=-26.0, le=-11.5)
    commune: Optional[str] = Field(default=None, max_length=120)
    description: str = Field(default="", max_length=1000)
    donor: str = Field(default="", max_length=120)
    contractor: str = Field(default="", max_length=120)
    budget_ar: int = Field(default=0, ge=0)
    disbursed_ar: int = Field(default=0, ge=0)
    physical_progress_pct: int = Field(default=0, ge=0, le=100)
    financial_progress_pct: int = Field(default=0, ge=0, le=100)
    status: ProjectStatus = "planifie"
    geometry_kind: GeometryKind = "ponctuel"


class ProjectUpdate(BaseModel):
    status: Optional[ProjectStatus] = None
    physical_progress_pct: Optional[int] = Field(default=None, ge=0, le=100)
    financial_progress_pct: Optional[int] = Field(default=None, ge=0, le=100)
    disbursed_ar: Optional[int] = Field(default=None, ge=0)
    contractor: Optional[str] = Field(default=None, max_length=120)


class MilestoneCreate(BaseModel):
    title: str = Field(min_length=2, max_length=180)
    target_date: Optional[date] = None
    status: MilestoneStatus = "a_faire"
    progress_pct: int = Field(default=0, ge=0, le=100)
    notes: str = Field(default="", max_length=500)


class HazardZoneCreate(BaseModel):
    hazard_type: HazardType
    severity: HazardSeverity = "eleve"
    name: str = Field(min_length=3, max_length=180)
    lon: float = Field(ge=43.0, le=51.0)
    lat: float = Field(ge=-26.0, le=-11.5)
    radius_m: float = Field(default=120.0, ge=25.0, le=2000.0)
    contingency_measure: str = Field(default="", max_length=600)
