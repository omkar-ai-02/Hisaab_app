"""
Auth router — Google OAuth + Email login; verifies Supabase JWT via JWKS; mints LiveKit tokens.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import timedelta
from functools import lru_cache
from types import SimpleNamespace

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException
from jwt import PyJWKClient
from livekit.api import AccessToken, VideoGrants
from pydantic import BaseModel
from supabase import Client, create_client

from app.config import get_settings

logger = logging.getLogger("hisaab.api.auth")
router = APIRouter()
settings = get_settings()


@lru_cache(maxsize=1)
def _get_jwks_client() -> PyJWKClient:
    jwks_url = f"{settings.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
    return PyJWKClient(jwks_url, cache_keys=True)


def get_supabase_admin() -> Client:
    return create_client(settings.supabase_url, settings.supabase_service_key)


def verify_supabase_jwt(authorization: str = Header(...)) -> dict:
    """
    Verify the Supabase JWT using the project's JWKS endpoint (ES256/RS256),
    falling back to `supabase.auth.get_user(token)` if JWKS key lookup is unavailable.
    """
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid authorization header")
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing bearer token")

    # 1. Preferred stateless verification via Supabase JWKS (asymmetric ES256/RS256)
    try:
        unverified_header = jwt.get_unverified_header(token)
        alg = unverified_header.get("alg", "")
        if alg in ("ES256", "RS256", "EdDSA") and unverified_header.get("kid"):
            signing_key = _get_jwks_client().get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["ES256", "RS256", "EdDSA"],
                audience="authenticated",
                issuer=f"{settings.supabase_url.rstrip('/')}/auth/v1",
            )
            user = SimpleNamespace(
                id=payload["sub"],
                email=payload.get("email"),
                role=payload.get("role"),
            )
            return {"user": user, "jwt": token}
    except jwt.ExpiredSignatureError as e:
        raise HTTPException(status_code=401, detail="Token expired") from e
    except jwt.InvalidTokenError as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}") from e
    except Exception as e:
        # e.g., JWKS fetch transient error — fall back to Auth server check
        logger.debug("JWKS check skipped/fell back to get_user: %s", type(e).__name__)

    # 2. Fallback: verify via Supabase Auth server (handles HS256 / session check)
    try:
        supabase = create_client(settings.supabase_url, settings.supabase_anon_key)
        user_resp = supabase.auth.get_user(token)
        if not user_resp or not user_resp.user:
            raise HTTPException(status_code=401, detail="Invalid token")
        return {"user": user_resp.user, "jwt": token}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=401, detail="Token verification failed") from e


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

    room_name = body.room_name or f"hisaab-{user_id}"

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
    user_id = str(user.id)
    for table in ["conversations", "documents", "reminders", "payments",
                  "ledger_entries", "employers"]:
        supabase.table(table).delete().eq("user_id", user_id).execute()
    supabase.table("profiles").delete().eq("id", user_id).execute()
    supabase.auth.admin.delete_user(user_id)
    return None
