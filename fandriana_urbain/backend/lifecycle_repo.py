"""Workflow de validation terrain non destructif : correction géométrique et fusion de doublons."""

from __future__ import annotations

import json
import math
from typing import Any

from fastapi import HTTPException, status

from db_pool import get_cursor, write_audit
from households_repo import recompute_house_occupants
from houses_repo import get_house
from schemas import GeometryCorrectionRequest, MergeDuplicatesRequest
from security import AuthUser, assert_can_write_scope


def _square_geojson(lon: float, lat: float, half_m: float = 4.5) -> str:
    dlat = half_m / 111320.0
    dlon = half_m / (111320.0 * max(0.2, math.cos(math.radians(lat))))
    ring = [
        [round(lon - dlon, 6), round(lat - dlat, 6)],
        [round(lon + dlon, 6), round(lat - dlat, 6)],
        [round(lon + dlon, 6), round(lat + dlat, 6)],
        [round(lon - dlon, 6), round(lat + dlat, 6)],
        [round(lon - dlon, 6), round(lat - dlat, 6)],
    ]
    return json.dumps({"type": "Polygon", "coordinates": [ring]})


def _resolve_spatial_admin(
    cur: Any, lon: float, lat: float, default_did: int, default_cid: int, default_fid: int | None,
    default_com: str, default_fkt: str,
) -> tuple[int, int, int | None, str, str]:
    cur.execute(
        """
        SELECT f.id AS fokontany_id, f.name AS fokontany_name,
               c.id AS commune_id, c.name AS commune_name, c.district_id
        FROM fokontany f
        JOIN communes c ON c.id = f.commune_id
        WHERE f.is_official = TRUE AND f.geom IS NOT NULL
          AND ST_Contains(f.geom, ST_SetSRID(ST_Point(%s, %s), 4326))
        LIMIT 1
        """,
        (lon, lat),
    )
    row = cur.fetchone()
    if row:
        return row["district_id"], row["commune_id"], row["fokontany_id"], row["commune_name"], row["fokontany_name"]
    return default_did, default_cid, default_fid, default_com, default_fkt


