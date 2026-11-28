"""
Token Service — mint LiveKit tokens with 15-minute TTL, explicit agent dispatch,
daily budget check, single-active-session guard, and concurrent-capacity guard.
Used by /api/auth/livekit-token.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta

from livekit.api import (
    AccessToken,
    DeleteRoomRequest,
    ListRoomsRequest,
    LiveKitAPI,
    RoomAgentDispatch,
    RoomConfiguration,
    VideoGrants,
)
from supabase import Client, create_client

from app.config import get_settings

logger = logging.getLogger("hisaab.api.token")

# Agent name must match WorkerOptions / server registration in services/agent
AGENT_NAME = "hisaab"
# Short TTL: token only needs to cover initial WebRTC room connection
TOKEN_TTL_MINUTES = 15
# Close empty LiveKit rooms quickly so idle/navigated-away rooms do not waste minutes
ROOM_EMPTY_TIMEOUT_SECONDS = 20


class VoiceSessionGuardError(Exception):
    """Raised when pre-mint checks fail with a localized-friendly error code."""

    def __init__(self, status_code: int, error_code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.error_code = error_code
        self.detail = detail


def build_session_room_name(user_id: str, now: int | None = None) -> str:
    """Create a unique per-session room name: hisaab-<user-short-id>-<unix-ts>."""
    ts = int(time.time()) if now is None else now
    return f"hisaab-{user_id[:8]}-{ts}"


def _get_user_supabase(supabase_jwt: str) -> Client:
    """Create a user-scoped Supabase client (RLS-enforced via user JWT)."""
    settings = get_settings()
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    client.postgrest.auth(supabase_jwt)
    return client


async def check_daily_voice_budget(user_id: str, supabase_jwt: str) -> float:
    """
    Verify user has remaining daily voice minutes before minting a token.
    Returns remaining minutes. Raises VoiceSessionGuardError('DAILY_LIMIT') if exhausted.
    """
    settings = get_settings()
    cap = settings.daily_voice_minutes_cap

    def _query() -> dict | None:
        client = _get_user_supabase(supabase_jwt)
        res = (
            client.table("profiles")
            .select("daily_voice_minutes_used, daily_voice_reset_at")
            .eq("id", user_id)
            .maybe_single()
            .execute()
        )
        return res.data if res else None

    try:
        row = await asyncio.to_thread(_query)
    except Exception as exc:
        logger.warning("Daily budget pre-check failed (%s); allowing session", type(exc).__name__)
        return cap

    if not row:
        return cap

    used = float(row.get("daily_voice_minutes_used") or 0.0)
    reset_at_str = row.get("daily_voice_reset_at")
    if reset_at_str:
        try:
            reset_at = datetime.fromisoformat(reset_at_str.replace("Z", "+00:00"))
            now = datetime.now(UTC)
            if reset_at.date() < now.date() or (now - reset_at).total_seconds() >= 86400:
                used = 0.0
        except ValueError:
            pass

    remaining = max(0.0, cap - used)
    if remaining <= 0.0:
        raise VoiceSessionGuardError(
            status_code=429,
            error_code="DAILY_LIMIT",
            detail=(
                f"Daily voice limit of {cap:.0f} minutes reached. " "Please try again tomorrow."
            ),
        )
    return remaining


async def list_active_livekit_rooms() -> list:
    """List current rooms from LiveKit Cloud within a tight 5s timeout."""
    settings = get_settings()
    lkapi = LiveKitAPI(
        url=settings.livekit_url,
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret,
    )
    try:
        resp = await asyncio.wait_for(
            lkapi.room.list_rooms(ListRoomsRequest()),
            timeout=5.0,
        )
        return list(resp.rooms)
    finally:
        await lkapi.aclose()


async def check_active_session_and_capacity(user_id: str) -> None:
    """
    Ensure:
      1. If the same user already has a room (active or stale), delete it so
         latest session wins cleanly (takeover instead of ALREADY_ACTIVE 409).
      2. Stale/empty rooms (`num_participants == 0`) are ignored for capacity.
      3. Global concurrent active session limit is still enforced (`SERVICE_BUSY`, 503).
    """
    settings = get_settings()
    user_prefix = f"hisaab-{user_id[:8]}-"

    lkapi = LiveKitAPI(
        url=settings.livekit_url,
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret,
    )
    try:
        try:
            resp = await asyncio.wait_for(
                lkapi.room.list_rooms(ListRoomsRequest()),
                timeout=5.0,
            )
            rooms = list(resp.rooms)
        except Exception as exc:
            msg = str(exc).lower()
            if any(tok in msg for tok in ("429", "503", "limit", "capacity", "concurrent", "busy")):
                raise VoiceSessionGuardError(
                    status_code=503,
                    error_code="SERVICE_BUSY",
                    detail="Voice servers are busy right now. Please try again in a moment.",
                ) from exc
            logger.warning("LiveKit room list check skipped (%s)", type(exc).__name__)
            return

        remaining_active = []
        for room in rooms:
            rname = getattr(room, "name", "")
            npart = getattr(room, "num_participants", 0)
            if rname.startswith(user_prefix):
                try:
                    await asyncio.wait_for(
                        lkapi.room.delete_room(DeleteRoomRequest(room=rname)),
                        timeout=3.0,
                    )
                    logger.info("Replaced previous user room during takeover")
                except Exception as exc:
                    logger.warning("Failed deleting old user room (%s)", type(exc).__name__)
                continue
            if npart > 0:
                remaining_active.append(room)

        if len(remaining_active) >= settings.global_concurrent_sessions:
            raise VoiceSessionGuardError(
                status_code=503,
                error_code="SERVICE_BUSY",
                detail=(
                    f"All {settings.global_concurrent_sessions} voice slots are currently busy. "
                    "Please try again shortly."
                ),
            )
    finally:
        await lkapi.aclose()


def mint_livekit_token(
    user_id: str,
    user_email: str | None,
    supabase_jwt: str,
    room_name: str | None = None,
    language: str = "hi",
    greet: bool = True,
) -> tuple[str, str]:
    """
    Mint a short-lived (15 min) LiveKit JWT with explicit agent dispatch (`agent_name="hisaab"`),
    short empty_timeout (20s), and initial `greet` participant attribute.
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
        .with_attributes({"greet": "true" if greet else "false"})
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
                empty_timeout=ROOM_EMPTY_TIMEOUT_SECONDS,
                agents=[RoomAgentDispatch(agent_name=AGENT_NAME)],
            )
        )
        .with_ttl(timedelta(minutes=TOKEN_TTL_MINUTES))
        .to_jwt()
    )

    return token, resolved_room
