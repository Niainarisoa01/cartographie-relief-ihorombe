"""Accès PostGIS Phase 1 : Gestion multi-ménages (0..N) rattachés aux bâtiments."""

from __future__ import annotations

from typing import Any

from db_pool import get_cursor, write_audit
from schemas import HouseholdCreate, HouseholdUpdate
from security import AuthUser, assert_can_write_scope, build_scope_clauses


def _serialize_household(row: dict[str, Any], user: AuthUser) -> dict[str, Any]:
    d = dict(row)
    for dt_col in ("created_at", "updated_at"):
        if d.get(dt_col) is not None and not isinstance(d[dt_col], str):
            d[dt_col] = d[dt_col].isoformat()
    if user.role == "observateur":
        if d.get("head_name"):
            d["head_name"] = "*** (protégé)"
        if d.get("phone"):
            d["phone"] = "***"
        if d.get("vulnerability_notes"):
            d["vulnerability_notes"] = "*** (protégé)"
    return d


def recompute_house_occupants(cur: Any, house_id: str) -> int | None:
    """Recalcule houses.occupants depuis les ménages actifs si au moins 1 ménage est enregistré."""
    cur.execute(
        """
        SELECT COUNT(*) AS cnt, COALESCE(SUM(occupants_count), 0) AS total_occ
        FROM households
        WHERE house_id = %s AND is_active = TRUE
        """,
        (house_id,),
    )
    agg = cur.fetchone()
    if agg and int(agg["cnt"]) > 0:
        total = int(agg["total_occ"])
        cur.execute("UPDATE houses SET occupants = %s, updated_at = NOW() WHERE id = %s", (total, house_id))
        return total
    return None


def list_households(user: AuthUser, house_id: str) -> list[dict[str, Any]] | None:
    clauses, params = build_scope_clauses(user, "h")
    clauses.append("h.id = %s")
    params.append(house_id)
    with get_cursor(commit=False) as cur:
        cur.execute(f"SELECT h.id FROM houses h WHERE {' AND '.join(clauses)}", params)
        if cur.fetchone() is None:
            return None
        cur.execute(
            """
            SELECT id, house_id, household_code, head_name, phone, occupants_count,
                   children_under5, elderly_65plus, vulnerability_level, vulnerability_notes,
                   water_access, electricity_access, sanitation_access, occupancy_status,
                   is_active, created_by, created_at, updated_at
            FROM households
            WHERE house_id = %s AND is_active = TRUE
            ORDER BY id ASC
            """,
            (house_id,),
        )
        return [_serialize_household(r, user) for r in cur.fetchall()]


def create_household(
    user: AuthUser, house_id: str, payload: HouseholdCreate, ip_address: str = ""
) -> dict[str, Any] | None:
    with get_cursor(commit=True) as cur:
        cur.execute(
            "SELECT id, district_id, commune_id, fokontany_id, lifecycle_status FROM houses WHERE id = %s FOR UPDATE",
            (house_id,),
        )
        h_row = cur.fetchone()
        if h_row is None:
            return None
        assert_can_write_scope(user, h_row["district_id"], h_row["commune_id"], h_row["fokontany_id"])

        cur.execute("SELECT COUNT(*) AS cnt FROM households WHERE house_id = %s", (house_id,))
        seq = int(cur.fetchone()["cnt"]) + 1
        code = f"{house_id}-M{seq:02d}"

        cur.execute(
            """
            INSERT INTO households (
                house_id, household_code, head_name, phone, occupants_count,
                children_under5, elderly_65plus, vulnerability_level, vulnerability_notes,
                water_access, electricity_access, sanitation_access, occupancy_status, created_by
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                house_id, code, payload.head_name.strip(), payload.phone.strip(),
                payload.occupants_count, payload.children_under5, payload.elderly_65plus,
                payload.vulnerability_level, payload.vulnerability_notes.strip(),
                payload.water_access, payload.electricity_access, payload.sanitation_access,
                payload.occupancy_status, user.id,
            ),
        )
        created = _serialize_household(cur.fetchone(), user)
        recompute_house_occupants(cur, house_id)
        write_audit(
            cur, user, "CREATE", "household", str(created["id"]),
            None, {"house_id": house_id, "household_code": code, "occupants_count": payload.occupants_count},
            ip_address,
        )
        return created


def update_household(
    user: AuthUser, household_id: int, payload: HouseholdUpdate, ip_address: str = ""
) -> dict[str, Any] | None:
    data = payload.model_dump(exclude_unset=True)
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT hd.*, h.district_id, h.commune_id, h.fokontany_id
            FROM households hd
            JOIN houses h ON h.id = hd.house_id
            WHERE hd.id = %s AND hd.is_active = TRUE
            FOR UPDATE OF hd
            """,
            (household_id,),
        )
        existing = cur.fetchone()
        if existing is None:
            return None
        assert_can_write_scope(user, existing["district_id"], existing["commune_id"], existing["fokontany_id"])

        editable = (
            "head_name", "phone", "occupants_count", "children_under5", "elderly_65plus",
            "vulnerability_level", "vulnerability_notes", "water_access",
            "electricity_access", "sanitation_access", "occupancy_status",
        )
        sets, params, diff_before, diff_after = [], [], {}, {}
        for col in editable:
            if col in data:
                val = data[col].strip() if isinstance(data[col], str) else data[col]
                if val != existing[col]:
                    diff_before[col], diff_after[col] = existing[col], val
                sets.append(f"{col} = %s")
                params.append(val)
        if not sets:
            return _serialize_household(existing, user)
        sets.append("updated_at = NOW()")
        params.append(household_id)
        cur.execute(f"UPDATE households SET {', '.join(sets)} WHERE id = %s RETURNING *", params)
        updated = _serialize_household(cur.fetchone(), user)
        recompute_house_occupants(cur, existing["house_id"])
        if diff_after:
            write_audit(cur, user, "UPDATE", "household", str(household_id), diff_before, diff_after, ip_address)
        return updated


def deactivate_household(
    user: AuthUser, household_id: int, ip_address: str = ""
) -> dict[str, Any] | None:
    with get_cursor(commit=True) as cur:
        cur.execute(
            """
            SELECT hd.id, hd.house_id, hd.household_code, h.district_id, h.commune_id, h.fokontany_id
            FROM households hd
            JOIN houses h ON h.id = hd.house_id
            WHERE hd.id = %s AND hd.is_active = TRUE
            FOR UPDATE OF hd
            """,
            (household_id,),
        )
        existing = cur.fetchone()
        if existing is None:
            return None
        assert_can_write_scope(user, existing["district_id"], existing["commune_id"], existing["fokontany_id"])
        cur.execute("UPDATE households SET is_active = FALSE, updated_at = NOW() WHERE id = %s", (household_id,))
        recompute_house_occupants(cur, existing["house_id"])
        write_audit(
            cur, user, "ARCHIVE", "household", str(household_id),
            {"is_active": True}, {"is_active": False, "house_id": existing["house_id"]}, ip_address,
        )
        return {"status": "archived", "id": household_id, "house_id": existing["house_id"]}
