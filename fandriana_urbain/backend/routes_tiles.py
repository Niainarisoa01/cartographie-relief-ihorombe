"""Serveur de tuiles satellite locales 100 % hors-ligne depuis MBTiles (avec overzoom lissé)."""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from PIL import Image

from deps import get_current_user
from security import AuthUser

router = APIRouter(prefix="/api", tags=["tiles"])

PROJECT_DIR = Path(__file__).resolve().parent.parent
SAT_MBTILES = PROJECT_DIR / "data" / "sat_fandriana.mbtiles"


def _fetch_tile_with_overzoom(z: int, x: int, y: int) -> bytes | None:
    if not SAT_MBTILES.exists():
        return None
    conn = sqlite3.connect(f"file:{SAT_MBTILES}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        cur_z, cur_x, cur_y = z, x, y
        scale = 1
        while cur_z >= 10:
            tms_y = (1 << cur_z) - 1 - cur_y
            cur.execute(
                "SELECT tile_data FROM tiles WHERE zoom_level = ? AND tile_column = ? AND tile_row = ? LIMIT 1",
                (cur_z, cur_x, tms_y),
            )
            row = cur.fetchone()
            if row is not None:
                raw = bytes(row[0])
                if scale == 1:
                    return raw
                # Découpe et rééchantillonnage propre depuis la tuile parente (zéro trou hors-ligne)
                dx = x - (cur_x * scale)
                dy = y - (cur_y * scale)
                with Image.open(io.BytesIO(raw)) as im:
                    w, h = im.size
                    sub_w, sub_h = w / scale, h / scale
                    box = (
                        int(round(dx * sub_w)),
                        int(round(dy * sub_h)),
                        int(round((dx + 1) * sub_w)),
                        int(round((dy + 1) * sub_h)),
                    )
                    cropped = im.crop(box).resize((256, 256), Image.Resampling.BILINEAR)
                    buf = io.BytesIO()
                    cropped.convert("RGB").save(buf, format="JPEG", quality=85)
                    return buf.getvalue()
            cur_z -= 1
            cur_x //= 2
            cur_y //= 2
            scale *= 2
        return None
    finally:
        conn.close()


@router.get("/tiles/sat/{z}/{x}/{y}.jpg")
def api_get_satellite_tile(
    z: int,
    x: int,
    y: int,
    _user: AuthUser = Depends(get_current_user),
) -> Response:
    if z < 10 or z > 18:
        raise HTTPException(status_code=400, detail="Niveau de zoom satellite hors limites (10..18).")
    max_coord = (1 << z) - 1
    if x < 0 or x > max_coord or y < 0 or y > max_coord:
        raise HTTPException(status_code=400, detail="Coordonnées XYZ invalides.")

    tile_bytes = _fetch_tile_with_overzoom(z, x, y)
    if tile_bytes is None:
        raise HTTPException(status_code=404, detail="Tuile satellite locale non disponible.")

    return Response(
        content=tile_bytes,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )
