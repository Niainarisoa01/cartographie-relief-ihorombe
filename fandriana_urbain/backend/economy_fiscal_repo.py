"""Module 2 Phase 2 : Économie locale et fiscalité communale (IFPB/IFT à accès restreint)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException, status

from db_pool import get_cursor, write_audit
from schemas_phase2 import EconomicActivityCreate, FiscalRollUpsert
from security import AuthUser, assert_can_write_scope, build_scope_clauses
from spatial_utils import resolve_admin_by_point

FISCAL_ROLES = {"super_admin", "chef_district", "maire"}


def assert_fiscal_access(user: AuthUser) -> None:
    if user.role not in FISCAL_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès fiscal restreint aux profils habilités (Mairie / District).",
        )


def _serialize_activity(row: dict[str, Any], user: AuthUser) -> dict[str, Any]:
    d = dict(row)
    for k in ("created_at", "updated_at"):
        if d.get(k) is not None and not isinstance(d[k], str):
            d[k] = d[k].isoformat()
    if user.role == "observateur":
        if d.get("operator_name"):
            d["operator_name"] = "*** (protégé)"
        if d.get("phone"):
            d["phone"] = "***"
        if d.get("patent_ref"):
            d["patent_ref"] = "***"
    return d


def list_activities(
    user: AuthUser, commune: str | None = None, activity_type: str | None = None, limit: int = 500
) -> list[dict[str, Any]]:
    clauses, params = build_scope_clauses(user, "e")
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    if activity_type:
        clauses.append("e.activity_type = %s")
        params.append(activity_type)
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(int(limit), 2000)))
    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT e.id, e.district_id, e.commune_id, e.fokontany_id, e.house_id,
                   e.activity_type, e.business_name, e.operator_name, e.phone,
                   e.patent_ref, e.employees_count, e.daily_market_fee_ar, e.is_formal,
                   e.status, e.source, e.lon, e.lat,
                   c.name AS commune_name, COALESCE(f.name, '') AS fokontany_name,
                   e.created_at, e.updated_at
            FROM economic_activities e
            JOIN communes c ON c.id = e.commune_id
            LEFT JOIN fokontany f ON f.id = e.fokontany_id
            {where_sql}
            ORDER BY e.id DESC
            LIMIT %s
            """,
            params,
        )
        return [_serialize_activity(r, user) for r in cur.fetchall()]


def create_activity(
    user: AuthUser, payload: EconomicActivityCreate, ip_address: str = ""
) -> dict[str, Any]:
    with get_cursor(commit=True) as cur:
        did, cid, fid, cname, _ = resolve_admin_by_point(cur, payload.lon, payload.lat)
        assert_can_write_scope(user, did, cid, fid)
        cur.execute(
            """
            INSERT INTO economic_activities (
                district_id, commune_id, fokontany_id, house_id, activity_type,
                business_name, operator_name, phone, patent_ref, employees_count,
                daily_market_fee_ar, is_formal, source, lon, lat, geom, created_by
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'terrain', %s, %s,
                ST_SetSRID(ST_Point(%s, %s), 4326), %s
            )
            RETURNING id
            """,
            (
                did, cid, fid, payload.house_id, payload.activity_type,
                payload.business_name.strip(), payload.operator_name.strip(),
                payload.phone.strip(), payload.patent_ref.strip(), payload.employees_count,
                payload.daily_market_fee_ar, payload.is_formal,
                payload.lon, payload.lat, payload.lon, payload.lat, user.id,
            ),
        )
        new_id = int(cur.fetchone()["id"])
        write_audit(
            cur, user, "CREATE", "economic_activity", str(new_id),
            None, {"business_name": payload.business_name.strip(), "commune": cname}, ip_address,
        )
    for row in list_activities(user, limit=1000):
        if row["id"] == new_id:
            return row
    return {"id": new_id}


