"""Schémas Pydantic v2 stricts (Auth, RBAC, Bâti, Ménages, Fokontany, Validation terrain)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

UsageType = Literal["habitation", "commerce", "equipement_public", "mixte", "vacant", "en_construction"]
WaterStatus = Literal["jirama", "borne_puits", "aucun"]
ElectricityStatus = Literal["jirama", "solaire", "aucun"]
SanitationStatus = Literal["conforme", "basique", "absent"]
TaxStatus = Literal["a_jour", "en_retard", "exonere"]
BuildingCondition = Literal["bon", "moyen", "a_rehabiliter", "risque"]
AlertLevel = Literal["normal", "vigilance", "alerte"]
VerificationStatus = Literal["non_verifie", "en_verification", "verifie_terrain"]
UserRole = Literal["super_admin", "chef_district", "maire", "chef_fokontany", "agent_terrain", "observateur"]
EventType = Literal[
    "visite_terrain", "panne_eau", "panne_electricite", "risque_pente_inondation",
    "travaux", "fiscalite", "resolu", "autre",
]
VulnerabilityLevel = Literal["aucune", "moderee", "elevee", "critique"]
OccupancyStatus = Literal["proprietaire", "locataire", "heberge", "autre"]
HouseholdWater = Literal["heritage_batiment", "jirama", "borne_puits", "aucun"]
HouseholdElec = Literal["heritage_batiment", "jirama", "solaire", "aucun"]
HouseholdSanitation = Literal["heritage_batiment", "conforme", "basique", "absent"]
AttachmentCategory = Literal["photo_facade", "arrete_permis", "croquis", "autre"]


class LoginRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=4, max_length=128)


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    role: UserRole
    district_id: Optional[int] = Field(default=None, ge=1)
    commune_id: Optional[int] = Field(default=None, ge=1)
    fokontany_id: Optional[int] = Field(default=None, ge=1)


class HouseCreate(BaseModel):
    """Création d'un nouveau bâtiment géolocalisé dans un district."""

    lon: float = Field(ge=43.0, le=51.0)
    lat: float = Field(ge=-26.0, le=-11.5)
    name: str = Field(default="", max_length=160)
    commune: str = Field(default="Fandriana", min_length=1, max_length=120)
    fokontany: str = Field(default="Centre Fandriana", min_length=1, max_length=120)
    address: str = Field(default="", max_length=200)
    usage_type: UsageType = "habitation"
    building_condition: BuildingCondition = "bon"
    levels: int = Field(default=1, ge=1, le=15)
    occupants: int = Field(default=0, ge=0, le=200)
    owner_name: str = Field(default="", max_length=160)
    phone: str = Field(default="", max_length=40)
    water_status: WaterStatus = "borne_puits"
    electricity_status: ElectricityStatus = "solaire"
    sanitation_status: SanitationStatus = "basique"
    tax_status: TaxStatus = "a_jour"
    alert_level: AlertLevel = "normal"
    notes: str = Field(default="", max_length=500)
    verify_now: bool = True


class HouseUpdate(BaseModel):
    """Mise à jour partielle de la situation d'un bâtiment."""

    name: Optional[str] = Field(default=None, max_length=160)
    commune: Optional[str] = Field(default=None, min_length=1, max_length=120)
    fokontany: Optional[str] = Field(default=None, min_length=1, max_length=120)
    address: Optional[str] = Field(default=None, max_length=200)
    usage_type: Optional[UsageType] = None
    building_condition: Optional[BuildingCondition] = None
    levels: Optional[int] = Field(default=None, ge=1, le=15)
    occupants: Optional[int] = Field(default=None, ge=0, le=200)
    owner_name: Optional[str] = Field(default=None, max_length=160)
    phone: Optional[str] = Field(default=None, max_length=40)
    water_status: Optional[WaterStatus] = None
    electricity_status: Optional[ElectricityStatus] = None
    sanitation_status: Optional[SanitationStatus] = None
    tax_status: Optional[TaxStatus] = None
    alert_level: Optional[AlertLevel] = None
    notes: Optional[str] = Field(default=None, max_length=500)
    verification_status: Optional[VerificationStatus] = None
    verify_now: bool = False


class EventCreate(BaseModel):
    """Déclaration d'un événement ou d'une alerte temps réel sur un bâtiment."""

    event_type: EventType
    severity: AlertLevel = "vigilance"
    description: str = Field(min_length=2, max_length=400)
    reporter: str = Field(default="Agent communal", min_length=1, max_length=120)
    update_house_alert: bool = True


class HouseholdCreate(BaseModel):
    """Ménage rattaché à un bâtiment (0..N ménages par bâtiment)."""

    head_name: str = Field(min_length=2, max_length=160)
    phone: str = Field(default="", max_length=40)
    occupants_count: int = Field(default=1, ge=0, le=200)
    children_under5: int = Field(default=0, ge=0, le=100)
    elderly_65plus: int = Field(default=0, ge=0, le=100)
    vulnerability_level: VulnerabilityLevel = "aucune"
    vulnerability_notes: str = Field(default="", max_length=400)
    water_access: HouseholdWater = "heritage_batiment"
    electricity_access: HouseholdElec = "heritage_batiment"
    sanitation_access: HouseholdSanitation = "heritage_batiment"
    occupancy_status: OccupancyStatus = "proprietaire"


class HouseholdUpdate(BaseModel):
    head_name: Optional[str] = Field(default=None, min_length=2, max_length=160)
    phone: Optional[str] = Field(default=None, max_length=40)
    occupants_count: Optional[int] = Field(default=None, ge=0, le=200)
    children_under5: Optional[int] = Field(default=None, ge=0, le=100)
    elderly_65plus: Optional[int] = Field(default=None, ge=0, le=100)
    vulnerability_level: Optional[VulnerabilityLevel] = None
    vulnerability_notes: Optional[str] = Field(default=None, max_length=400)
    water_access: Optional[HouseholdWater] = None
    electricity_access: Optional[HouseholdElec] = None
    sanitation_access: Optional[HouseholdSanitation] = None
    occupancy_status: Optional[OccupancyStatus] = None


class FokontanyUpdate(BaseModel):
    chef_name: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=40)
    office_address: Optional[str] = Field(default=None, max_length=200)
    population_officielle: Optional[int] = Field(default=None, ge=0, le=500000)


class GeometryCorrectionRequest(BaseModel):
    """Correction non destructive de l'emplacement ou l'emprise d'un bâtiment."""

    lon: float = Field(ge=43.0, le=51.0)
    lat: float = Field(ge=-26.0, le=-11.5)
    reason: str = Field(min_length=3, max_length=300)
    half_size_m: float = Field(default=4.5, ge=2.0, le=40.0)


class MergeDuplicatesRequest(BaseModel):
    """Fusion non destructive d'un ou plusieurs doublons dans un bâtiment cible."""

    duplicate_ids: list[str] = Field(min_length=1, max_length=10)
    reason: str = Field(min_length=3, max_length=300)
