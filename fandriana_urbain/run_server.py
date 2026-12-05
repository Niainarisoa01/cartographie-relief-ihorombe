"""Point d'entrée unique : démarre PostgreSQL/PostGIS si local, charge .env.local et lance FastAPI."""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
from pathlib import Path

import uvicorn

PROJECT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_DIR / "backend"))


def load_env_local() -> None:
    env_file = PROJECT_DIR / ".env.local"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def ensure_local_postgres() -> None:
    pg_script = PROJECT_DIR / "scripts" / "pg_local.sh"
    if not os.getenv("DATABASE_URL") or "127.0.0.1:5433" in os.environ["DATABASE_URL"]:
        if pg_script.exists():
            subprocess.run([str(pg_script), "start"], check=True)


def find_available_port(host: str, preferred_port: int) -> int:
    for port in range(preferred_port, preferred_port + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"Aucun port disponible entre {preferred_port} et {preferred_port + 49}")


if __name__ == "__main__":
    load_env_local()
    ensure_local_postgres()

    parser = argparse.ArgumentParser(description="Serveur SIG-District Fandriana (PostGIS + RBAC)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("PORT", "8085")),
        help="Port HTTP souhaité (défaut : 8085)",
    )
    args = parser.parse_args()

    host = "127.0.0.1"
    port = find_available_port(host, args.port)
    print("SIG-District Fandriana (PostGIS + RBAC + Audit)")
    print(f"Interface WebSIG sécurisée : http://{host}:{port}/")
    uvicorn.run("app:app", host=host, port=port, reload=False, log_level="info")
