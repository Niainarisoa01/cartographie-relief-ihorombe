"""Tests d'intégration Phase 1 : Fokontany officiels, multi-ménages, pièces jointes et workflow non destructif."""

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
def p1_accounts() -> dict[str, tuple[str, str]]:
    dsn = db.get_dsn()
    created_users = []
    creds: dict[str, tuple[str, str]] = {}

    with psycopg2.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM districts WHERE name = 'Fandriana' LIMIT 1")
            did = cur.fetchone()[0]
            cur.execute("SELECT id FROM communes WHERE district_id = %s AND name = 'Fandriana' LIMIT 1", (did,))
            fdr_cid = cur.fetchone()[0]
            specs = [
                ("pytest_p1_chef", "Chef P1", "chef_district", did, None, None),
                ("pytest_p1_maire", "Maire P1", "maire", did, fdr_cid, None),
                ("pytest_p1_obs", "Obs P1", "observateur", did, None, None),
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
            cur.execute("DELETE FROM houses WHERE notes = 'PYTEST_PHASE1_TMP'")
            cur.execute("DELETE FROM users WHERE id = ANY(%s)", (created_users,))
        conn.commit()


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["user"]["csrf_token"]


def test_official_fokontany_import_and_rbac_fiches(client: TestClient, p1_accounts: dict) -> None:
    u_chef, pw_chef = p1_accounts["chef_district"]
    csrf_chef = _login(client, u_chef, pw_chef)

    all_fkt = client.get("/api/fokontany").json()
    assert len(all_fkt) == 302
    assert all(f["is_official"] is True and f["pcode"].startswith("MG") for f in all_fkt)

    gj = client.get("/api/fokontany.geojson").json()
    assert gj["type"] == "FeatureCollection"
    assert len(gj["features"]) == 302
    assert "houses_count" in gj["features"][0]["properties"]
    assert "verified_pct" in gj["features"][0]["properties"]

    # Maire de Fandriana ne voit que les 43 Fokontany de la commune de Fandriana
    u_maire, pw_maire = p1_accounts["maire"]
    _login(client, u_maire, pw_maire)
    fdr_fkt = client.get("/api/fokontany").json()
    assert len(fdr_fkt) == 43
    assert all(f["commune_name"] == "Fandriana" for f in fdr_fkt)

    # Édition fiche Fokontany + audit, puis restauration état initial
    fkt_id = fdr_fkt[0]["id"]
    orig_chef, orig_pop = fdr_fkt[0]["chef_name"], fdr_fkt[0]["population_officielle"]
    csrf_chef = _login(client, u_chef, pw_chef)
    r_patch = client.patch(
        f"/api/fokontany/{fkt_id}",
        json={"chef_name": "Rakoto Jean", "population_officielle": 1240},
        headers={"X-CSRF-Token": csrf_chef},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["chef_name"] == "Rakoto Jean"
    assert r_patch.json()["population_officielle"] == 1240
    client.patch(
        f"/api/fokontany/{fkt_id}",
        json={"chef_name": orig_chef, "population_officielle": orig_pop},
        headers={"X-CSRF-Token": csrf_chef},
    )


def test_multi_households_and_pii_masking(client: TestClient, p1_accounts: dict) -> None:
    u_chef, pw_chef = p1_accounts["chef_district"]
    csrf = _login(client, u_chef, pw_chef)

    h = client.post(
        "/api/houses",
        json={"lon": 47.3832, "lat": -20.2332, "commune": "Fandriana", "notes": "PYTEST_PHASE1_TMP", "occupants": 0},
        headers={"X-CSRF-Token": csrf},
    ).json()
    hid = h["id"]

    # Ajouter 2 ménages dans le même bâtiment (3 + 5 = 8 occupants automatiques)
    r1 = client.post(
        f"/api/houses/{hid}/households",
        json={"head_name": "Rasoa Lalao", "phone": "0341111111", "occupants_count": 3, "vulnerability_level": "moderee", "vulnerability_notes": "Femme enceinte"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r1.status_code == 201
    r2 = client.post(
        f"/api/houses/{hid}/households",
        json={"head_name": "Randria Paul", "occupants_count": 5, "water_access": "jirama", "occupancy_status": "locataire"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r2.status_code == 201

    h_after = client.get(f"/api/houses/{hid}").json()
    assert h_after["households_count"] == 2
    assert h_after["occupants"] == 8

    # Observateur : PII ménage masquées
    u_obs, pw_obs = p1_accounts["observateur"]
    _login(client, u_obs, pw_obs)
    hh_obs = client.get(f"/api/houses/{hid}/households").json()
    assert len(hh_obs) == 2
    assert hh_obs[0]["head_name"] == "*** (protégé)"
    assert hh_obs[0]["phone"] == "***"
    assert hh_obs[0]["vulnerability_notes"] == "*** (protégé)"

    # Archiver le 2e ménage -> occupants retombe à 3
    csrf = _login(client, u_chef, pw_chef)
    assert client.delete(f"/api/households/{r2.json()['id']}", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert client.get(f"/api/houses/{hid}").json()["occupants"] == 3


def test_secure_attachments_magic_bytes_and_storage(client: TestClient, p1_accounts: dict) -> None:
    u_chef, pw_chef = p1_accounts["chef_district"]
    csrf = _login(client, u_chef, pw_chef)
    hid = client.post(
        "/api/houses",
        json={"lon": 47.3840, "lat": -20.2340, "commune": "Fandriana", "notes": "PYTEST_PHASE1_TMP"},
        headers={"X-CSRF-Token": csrf},
    ).json()["id"]

    # 1. Faux .jpg contenant un script HTML -> rejeté par magic-bytes (400)
    r_bad = client.post(
        f"/api/houses/{hid}/attachments",
        data={"category": "photo_facade", "caption": "Malveillant"},
        files={"file": ("evil.jpg", b"<script>alert(1)</script>", "image/jpeg")},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_bad.status_code == 400

    # 2. PNG valide -> stocké hors frontend/ et téléchargeable
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    r_ok = client.post(
        f"/api/houses/{hid}/attachments",
        data={"category": "photo_facade", "caption": "Façade est"},
        files={"file": ("facade.png", png_bytes, "image/png")},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_ok.status_code == 201
    att_id = r_ok.json()["id"]

    # Vérifier le stockage physique hors frontend/
    storage_dir = PROJECT_DIR / "storage" / "attachments"
    assert storage_dir.exists()
    assert not (PROJECT_DIR / "frontend" / "storage").exists()

    r_dl = client.get(f"/api/attachments/{att_id}/file")
    assert r_dl.status_code == 200
    assert r_dl.content == png_bytes
    assert r_dl.headers.get("x-content-type-options") == "nosniff"

    # Suppression tracée
    assert client.delete(f"/api/attachments/{att_id}", headers={"X-CSRF-Token": csrf}).status_code == 200


def test_non_destructive_geometry_correction_and_merge(client: TestClient, p1_accounts: dict) -> None:
    u_chef, pw_chef = p1_accounts["chef_district"]
    csrf = _login(client, u_chef, pw_chef)

    b1 = client.post(
        "/api/houses",
        json={"lon": 47.3821, "lat": -20.2321, "commune": "Fandriana", "notes": "PYTEST_PHASE1_TMP", "verify_now": False},
        headers={"X-CSRF-Token": csrf},
    ).json()["id"]
    b2 = client.post(
        "/api/houses",
        json={"lon": 47.3822, "lat": -20.2322, "commune": "Fandriana", "notes": "PYTEST_PHASE1_TMP", "verify_now": False},
        headers={"X-CSRF-Token": csrf},
    ).json()["id"]

    client.post(
        f"/api/houses/{b1}/households",
        json={"head_name": "Ménage Source", "occupants_count": 4},
        headers={"X-CSRF-Token": csrf},
    )

    # 1. Correction géométrique non destructive sur b1
    r_corr = client.post(
        f"/api/houses/{b1}/correct-geometry",
        json={"lon": 47.3829, "lat": -20.2329, "reason": "Recalage ortho terrain"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_corr.status_code == 200
    res_corr = r_corr.json()
    new_id = res_corr["new_house"]["id"]
    assert res_corr["new_house"]["archived_from"] == b1
    assert res_corr["new_house"]["verification_status"] == "verifie_terrain"
    assert res_corr["archived_house"]["lifecycle_status"] == "archive"
    assert res_corr["archived_house"]["replaced_by_id"] == new_id

    # Ménage transféré vers new_id
    assert len(client.get(f"/api/houses/{new_id}/households").json()) == 1

    # 2. Fusion doublon b2 dans new_id
    r_merge = client.post(
        f"/api/houses/{new_id}/merge",
        json={"duplicate_ids": [b2], "reason": "Doublon Open Buildings"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_merge.status_code == 200
    merged = r_merge.json()["target_house"]
    assert b1 in merged["archived_from"] and b2 in merged["archived_from"]
    assert client.get(f"/api/houses/{b2}").json()["lifecycle_status"] == "fusionne"
    assert client.get(f"/api/houses/{b2}").json()["replaced_by_id"] == new_id
