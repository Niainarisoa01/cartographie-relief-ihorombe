"""Tests d'intégration Phase 0 contre PostgreSQL + PostGIS réel."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg2
import pytest
from fastapi.testclient import TestClient

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "backend"))


def _load_env() -> None:
    env_file = PROJECT_DIR / ".env.local"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env()
import app as fandriana_app  # noqa: E402
import pg_database as db  # noqa: E402
from security import hash_password  # noqa: E402


@pytest.fixture(scope="module")
def client() -> TestClient:
    with TestClient(fandriana_app.app) as c:
        yield c


@pytest.fixture(scope="module")
def test_accounts() -> dict[str, tuple[str, str]]:
    """Crée des comptes de test temporaires (Argon2id) et les supprime en fin de module."""
    dsn = db.get_dsn()
    created_users = []
    creds: dict[str, tuple[str, str]] = {}

    with psycopg2.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM districts WHERE name = 'Fandriana' LIMIT 1")
            did = cur.fetchone()[0]
            cur.execute("SELECT id FROM communes WHERE district_id = %s AND name = 'Fandriana' LIMIT 1", (did,))
            fdr_cid = cur.fetchone()[0]
            cur.execute("SELECT id FROM communes WHERE district_id = %s AND name = 'Milamaina' LIMIT 1", (did,))
            mil_cid = cur.fetchone()[0]
            cur.execute("SELECT id FROM fokontany WHERE commune_id = %s AND name = 'Milamaina' LIMIT 1", (mil_cid,))
            mil_fid = cur.fetchone()[0]

            specs = [
                ("pytest_chef", "Chef Test", "chef_district", did, None, None),
                ("pytest_maire_fdr", "Maire Test", "maire", did, fdr_cid, None),
                ("pytest_agent_mil", "Agent Test", "agent_terrain", did, mil_cid, mil_fid),
                ("pytest_obs", "Observateur Test", "observateur", did, None, None),
            ]
            for uname, fname, role, d_id, c_id, f_id in specs:
                pw = f"Pw_{uname}_2026!"
                cur.execute(
                    """
                    INSERT INTO users (username, full_name, password_hash, role, district_id, commune_id, fokontany_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash
                    RETURNING id
                    """,
                    (uname, fname, hash_password(pw), role, d_id, c_id, f_id),
                )
                created_users.append(cur.fetchone()[0])
                creds[role] = (uname, pw)
        conn.commit()

    yield creds

    with psycopg2.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM houses WHERE data_source = 'field_gps' AND notes = 'PYTEST_TMP'")
            cur.execute("DELETE FROM users WHERE id = ANY(%s)", (created_users,))
        conn.commit()


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["user"]["csrf_token"]


def test_unauthenticated_access_rejected(client: TestClient) -> None:
    client.cookies.clear()
    for path in ("/api/stats", "/api/houses", "/api/audit-logs", "/api/export/gpkg"):
        r = client.get(path)
        assert r.status_code == 401


def test_login_argon2id_session_and_revocation(client: TestClient, test_accounts: dict) -> None:
    uname, pw = test_accounts["chef_district"]
    r_bad = client.post("/api/auth/login", json={"username": uname, "password": "wrong_password"})
    assert r_bad.status_code == 401

    csrf = _login(client, uname, pw)
    assert client.get("/api/auth/me").status_code == 200

    # Logout sans CSRF doit être refusé (403)
    assert client.post("/api/auth/logout").status_code == 403

    # Logout avec CSRF révoque la session
    r_out = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r_out.status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_migration_integrity_and_unverified_flags(client: TestClient, test_accounts: dict) -> None:
    uname, pw = test_accounts["chef_district"]
    _login(client, uname, pw)

    st = client.get("/api/stats").json()
    assert st["total_houses"] >= 97359
    assert st["unverified_count"] >= 97359

    h1 = client.get("/api/houses/FDR-00001").json()
    assert h1["commune"] == "Milamaina"
    assert h1["verification_status"] == "non_verifie"
    assert h1["is_heuristic_default"] is True
    assert h1["data_source"] in ("open_buildings_v3", "osm")


def test_territorial_rbac_isolation_and_pii_masking(client: TestClient, test_accounts: dict) -> None:
    # 1. Maire de Fandriana : ne voit que Fandriana (16 500), bloqué sur Milamaina (FDR-00001)
    u_maire, pw_maire = test_accounts["maire"]
    csrf_maire = _login(client, u_maire, pw_maire)
    st_maire = client.get("/api/stats").json()
    assert len(st_maire["communes"]) == 1
    assert st_maire["communes"][0]["commune"] == "Fandriana"
    assert client.get("/api/houses/FDR-00001").status_code == 404
    assert client.patch(
        "/api/houses/FDR-00001",
        json={"occupants": 9},
        headers={"X-CSRF-Token": csrf_maire},
    ).status_code == 403

    # 2. Agent terrain Milamaina : accès Milamaina uniquement, pas d'accès audit/users
    u_ag, pw_ag = test_accounts["agent_terrain"]
    _login(client, u_ag, pw_ag)
    assert client.get("/api/houses/FDR-00001").status_code == 200
    assert client.get("/api/audit-logs").status_code == 403
    assert client.get("/api/users").status_code == 403

    # 3. Observateur : lecture seule (403 sur mutation)
    u_obs, pw_obs = test_accounts["observateur"]
    csrf_obs = _login(client, u_obs, pw_obs)
    assert client.post(
        "/api/houses",
        json={"lon": 47.383, "lat": -20.233, "commune": "Fandriana"},
        headers={"X-CSRF-Token": csrf_obs},
    ).status_code == 403


def test_csrf_verify_workflow_and_immutable_audit(client: TestClient, test_accounts: dict) -> None:
    uname, pw = test_accounts["chef_district"]
    csrf = _login(client, uname, pw)

    # Création sans CSRF -> 403
    payload = {
        "lon": 47.3835,
        "lat": -20.2335,
        "commune": "Fandriana",
        "fokontany": "Centre Fandriana",
        "owner_name": "Rakoto Test",
        "phone": "0340000000",
        "notes": "PYTEST_TMP",
        "verify_now": False,
    }
    assert client.post("/api/houses", json=payload).status_code == 403

    # Création avec CSRF -> 201 (non vérifiée initialement)
    r_cr = client.post("/api/houses", json=payload, headers={"X-CSRF-Token": csrf})
    assert r_cr.status_code == 201
    hid = r_cr.json()["id"]
    assert r_cr.json()["verification_status"] == "non_verifie"
    assert r_cr.json()["is_heuristic_default"] is True

    # Certification terrain -> verification_status = verifie_terrain
    r_up = client.patch(
        f"/api/houses/{hid}",
        json={"water_status": "jirama", "occupants": 5, "verify_now": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_up.status_code == 200
    updated = r_up.json()
    assert updated["verification_status"] == "verifie_terrain"
    assert updated["is_heuristic_default"] is False
    assert updated["verified_by_username"] == uname
    assert updated["verified_at"] is not None

    # Vérifier le masquage PII pour l'observateur sur cette maison
    u_obs, pw_obs = test_accounts["observateur"]
    _login(client, u_obs, pw_obs)
    h_obs = client.get(f"/api/houses/{hid}").json()
    assert h_obs["owner_name"] == "*** (protégé)"
    assert h_obs["phone"] == "***"

    # Revenir en chef_district et vérifier audit_logs + immutabilité trigger SQL
    _login(client, uname, pw)
    logs = client.get("/api/audit-logs?limit=20").json()
    assert any(lg["entity_id"] == hid and lg["action"] == "UPDATE" for lg in logs)

    with psycopg2.connect(db.get_dsn()) as conn:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.Error, match="immuable"):
                cur.execute("DELETE FROM audit_logs WHERE entity_id = %s", (hid,))


def test_postgis_bbox_and_gpkg_export(client: TestClient, test_accounts: dict) -> None:
    uname, pw = test_accounts["chef_district"]
    _login(client, uname, pw)

    r_gj = client.get("/api/houses.geojson?bbox=47.375,-20.245,47.395,-20.225&limit=500")
    assert r_gj.status_code == 200
    assert len(r_gj.json()["features"]) > 100

    r_gpkg = client.get("/api/export/gpkg?commune=Milamaina")
    assert r_gpkg.status_code == 200
    assert len(r_gpkg.content) > 50000
