"""Schémas Pydantic v2 stricts pour la validation des données par maison."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

UsageType = Literal[
    "habitation",
    "commerce",
    "equipement_public",
    "mixte",
    "vacant",
    "en_construction",
]
WaterStatus = Literal["jirama", "borne_puits", "aucun"]
ElectricityStatus = Literal["jirama", "solaire", "aucun"]
SanitationStatus = Literal["conforme", "basique", "absent"]
TaxStatus = Literal["a_jour", "en_retard", "exonere"]
BuildingCondition = Literal["bon", "moyen", "a_rehabiliter", "risque"]
AlertLevel = Literal["normal", "vigilance", "alerte"]
EventType = Literal[
    "visite_terrain",
    "panne_eau",
    "panne_electricite",
    "risque_pente_inondation",
    "travaux",
    "fiscalite",
    "resolu",
    "autre",
]


class HouseCreate(BaseModel):
    """Création d'une nouvelle maison géolocalisée dans le district de Fandriana."""

    lon: float = Field(ge=47.10, le=47.80)
    lat: float = Field(ge=-20.60, le=-19.95)
    name: str = Field(default="", max_length=120)
    commune: str = Field(default="Fandriana", min_length=1, max_length=80)
    fokontany: str = Field(default="Centre Fandriana", min_length=1, max_length=80)
    address: str = Field(default="", max_length=160)
    usage_type: UsageType = "habitation"
    building_condition: BuildingCondition = "bon"
    levels: int = Field(default=1, ge=1, le=15)
    occupants: int = Field(default=4, ge=0, le=200)
    owner_name: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=32)
    water_status: WaterStatus = "borne_puits"
    electricity_status: ElectricityStatus = "jirama"
    sanitation_status: SanitationStatus = "basique"
    tax_status: TaxStatus = "a_jour"
    alert_level: AlertLevel = "normal"
    notes: str = Field(default="", max_length=500)


class HouseUpdate(BaseModel):
    """Mise à jour partielle de la situation d'une maison."""

    name: Optional[str] = Field(default=None, max_length=120)
    commune: Optional[str] = Field(default=None, min_length=1, max_length=80)
    fokontany: Optional[str] = Field(default=None, min_length=1, max_length=80)
    address: Optional[str] = Field(default=None, max_length=160)
    usage_type: Optional[UsageType] = None
    building_condition: Optional[BuildingCondition] = None
    levels: Optional[int] = Field(default=None, ge=1, le=15)
    occupants: Optional[int] = Field(default=None, ge=0, le=200)
    owner_name: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=32)
    water_status: Optional[WaterStatus] = None
    electricity_status: Optional[ElectricityStatus] = None
    sanitation_status: Optional[SanitationStatus] = None
    tax_status: Optional[TaxStatus] = None
    alert_level: Optional[AlertLevel] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class EventCreate(BaseModel):
    """Déclaration d'un événement ou d'une alerte temps réel sur une maison."""

    event_type: EventType
    severity: AlertLevel = "vigilance"
    description: str = Field(min_length=2, max_length=400)
    reporter: str = Field(default="Agent communal", min_length=1, max_length=80)
    update_house_alert: bool = True
