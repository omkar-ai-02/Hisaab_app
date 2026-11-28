"""
Auth router — Google OAuth + Email login; verifies Supabase JWT via JWKS; mints LiveKit tokens.
"""

import logging
from functools import lru_cache
from types import SimpleNamespace

import jwt
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
from jwt import PyJWKClient
from pydantic import BaseModel, Field
from supabase import Client, create_client

from app.config import get_settings
from app.middleware.rate_limit import limiter, user_or_ip_key
from app.services.token_service import (
    check_active_session_and_capacity,
    check_daily_voice_budget,
)
from app.services.token_service import (
    mint_livekit_token as _mint_token,
)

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
    language: str = Field(default="hi", pattern="^(hi|mr|en|hi-mix|hinglish)$")
    greet: bool = True


class LiveKitTokenResponse(BaseModel):
    token: str
    room_name: str
    livekit_url: str


@router.post("/livekit-token", response_model=LiveKitTokenResponse)
@limiter.limit(settings.livekit_token_rate_limit, key_func=user_or_ip_key)
async def mint_livekit_token(
    request: Request,
    body: LiveKitTokenRequest = Body(default_factory=LiveKitTokenRequest),
    auth_data: dict = Depends(verify_supabase_jwt),
):
    """
    Mint a short-lived (15 min) LiveKit token that embeds the user's Supabase JWT
    in participant metadata and configures explicit agent dispatch (`agent_name="hisaab"`).
    Verifies remaining daily voice minutes, no duplicate active session, and
    global concurrent-session capacity before minting.
    The service key is NEVER sent to the agent.
    """
    user = auth_data["user"]
    supabase_jwt = auth_data["jwt"]
    user_id = str(user.id)

    await check_daily_voice_budget(user_id, supabase_jwt)
    await check_active_session_and_capacity(user_id)

    token, room_name = _mint_token(
        user_id=user_id,
        user_email=user.email,
        supabase_jwt=supabase_jwt,
        room_name=body.room_name,
        language=body.language,
        greet=body.greet,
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
    for table in [
        "ledger_events",
        "latency_metrics",
        "conversations",
        "documents",
        "reminders",
        "payments",
        "ledger_entries",
        "employers",
    ]:
        supabase.table(table).delete().eq("user_id", user_id).execute()
    supabase.table("profiles").delete().eq("id", user_id).execute()
    supabase.auth.admin.delete_user(user_id)
    return None


class UserSettingsPatch(BaseModel):
    transcript_consent: bool | None = None
    language: str | None = Field(default=None, pattern="^(hi|mr|en|hi-mix)$")


@router.get("/settings")
async def get_user_settings(auth_data: dict = Depends(verify_supabase_jwt)):
    """Read profile privacy/language settings under user JWT."""
    user = auth_data["user"]
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    client.postgrest.auth(auth_data["jwt"])
    res = (
        client.table("profiles")
        .select("id, name, language, transcript_consent")
        .eq("id", str(user.id))
        .maybe_single()
        .execute()
    )
    return res.data or {"id": str(user.id), "language": "hi", "transcript_consent": False}


@router.patch("/settings")
async def update_user_settings(
    body: UserSettingsPatch,
    auth_data: dict = Depends(verify_supabase_jwt),
):
    """Update transcript_consent or language under user JWT."""
    user = auth_data["user"]
    payload = body.model_dump(exclude_none=True)
    if not payload:
        return await get_user_settings(auth_data)
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    client.postgrest.auth(auth_data["jwt"])
    res = client.table("profiles").update(payload).eq("id", str(user.id)).execute()
    return (res.data or [payload])[0]
