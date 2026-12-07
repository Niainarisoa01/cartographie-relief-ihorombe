"""Façade compatibilité pour l'accès PostgreSQL + PostGIS."""

from analytics_repo import (
    get_accessibility_buffers_geojson,
    get_charts_analytics,
    get_forests_geojson,
    get_forests_stats,
    get_water_bodies_geojson,
    get_water_bodies_stats,
)
from attachments_repo import delete_attachment, get_attachment_file, list_attachments, save_attachment
from auth_repo import (
    authenticate_user,
    create_user,
    get_session_user,
    list_audit_logs,
    list_users,
    revoke_session,
)
from db_pool import close_pool, get_cursor, get_dsn, init_pool
from export_gpkg import export_houses_geojson, export_houses_geopackage
from economy_fiscal_repo import (
    create_activity,
    list_activities,
    list_fiscal_rolls,
    upsert_fiscal_roll,
)
from fokontany_repo import (
    export_fokontany_geojson,
    get_fokontany,
    list_fokontany,
    update_fokontany,
)
from households_repo import create_household, deactivate_household, list_households, update_household
from houses_repo import (
    add_house_event,
    create_house,
    get_house,
    get_stats,
    list_houses,
    list_recent_events,
    update_house,
)
from infra_repo import (
    create_infrastructure,
    export_infrastructures_geojson,
    get_fokontany_accessibility,
    list_infrastructures,
    update_infrastructure,
)
from lifecycle_repo import correct_house_geometry, merge_house_duplicates
from search_repo import get_admin_boundary_geojson, search_territorial
from projects_risks_repo import (
    add_milestone,
    create_hazard_zone,
    create_project,
    get_deficit_investment_arbitrage,
    get_resilience_contingency_summary,
    list_hazard_zones,
    list_projects,
    update_project,
)

__all__ = [
    "add_house_event",
    "add_milestone",
    "authenticate_user",
    "close_pool",
    "correct_house_geometry",
    "create_activity",
    "create_hazard_zone",
    "create_house",
    "create_household",
    "create_infrastructure",
    "create_project",
    "create_user",
    "deactivate_household",
    "delete_attachment",
    "export_fokontany_geojson",
    "export_houses_geojson",
    "export_houses_geopackage",
    "export_infrastructures_geojson",
    "get_accessibility_buffers_geojson",
    "get_admin_boundary_geojson",
    "get_attachment_file",
    "get_charts_analytics",
    "get_cursor",
    "get_deficit_investment_arbitrage",
    "get_dsn",
    "get_fokontany",
    "get_fokontany_accessibility",
    "get_forests_geojson",
    "get_forests_stats",
    "get_house",
    "get_resilience_contingency_summary",
    "get_session_user",
    "get_stats",
    "get_water_bodies_geojson",
    "get_water_bodies_stats",
    "init_pool",
    "list_activities",
    "list_attachments",
    "list_audit_logs",
    "list_fiscal_rolls",
    "list_fokontany",
    "list_hazard_zones",
    "list_households",
    "list_houses",
    "list_infrastructures",
    "list_projects",
    "list_recent_events",
    "list_users",
    "merge_house_duplicates",
    "revoke_session",
    "save_attachment",
    "search_territorial",
    "update_fokontany",
    "update_house",
    "update_household",
    "update_infrastructure",
    "update_project",
    "upsert_fiscal_roll",
]
