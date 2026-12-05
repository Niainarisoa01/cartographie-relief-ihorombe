"""Phase 0 : Schéma PostGIS territorial, RBAC, sessions, qualité données et audit immuable.

Revision ID: 0001_phase0_postgis
Revises:
Create Date: 2026-12-05
"""

from __future__ import annotations

from alembic import op

revision = "0001_phase0_postgis"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis;")

    op.execute(
        """
        CREATE TABLE districts (
            id SERIAL PRIMARY KEY,
            code VARCHAR(32) UNIQUE NOT NULL,
            name VARCHAR(120) UNIQUE NOT NULL,
            region_name VARCHAR(120) NOT NULL,
            geom GEOMETRY(MultiPolygon, 4326)
        );
        CREATE INDEX idx_districts_geom ON districts USING GIST (geom);

        CREATE TABLE communes (
            id SERIAL PRIMARY KEY,
            district_id INTEGER NOT NULL REFERENCES districts(id) ON DELETE RESTRICT,
            code VARCHAR(32) NOT NULL,
            name VARCHAR(120) NOT NULL,
            geom GEOMETRY(MultiPolygon, 4326),
            UNIQUE (district_id, name)
        );
        CREATE INDEX idx_communes_district ON communes(district_id);
        CREATE INDEX idx_communes_geom ON communes USING GIST (geom);

        CREATE TABLE fokontany (
            id SERIAL PRIMARY KEY,
            commune_id INTEGER NOT NULL REFERENCES communes(id) ON DELETE RESTRICT,
            code VARCHAR(32) NOT NULL,
            name VARCHAR(120) NOT NULL,
            is_official BOOLEAN NOT NULL DEFAULT FALSE,
            geom GEOMETRY(MultiPolygon, 4326),
            UNIQUE (commune_id, name)
        );
        CREATE INDEX idx_fokontany_commune ON fokontany(commune_id);
        CREATE INDEX idx_fokontany_geom ON fokontany USING GIST (geom);

        CREATE TABLE users (
            id SERIAL PRIMARY KEY,
            username VARCHAR(64) UNIQUE NOT NULL,
            full_name VARCHAR(120) NOT NULL,
            password_hash TEXT NOT NULL,
            role VARCHAR(32) NOT NULL CHECK (
                role IN ('super_admin', 'chef_district', 'maire', 'chef_fokontany', 'agent_terrain', 'observateur')
            ),
            district_id INTEGER REFERENCES districts(id) ON DELETE SET NULL,
            commune_id INTEGER REFERENCES communes(id) ON DELETE SET NULL,
            fokontany_id INTEGER REFERENCES fokontany(id) ON DELETE SET NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE user_sessions (
            token_hash VARCHAR(64) PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            csrf_token VARCHAR(64) NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            revoked_at TIMESTAMPTZ,
            ip_address VARCHAR(64) DEFAULT '',
            user_agent VARCHAR(256) DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX idx_sessions_user ON user_sessions(user_id);
        CREATE INDEX idx_sessions_expires ON user_sessions(expires_at);

        CREATE TABLE houses (
            id VARCHAR(32) PRIMARY KEY,
            district_id INTEGER NOT NULL REFERENCES districts(id) ON DELETE RESTRICT,
            commune_id INTEGER NOT NULL REFERENCES communes(id) ON DELETE RESTRICT,
            fokontany_id INTEGER REFERENCES fokontany(id) ON DELETE SET NULL,
            osm_id VARCHAR(64) NOT NULL DEFAULT '',
            plus_code VARCHAR(32) NOT NULL DEFAULT '',
            name VARCHAR(160) NOT NULL DEFAULT '',
            commune VARCHAR(120) NOT NULL,
            fokontany VARCHAR(120) NOT NULL,
            address VARCHAR(200) NOT NULL DEFAULT '',
            lon DOUBLE PRECISION NOT NULL,
            lat DOUBLE PRECISION NOT NULL,
            area_m2 DOUBLE PRECISION NOT NULL DEFAULT 64.0,
            elevation_m DOUBLE PRECISION NOT NULL DEFAULT 1400.0,
            slope_deg DOUBLE PRECISION NOT NULL DEFAULT 4.0,
            confidence DOUBLE PRECISION NOT NULL DEFAULT 1.0,
            geom GEOMETRY(Polygon, 4326) NOT NULL,
            geom_utm GEOMETRY(Polygon, 32738) NOT NULL,
            usage_type VARCHAR(32) NOT NULL DEFAULT 'habitation',
            building_condition VARCHAR(32) NOT NULL DEFAULT 'bon',
            levels INTEGER NOT NULL DEFAULT 1,
            occupants INTEGER NOT NULL DEFAULT 0,
            owner_name VARCHAR(160) NOT NULL DEFAULT '',
            phone VARCHAR(40) NOT NULL DEFAULT '',
            water_status VARCHAR(32) NOT NULL DEFAULT 'borne_puits',
            electricity_status VARCHAR(32) NOT NULL DEFAULT 'solaire',
            sanitation_status VARCHAR(32) NOT NULL DEFAULT 'basique',
            tax_status VARCHAR(32) NOT NULL DEFAULT 'a_jour',
            alert_level VARCHAR(24) NOT NULL DEFAULT 'normal',
            notes TEXT NOT NULL DEFAULT '',
            data_source VARCHAR(32) NOT NULL DEFAULT 'open_buildings_v3' CHECK (
                data_source IN ('open_buildings_v3', 'osm', 'field_gps', 'qgis_import')
            ),
            verification_status VARCHAR(32) NOT NULL DEFAULT 'non_verifie' CHECK (
                verification_status IN ('non_verifie', 'en_verification', 'verifie_terrain')
            ),
            is_heuristic_default BOOLEAN NOT NULL DEFAULT TRUE,
            verified_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            verified_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX idx_houses_geom ON houses USING GIST (geom);
        CREATE INDEX idx_houses_geom_utm ON houses USING GIST (geom_utm);
        CREATE INDEX idx_houses_district ON houses(district_id);
        CREATE INDEX idx_houses_commune_id ON houses(commune_id);
        CREATE INDEX idx_houses_fokontany_id ON houses(fokontany_id);
        CREATE INDEX idx_houses_fokontany_name ON houses(fokontany);
        CREATE INDEX idx_houses_verification ON houses(verification_status);
        CREATE INDEX idx_houses_alert ON houses(alert_level);

        CREATE TABLE house_events (
            id BIGSERIAL PRIMARY KEY,
            house_id VARCHAR(32) NOT NULL REFERENCES houses(id) ON DELETE CASCADE,
            event_type VARCHAR(48) NOT NULL,
            severity VARCHAR(24) NOT NULL,
            description TEXT NOT NULL,
            reporter VARCHAR(120) NOT NULL,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX idx_events_house ON house_events(house_id);
        CREATE INDEX idx_events_created ON house_events(created_at DESC);

        CREATE TABLE audit_logs (
            id BIGSERIAL PRIMARY KEY,
            user_id INTEGER,
            username VARCHAR(64) NOT NULL DEFAULT 'system',
            user_role VARCHAR(32) NOT NULL DEFAULT 'system',
            action VARCHAR(32) NOT NULL,
            entity_type VARCHAR(48) NOT NULL,
            entity_id VARCHAR(64) NOT NULL,
            diff_before JSONB,
            diff_after JSONB,
            ip_address VARCHAR(64) NOT NULL DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX idx_audit_entity ON audit_logs(entity_type, entity_id);
        CREATE INDEX idx_audit_created ON audit_logs(created_at DESC);

        CREATE OR REPLACE FUNCTION prevent_audit_logs_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs est immuable : modification ou suppression interdite';
        END;
        $$ LANGUAGE plpgsql;

        CREATE TRIGGER trg_audit_logs_immutable
            BEFORE UPDATE OR DELETE ON audit_logs
            FOR EACH ROW
            EXECUTE FUNCTION prevent_audit_logs_mutation();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;
        DROP FUNCTION IF EXISTS prevent_audit_logs_mutation();
        DROP TABLE IF EXISTS audit_logs;
        DROP TABLE IF EXISTS house_events;
        DROP TABLE IF EXISTS houses;
        DROP TABLE IF EXISTS user_sessions;
        DROP TABLE IF EXISTS users;
        DROP TABLE IF EXISTS fokontany;
        DROP TABLE IF EXISTS communes;
        DROP TABLE IF EXISTS districts;
        """
    )
