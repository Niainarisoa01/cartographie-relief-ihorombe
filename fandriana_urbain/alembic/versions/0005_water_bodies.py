"""Phase 2+ : Table water_bodies (lacs OSM + plans d'eau et larges fleuves ESA WorldCover 10m).

Revision ID: 0005_water_bodies
Revises: 0004_forest_zones
Create Date: 2026-12-07
"""

from __future__ import annotations

from alembic import op

revision = "0005_water_bodies"
down_revision = "0004_forest_zones"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS water_bodies (
            id BIGSERIAL PRIMARY KEY,
            code VARCHAR(48) UNIQUE NOT NULL,
            district_id INTEGER NOT NULL REFERENCES districts(id) ON DELETE RESTRICT,
            commune_id INTEGER REFERENCES communes(id) ON DELETE SET NULL,
            fokontany_id INTEGER REFERENCES fokontany(id) ON DELETE SET NULL,
            name VARCHAR(180) NOT NULL DEFAULT '',
            water_type VARCHAR(32) NOT NULL CHECK (
                water_type IN ('lac_osm', 'fleuve_esa10m', 'retenue_eau', 'zone_humide')
            ),
            source VARCHAR(48) NOT NULL DEFAULT 'ESA_WorldCover_10m',
            area_ha DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            lon DOUBLE PRECISION NOT NULL,
            lat DOUBLE PRECISION NOT NULL,
            geom GEOMETRY(MultiPolygon, 4326) NOT NULL,
            geom_utm GEOMETRY(MultiPolygon, 32738) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_water_geom ON water_bodies USING GIST (geom);
        CREATE INDEX IF NOT EXISTS idx_water_geom_utm ON water_bodies USING GIST (geom_utm);
        CREATE INDEX IF NOT EXISTS idx_water_commune ON water_bodies(commune_id);
        CREATE INDEX IF NOT EXISTS idx_water_type ON water_bodies(water_type);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS water_bodies;")
