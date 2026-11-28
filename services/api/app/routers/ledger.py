"""Ledger router — CRUD, confirmed-entry audit trail, and SQL dues computation."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from supabase import Client, create_client

from app.config import get_settings
from app.routers.auth import verify_supabase_jwt
from packages.shared.schemas import (
    DuesResult,
    LedgerEntry,
    LedgerEntryCreate,
    LedgerEntryUpdate,
    LedgerEvent,
    Payment,
    PaymentCreate,
)

router = APIRouter()
settings = get_settings()


def get_user_supabase(auth_data: dict = Depends(verify_supabase_jwt)) -> tuple[Client, str]:
    """Return a Supabase client scoped to the user's JWT (RLS-enforced)."""
    jwt = auth_data["jwt"]
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    client.postgrest.auth(jwt)
    return client, str(auth_data["user"].id)


@router.get("/entries", response_model=list[LedgerEntry])
async def list_entries(
    employer_id: UUID | None = Query(None),
    status: str = Query("confirmed"),
    since: date | None = Query(None),
    until: date | None = Query(None),
    limit: int = Query(50, le=200),
    deps: tuple = Depends(get_user_supabase),
):
    client, user_id = deps
    query = (
        client.table("ledger_entries")
        .select("*")
        .eq("user_id", user_id)
        .eq("status", status)
        .order("work_date", desc=True)
        .limit(limit)
    )
    if employer_id:
        query = query.eq("employer_id", str(employer_id))
    if since:
        query = query.gte("work_date", since.isoformat())
    if until:
        query = query.lte("work_date", until.isoformat())
    result = query.execute()
    return result.data


@router.post("/entries", response_model=LedgerEntry, status_code=201)
async def create_entry(
    body: LedgerEntryCreate,
    deps: tuple = Depends(get_user_supabase),
):
    """Create a new ledger entry in 'draft' status (must be confirmed to count toward dues)."""
    client, user_id = deps
    data = body.model_dump()
    data["user_id"] = user_id
    data["employer_id"] = str(data["employer_id"])
    data["entry_type"] = body.entry_type.value
    data["work_date"] = data["work_date"].isoformat()
    data["status"] = "draft"
    result = client.table("ledger_entries").insert(data).execute()
    return LedgerEntry(**result.data[0])


