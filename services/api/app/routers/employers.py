"""Employers router — CRUD with alias support for fuzzy matching."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from supabase import Client

from app.config import get_settings
from app.routers.auth import verify_supabase_jwt
from app.routers.ledger import get_user_supabase
from packages.shared.schemas import Employer, EmployerCreate, EmployerUpdate

router = APIRouter()


@router.get("/", response_model=list[Employer])
async def list_employers(deps: tuple = Depends(get_user_supabase)):
    client, user_id = deps
    result = client.table("employers").select("*").eq("user_id", user_id).execute()
    return result.data


@router.post("/", response_model=Employer, status_code=201)
async def create_employer(body: EmployerCreate, deps: tuple = Depends(get_user_supabase)):
    client, user_id = deps
    data = body.model_dump()
    data["user_id"] = user_id
    result = client.table("employers").insert(data).execute()
    return Employer(**result.data[0])


@router.patch("/{employer_id}", response_model=Employer)
async def update_employer(
    employer_id: UUID,
    body: EmployerUpdate,
    deps: tuple = Depends(get_user_supabase),
):
    client, user_id = deps
    data = body.model_dump(exclude_none=True)
    result = (
        client.table("employers")
        .update(data)
        .eq("id", str(employer_id))
        .eq("user_id", user_id)
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Employer not found")
    return Employer(**result.data[0])


@router.delete("/{employer_id}", status_code=204)
async def delete_employer(employer_id: UUID, deps: tuple = Depends(get_user_supabase)):
    client, user_id = deps
    client.table("employers").delete().eq("id", str(employer_id)).eq("user_id", user_id).execute()
    return None
