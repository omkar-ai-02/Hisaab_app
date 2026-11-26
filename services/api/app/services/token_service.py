"""
Token Service — mint LiveKit tokens embedding Supabase JWT in participant metadata
and explicit agent dispatch (agent_name="hisaab") via RoomConfiguration.
Used by the /api/auth/livekit-token endpoint.
"""

from __future__ import annotations

import json
import time
from datetime import timedelta

from livekit.api import (
    AccessToken,
    RoomAgentDispatch,
    RoomConfiguration,
    VideoGrants,
)

from app.config import get_settings

# Agent name must match WorkerOptions / @rtc_session(agent_name=...) in services/agent
AGENT_NAME = "hisaab"
# Short TTL: tokens are single-session; frontend fetches a fresh token per session
TOKEN_TTL_HOURS = 2


def build_session_room_name(user_id: str, now: int | None = None) -> str:
    """Create a unique per-session room name: hisaab-<user-short-id>-<unix-ts>."""
    ts = int(time.time()) if now is None else now
    return f"hisaab-{user_id[:8]}-{ts}"


def mint_livekit_token(
    user_id: str,
    user_email: str | None,
    supabase_jwt: str,
    room_name: str | None = None,
    language: str = "hi",
) -> tuple[str, str]:
    """
    Mint a LiveKit JWT with explicit agent dispatch (`agent_name="hisaab"`).
    Embeds only non-sensitive hints (language, display_name, user_id, issued_at)
    plus the user's Supabase access token in participant metadata so the agent
    can build a user-scoped Supabase client (RLS enforced, no service key).

    NEVER log the returned token or participant metadata.

    Returns: (livekit_token, room_name)
    """
    settings = get_settings()
    now = int(time.time())
    resolved_room = room_name or build_session_room_name(user_id, now=now)
    display_name = user_email or user_id

    metadata = json.dumps(
        {
            "supabase_access_token": supabase_jwt,
            "user_id": user_id,
            "language": language,
            "display_name": display_name,
            "issued_at": now,
        }
    )

    token = (
        AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(user_id)
        .with_name(display_name)
        .with_metadata(metadata)
        .with_grants(
            VideoGrants(
                room_join=True,
                room=resolved_room,
                can_publish=True,
                can_subscribe=True,
            )
        )
        .with_room_config(
            RoomConfiguration(
                agents=[RoomAgentDispatch(agent_name=AGENT_NAME)],
            )
        )
        .with_ttl(timedelta(hours=TOKEN_TTL_HOURS))
        .to_jwt()
    )

    return token, resolved_room