@router.post("/entries/{entry_id}/confirm", response_model=LedgerEntry)
async def confirm_entry(
    entry_id: UUID,
    deps: tuple = Depends(get_user_supabase),
):
    """Confirm a draft ledger entry so it counts toward dues."""
    client, user_id = deps
    result = (
        client.table("ledger_entries")
        .update({"status": "confirmed"})
        .eq("id", str(entry_id))
        .eq("user_id", user_id)
        .eq("status", "draft")
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Draft entry not found")
    return LedgerEntry(**result.data[0])


@router.post("/drafts/{draft_id}/confirm", response_model=LedgerEntry)
async def confirm_draft_rpc(
    draft_id: UUID,
    deps: tuple = Depends(get_user_supabase),
):
    """Confirm a draft via Postgres `confirm_draft` RPC (idempotent, RLS + audit log)."""
    client, _ = deps
    try:
        res = client.rpc(
            "confirm_draft", {"p_draft_id": str(draft_id), "p_source": "tap"}
        ).execute()
    except Exception as exc:
        msg = str(exc)
        if "DRAFT_EXPIRED" in msg:
            raise HTTPException(status_code=410, detail="Draft has expired") from exc
        if "DRAFT_NOT_FOUND" in msg or "DRAFT_NOT_ACTIVE" in msg:
            raise HTTPException(status_code=404, detail="Draft entry not found") from exc
        raise
    if not res.data:
        raise HTTPException(status_code=404, detail="Draft entry not found")
    return LedgerEntry(**res.data[0])


@router.patch("/entries/{entry_id}", response_model=LedgerEntry)
async def update_entry(
    entry_id: UUID,
    body: LedgerEntryUpdate,
    deps: tuple = Depends(get_user_supabase),
):
    """Update a draft directly, or edit a confirmed entry via `correct_confirmed_entry` RPC."""
    client, user_id = deps
    existing = (
        client.table("ledger_entries")
        .select("id, status")
        .eq("id", str(entry_id))
        .eq("user_id", user_id)
        .maybe_single()
        .execute()
    )
    if not existing or not existing.data:
        raise HTTPException(status_code=404, detail="Entry not found")

    if existing.data.get("status") == "confirmed":
        rpc_params = {
            "p_entry_id": str(entry_id),
            "p_amount_earned": body.amount_earned,
            "p_hours": body.hours,
            "p_days": body.days,
            "p_work_date": body.work_date.isoformat() if body.work_date else None,
            "p_notes": body.notes,
            "p_source": "tap",
        }
        res = client.rpc("correct_confirmed_entry", rpc_params).execute()
        if not res.data:
            raise HTTPException(status_code=404, detail="Confirmed entry not found")
        return LedgerEntry(**res.data[0])

    data = body.model_dump(exclude_none=True)
    if "work_date" in data:
        data["work_date"] = data["work_date"].isoformat()
    result = (
        client.table("ledger_entries")
        .update(data)
        .eq("id", str(entry_id))
        .eq("user_id", user_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Entry not found")
    return LedgerEntry(**result.data[0])


@router.delete("/entries/{entry_id}", status_code=204)
async def delete_entry(
    entry_id: UUID,
    deps: tuple = Depends(get_user_supabase),
):
    """Soft-delete a ledger entry and record a 'deleted' audit event."""
    client, _ = deps
    try:
        res = client.rpc(
            "soft_delete_entry", {"p_entry_id": str(entry_id), "p_source": "tap"}
        ).execute()
    except Exception as exc:
        if "ENTRY_NOT_FOUND" in str(exc):
            raise HTTPException(status_code=404, detail="Entry not found") from exc
        raise
    if not res.data:
        raise HTTPException(status_code=404, detail="Entry not found")
    return None


@router.get("/entries/{entry_id}/events", response_model=list[LedgerEvent])
async def list_entry_events(
    entry_id: UUID,
    deps: tuple = Depends(get_user_supabase),
):
    """Return the immutable audit trail for a ledger entry."""
    client, user_id = deps
    res = (
        client.table("ledger_events")
        .select("*")
        .eq("ledger_entry_id", str(entry_id))
        .eq("user_id", user_id)
        .order("created_at", desc=False)
        .execute()
    )
    return res.data or []


@router.get("/dues/by-employer", response_model=list[DuesResult])
async def get_dues_by_employer(
    since: date | None = Query(None),
    deps: tuple = Depends(get_user_supabase),
):
    """Return SQL-computed dues broken down per active employer."""
    client, user_id = deps
    params: dict = {"p_user_id": user_id}
    if since:
        params["p_since"] = since.isoformat()
    result = client.rpc("compute_dues", params).execute()
    return [DuesResult(**row) for row in (result.data or [])]


@router.get("/dues", response_model=DuesResult)
async def get_dues(
    employer_id: UUID | None = Query(None),
    since: date | None = Query(None),
    deps: tuple = Depends(get_user_supabase),
):
    """
    Compute dues in SQL — NEVER delegated to LLM.
    Uses Decimal summation when aggregating across employers.
    """
    client, user_id = deps
    params: dict = {"p_user_id": user_id}
    if employer_id:
        params["p_employer_id"] = str(employer_id)
    if since:
        params["p_since"] = since.isoformat()

    result = client.rpc("compute_dues", params).execute()
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="No confirmed entries found")
    if len(rows) == 1:
        return DuesResult(**rows[0])

    total_earned = sum((Decimal(str(r["total_earned"])) for r in rows), Decimal("0"))
    total_paid = sum((Decimal(str(r["total_paid"])) for r in rows), Decimal("0"))
    total_pending = sum((Decimal(str(r["total_pending"])) for r in rows), Decimal("0"))
    oldest_dates = [r["oldest_unpaid_date"] for r in rows if r.get("oldest_unpaid_date")]
    entry_count = sum(int(r["entry_count"]) for r in rows)
    return DuesResult(
        employer_id=None,
        employer_name="All employers",
        total_earned=float(total_earned),
        total_paid=float(total_paid),
        total_pending=float(total_pending),
        oldest_unpaid_date=min(oldest_dates) if oldest_dates else None,
        entry_count=entry_count,
    )


@router.post("/payments", response_model=Payment, status_code=201)
async def record_payment(
    body: PaymentCreate,
    deps: tuple = Depends(get_user_supabase),
):
    client, user_id = deps
    data = body.model_dump()
    data["user_id"] = user_id
    data["employer_id"] = str(data["employer_id"])
    data["paid_at"] = body.paid_at.isoformat()
    if data.get("ledger_entry_id"):
        data["ledger_entry_id"] = str(data["ledger_entry_id"])
    result = client.table("payments").insert(data).execute()
    return Payment(**result.data[0])
