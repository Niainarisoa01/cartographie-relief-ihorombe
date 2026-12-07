"""Phase 2+ : Table forest_zones pour le couvert forestier ESA WorldCover 10m et les boisements OSM.

Revision ID: 0004_forest_zones
Revises: 0003_phase2_business_modules
Create Date: 2026-12-07
"""

from __future__ import annotations

from alembic import op

revision = "0004_forest_zones"
down_revision = "0003_phase2_business_modules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS forest_zones (
            id BIGSERIAL PRIMARY KEY,
            code VARCHAR(48) UNIQUE NOT NULL,
            district_id INTEGER NOT NULL REFERENCES districts(id) ON DELETE RESTRICT,
            commune_id INTEGER REFERENCES communes(id) ON DELETE SET NULL,
            fokontany_id INTEGER REFERENCES fokontany(id) ON DELETE SET NULL,
            name VARCHAR(180) NOT NULL DEFAULT '',
            forest_type VARCHAR(48) NOT NULL CHECK (
                forest_type IN ('foret_dense_esa10m', 'foret_osm', 'boisement_osm', 'aire_protegee')
            ),
            source VARCHAR(48) NOT NULL DEFAULT 'ESA_WorldCover_10m',
            area_ha DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            lon DOUBLE PRECISION NOT NULL,
            lat DOUBLE PRECISION NOT NULL,
            geom GEOMETRY(MultiPolygon, 4326) NOT NULL,
            geom_utm GEOMETRY(MultiPolygon, 32738) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_forest_geom ON forest_zones USING GIST (geom);
        CREATE INDEX IF NOT EXISTS idx_forest_geom_utm ON forest_zones USING GIST (geom_utm);
        CREATE INDEX IF NOT EXISTS idx_forest_commune ON forest_zones(commune_id);
        CREATE INDEX IF NOT EXISTS idx_forest_type ON forest_zones(forest_type);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS forest_zones;")