def correct_house_geometry(
    user: AuthUser, house_id: str, payload: GeometryCorrectionRequest, ip_address: str = ""
) -> dict[str, Any] | None:
    """Archive l'ancien bâtiment et crée un successeur certifié en conservant archived_from."""
    geom_json = _square_geojson(payload.lon, payload.lat, payload.half_size_m)
    area_m2 = round((payload.half_size_m * 2.0) ** 2, 1)

    with get_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM houses WHERE id = %s FOR UPDATE", (house_id,))
        old = cur.fetchone()
        if old is None:
            return None
        if old["lifecycle_status"] != "actif":
            raise HTTPException(status_code=409, detail="Ce bâtiment est déjà archivé ou fusionné.")
        assert_can_write_scope(user, old["district_id"], old["commune_id"], old["fokontany_id"])

        did, cid, fid, cname, fname = _resolve_spatial_admin(
            cur, payload.lon, payload.lat,
            old["district_id"], old["commune_id"], old["fokontany_id"], old["commune"], old["fokontany"],
        )
        assert_can_write_scope(user, did, cid, fid)

        cur.execute("SELECT COALESCE(MAX(CAST(SUBSTRING(id FROM 5) AS INTEGER)), 0) AS max_num FROM houses WHERE id ~ '^FDR-[0-9]+$'")
        new_id = f"FDR-{int(cur.fetchone()['max_num']) + 1:05d}"

        cur.execute(
            """
            INSERT INTO houses (
                id, district_id, commune_id, fokontany_id, osm_id, plus_code, name,
                commune, fokontany, address, lon, lat, area_m2, elevation_m, slope_deg,
                confidence, geom, geom_utm, usage_type, building_condition, levels,
                occupants, owner_name, phone, water_status, electricity_status,
                sanitation_status, tax_status, alert_level, notes,
                data_source, verification_status, is_heuristic_default, verified_by, verified_at,
                lifecycle_status, archived_from
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1.0,
                ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326),
                ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), 32738),
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                'field_gps', 'verifie_terrain', FALSE, %s, NOW(), 'actif', %s
            )
            """,
            (
                new_id, did, cid, fid, old["osm_id"], old["plus_code"], old["name"],
                cname, fname, old["address"], payload.lon, payload.lat, area_m2,
                old["elevation_m"], old["slope_deg"], geom_json, geom_json,
                old["usage_type"], old["building_condition"], old["levels"],
                old["occupants"], old["owner_name"], old["phone"],
                old["water_status"], old["electricity_status"], old["sanitation_status"],
                old["tax_status"], old["alert_level"], old["notes"], user.id, house_id,
            ),
        )

        # Transférer ménages actifs & pièces jointes vers le bâtiment corrigé
        cur.execute("UPDATE households SET house_id = %s, updated_at = NOW() WHERE house_id = %s AND is_active = TRUE", (new_id, house_id))
        cur.execute("UPDATE house_attachments SET house_id = %s WHERE house_id = %s", (new_id, house_id))

        # Archiver l'ancien bâtiment sans suppression destructive
        cur.execute(
            """
            UPDATE houses
            SET lifecycle_status = 'archive',
                replaced_by_id = %s,
                archived_reason = %s,
                archived_at = NOW(),
                archived_by = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (new_id, payload.reason.strip(), user.id, house_id),
        )
        cur.execute(
            "INSERT INTO house_events (house_id, event_type, severity, description, reporter, created_by) "
            "VALUES (%s, 'visite_terrain', 'normal', %s, %s, %s)",
            (new_id, f"Géométrie corrigée depuis {house_id} : {payload.reason.strip()}", user.full_name, user.id),
        )
        write_audit(
            cur, user, "CORRECT_GEOMETRY", "house", house_id,
            {"lon": old["lon"], "lat": old["lat"], "lifecycle_status": "actif"},
            {"replaced_by_id": new_id, "archived_from": house_id, "lon": payload.lon, "lat": payload.lat},
            ip_address,
        )
    return {"archived_house": get_house(user, house_id), "new_house": get_house(user, new_id)}


def merge_house_duplicates(
    user: AuthUser, target_id: str, payload: MergeDuplicatesRequest, ip_address: str = ""
) -> dict[str, Any] | None:
    """Fusionne des doublons Open Buildings dans target_id tout en archivant leurs identifiants."""
    dup_ids = [d.strip().upper() for d in payload.duplicate_ids if d.strip() and d.strip().upper() != target_id]
    if not dup_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Aucun identifiant doublon valide.")

    with get_cursor(commit=True) as cur:
        cur.execute("SELECT * FROM houses WHERE id = %s FOR UPDATE", (target_id,))
        target = cur.fetchone()
        if target is None:
            return None
        if target["lifecycle_status"] != "actif":
            raise HTTPException(status_code=409, detail="Le bâtiment cible doit être actif.")
        assert_can_write_scope(user, target["district_id"], target["commune_id"], target["fokontany_id"])

        cur.execute("SELECT COUNT(*) AS cnt FROM households WHERE house_id = %s", (target_id,))
        seq = int(cur.fetchone()["cnt"])
        merged_list: list[str] = []

        for did in dup_ids:
            cur.execute("SELECT * FROM houses WHERE id = %s FOR UPDATE", (did,))
            dup = cur.fetchone()
            if dup is None:
                raise HTTPException(status_code=404, detail=f"Doublon introuvable : {did}")
            if dup["lifecycle_status"] != "actif":
                raise HTTPException(status_code=409, detail=f"Doublon déjà archivé/fusionné : {did}")
            assert_can_write_scope(user, dup["district_id"], dup["commune_id"], dup["fokontany_id"])

            cur.execute("SELECT id FROM households WHERE house_id = %s AND is_active = TRUE ORDER BY id", (did,))
            for hrow in cur.fetchall():
                seq += 1
                cur.execute(
                    "UPDATE households SET house_id = %s, household_code = %s, updated_at = NOW() WHERE id = %s",
                    (target_id, f"{target_id}-M{seq:02d}", hrow["id"]),
                )
            cur.execute("UPDATE house_attachments SET house_id = %s WHERE house_id = %s", (target_id, did))
            cur.execute(
                """
                UPDATE houses
                SET lifecycle_status = 'fusionne',
                    replaced_by_id = %s,
                    archived_reason = %s,
                    archived_at = NOW(),
                    archived_by = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (target_id, f"Fusionné dans {target_id} : {payload.reason.strip()}", user.id, did),
            )
            merged_list.append(did)

        existing_arch = [x.strip() for x in (target["archived_from"] or "").split(",") if x.strip()]
        combined = ",".join(dict.fromkeys(existing_arch + merged_list))[:160]
        cur.execute(
            """
            UPDATE houses
            SET archived_from = %s,
                verification_status = 'verifie_terrain',
                is_heuristic_default = FALSE,
                verified_by = COALESCE(verified_by, %s),
                verified_at = COALESCE(verified_at, NOW()),
                updated_at = NOW()
            WHERE id = %s
            """,
            (combined, user.id, target_id),
        )
        recompute_house_occupants(cur, target_id)
        cur.execute(
            "INSERT INTO house_events (house_id, event_type, severity, description, reporter, created_by) "
            "VALUES (%s, 'visite_terrain', 'normal', %s, %s, %s)",
            (target_id, f"Fusion doublons ({', '.join(merged_list)}) : {payload.reason.strip()}", user.full_name, user.id),
        )
        write_audit(
            cur, user, "MERGE_DUPLICATE", "house", target_id,
            None, {"merged_ids": merged_list, "archived_from": combined, "reason": payload.reason.strip()},
            ip_address,
        )
    return {"target_house": get_house(user, target_id), "merged_ids": merged_list}
