"""Stockage sécurisé des pièces jointes hors racine web (magic-bytes + taille bornée)."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status

from db_pool import get_cursor, write_audit
from security import AuthUser, assert_can_write_scope, build_scope_clauses

PROJECT_DIR = Path(__file__).resolve().parent.parent
ATTACHMENTS_DIR = (PROJECT_DIR / "storage" / "attachments").resolve()
MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024  # 5 Mio strict
ALLOWED_CATEGORIES = {"photo_facade", "arrete_permis", "croquis", "autre"}


def detect_magic_mime(data: bytes) -> tuple[str, str]:
    """Valide les octets magiques réels (JPEG, PNG, WebP, PDF) indépendamment du Content-Type."""
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Fichier vide.")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Taille maximale dépassée (5 Mio maximum).",
        )
    if data.startswith(b"\xff\xd8\xff"):
        return ("image/jpeg", ".jpg")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ("image/png", ".png")
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("image/webp", ".webp")
    if data.startswith(b"%PDF-"):
        return ("application/pdf", ".pdf")
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Format refusé par vérification magic-bytes (JPEG, PNG, WebP ou PDF uniquement).",
    )


def _safe_attachment_path(stored_filename: str) -> Path:
    ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)
    target = (ATTACHMENTS_DIR / stored_filename).resolve()
    if target.parent != ATTACHMENTS_DIR:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chemin de fichier invalide.")
    return target


def list_attachments(user: AuthUser, house_id: str) -> list[dict[str, Any]] | None:
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.id = %s")
    params.append(house_id)
    with get_cursor(commit=False) as cur:
        cur.execute(f"SELECT h.id FROM houses h WHERE {' AND '.join(clauses)}", params)
        if cur.fetchone() is None:
            return None
        cur.execute(
            """
            SELECT a.id, a.house_id, a.category, a.original_filename, a.mime_type,
                   a.size_bytes, a.sha256, a.caption, a.created_at,
                   u.username AS uploaded_by_username
            FROM house_attachments a
            LEFT JOIN users u ON u.id = a.uploaded_by
            WHERE a.house_id = %s
            ORDER BY a.id DESC
            """,
            (house_id,),
        )
        out = []
        for r in cur.fetchall():
            d = dict(r)
            if d.get("created_at") and not isinstance(d["created_at"], str):
                d["created_at"] = d["created_at"].isoformat()
            out.append(d)
        return out


def save_attachment(
    user: AuthUser,
    house_id: str,
    category: str,
    original_filename: str,
    caption: str,
    raw_bytes: bytes,
    ip_address: str = "",
) -> dict[str, Any] | None:
    if category not in ALLOWED_CATEGORIES:
        raise HTTPException(status_code=400, detail="Catégorie de pièce jointe invalide.")
    mime_type, ext = detect_magic_mime(raw_bytes)
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    safe_orig = Path(original_filename or f"piece{ext}").name[:160]
    stored_name = f"{uuid.uuid4().hex}{ext}"

    with get_cursor(commit=True) as cur:
        cur.execute("SELECT id, district_id, commune_id, fokontany_id FROM houses WHERE id = %s FOR UPDATE", (house_id,))
        h_row = cur.fetchone()
        if h_row is None:
            return None
        assert_can_write_scope(user, h_row["district_id"], h_row["commune_id"], h_row["fokontany_id"])

        dest = _safe_attachment_path(stored_name)
        dest.write_bytes(raw_bytes)

        cur.execute(
            """
            INSERT INTO house_attachments (
                house_id, category, original_filename, stored_filename,
                mime_type, size_bytes, sha256, caption, uploaded_by
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id, house_id, category, original_filename, mime_type, size_bytes, sha256, caption, created_at
            """,
            (house_id, category, safe_orig, stored_name, mime_type, len(raw_bytes), sha256_hex, caption.strip()[:240], user.id),
        )
        created = dict(cur.fetchone())
        if created.get("created_at") and not isinstance(created["created_at"], str):
            created["created_at"] = created["created_at"].isoformat()
        created["uploaded_by_username"] = user.username
        write_audit(
            cur, user, "UPLOAD_ATTACHMENT", "house_attachment", str(created["id"]),
            None, {"house_id": house_id, "category": category, "mime_type": mime_type, "size_bytes": len(raw_bytes)},
            ip_address,
        )
        return created


def get_attachment_file(user: AuthUser, attachment_id: int) -> tuple[Path, str, str] | None:
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("a.id = %s")
    params.append(attachment_id)
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT a.stored_filename, a.mime_type, a.original_filename
            FROM house_attachments a
            JOIN houses h ON h.id = a.house_id
            WHERE {' AND '.join(clauses)}
            """,
            params,
        )
        row = cur.fetchone()
        if row is None:
            return None
        file_path = _safe_attachment_path(row["stored_filename"])
        if not file_path.exists():
            return None
        return file_path, row["mime_type"], row["original_filename"]


def delete_attachment(user: AuthUser, attachment_id: int, ip_address: str = "") -> dict[str, Any] | None:
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT a.id, a.house_id, a.stored_filename, a.original_filename,
                   h.district_id, h.commune_id, h.fokontany_id
            FROM house_attachments a
            JOIN houses h ON h.id = a.house_id
            WHERE a.id = %s
            FOR UPDATE OF a
            """,
            (attachment_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        assert_can_write_scope(user, row["district_id"], row["commune_id"], row["fokontany_id"])
        cur.execute("DELETE FROM house_attachments WHERE id = %s", (attachment_id,))
        file_path = _safe_attachment_path(row["stored_filename"])
        if file_path.exists():
            file_path.unlink()
        write_audit(
            cur, user, "DELETE_ATTACHMENT", "house_attachment", str(attachment_id),
            {"house_id": row["house_id"], "original_filename": row["original_filename"]}, None, ip_address,
        )
        return {"status": "deleted", "id": attachment_id, "house_id": row["house_id"]}
