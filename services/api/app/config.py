"""
Hisaab FastAPI — Configuration
All values loaded from environment via pydantic-settings.
Never hardcode secrets here.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── FastAPI ──────────────────────────────────────────────────────────
    api_port: int = Field(8000, alias="API_PORT")
    secret_key: str = Field(..., alias="SECRET_KEY")
    cors_origins: str = Field("http://localhost:3000", alias="CORS_ORIGINS")
    log_level: str = Field("INFO", alias="LOG_LEVEL")
    enable_latency_dashboard: bool = Field(True, alias="ENABLE_LATENCY_DASHBOARD")

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",")]

    # ── Supabase ─────────────────────────────────────────────────────────
    supabase_url: str = Field(..., alias="SUPABASE_URL")
    supabase_anon_key: str = Field(..., alias="SUPABASE_ANON_KEY")
    supabase_service_key: str = Field(..., alias="SUPABASE_SERVICE_KEY")
    database_url: str = Field(..., alias="DATABASE_URL")

    # ── LiveKit (for token minting) ──────────────────────────────────────
    livekit_url: str = Field(..., alias="LIVEKIT_URL")
    livekit_api_key: str = Field(..., alias="LIVEKIT_API_KEY")
    livekit_api_secret: str = Field(..., alias="LIVEKIT_API_SECRET")

    # ── ElevenLabs ───────────────────────────────────────────────────────
    elevenlabs_api_key: str = Field(..., alias="ELEVENLABS_API_KEY")

    # ── Feature flags ────────────────────────────────────────────────────
    phone_otp_enabled: bool = Field(False, alias="PHONE_OTP_ENABLED")
    dues_notice_threshold_inr: float = Field(500.0, alias="DUES_NOTICE_THRESHOLD_INR")
    dues_age_days_threshold: int = Field(30, alias="DUES_AGE_DAYS_THRESHOLD")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
