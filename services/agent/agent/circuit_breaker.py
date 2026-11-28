"""
Simple in-process circuit breaker for LLM providers.

Tracks per-provider failure timestamps. If a provider fails within the
cooldown window, it is "open" (skipped). After the window, it is "half-open"
and will be attempted again.

Thread-safe (no asyncio required) using a plain dict + lock.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator

logger = logging.getLogger("hisaab.agent.circuit_breaker")

_lock = threading.Lock()
# provider_id -> unix timestamp of last failure (0 = no failure)
_last_failure: dict[str, float] = {}


def record_failure(provider_id: str) -> None:
    """Record that a provider just failed. Opens its circuit."""
    with _lock:
        _last_failure[provider_id] = time.time()
    logger.warning("circuit_breaker | provider=%s OPEN", provider_id)


def record_success(provider_id: str) -> None:
    """Record that a provider succeeded. Closes its circuit."""
    with _lock:
        if _last_failure.get(provider_id, 0) > 0:
            _last_failure[provider_id] = 0
            logger.info("circuit_breaker | provider=%s CLOSED", provider_id)


def is_open(provider_id: str, cooldown_sec: float) -> bool:
    """Return True if the provider's circuit is open (should be skipped)."""
    with _lock:
        last = _last_failure.get(provider_id, 0)
    if last == 0:
        return False
    elapsed = time.time() - last
    if elapsed < cooldown_sec:
        logger.debug(
            "circuit_breaker | provider=%s OPEN remaining=%.1fs",
            provider_id,
            cooldown_sec - elapsed,
        )
        return True
    # Half-open: allow one probe
    return False


def filter_available(
    providers: list[tuple[str, object]],
    cooldown_sec: float,
) -> Iterator[tuple[str, object]]:
    """
    Yield (provider_id, provider) for each provider whose circuit is closed.

    Args:
        providers: Ordered list of (provider_id, provider_object).
        cooldown_sec: Circuit open duration in seconds.
    """
    for pid, pobj in providers:
        if not is_open(pid, cooldown_sec):
            yield pid, pobj


def reset_all() -> None:
    """Reset all breakers. Used in tests only."""
    with _lock:
        _last_failure.clear()
