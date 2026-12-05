"""Phase 1 : Référentiel officiel Fokontany, table households, pièces jointes et workflow non destructif.

Revision ID: 0002_phase1_fokontany_households
Revises: 0001_phase0_postgis
Create Date: 2026-12-06
"""

from __future__ import annotations

from alembic import op

revision = "0002_phase1_fokontany_households"
down_revision = "0001_phase0_postgis"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE fokontany
            ADD COLUMN IF NOT EXISTS pcode VARCHAR(48) NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS source VARCHAR(64) NOT NULL DEFAULT 'osm_heuristic',
            ADD COLUMN IF NOT EXISTS chef_name VARCHAR(120) NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS phone VARCHAR(40) NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS office_address VARCHAR(200) NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS population_officielle INTEGER NOT NULL DEFAULT 0,
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        CREATE INDEX IF NOT EXISTS idx_fokontany_pcode ON fokontany(pcode);

        ALTER TABLE houses
            ADD COLUMN IF NOT EXISTS lifecycle_status VARCHAR(24) NOT NULL DEFAULT 'actif'
                CHECK (lifecycle_status IN ('actif', 'archive', 'fusionne')),
            ADD COLUMN IF NOT EXISTS archived_from VARCHAR(160) NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS replaced_by_id VARCHAR(32) REFERENCES houses(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS archived_reason TEXT NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS archived_by INTEGER REFERENCES users(id) ON DELETE SET NULL;

        CREATE INDEX IF NOT EXISTS idx_houses_lifecycle ON houses(lifecycle_status);
        CREATE INDEX IF NOT EXISTS idx_houses_replaced_by ON houses(replaced_by_id);

        CREATE OR REPLACE VIEW buildings AS
            SELECT * FROM houses;

        CREATE TABLE IF NOT EXISTS households (
            id BIGSERIAL PRIMARY KEY,
            house_id VARCHAR(32) NOT NULL REFERENCES houses(id) ON DELETE CASCADE,
            household_code VARCHAR(48) NOT NULL,
            head_name VARCHAR(160) NOT NULL,
            phone VARCHAR(40) NOT NULL DEFAULT '',
            occupants_count INTEGER NOT NULL DEFAULT 1 CHECK (occupants_count >= 0 AND occupants_count <= 200),
            children_under5 INTEGER NOT NULL DEFAULT 0 CHECK (children_under5 >= 0 AND children_under5 <= 100),
            elderly_65plus INTEGER NOT NULL DEFAULT 0 CHECK (elderly_65plus >= 0 AND elderly_65plus <= 100),
            vulnerability_level VARCHAR(24) NOT NULL DEFAULT 'aucune'
                CHECK (vulnerability_level IN ('aucune', 'moderee', 'elevee', 'critique')),
            vulnerability_notes TEXT NOT NULL DEFAULT '',
            water_access VARCHAR(32) NOT NULL DEFAULT 'heritage_batiment'
                CHECK (water_access IN ('heritage_batiment', 'jirama', 'borne_puits', 'aucun')),
            electricity_access VARCHAR(32) NOT NULL DEFAULT 'heritage_batiment'
                CHECK (electricity_access IN ('heritage_batiment', 'jirama', 'solaire', 'aucun')),
            sanitation_access VARCHAR(32) NOT NULL DEFAULT 'heritage_batiment'
                CHECK (sanitation_access IN ('heritage_batiment', 'conforme', 'basique', 'absent')),
            occupancy_status VARCHAR(24) NOT NULL DEFAULT 'proprietaire'
                CHECK (occupancy_status IN ('proprietaire', 'locataire', 'heberge', 'autre')),
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (house_id, household_code)
        );
        CREATE INDEX IF NOT EXISTS idx_households_house ON households(house_id);
        CREATE INDEX IF NOT EXISTS idx_households_active ON households(is_active);
        CREATE INDEX IF NOT EXISTS idx_households_vuln ON households(vulnerability_level);

        CREATE TABLE IF NOT EXISTS house_attachments (
            id BIGSERIAL PRIMARY KEY,
            house_id VARCHAR(32) NOT NULL REFERENCES houses(id) ON DELETE CASCADE,
            category VARCHAR(32) NOT NULL DEFAULT 'photo_facade'
                CHECK (category IN ('photo_facade', 'arrete_permis', 'croquis', 'autre')),
            original_filename VARCHAR(180) NOT NULL,
            stored_filename VARCHAR(120) UNIQUE NOT NULL,
            mime_type VARCHAR(64) NOT NULL,
            size_bytes INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 5242880),
            sha256 VARCHAR(64) NOT NULL,
            caption VARCHAR(240) NOT NULL DEFAULT '',
            uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_attachments_house ON house_attachments(house_id);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS house_attachments;
        DROP TABLE IF EXISTS households;
        DROP VIEW IF EXISTS buildings;
        ALTER TABLE houses
            DROP COLUMN IF EXISTS archived_by,
            DROP COLUMN IF EXISTS archived_at,
            DROP COLUMN IF EXISTS archived_reason,
            DROP COLUMN IF EXISTS replaced_by_id,
            DROP COLUMN IF EXISTS archived_from,
            DROP COLUMN IF EXISTS lifecycle_status;
        ALTER TABLE fokontany
            DROP COLUMN IF EXISTS updated_at,
            DROP COLUMN IF EXISTS population_officielle,
            DROP COLUMN IF EXISTS office_address,
            DROP COLUMN IF EXISTS phone,
            DROP COLUMN IF EXISTS chef_name,
            DROP COLUMN IF EXISTS source,
            DROP COLUMN IF EXISTS pcode;
        """
    )
