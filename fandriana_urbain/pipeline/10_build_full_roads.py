"""Complément complet du réseau routier OSM du District de Fandriana :
Fusionne les routes classées existantes (primary..residential) avec toutes les pistes rurales (track),
voies d'accès (service) et sentiers villageois (path, footway, steps, pedestrian).
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import requests
from osgeo import ogr

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "pipeline"))

from config import DISTRICT_BBOX_WGS84, FRONTEND_DATA_DIR, RAW_DIR, ensure_dirs  # noqa: E402

OVERPASS_ENDPOINTS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)


def fetch_missing_osm_highways(bbox: tuple[float, float, float, float], cache_path: Path) -> list[dict[str, Any]]:
    if cache_path.exists() and cache_path.stat().st_size > 1000:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        print(f"[OK] Pistes et sentiers OSM déjà en cache ({len(payload.get('elements', []))} éléments)")
    else:
        w, s, e, n = bbox
        bb = f"{s:.4f},{w:.4f},{n:.4f},{e:.4f}"
        ql = (
            f'[out:json][timeout:60];way["highway"]'
            f'["highway"!~"^(primary|secondary|tertiary|unclassified|residential)$"]({bb});out geom;'
        )
        payload = None
        headers = {"User-Agent": "GestionUrbaineFandriana/1.0"}
        for idx in range(6):
            ep = OVERPASS_ENDPOINTS[idx % len(OVERPASS_ENDPOINTS)]
            try:
                print(f"[DL] Overpass pistes/sentiers -> {ep}")
                r = requests.post(ep, data={"data": ql}, headers=headers, timeout=60)
                r.raise_for_status()
                payload = r.json()
                break
            except Exception as exc:
                print(f"[WARN] Tentative {idx + 1} échouée : {exc}")
                time.sleep(2 * (idx + 1))
        if payload is None:
            raise RuntimeError("Impossible de télécharger les pistes et sentiers OSM.")
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    feats: list[dict[str, Any]] = []
    for el in payload.get("elements", []):
        if el.get("type") != "way":
            continue
        tags = el.get("tags", {})
        hw = (tags.get("highway") or "").strip()
        if not hw or hw in ("route", "proposed", "construction"):
            continue
        coords = [[round(pt["lon"], 5), round(pt["lat"], 5)] for pt in el.get("geometry", [])]
        if len(coords) < 2:
            continue
        feats.append(
            {
                "type": "Feature",
                "properties": {
                    "osm_id": f"way/{el.get('id')}",
                    "name": (tags.get("name") or "").strip(),
                    "highway": hw,
                    "surface": (tags.get("surface") or "").strip(),
                    "tracktype": (tags.get("tracktype") or "").strip(),
                },
                "geometry": {"type": "LineString", "coordinates": coords},
            }
        )
    return feats


def build_full_roads_geojson() -> None:
    ensure_dirs()
    base_roads_path = RAW_DIR / "osm" / "district_roads.geojson"
    base_fc = json.loads(base_roads_path.read_text(encoding="utf-8")) if base_roads_path.exists() else {"features": []}
    missing_feats = fetch_missing_osm_highways(DISTRICT_BBOX_WGS84, RAW_DIR / "osm" / "district_roads_missing.json")

    communes_fc = json.loads((FRONTEND_DATA_DIR / "communes.geojson").read_text(encoding="utf-8"))
    district_union: ogr.Geometry | None = None
    for cf in communes_fc.get("features", []):
        cg = ogr.CreateGeometryFromJson(json.dumps(cf["geometry"]))
        if not cg.IsValid():
            cg = cg.MakeValid()
        district_union = cg.Clone() if district_union is None else district_union.Union(cg)

    if district_union is not None:
        district_union = district_union.Buffer(0.015)

    minx, maxx, miny, maxy = district_union.GetEnvelope() if district_union else (47.15, 47.74, -20.56, -20.01)

    seen_ids: set[str] = set()
    merged: list[dict[str, Any]] = []
    for feat in list(base_fc.get("features", [])) + missing_feats:
        p = feat.get("properties") or {}
        oid = str(p.get("osm_id") or "")
        if oid and oid in seen_ids:
            continue
        coords = (feat.get("geometry") or {}).get("coordinates") or []
        if len(coords) < 2:
            continue
        hw = (p.get("highway") or "road").strip()
        rounded = [[round(pt[0], 5), round(pt[1], 5)] for pt in coords]
        if hw not in ("primary", "secondary", "tertiary"):
            if not any(minx <= lon <= maxx and miny <= lat <= maxy for lon, lat in rounded):
                continue
            if district_union is not None:
                g = ogr.CreateGeometryFromJson(json.dumps({"type": "LineString", "coordinates": rounded}))
                if g is None or not g.Intersects(district_union):
                    continue
        if oid:
            seen_ids.add(oid)
        merged.append(
            {
                "type": "Feature",
                "properties": {
                    "osm_id": oid,
                    "name": (p.get("name") or "").strip(),
                    "highway": (p.get("highway") or "road").strip(),
                    "surface": (p.get("surface") or "").strip(),
                    "tracktype": (p.get("tracktype") or "").strip(),
                },
                "geometry": {"type": "LineString", "coordinates": rounded},
            }
        )

    out_path = FRONTEND_DATA_DIR / "roads.geojson"
    out_path.write_text(json.dumps({"type": "FeatureCollection", "features": merged}, ensure_ascii=False), encoding="utf-8")
    counts = Counter(f["properties"]["highway"] for f in merged)
    print(f"[OK] roads.geojson complet : {len(merged)} tronçons ({out_path.stat().st_size / 1e6:.2f} Mo)")
    print(f"[INFO] Détail par type : {dict(counts)}")


if __name__ == "__main__":
    build_full_roads_geojson()
