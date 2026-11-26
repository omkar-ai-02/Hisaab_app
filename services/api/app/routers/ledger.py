"""Ledger router — CRUD for ledger_entries and payments, dues computation."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from supabase import Client, create_client

from app.config import get_settings
from app.routers.auth import verify_supabase_jwt
from packages.shared.schemas import (
    DuesResult, LedgerEntry, LedgerEntryCreate, LedgerEntryUpdate, Payment, PaymentCreate,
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
    limit: int = Query(50, le=200),
    deps: tuple = Depends(get_user_supabase),
):
    client, user_id = deps
    query = client.table("ledger_entries").select("*").eq("user_id", user_id).eq("status", status).limit(limit)
    if employer_id:
        query = query.eq("employer_id", str(employer_id))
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


@router.patch("/entries/{entry_id}", response_model=LedgerEntry)
async def update_entry(
    entry_id: UUID,
    body: LedgerEntryUpdate,
    deps: tuple = Depends(get_user_supabase),
):
    client, user_id = deps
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
    """Soft-delete a ledger entry by setting status='deleted'."""
    client, user_id = deps
    result = (
        client.table("ledger_entries")
        .update({"status": "deleted"})
        .eq("id", str(entry_id))
        .eq("user_id", user_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Entry not found")
    return None


@router.get("/dues", response_model=DuesResult)
async def get_dues(
    employer_id: UUID | None = Query(None),
    since: date | None = Query(None),
    deps: tuple = Depends(get_user_supabase),
):
    """
    Compute dues in SQL — NEVER delegated to LLM.
    Uses the confirmed_entries view which excludes drafts.
    """
    client, user_id = deps
    # Call a Postgres RPC that computes dues server-side
    params: dict = {"p_user_id": user_id}
    if employer_id:
        params["p_employer_id"] = str(employer_id)
    if since:
        params["p_since"] = since.isoformat()

    result = client.rpc("compute_dues", params).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="No confirmed entries found")
    return DuesResult(**result.data[0])


@router.post("/payments", response_model=Payment, status_code=201)
async def record_payment(
    body: PaymentCreate,
    deps: tuple = Depends(get_user_supabase),
):
    client, user_id = deps
    data = body.model_dump()
    data["user_id"] = user_id
    data["employer_id"] = str(data["employer_id"])
    if data.get("ledger_entry_id"):
        data["ledger_entry_id"] = str(data["ledger_entry_id"])
    result = client.table("payments").insert(data).execute()
    return Payment(**result.data[0])
