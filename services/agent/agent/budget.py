"""
Budget Guard — per-user daily voice-minute cap + global session cap.
Protects LiveKit Cloud free tier (1,000 session-min/month, 5 concurrent sessions).
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from agent.config import get_agent_settings
from agent.jwt_client import UserContext

logger = logging.getLogger("hisaab.agent.budget")
settings = get_agent_settings()

# Simple in-process global session counter (single worker process assumption)
_active_sessions: int = 0


class BudgetExceededError(Exception):
    pass


async def check_budget(ctx: UserContext) -> None:
    """
    Raises BudgetExceededError if:
    - User has exceeded their daily voice-minute cap, or
    - Global concurrent session limit would be exceeded.
    Call at session start.
    """
    global _active_sessions

    # Check global cap
    if _active_sessions >= settings.global_concurrent_sessions:
        raise BudgetExceededError(
            f"Sabhi {settings.global_concurrent_sessions} sessions busy hain. "
            "Thodi der baad try karein. / "
            f"All {settings.global_concurrent_sessions} voice sessions are busy. "
            "Please try again shortly."
        )

    # Check per-user daily cap via Supabase
    client = await ctx.get_client()
    result = await client.table("profiles").select(
        "daily_voice_minutes_used, daily_voice_reset_at"
    ).eq("id", ctx.user_id).single().execute()

    if result.data:
        used = float(result.data.get("daily_voice_minutes_used") or 0)
        reset_at_str = result.data.get("daily_voice_reset_at")
        reset_at = datetime.fromisoformat(reset_at_str) if reset_at_str else None

        # Reset counter if it's a new day
        now = datetime.now(timezone.utc)
        if reset_at and (now - reset_at).days >= 1:
            await client.table("profiles").update({
                "daily_voice_minutes_used": 0,
                "daily_voice_reset_at": now.isoformat(),
            }).eq("id", ctx.user_id).execute()
            used = 0

        if used >= settings.daily_voice_minutes_cap:
            raise BudgetExceededError(
                f"Aaj ka {settings.daily_voice_minutes_cap}-minute voice limit poora ho gaya. "
                "Kal phir aayein. / "
                f"Daily voice limit of {settings.daily_voice_minutes_cap} minutes reached. "
                "Please try again tomorrow."
            )


def increment_sessions() -> None:
    global _active_sessions
    _active_sessions += 1
    logger.info("Active sessions: %d/%d", _active_sessions, settings.global_concurrent_sessions)


def decrement_sessions() -> None:
    global _active_sessions
    _active_sessions = max(0, _active_sessions - 1)
    logger.info("Active sessions: %d/%d", _active_sessions, settings.global_concurrent_sessions)


async def consume_minutes(ctx: UserContext, minutes: float) -> None:
    """Update the user's voice-minute usage in Supabase."""
    client = await ctx.get_client()
    await client.rpc("increment_voice_minutes", {
        "p_user_id": ctx.user_id,
        "p_minutes": minutes,
    }).execute()
