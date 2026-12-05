"""Façade compatibilité pour l'accès PostgreSQL + PostGIS."""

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
from lifecycle_repo import correct_house_geometry, merge_house_duplicates

__all__ = [
    "add_house_event",
    "authenticate_user",
    "close_pool",
    "correct_house_geometry",
    "create_house",
    "create_household",
    "create_user",
    "deactivate_household",
    "delete_attachment",
    "export_fokontany_geojson",
    "export_houses_geojson",
    "export_houses_geopackage",
    "get_attachment_file",
    "get_cursor",
    "get_dsn",
    "get_fokontany",
    "get_house",
    "get_session_user",
    "get_stats",
    "init_pool",
    "list_attachments",
    "list_audit_logs",
    "list_fokontany",
    "list_households",
    "list_houses",
    "list_recent_events",
    "list_users",
    "merge_house_duplicates",
    "revoke_session",
    "save_attachment",
    "update_fokontany",
    "update_house",
    "update_household",
]
