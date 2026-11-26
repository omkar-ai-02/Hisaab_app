"""
Token Service — mint LiveKit tokens embedding Supabase JWT in participant metadata.
Used by the /api/auth/livekit-token endpoint.
"""

from __future__ import annotations

import json
import time
from datetime import timedelta

from livekit.api import AccessToken, VideoGrants

from app.config import get_settings

settings = get_settings()


def mint_livekit_token(
    user_id: str,
    user_email: str | None,
    supabase_jwt: str,
    room_name: str | None = None,
) -> tuple[str, str]:
    """
    Mint a LiveKit JWT.
    Embeds the user's Supabase JWT in participant metadata so the agent
    can build a user-scoped Supabase client (RLS enforced, no service key).

    Returns: (livekit_token, room_name)
    """
    resolved_room = room_name or f"hisaab-{user_id}"

    metadata = json.dumps({
        "supabase_jwt": supabase_jwt,
        "user_id": user_id,
        "issued_at": int(time.time()),
    })

    token = (
        AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(user_id)
        .with_name(user_email or user_id)
        .with_metadata(metadata)
        .with_grants(
            VideoGrants(
                room_join=True,
                room=resolved_room,
                can_publish=True,
                can_subscribe=True,
            )
        )
        .with_ttl(timedelta(hours=4))
        .to_jwt()
    )

    return token, resolved_room
