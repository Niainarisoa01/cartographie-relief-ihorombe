"""Façade compatibilité pour l'accès PostgreSQL + PostGIS."""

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
from houses_repo import (
    add_house_event,
    create_house,
    get_house,
    get_stats,
    list_houses,
    list_recent_events,
    update_house,
)

__all__ = [
    "add_house_event",
    "authenticate_user",
    "close_pool",
    "create_house",
    "create_user",
    "export_houses_geojson",
    "export_houses_geopackage",
    "get_cursor",
    "get_dsn",
    "get_house",
    "get_session_user",
    "get_stats",
    "init_pool",
    "list_audit_logs",
    "list_houses",
    "list_recent_events",
    "list_users",
    "revoke_session",
    "update_house",
]
