"""Serveur HTTP local sécurisé pour le visualiseur Web 3D d'Ihorombe (127.0.0.1 uniquement)."""

from __future__ import annotations

import functools
import http.server
import socketserver
from pathlib import Path

from config import WEB_DIR

HOST = "127.0.0.1"
PORT = 8765


class SecureMapHandler(http.server.SimpleHTTPRequestHandler):
    """Gestionnaire HTTP statique avec en-têtes de sécurité stricts."""

    def do_GET(self) -> None:
        if self.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        super().do_GET()

    def end_headers(self) -> None:
        self.send_header(
            "Content-Security-Policy",
            (
                "default-src 'self'; "
                "script-src 'self'; "
                "worker-src 'self' blob:; "
                "style-src 'self'; "
                "img-src 'self' data: blob:; "
                "connect-src 'self'; "
                "object-src 'none'; "
                "frame-ancestors 'none';"
            ),
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()


def main() -> None:
    web_root = str(Path(WEB_DIR).resolve())
    handler = functools.partial(SecureMapHandler, directory=web_root)
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer((HOST, PORT), handler) as httpd:
        print(f"Visualiseur cartographique 3D Ihorombe : http://{HOST}:{PORT}/")
        print("Appuyez sur Ctrl+C pour arrêter.")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