def list_fiscal_rolls(
    user: AuthUser,
    tax_year: int | None = None,
    commune: str | None = None,
    recovery_status: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    assert_fiscal_access(user)
    clauses, params = build_scope_clauses(user, "fr")
    if tax_year is not None:
        clauses.append("fr.tax_year = %s")
        params.append(tax_year)
    if commune:
        clauses.append("c.name = %s")
        params.append(commune)
    if recovery_status:
        clauses.append("fr.recovery_status = %s")
        params.append(recovery_status)
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    with get_cursor(commit=False) as cur:
        cur.execute(
            f"""
            SELECT COUNT(*) AS roles_count,
                   COALESCE(SUM(fr.assessed_amount_ar), 0) AS total_assessed_ar,
                   COALESCE(SUM(fr.paid_amount_ar), 0) AS total_paid_ar,
                   SUM(CASE WHEN fr.recovery_status = 'en_retard' THEN 1 ELSE 0 END) AS late_count,
                   SUM(CASE WHEN fr.recovery_status = 'exonere' THEN 1 ELSE 0 END) AS exempt_count
            FROM fiscal_rolls fr
            JOIN communes c ON c.id = fr.commune_id
            {where_sql}
            """,
            params,
        )
        agg = cur.fetchone()
        assessed = int(agg["total_assessed_ar"] or 0)
        paid = int(agg["total_paid_ar"] or 0)

        cur.execute(
            f"""
            SELECT fr.id, fr.house_id, fr.tax_year, fr.tax_type, fr.taxpayer_name,
                   fr.assessed_amount_ar, fr.paid_amount_ar, fr.recovery_status,
                   fr.exemption_reason, fr.receipt_ref, fr.due_date, fr.paid_at,
                   c.name AS commune_name, COALESCE(f.name, '') AS fokontany_name, fr.updated_at
            FROM fiscal_rolls fr
            JOIN communes c ON c.id = fr.commune_id
            LEFT JOIN fokontany f ON f.id = fr.fokontany_id
            {where_sql}
            ORDER BY fr.updated_at DESC, fr.id DESC
            LIMIT %s
            """,
            params + [max(1, min(int(limit), 1000))],
        )
        items = []
        for r in cur.fetchall():
            d = dict(r)
            for k in ("due_date", "paid_at", "updated_at"):
                if d.get(k) is not None and not isinstance(d[k], str):
                    d[k] = d[k].isoformat()
            items.append(d)

    return {
        "summary": {
            "roles_count": int(agg["roles_count"] or 0),
            "total_assessed_ar": assessed,
            "total_paid_ar": paid,
            "recovery_rate_pct": round(100.0 * paid / assessed, 1) if assessed > 0 else 0.0,
            "late_count": int(agg["late_count"] or 0),
            "exempt_count": int(agg["exempt_count"] or 0),
        },
        "items": items,
    }


def upsert_fiscal_roll(
    user: AuthUser, payload: FiscalRollUpsert, ip_address: str = ""
) -> dict[str, Any] | None:
    assert_fiscal_access(user)
    with get_cursor(commit=True) as cur:
        cur.execute(
            "SELECT id, district_id, commune_id, fokontany_id, owner_name FROM houses WHERE id = %s FOR UPDATE",
            (payload.house_id,),
        )
        h_row = cur.fetchone()
        if h_row is None:
            return None
        assert_can_write_scope(user, h_row["district_id"], h_row["commune_id"], h_row["fokontany_id"])

        taxpayer = payload.taxpayer_name.strip() or h_row["owner_name"] or ""
        paid_at_sql = "NOW()" if payload.recovery_status == "paye" else "NULL"

        cur.execute(
            f"""
            INSERT INTO fiscal_rolls (
                house_id, district_id, commune_id, fokontany_id, tax_year, tax_type,
                taxpayer_name, assessed_amount_ar, paid_amount_ar, recovery_status,
                exemption_reason, receipt_ref, due_date, paid_at, updated_by
            ) VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, {paid_at_sql}, %s
            )
            ON CONFLICT (house_id, tax_year, tax_type) DO UPDATE SET
                taxpayer_name = EXCLUDED.taxpayer_name,
                assessed_amount_ar = EXCLUDED.assessed_amount_ar,
                paid_amount_ar = EXCLUDED.paid_amount_ar,
                recovery_status = EXCLUDED.recovery_status,
                exemption_reason = EXCLUDED.exemption_reason,
                receipt_ref = EXCLUDED.receipt_ref,
                due_date = EXCLUDED.due_date,
                paid_at = CASE WHEN EXCLUDED.recovery_status = 'paye' THEN COALESCE(fiscal_rolls.paid_at, NOW()) ELSE NULL END,
                updated_by = EXCLUDED.updated_by,
                updated_at = NOW()
            RETURNING *
            """,
            (
                payload.house_id, h_row["district_id"], h_row["commune_id"], h_row["fokontany_id"],
                payload.tax_year, payload.tax_type, taxpayer, payload.assessed_amount_ar,
                payload.paid_amount_ar, payload.recovery_status, payload.exemption_reason.strip(),
                payload.receipt_ref.strip(), payload.due_date, user.id,
            ),
        )
        row = dict(cur.fetchone())
        house_tax = "a_jour" if payload.recovery_status == "paye" else ("exonere" if payload.recovery_status == "exonere" else "en_retard")
        cur.execute("UPDATE houses SET tax_status = %s, updated_at = NOW() WHERE id = %s", (house_tax, payload.house_id))
        write_audit(
            cur, user, "UPSERT_FISCAL", "fiscal_roll", f"{payload.house_id}:{payload.tax_year}:{payload.tax_type}",
            None, {"recovery_status": payload.recovery_status, "paid_amount_ar": payload.paid_amount_ar}, ip_address,
        )
    for k in ("due_date", "paid_at", "created_at", "updated_at"):
        if row.get(k) is not None and not isinstance(row[k], str):
            row[k] = row[k].isoformat()
    return row
