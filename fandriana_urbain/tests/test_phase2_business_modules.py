"""Tests d'intégration Phase 2 : Infrastructures, Économie/Fiscalité, Projets PCD/PRD, Risques BNGRC."""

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
def p2_accounts() -> dict[str, tuple[str, str]]:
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

            specs = [
                ("pytest_p2_chef", "Chef P2", "chef_district", did, None, None),
                ("pytest_p2_maire", "Maire P2", "maire", did, fdr_cid, None),
                ("pytest_p2_agent", "Agent P2", "agent_terrain", did, mil_cid, None),
                ("pytest_p2_obs", "Obs P2", "observateur", did, None, None),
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
            cur.execute("DELETE FROM infrastructures WHERE name LIKE 'PYTEST_%'")
            cur.execute("DELETE FROM economic_activities WHERE business_name LIKE 'PYTEST_%'")
            cur.execute("DELETE FROM fiscal_rolls WHERE receipt_ref = 'PYTEST_REC_01'")
            cur.execute("DELETE FROM development_projects WHERE title LIKE 'PYTEST_%'")
            cur.execute("DELETE FROM hazard_zones WHERE name LIKE 'PYTEST_%'")
            cur.execute("DELETE FROM houses WHERE notes = 'PYTEST_PHASE2_TMP'")
            cur.execute("DELETE FROM users WHERE id = ANY(%s)", (created_users,))
        conn.commit()


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["user"]["csrf_token"]


def test_infrastructures_and_spatial_accessibility(client: TestClient, p2_accounts: dict) -> None:
    u_chef, pw_chef = p2_accounts["chef_district"]
    csrf = _login(client, u_chef, pw_chef)

    r_cr = client.post(
        "/api/infrastructures",
        json={"infra_type": "point_eau", "name": "PYTEST_BF Centre", "lon": 47.383, "lat": -20.233},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_cr.status_code == 201
    assert r_cr.json()["commune_name"] == "Fandriana"

    acc = client.get("/api/accessibility?commune=Fandriana&limit=20").json()
    assert acc["by_type"]["point_eau"] >= 1
    assert len(acc["fokontany_accessibility"]) >= 1
    assert any(row["pct_water_500m"] > 0 for row in acc["fokontany_accessibility"])


def test_economy_and_restricted_fiscal_rbac(client: TestClient, p2_accounts: dict) -> None:
    u_chef, pw_chef = p2_accounts["chef_district"]
    csrf_chef = _login(client, u_chef, pw_chef)

    r_act = client.post(
        "/api/economy/activities",
        json={
            "activity_type": "commerce",
            "business_name": "PYTEST_Épicerie Soa",
            "operator_name": "Rabe Solo",
            "phone": "0342222222",
            "patent_ref": "PAT-2026-99",
            "lon": 47.3831,
            "lat": -20.2331,
            "is_formal": True,
        },
        headers={"X-CSRF-Token": csrf_chef},
    )
    assert r_act.status_code == 201

    h_fdr = client.post(
        "/api/houses",
        json={"lon": 47.3831, "lat": -20.2331, "commune": "Fandriana", "notes": "PYTEST_PHASE2_TMP"},
        headers={"X-CSRF-Token": csrf_chef},
    ).json()["id"]

    # Maire de Fandriana : accès autorisé sur maison Fandriana, refusé sur Milamaina (FDR-00001)
    u_maire, pw_maire = p2_accounts["maire"]
    csrf_maire = _login(client, u_maire, pw_maire)
    r_fis = client.post(
        "/api/fiscal/rolls",
        json={
            "house_id": h_fdr,
            "tax_year": 2026,
            "tax_type": "IFPB",
            "assessed_amount_ar": 45000,
            "paid_amount_ar": 45000,
            "recovery_status": "paye",
            "receipt_ref": "PYTEST_REC_01",
        },
        headers={"X-CSRF-Token": csrf_maire},
    )
    assert r_fis.status_code == 201
    assert client.post(
        "/api/fiscal/rolls",
        json={"house_id": "FDR-00001", "tax_year": 2026, "tax_type": "IFPB", "assessed_amount_ar": 20000},
        headers={"X-CSRF-Token": csrf_maire},
    ).status_code == 403

    # Agent terrain et Observateur : strictement 403 sur les rôles fiscaux + PII masquée économie pour observateur
    u_ag, pw_ag = p2_accounts["agent_terrain"]
    _login(client, u_ag, pw_ag)
    assert client.get("/api/fiscal/rolls").status_code == 403

    u_obs, pw_obs = p2_accounts["observateur"]
    _login(client, u_obs, pw_obs)
    assert client.get("/api/fiscal/rolls").status_code == 403
    acts_obs = client.get("/api/economy/activities").json()
    p_act = next(a for a in acts_obs if a["business_name"] == "PYTEST_Épicerie Soa")
    assert p_act["operator_name"] == "*** (protégé)"
    assert p_act["phone"] == "***"


def test_projects_arbitrage_and_resilience_bngrc(client: TestClient, p2_accounts: dict) -> None:
    u_chef, pw_chef = p2_accounts["chef_district"]
    csrf = _login(client, u_chef, pw_chef)

    r_prj = client.post(
        "/api/projects",
        json={
            "plan_level": "PCD",
            "sector": "eau",
            "title": "PYTEST_Adduction Lavaka",
            "donor": "FID",
            "budget_ar": 120000000,
            "lon": 47.384,
            "lat": -20.234,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r_prj.status_code == 201
    pid = r_prj.json()["id"]

    r_ms = client.post(
        f"/api/projects/{pid}/milestones",
        json={"title": "Étude hydrogéologique", "status": "valide", "progress_pct": 100},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_ms.status_code == 201

    arb = client.get("/api/projects/arbitrage?limit=10").json()
    assert len(arb) == 10 and arb[0]["priority_score"] >= arb[-1]["priority_score"]

    # Risques naturels BNGRC : vérifier croisement pente >= 16° (13 070) + ajout zone lavaka
    r_hz = client.post(
        "/api/risks/hazards",
        json={
            "hazard_type": "lavaka_erosion",
            "severity": "critique",
            "name": "PYTEST_Lavaka Nord",
            "lon": 47.385,
            "lat": -20.235,
            "radius_m": 150.0,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r_hz.status_code == 201

    cont = client.get("/api/risks/contingency").json()
    assert cont["totals"]["slope_16plus"] >= 13070
    assert cont["totals"]["slope_25plus"] >= 760
    assert len(cont["by_commune"]) == 13


def test_offline_satellite_mbtiles_endpoint(client: TestClient, p2_accounts: dict) -> None:
    client.cookies.clear()
    assert client.get("/api/tiles/sat/15/20696/18265.jpg").status_code == 401

    u_chef, pw_chef = p2_accounts["chef_district"]
    _login(client, u_chef, pw_chef)
    assert client.get("/api/tiles/sat/99/0/0.jpg").status_code == 400
    r_ok = client.get("/api/tiles/sat/15/20696/18265.jpg")
    assert r_ok.status_code == 200
    assert r_ok.headers["content-type"].startswith("image/jpeg")
    assert r_ok.content[:2] == b"\xff\xd8"

    # Overzoom lissé z18 depuis z17/z15 sans trou hors-ligne
    r_oz = client.get("/api/tiles/sat/18/165568/146120.jpg")
    assert r_oz.status_code == 200
    assert r_oz.content[:2] == b"\xff\xd8"


def test_accessibility_zones_and_analytics_charts(client):
    r_acc = client.get("/api/accessibility/zones.geojson")
    assert r_acc.status_code == 200
    acc_geo = r_acc.json()
    assert acc_geo["type"] == "FeatureCollection"
    zone_types = {f["properties"]["zone_type"] for f in acc_geo["features"]}
    assert "health_5km" in zone_types
    assert "water_500m" in zone_types
    for feat in acc_geo["features"]:
        assert feat["geometry"]["type"] in ("Polygon", "MultiPolygon")

    r_charts = client.get("/api/analytics/charts")
    assert r_charts.status_code == 200
    payload = r_charts.json()
    assert payload["total_houses"] >= 97359
    assert sum(b["count"] for b in payload["slope_histogram"]) == payload["total_houses"]
    assert len(payload["usage_breakdown"]) >= 1
    assert len(payload["territorial_bars"]) >= 1
    assert len(payload["radar_scores"]) == 6

    r_com = client.get("/api/analytics/charts?commune=Fandriana")
    assert r_com.status_code == 200
    assert r_com.json()["scope"] == "Fandriana"
    assert 0 < r_com.json()["total_houses"] < payload["total_houses"]


def test_territorial_search_fokontany_commune_and_rbac(client, p2_accounts):
    # Connexion Chef District : accès complet district Fandriana
    u_chef, p_chef = p2_accounts["chef_district"]
    r_login = client.post("/api/auth/login", json={"username": u_chef, "password": p_chef})
    assert r_login.status_code == 200

    # Recherche Fokontany avec centre + bbox de cadrage
    r_fkt = client.get("/api/search?q=Fandriana&kind=fokontany")
    assert r_fkt.status_code == 200
    items = r_fkt.json()["results"]
    assert len(items) >= 1
    first = items[0]
    assert first["kind"] == "fokontany"
    assert first["commune"]
    assert first["lon"] is not None and first["lat"] is not None
    assert isinstance(first["bbox"], list) and len(first["bbox"]) == 4

    # Recherche multi-entités globale (communes, fokontany, infrastructures, bâtiments)
    r_all = client.get("/api/search?q=Fandriana&limit=25")
    assert r_all.status_code == 200
    all_items = r_all.json()["results"]
    kinds = {it["kind"] for it in all_items}
    assert "commune" in kinds
    assert "fokontany" in kinds

    # Tracé de la limite administrative d'un Fokontany puis d'une Commune
    r_bfkt = client.get(f"/api/search/boundary.geojson?kind=fokontany&id={first['id']}")
    assert r_bfkt.status_code == 200
    bfkt_geo = r_bfkt.json()
    assert len(bfkt_geo["features"]) == 1
    assert bfkt_geo["features"][0]["properties"]["kind"] == "fokontany"
    assert bfkt_geo["features"][0]["geometry"]["type"] in ("Polygon", "MultiPolygon")

    com_item = next(it for it in all_items if it["kind"] == "commune")
    r_bcom = client.get(f"/api/search/boundary.geojson?kind=commune&id={com_item['id']}")
    assert r_bcom.status_code == 200
    bcom_geo = r_bcom.json()
    assert len(bcom_geo["features"]) == 1
    assert bcom_geo["features"][0]["properties"]["kind"] == "commune"
    assert bcom_geo["features"][0]["geometry"]["type"] in ("Polygon", "MultiPolygon")

    # Trouver l'ID d'un Fokontany de Milamaina pour tester l'isolation sur boundary.geojson
    mil_fkt = client.get("/api/search?q=Milamaina&kind=fokontany").json()["results"]
    mil_fkt_id = mil_fkt[0]["id"] if mil_fkt else None

    # Recherche bâtiment exacte par ID FDR-
    r_house = client.get("/api/search?q=FDR-00001&kind=house")
    assert r_house.status_code == 200
    assert any(it["kind"] == "house" and it["id"] == "FDR-00001" for it in r_house.json()["results"])

    # Isolation RBAC : le maire de Fandriana ne voit pas la commune de Milamaina ni sa limite
    u_maire, p_maire = p2_accounts["maire"]
    assert client.post("/api/auth/login", json={"username": u_maire, "password": p_maire}).status_code == 200
    r_iso = client.get("/api/search?q=Milamaina")
    assert r_iso.status_code == 200
    assert all(it["commune"] != "Milamaina" for it in r_iso.json()["results"])
    if mil_fkt_id:
        r_biso = client.get(f"/api/search/boundary.geojson?kind=fokontany&id={mil_fkt_id}")
        assert r_biso.status_code == 200
        assert r_biso.json()["features"] == []

    # Requête vide -> liste vide propre
    assert client.get("/api/search?q=").json()["results"] == []


def test_forests_layer_stats_and_search(client, p2_accounts):
    u_chef, p_chef = p2_accounts["chef_district"]
    assert client.post("/api/auth/login", json={"username": u_chef, "password": p_chef}).status_code == 200

    r_stats = client.get("/api/forests/stats")
    assert r_stats.status_code == 200
    st = r_stats.json()
    assert st["count_zones"] >= 3000
    assert st["total_ha"] >= 35000.0
    assert len(st["by_type"]) >= 1

    r_geo = client.get("/api/forests.geojson?commune=Fandriana")
    assert r_geo.status_code == 200
    fgeo = r_geo.json()
    assert fgeo["type"] == "FeatureCollection"
    assert len(fgeo["features"]) >= 10
    sample = fgeo["features"][0]
    assert sample["geometry"]["type"] in ("Polygon", "MultiPolygon")
    assert sample["properties"]["area_ha"] > 0

    r_s = client.get("/api/search?q=Massif&kind=forest")
    assert r_s.status_code == 200
    hits = r_s.json()["results"]
    assert len(hits) >= 1
    assert hits[0]["kind"] == "forest"

    r_bf = client.get(f"/api/search/boundary.geojson?kind=forest&id={hits[0]['id']}")
    assert r_bf.status_code == 200
    assert len(r_bf.json()["features"]) == 1
    assert r_bf.json()["features"][0]["properties"]["kind"] == "forest"


def test_hydrography_water_bodies_and_search(client, p2_accounts):
    u_chef, p_chef = p2_accounts["chef_district"]
    assert client.post("/api/auth/login", json={"username": u_chef, "password": p_chef}).status_code == 200

    r_stats = client.get("/api/water-bodies/stats")
    assert r_stats.status_code == 200
    st = r_stats.json()
    assert st["count_bodies"] >= 300
    assert st["total_ha"] >= 300.0
    assert len(st["by_type"]) >= 1

    r_geo = client.get("/api/water-bodies.geojson")
    assert r_geo.status_code == 200
    wgeo = r_geo.json()
    assert wgeo["type"] == "FeatureCollection"
    assert len(wgeo["features"]) >= 300
    assert wgeo["features"][0]["geometry"]["type"] in ("Polygon", "MultiPolygon")

    r_s = client.get("/api/search?q=Plan&kind=water")
    assert r_s.status_code == 200
    hits = r_s.json()["results"]
    assert len(hits) >= 1
    assert hits[0]["kind"] == "water"

    r_bw = client.get(f"/api/search/boundary.geojson?kind=water&id={hits[0]['id']}")
    assert r_bw.status_code == 200
    assert len(r_bw.json()["features"]) == 1
    assert r_bw.json()["features"][0]["properties"]["kind"] == "water"


def test_full_roads_network_coverage():
    import json

    roads_path = PROJECT_DIR / "frontend" / "data" / "roads.geojson"
    fc = json.loads(roads_path.read_text(encoding="utf-8"))
    feats = fc.get("features", [])
    assert len(feats) >= 5000
    hw_types = {f["properties"].get("highway") for f in feats}
    assert {"primary", "secondary", "tertiary", "residential", "unclassified", "track", "path"}.issubset(hw_types)
