"""Client Overpass borné et validation des réponses OSM.

Les réponses Overpass et les caches JSON locaux sont traités comme des entrées non fiables :
taille limitée avant lecture complète, structure vérifiée, coordonnées et étiquettes filtrées.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any, Callable

import requests

OVERPASS_ENDPOINTS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
USER_AGENT = "GestionUrbaineFandriana/1.0"
MAX_RESPONSE_BYTES = 200 * 1024 * 1024
MAX_ELEMENTS = 400_000
MAX_POINTS_PER_GEOMETRY = 50_000
MAX_TAG_LENGTH = 200
REQUEST_TIMEOUT_S = 90
_CHUNK_SIZE = 1 << 16


class OverpassError(RuntimeError):
    """Réponse Overpass indisponible, mal formée ou hors limites."""


def validate_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise OverpassError("Réponse Overpass invalide : objet JSON attendu.")
    elements = payload.get("elements")
    if not isinstance(elements, list):
        raise OverpassError("Réponse Overpass invalide : champ 'elements' absent ou non liste.")
    if len(elements) > MAX_ELEMENTS:
        raise OverpassError(f"Réponse Overpass trop volumineuse ({len(elements)} > {MAX_ELEMENTS} éléments).")
    if any(not isinstance(el, dict) for el in elements):
        raise OverpassError("Réponse Overpass invalide : élément non objet.")
    return payload


def parse_payload(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_RESPONSE_BYTES:
        raise OverpassError("Réponse Overpass trop volumineuse.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OverpassError("JSON Overpass mal formé.") from exc
    return validate_payload(data)


def _read_bounded(resp: Any) -> bytes:
    declared = str(resp.headers.get("Content-Length") or "")
    if declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES:
        raise OverpassError("Réponse Overpass trop volumineuse (Content-Length).")
    buf = bytearray()
    for chunk in resp.iter_content(_CHUNK_SIZE):
        buf.extend(chunk)
        if len(buf) > MAX_RESPONSE_BYTES:
            raise OverpassError("Réponse Overpass trop volumineuse (flux).")
    return bytes(buf)


def fetch_overpass(
    query: str,
    label: str,
    attempts: int = 6,
    post: Callable[..., Any] = requests.post,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Interroge les miroirs Overpass à tour de rôle ; lève OverpassError après `attempts` échecs."""
    last_error = "aucune tentative"
    for idx in range(attempts):
        endpoint = OVERPASS_ENDPOINTS[idx % len(OVERPASS_ENDPOINTS)]
        try:
            print(f"[DL] Overpass {label} -> {endpoint}")
            with post(
                endpoint,
                data={"data": query},
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT_S,
                stream=True,
            ) as resp:
                resp.raise_for_status()
                return parse_payload(_read_bounded(resp))
        except (requests.RequestException, OverpassError) as exc:
            last_error = type(exc).__name__
            print(f"[WARN] Tentative {idx + 1} échouée ({last_error})")
            sleep(2 * (idx + 1))
    raise OverpassError(f"Impossible de télécharger {label} depuis Overpass ({last_error}).")


def load_cached_payload(path: Path) -> dict[str, Any]:
    """Relit un cache Overpass local en appliquant les mêmes limites qu'une réponse réseau."""
    if path.stat().st_size > MAX_RESPONSE_BYTES:
        raise OverpassError(f"Cache Overpass trop volumineux : {path.name}")
    return parse_payload(path.read_bytes())


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def geometry_points(raw: Any) -> list[list[float]]:
    """Convertit une géométrie Overpass en [[lon, lat], ...] en ignorant les points invalides."""
    if not isinstance(raw, list):
        return []
    if len(raw) > MAX_POINTS_PER_GEOMETRY:
        raise OverpassError(f"Géométrie Overpass trop longue ({len(raw)} points).")
    points: list[list[float]] = []
    for pt in raw:
        if not isinstance(pt, dict):
            continue
        lon, lat = pt.get("lon"), pt.get("lat")
        if _is_number(lon) and _is_number(lat) and -180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0:
            points.append([float(lon), float(lat)])
    return points


def element_tags(element: dict[str, Any]) -> dict[str, Any]:
    tags = element.get("tags")
    return tags if isinstance(tags, dict) else {}


def clean_tag(tags: dict[str, Any], key: str) -> str:
    """Retourne une étiquette texte nettoyée et bornée ('' si absente ou non textuelle)."""
    value = tags.get(key)
    if not isinstance(value, str):
        return ""
    return value.strip()[:MAX_TAG_LENGTH]
