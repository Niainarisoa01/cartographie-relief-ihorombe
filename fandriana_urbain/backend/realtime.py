"""Hub de diffusion temps réel via Server-Sent Events (SSE)."""

from __future__ import annotations

import asyncio
import json
from typing import Any


class RealtimeHub:
    """Gère les abonnements SSE des clients web connectés."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[str]] = set()

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subscribers.discard(q)

    async def broadcast(self, event_name: str, payload: dict[str, Any]) -> None:
        message = f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        stale: list[asyncio.Queue[str]] = []
        for q in list(self._subscribers):
            try:
                if q.full():
                    q.get_nowait()
                q.put_nowait(message)
            except Exception:
                stale.append(q)
        for q in stale:
            self._subscribers.discard(q)


hub = RealtimeHub()
