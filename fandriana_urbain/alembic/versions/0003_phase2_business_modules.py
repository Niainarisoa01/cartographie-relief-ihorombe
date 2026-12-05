"""Phase 2 : Modules Métiers District (Infrastructures, Économie/Fiscalité, Projets PCD/PRD, Risques BNGRC).

Revision ID: 0003_phase2_business_modules
Revises: 0002_phase1_fokontany_households
Create Date: 2026-12-06
"""

from __future__ import annotations

from alembic import op

revision = "0003_phase2_business_modules"
down_revision = "0002_phase1_fokontany_households"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS infrastructures (
            id BIGSERIAL PRIMARY KEY,
            code VARCHAR(40) UNIQUE NOT NULL,
            district_id INTEGER NOT NULL REFERENCES districts(id) ON DELETE RESTRICT,
            commune_id INTEGER NOT NULL REFERENCES communes(id) ON DELETE RESTRICT,
            fokontany_id INTEGER REFERENCES fokontany(id) ON DELETE SET NULL,
            house_id VARCHAR(32) REFERENCES houses(id) ON DELETE SET NULL,
            infra_type VARCHAR(40) NOT NULL CHECK (
                infra_type IN (
                    'epp', 'ceg', 'lycee', 'csb', 'chrd',
                    'point_eau', 'marche', 'batiment_public',
                    'piste_rurale', 'ouvrage_hydroagricole'
                )
            ),
            name VARCHAR(180) NOT NULL,
            status VARCHAR(32) NOT NULL DEFAULT 'operationnel' CHECK (
                status IN ('operationnel', 'degrade', 'en_panne', 'ferme', 'saisonnier_praticable', 'saisonnier_coupe')
            ),
            seasonal_access VARCHAR(32) NOT NULL DEFAULT 'toute_saison' CHECK (
                seasonal_access IN ('toute_saison', 'saison_seche_uniquement', 'coupe', 'non_applicable')
            ),
            capacity INTEGER NOT NULL DEFAULT 0 CHECK (capacity >= 0),
            manager_name VARCHAR(120) NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            source VARCHAR(48) NOT NULL DEFAULT 'terrain',
            lon DOUBLE PRECISION NOT NULL,
            lat DOUBLE PRECISION NOT NULL,
            geom GEOMETRY(Geometry, 4326) NOT NULL,
            geom_utm GEOMETRY(Geometry, 32738) NOT NULL,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_infra_geom ON infrastructures USING GIST (geom);
        CREATE INDEX IF NOT EXISTS idx_infra_geom_utm ON infrastructures USING GIST (geom_utm);
        CREATE INDEX IF NOT EXISTS idx_infra_type ON infrastructures(infra_type);
        CREATE INDEX IF NOT EXISTS idx_infra_fokontany ON infrastructures(fokontany_id);

        CREATE TABLE IF NOT EXISTS economic_activities (
            id BIGSERIAL PRIMARY KEY,
            district_id INTEGER NOT NULL REFERENCES districts(id) ON DELETE RESTRICT,
            commune_id INTEGER NOT NULL REFERENCES communes(id) ON DELETE RESTRICT,
            fokontany_id INTEGER REFERENCES fokontany(id) ON DELETE SET NULL,
            house_id VARCHAR(32) REFERENCES houses(id) ON DELETE SET NULL,
            activity_type VARCHAR(32) NOT NULL CHECK (
                activity_type IN ('commerce', 'artisanat', 'marche', 'service', 'collecte_agricole', 'transport', 'autre')
            ),
            business_name VARCHAR(180) NOT NULL,
            operator_name VARCHAR(160) NOT NULL DEFAULT '',
            phone VARCHAR(40) NOT NULL DEFAULT '',
            patent_ref VARCHAR(64) NOT NULL DEFAULT '',
            employees_count INTEGER NOT NULL DEFAULT 1 CHECK (employees_count >= 0 AND employees_count <= 2000),
            daily_market_fee_ar INTEGER NOT NULL DEFAULT 0 CHECK (daily_market_fee_ar >= 0),
            is_formal BOOLEAN NOT NULL DEFAULT FALSE,
            status VARCHAR(24) NOT NULL DEFAULT 'actif' CHECK (status IN ('actif', 'suspendu', 'ferme')),
            source VARCHAR(48) NOT NULL DEFAULT 'terrain',
            lon DOUBLE PRECISION NOT NULL,
            lat DOUBLE PRECISION NOT NULL,
            geom GEOMETRY(Point, 4326) NOT NULL,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_econ_geom ON economic_activities USING GIST (geom);
        CREATE INDEX IF NOT EXISTS idx_econ_commune ON economic_activities(commune_id);
        CREATE INDEX IF NOT EXISTS idx_econ_fokontany ON economic_activities(fokontany_id);

        CREATE TABLE IF NOT EXISTS fiscal_rolls (
            id BIGSERIAL PRIMARY KEY,
            house_id VARCHAR(32) NOT NULL REFERENCES houses(id) ON DELETE CASCADE,
            district_id INTEGER NOT NULL REFERENCES districts(id) ON DELETE RESTRICT,
            commune_id INTEGER NOT NULL REFERENCES communes(id) ON DELETE RESTRICT,
            fokontany_id INTEGER REFERENCES fokontany(id) ON DELETE SET NULL,
            tax_year INTEGER NOT NULL CHECK (tax_year >= 2020 AND tax_year <= 2100),
            tax_type VARCHAR(16) NOT NULL CHECK (tax_type IN ('IFPB', 'IFT')),
            taxpayer_name VARCHAR(160) NOT NULL DEFAULT '',
            assessed_amount_ar BIGINT NOT NULL DEFAULT 0 CHECK (assessed_amount_ar >= 0),
            paid_amount_ar BIGINT NOT NULL DEFAULT 0 CHECK (paid_amount_ar >= 0),
            recovery_status VARCHAR(24) NOT NULL DEFAULT 'en_retard' CHECK (
                recovery_status IN ('paye', 'partiel', 'en_retard', 'exonere')
            ),
            exemption_reason VARCHAR(200) NOT NULL DEFAULT '',
            receipt_ref VARCHAR(64) NOT NULL DEFAULT '',
            due_date DATE,
            paid_at TIMESTAMPTZ,
            updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (house_id, tax_year, tax_type)
        );
        CREATE INDEX IF NOT EXISTS idx_fiscal_commune_year ON fiscal_rolls(commune_id, tax_year);
        CREATE INDEX IF NOT EXISTS idx_fiscal_status ON fiscal_rolls(recovery_status);

        CREATE TABLE IF NOT EXISTS development_projects (
            id BIGSERIAL PRIMARY KEY,
            code VARCHAR(40) UNIQUE NOT NULL,
            district_id INTEGER NOT NULL REFERENCES districts(id) ON DELETE RESTRICT,
            commune_id INTEGER REFERENCES communes(id) ON DELETE SET NULL,
            fokontany_id INTEGER REFERENCES fokontany(id) ON DELETE SET NULL,
            plan_level VARCHAR(16) NOT NULL DEFAULT 'PCD' CHECK (plan_level IN ('PCD', 'PRD', 'PIC')),
            sector VARCHAR(32) NOT NULL CHECK (
                sector IN ('education', 'sante', 'eau', 'routes', 'agriculture', 'energie', 'gouvernance')
            ),
            title VARCHAR(200) NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            donor VARCHAR(120) NOT NULL DEFAULT '',
            contractor VARCHAR(120) NOT NULL DEFAULT '',
            budget_ar BIGINT NOT NULL DEFAULT 0 CHECK (budget_ar >= 0),
            disbursed_ar BIGINT NOT NULL DEFAULT 0 CHECK (disbursed_ar >= 0),
            physical_progress_pct INTEGER NOT NULL DEFAULT 0 CHECK (physical_progress_pct >= 0 AND physical_progress_pct <= 100),
            financial_progress_pct INTEGER NOT NULL DEFAULT 0 CHECK (financial_progress_pct >= 0 AND financial_progress_pct <= 100),
            status VARCHAR(24) NOT NULL DEFAULT 'planifie' CHECK (
                status IN ('planifie', 'en_cours', 'suspendu', 'acheve')
            ),
            geometry_kind VARCHAR(16) NOT NULL DEFAULT 'ponctuel' CHECK (
                geometry_kind IN ('ponctuel', 'lineaire', 'zonal')
            ),
            lon DOUBLE PRECISION NOT NULL,
            lat DOUBLE PRECISION NOT NULL,
            geom GEOMETRY(Geometry, 4326) NOT NULL,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_projects_geom ON development_projects USING GIST (geom);
        CREATE INDEX IF NOT EXISTS idx_projects_commune ON development_projects(commune_id);

        CREATE TABLE IF NOT EXISTS project_milestones (
            id BIGSERIAL PRIMARY KEY,
            project_id BIGINT NOT NULL REFERENCES development_projects(id) ON DELETE CASCADE,
            title VARCHAR(180) NOT NULL,
            target_date DATE,
            status VARCHAR(24) NOT NULL DEFAULT 'a_faire' CHECK (
                status IN ('a_faire', 'en_cours', 'valide', 'en_retard')
            ),
            progress_pct INTEGER NOT NULL DEFAULT 0 CHECK (progress_pct >= 0 AND progress_pct <= 100),
            notes TEXT NOT NULL DEFAULT '',
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_milestones_project ON project_milestones(project_id);

        CREATE TABLE IF NOT EXISTS hazard_zones (
            id BIGSERIAL PRIMARY KEY,
            code VARCHAR(40) UNIQUE NOT NULL,
            district_id INTEGER NOT NULL REFERENCES districts(id) ON DELETE RESTRICT,
            commune_id INTEGER REFERENCES communes(id) ON DELETE SET NULL,
            fokontany_id INTEGER REFERENCES fokontany(id) ON DELETE SET NULL,
            hazard_type VARCHAR(32) NOT NULL CHECK (
                hazard_type IN ('inondation_bas_fond', 'lavaka_erosion', 'glissement_pente', 'cyclone_vent')
            ),
            severity VARCHAR(24) NOT NULL DEFAULT 'eleve' CHECK (severity IN ('modere', 'eleve', 'critique')),
            name VARCHAR(180) NOT NULL,
            source VARCHAR(64) NOT NULL DEFAULT 'mnt_hydro_bngrc',
            contingency_measure TEXT NOT NULL DEFAULT '',
            geom GEOMETRY(Geometry, 4326) NOT NULL,
            geom_utm GEOMETRY(Geometry, 32738) NOT NULL,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_hazard_geom ON hazard_zones USING GIST (geom);
        CREATE INDEX IF NOT EXISTS idx_hazard_geom_utm ON hazard_zones USING GIST (geom_utm);
        CREATE INDEX IF NOT EXISTS idx_hazard_commune ON hazard_zones(commune_id);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS hazard_zones;
        DROP TABLE IF EXISTS project_milestones;
        DROP TABLE IF EXISTS development_projects;
        DROP TABLE IF EXISTS fiscal_rolls;
        DROP TABLE IF EXISTS economic_activities;
        DROP TABLE IF EXISTS infrastructures;
        """
    )
