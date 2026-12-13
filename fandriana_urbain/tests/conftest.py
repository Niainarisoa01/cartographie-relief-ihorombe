"""Marquage des tests d'intégration PostGIS et diagnostic clair si la base est absente."""

from __future__ import annotations

import os
import socket
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
INTEGRATION_PREFIX = "test_phase"
_DB_REACHABLE: bool | None = None


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        if item.path.name.startswith(INTEGRATION_PREFIX):
            item.add_marker(pytest.mark.integration)


def _db_address() -> tuple[str, int]:
    host = os.getenv("PGHOST")
    port = os.getenv("PGPORT")
    env_file = PROJECT_DIR / ".env.local"
    if (host is None or port is None) and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "PGHOST" and host is None:
                host = value.strip()
            elif key.strip() == "PGPORT" and port is None:
                port = value.strip()
    return host or "127.0.0.1", int(port or "5433")


def _db_is_reachable() -> bool:
    global _DB_REACHABLE
    if _DB_REACHABLE is None:
        try:
            with socket.create_connection(_db_address(), timeout=2):
                _DB_REACHABLE = True
        except OSError:
            _DB_REACHABLE = False
    return _DB_REACHABLE


def pytest_runtest_setup(item: pytest.Item) -> None:
    # Échec explicite (et non saut silencieux) : une base absente ne doit jamais passer pour un succès.
    if item.get_closest_marker("integration") and not _db_is_reachable():
        host, port = _db_address()
        pytest.fail(
            f"PostGIS injoignable sur {host}:{port}. Lancez : bash scripts/pg_local.sh start "
            "&& bash scripts/prepare_test_db.sh — ou excluez ces tests avec -m 'not integration'.",
            pytrace=False,
        )
