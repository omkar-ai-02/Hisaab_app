"""
Pytest fixtures for Hisaab API tests.
Isolates tests from any host/Windows User environment variables via monkeypatch.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def clean_api_env(monkeypatch: pytest.MonkeyPatch):
    """Clear all API-related environment variables for isolated config tests."""
    from app.config import get_settings

    get_settings.cache_clear()
    for key in (
        "SUPABASE_URL",
        "SUPABASE_ANON_KEY",
        "SUPABASE_SERVICE_KEY",
        "DATABASE_URL",
        "LIVEKIT_URL",
        "LIVEKIT_API_KEY",
        "LIVEKIT_API_SECRET",
        "ELEVENLABS_API_KEY",
        "API_PORT",
        "CORS_ORIGINS",
        "LOG_LEVEL",
        "ENABLE_DOCS",
        "ENABLE_LATENCY_DASHBOARD",
        "PHONE_OTP_ENABLED",
        "DUES_NOTICE_THRESHOLD_INR",
        "DUES_AGE_DAYS_THRESHOLD",
    ):
        monkeypatch.delenv(key, raising=False)
    yield
    get_settings.cache_clear()
