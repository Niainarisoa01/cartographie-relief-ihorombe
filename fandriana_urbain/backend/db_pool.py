"""Pool de connexions PostgreSQL/PostGIS et journalisation d'audit immuable."""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool

from security import AuthUser

PROJECT_DIR = Path(__file__).resolve().parent.parent
ENV_LOCAL = PROJECT_DIR / ".env.local"

_POOL: ThreadedConnectionPool | None = None


def get_dsn() -> str:
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"].replace("postgresql+psycopg2://", "postgresql://")
    if ENV_LOCAL.exists():
        for line in ENV_LOCAL.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATABASE_URL="):
                return line.split("=", 1)[1].strip().replace("postgresql+psycopg2://", "postgresql://")
    raise RuntimeError("DATABASE_URL non configuré.")


def init_pool(dsn: str | None = None) -> ThreadedConnectionPool:
    global _POOL
    if _POOL is None:
        _POOL = ThreadedConnectionPool(1, 20, dsn or get_dsn())
    return _POOL


def close_pool() -> None:
    global _POOL
    if _POOL is not None:
        _POOL.closeall()
        _POOL = None


@contextmanager
def get_cursor(commit: bool = False) -> Iterator[RealDictCursor]:
    pool = init_pool()
    conn = pool.getconn()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        if commit:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


def write_audit(
    cur: RealDictCursor,
    user: AuthUser | None,
    action: str,
    entity_type: str,
    entity_id: str,
    diff_before: dict[str, Any] | None,
    diff_after: dict[str, Any] | None,
    ip_address: str = "",
) -> None:
    cur.execute(
        """
        INSERT INTO audit_logs (
            user_id, username, user_role, action, entity_type, entity_id,
            diff_before, diff_after, ip_address
        ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
        """,
        (
            user.id if user else None,
            user.username if user else "system",
            user.role if user else "system",
            action,
            entity_type,
            entity_id,
            json.dumps(diff_before, default=str) if diff_before is not None else None,
            json.dumps(diff_after, default=str) if diff_after is not None else None,
            ip_address,
        ),
    )
