"""Utilitaires spatiaux partagés pour la résolution territoriale PostGIS."""

from __future__ import annotations

from typing import Any


def resolve_admin_by_point(
    cur: Any,
    lon: float,
    lat: float,
    fallback_commune: str | None = None,
) -> tuple[int, int, int | None, str, str]:
    """Résout (district_id, commune_id, fokontany_id, commune_name, fokontany_name) depuis un point WGS84."""
    cur.execute(
        """
        SELECT f.id AS fokontany_id, f.name AS fokontany_name,
               c.id AS commune_id, c.name AS commune_name, c.district_id
        FROM fokontany f
        JOIN communes c ON c.id = f.commune_id
        WHERE f.is_official = TRUE AND f.geom IS NOT NULL
          AND ST_Contains(f.geom, ST_SetSRID(ST_Point(%s, %s), 4326))
        LIMIT 1
        """,
        (lon, lat),
    )
    row = cur.fetchone()
    if row is not None:
        return (
            int(row["district_id"]),
            int(row["commune_id"]),
            int(row["fokontany_id"]),
            row["commune_name"],
            row["fokontany_name"],
        )

    if fallback_commune:
        cur.execute(
            "SELECT id AS commune_id, district_id, name AS commune_name FROM communes WHERE LOWER(name) = LOWER(%s) LIMIT 1",
            (fallback_commune.strip(),),
        )
        c_row = cur.fetchone()
    else:
        c_row = None

    if c_row is None:
        cur.execute(
            """
            SELECT id AS commune_id, district_id, name AS commune_name
            FROM communes
            WHERE geom IS NOT NULL
            ORDER BY ST_Distance(geom, ST_SetSRID(ST_Point(%s, %s), 4326)) ASC
            LIMIT 1
            """,
            (lon, lat),
        )
        c_row = cur.fetchone()

    cur.execute(
        """
        SELECT id, name
        FROM fokontany
        WHERE commune_id = %s
        ORDER BY (geom IS NOT NULL) DESC,
                 CASE WHEN geom IS NOT NULL THEN ST_Distance(geom, ST_SetSRID(ST_Point(%s, %s), 4326)) ELSE 0 END ASC,
                 id ASC
        LIMIT 1
        """,
        (c_row["commune_id"], lon, lat),
    )
    f_row = cur.fetchone()
    return (
        int(c_row["district_id"]),
        int(c_row["commune_id"]),
        int(f_row["id"]) if f_row else None,
        c_row["commune_name"],
        f_row["name"] if f_row else "",
    )
