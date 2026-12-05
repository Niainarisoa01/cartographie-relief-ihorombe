"""Point d'entrée unique : lance le serveur FastAPI + WebSIG temps réel de Fandriana."""

from __future__ import annotations

import argparse
import os
import socket
import sys
from pathlib import Path

import uvicorn

PROJECT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_DIR / "backend"))


def find_available_port(host: str, preferred_port: int) -> int:
    """Retourne preferred_port s'il est libre, sinon cherche le prochain port disponible."""
    for port in range(preferred_port, preferred_port + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex((host, port)) != 0:
                return port
    raise RuntimeError(f"Aucun port disponible entre {preferred_port} et {preferred_port + 49}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Serveur WebSIG Fandriana")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("PORT", "8085")),
        help="Port HTTP souhaité (défaut : 8085)",
    )
    args = parser.parse_args()

    host = "127.0.0.1"
    port = find_available_port(host, args.port)
    print("Système de Gestion Urbaine par Maison — Fandriana (Madagascar)")
    print(f"Interface WebSIG temps réel : http://{host}:{port}/")
    uvicorn.run("app:app", host=host, port=port, reload=False, log_level="info")
