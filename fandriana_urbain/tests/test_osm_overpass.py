"""Tests unitaires du client Overpass borné (sans réseau ni base de données)."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest
import requests

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "pipeline"))

import osm_overpass as ov  # noqa: E402


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200, headers: dict | None = None) -> None:
        self.body = body
        self.status = status
        self.headers = headers or {}

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise requests.HTTPError(f"HTTP {self.status}")

    def iter_content(self, size: int):
        for i in range(0, len(self.body), size):
            yield self.body[i : i + size]


def _payload(elements: list) -> bytes:
    return json.dumps({"elements": elements}).encode("utf-8")


def test_parse_valid_payload() -> None:
    assert ov.parse_payload(_payload([{"type": "way"}]))["elements"] == [{"type": "way"}]


@pytest.mark.parametrize(
    "raw",
    [b"not json", b"\xff\xfe", b"[]", b'{"elements": 3}', b'{"elements": [1]}', b"{}"],
)
def test_parse_rejects_malformed_payloads(raw: bytes) -> None:
    with pytest.raises(ov.OverpassError):
        ov.parse_payload(raw)


def test_rejects_too_many_elements(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ov, "MAX_ELEMENTS", 2)
    with pytest.raises(ov.OverpassError, match="trop volumineuse"):
        ov.parse_payload(_payload([{}, {}, {}]))


def test_rejects_oversized_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ov, "MAX_RESPONSE_BYTES", 10)
    with pytest.raises(ov.OverpassError):
        ov._read_bounded(FakeResponse(b"x" * 50))
    with pytest.raises(ov.OverpassError):
        ov._read_bounded(FakeResponse(b"", headers={"Content-Length": "999"}))


def test_fetch_retries_then_succeeds() -> None:
    calls: list[str] = []
    responses = [FakeResponse(b"", status=503), FakeResponse(b"garbage"), FakeResponse(_payload([]))]

    def fake_post(endpoint: str, **_kw: object) -> FakeResponse:
        calls.append(endpoint)
        return responses[len(calls) - 1]

    result = ov.fetch_overpass("q", "test", attempts=3, post=fake_post, sleep=lambda _s: None)
    assert result == {"elements": []}
    assert len(calls) == 3
    assert len(set(calls)) == 3  # rotation des miroirs


def test_fetch_raises_after_all_attempts() -> None:
    def failing_post(*_a: object, **_kw: object) -> FakeResponse:
        raise requests.ConnectionError("offline")

    with pytest.raises(ov.OverpassError, match="ConnectionError"):
        ov.fetch_overpass("q", "test", attempts=2, post=failing_post, sleep=lambda _s: None)


def test_geometry_points_filters_invalid_coordinates() -> None:
    raw = [
        {"lon": 47.3, "lat": -20.2},
        {"lon": 999, "lat": 0},
        {"lon": float("nan"), "lat": 0},
        {"lon": True, "lat": 0},
        {"lon": "47", "lat": "-20"},
        "pt",
        {"lat": 1},
    ]
    assert ov.geometry_points(raw) == [[47.3, -20.2]]
    assert ov.geometry_points(None) == []


def test_geometry_points_rejects_huge_geometry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ov, "MAX_POINTS_PER_GEOMETRY", 3)
    with pytest.raises(ov.OverpassError):
        ov.geometry_points([{"lon": 0, "lat": 0}] * 4)


def test_clean_tag_bounds_and_types() -> None:
    tags = {"name": "  Lalana Été  ", "long": "a" * 500, "num": 5}
    assert ov.clean_tag(tags, "name") == "Lalana Été"
    assert len(ov.clean_tag(tags, "long")) == ov.MAX_TAG_LENGTH
    assert ov.clean_tag(tags, "num") == ""
    assert ov.clean_tag(tags, "absent") == ""


def test_load_cached_payload_rejects_corrupted_cache(tmp_path: Path) -> None:
    cache = tmp_path / "cache.json"
    cache.write_text("{corrompu", encoding="utf-8")
    with pytest.raises(ov.OverpassError):
        ov.load_cached_payload(cache)


def test_highway_features_keeps_semantics() -> None:
    roads = importlib.import_module("10_build_full_roads")
    payload = {
        "elements": [
            {"type": "way", "id": 1, "tags": {"highway": "track", "name": "Piste A"},
             "geometry": [{"lon": 47.123456, "lat": -20.1}, {"lon": 47.2, "lat": -20.2}]},
            {"type": "way", "id": 2, "tags": {"highway": "construction"},
             "geometry": [{"lon": 47.1, "lat": -20.1}, {"lon": 47.2, "lat": -20.2}]},
            {"type": "way", "id": 3, "tags": {"highway": "path"}, "geometry": [{"lon": 47.1, "lat": -20.1}]},
            {"type": "node", "id": 4, "tags": {"highway": "path"}},
            {"type": "way", "id": 5, "tags": "corrompu", "geometry": "corrompu"},
        ]
    }
    feats = roads.highway_features_from_payload(payload)
    assert len(feats) == 1
    assert feats[0]["properties"] == {
        "osm_id": "way/1", "name": "Piste A", "highway": "track", "surface": "", "tracktype": "",
    }
    assert feats[0]["geometry"]["coordinates"][0] == [47.12346, -20.1]
