"""Auth router — Google OAuth + Email login; mints LiveKit tokens."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Header
from livekit.api import AccessToken, VideoGrants
from pydantic import BaseModel
from supabase import create_client, Client

from app.config import get_settings

router = APIRouter()
settings = get_settings()


def get_supabase_admin() -> Client:
    return create_client(settings.supabase_url, settings.supabase_service_key)


def verify_supabase_jwt(authorization: str = Header(...)) -> dict:
    """Verify the Supabase JWT and return the user payload."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid authorization header")
    token = authorization.removeprefix("Bearer ")
    try:
        supabase = create_client(settings.supabase_url, settings.supabase_anon_key)
        user = supabase.auth.get_user(token)
        if not user or not user.user:
            raise HTTPException(status_code=401, detail="Invalid token")
        return {"user": user.user, "jwt": token}
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Token verification failed: {e}")


class LiveKitTokenRequest(BaseModel):
    room_name: str | None = None


class LiveKitTokenResponse(BaseModel):
    token: str
    room_name: str
    livekit_url: str


@router.post("/livekit-token", response_model=LiveKitTokenResponse)
async def mint_livekit_token(
    body: LiveKitTokenRequest,
    auth_data: dict = Depends(verify_supabase_jwt),
):
    """
    Mint a LiveKit token that embeds the user's Supabase JWT in participant metadata.
    The agent reads this JWT and builds a user-scoped Supabase client (RLS-enforced).
    The service key is NEVER sent to the agent.
    """
    user = auth_data["user"]
    supabase_jwt = auth_data["jwt"]
    user_id = str(user.id)

    # Deterministic room name: one room per user (or use provided)
    room_name = body.room_name or f"hisaab-{user_id}"

    # Participant metadata carries the Supabase JWT for the agent
    metadata = json.dumps({
        "supabase_jwt": supabase_jwt,
        "user_id": user_id,
        "issued_at": int(time.time()),
    })

    token = (
        AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(user_id)
        .with_name(user.email or user_id)
        .with_metadata(metadata)
        .with_grants(
            VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
            )
        )
        .with_ttl(timedelta(hours=4))
        .to_jwt()
    )

    return LiveKitTokenResponse(
        token=token,
        room_name=room_name,
        livekit_url=settings.livekit_url,
    )


@router.delete("/account", status_code=204)
async def delete_account(auth_data: dict = Depends(verify_supabase_jwt)):
    """GDPR/privacy: delete all user data and auth account."""
    user = auth_data["user"]
    supabase = get_supabase_admin()
    # Delete user data (RLS doesn't apply with service key)
    user_id = str(user.id)
    for table in ["conversations", "documents", "reminders", "payments",
                  "ledger_entries", "employers", "profiles"]:
        supabase.table(table).delete().eq("user_id", user_id).execute()
    # Delete auth user
    supabase.auth.admin.delete_user(user_id)
    return None
