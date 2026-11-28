"""
Budget Guard — per-user daily voice-minute cap + global session cap.
Protects LiveKit Cloud free tier (1,000 session-min/month, 5 concurrent sessions).
In `console` mode (`ctx.is_console=True`), all Supabase reads/writes are skipped.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from agent.config import get_agent_settings
from agent.jwt_client import UserContext

logger = logging.getLogger("hisaab.agent.budget")

# Simple in-process global session counter
_active_sessions: int = 0


class BudgetExceededError(Exception):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def active_session_count() -> int:
    return _active_sessions


def reset_active_sessions() -> None:
    """Test helper to reset active session counter cleanly."""
    global _active_sessions
    _active_sessions = 0


async def check_budget(ctx: UserContext) -> float:
    """
    Check global concurrent-session cap and per-user daily voice-minute cap.
    Returns remaining daily voice minutes.
    In console mode, skips Supabase and returns the configured cap.
    Raises BudgetExceededError if exceeded.
    """
    settings = get_agent_settings()

    if _active_sessions >= settings.global_concurrent_sessions:
        raise BudgetExceededError(
            "SERVICE_BUSY",
            f"Sabhi {settings.global_concurrent_sessions} sessions abhi vyast hain. "
            "Kripya thodi der baad dobara koshish karein.",
        )

    effective_cap = (
        settings.demo_voice_minutes_cap if settings.demo_mode else settings.daily_voice_minutes_cap
    )

    if ctx.is_console:
        return effective_cap

    client = await ctx.get_client()
    result = (
        await client.table("profiles")
        .select("daily_voice_minutes_used, daily_voice_reset_at")
        .eq("id", ctx.user_id)
        .maybe_single()
        .execute()
    )

    used = 0.0
    if result and result.data:
        used = float(result.data.get("daily_voice_minutes_used") or 0.0)
        reset_at_str = result.data.get("daily_voice_reset_at")
        if reset_at_str:
            reset_at = datetime.fromisoformat(reset_at_str.replace("Z", "+00:00"))
            now = datetime.now(UTC)
            if reset_at.date() < now.date() or (now - reset_at).total_seconds() >= 86400:
                await (
                    client.table("profiles")
                    .update(
                        {
                            "daily_voice_minutes_used": 0,
                            "daily_voice_reset_at": now.isoformat(),
                        }
                    )
                    .eq("id", ctx.user_id)
                    .execute()
                )
                used = 0.0

    remaining = max(0.0, effective_cap - used)
    if remaining <= 0.0:
        cap_str = f"{effective_cap:.0f}"
        raise BudgetExceededError(
            "DAILY_LIMIT",
            f"Aaj ka {cap_str} minute ka voice limit poora ho gaya hai. Kripya kal phir aayein.",
        )
    return remaining


def increment_sessions() -> None:
    global _active_sessions
    _active_sessions += 1
    settings = get_agent_settings()
    logger.info("Active sessions: %d/%d", _active_sessions, settings.global_concurrent_sessions)


def decrement_sessions() -> None:
    global _active_sessions
    _active_sessions = max(0, _active_sessions - 1)
    settings = get_agent_settings()
    logger.info("Active sessions: %d/%d", _active_sessions, settings.global_concurrent_sessions)


async def consume_minutes(ctx: UserContext, minutes: float) -> None:
    """Persist consumed voice minutes via increment_voice_minutes RPC (skipped in console)."""
    if ctx.is_console or minutes <= 0:
        return
    client = await ctx.get_client()
    await client.rpc(
        "increment_voice_minutes",
        {
            "p_user_id": ctx.user_id,
            "p_minutes": round(minutes, 2),
        },
    ).execute()
