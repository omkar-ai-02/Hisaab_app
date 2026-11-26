"""
Hisaab Agent Worker — Configuration
Loaded from environment (secrets via `lk agent secret set`)
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── LiveKit ──────────────────────────────────────────────────────────
    livekit_url: str = Field(..., alias="LIVEKIT_URL")
    livekit_api_key: str = Field(..., alias="LIVEKIT_API_KEY")
    livekit_api_secret: str = Field(..., alias="LIVEKIT_API_SECRET")

    # ── Supabase (anon only — service key NEVER here) ────────────────────
    supabase_url: str = Field(..., alias="SUPABASE_URL")
    supabase_anon_key: str = Field(..., alias="SUPABASE_ANON_KEY")

    # ── Sarvam (STT + TTS + optional LLM) ───────────────────────────────
    sarvam_api_key: str = Field(..., alias="SARVAM_API_KEY")
    sarvam_llm_enabled: bool = Field(False, alias="SARVAM_LLM_ENABLED")
    sarvam_llm_model: str = Field("sarvam-30b", alias="SARVAM_LLM_MODEL")

    # ── OpenRouter ───────────────────────────────────────────────────────
    openrouter_api_key: str = Field(..., alias="OPENROUTER_API_KEY")
    openrouter_fast_model: str = Field("google/gemini-3.5-flash-lite", alias="OPENROUTER_FAST_MODEL")
    openrouter_quality_model: str = Field("google/gemini-3.5-flash", alias="OPENROUTER_QUALITY_MODEL")
    openrouter_fallback_model: str = Field("deepseek/deepseek-v4.1-flash", alias="OPENROUTER_FALLBACK_MODEL")

    # ── ElevenLabs (STT/TTS fallback) ───────────────────────────────────
    elevenlabs_api_key: str = Field(..., alias="ELEVENLABS_API_KEY")

    # ── Embedding ────────────────────────────────────────────────────────
    embedding_backend: str = Field("local", alias="EMBEDDING_BACKEND")  # local | local-e5 | hosted

    # ── Budget ───────────────────────────────────────────────────────────
    daily_voice_minutes_cap: float = Field(30.0, alias="DAILY_VOICE_MINUTES_CAP")
    global_concurrent_sessions: int = Field(4, alias="GLOBAL_CONCURRENT_SESSIONS")

    # ── Feature flags ────────────────────────────────────────────────────
    dues_notice_threshold_inr: float = Field(500.0, alias="DUES_NOTICE_THRESHOLD_INR")
    dues_age_days_threshold: int = Field(30, alias="DUES_AGE_DAYS_THRESHOLD")
    enable_latency_dashboard: bool = Field(True, alias="ENABLE_LATENCY_DASHBOARD")

    # ── Logging ──────────────────────────────────────────────────────────
    log_level: str = Field("INFO", alias="LOG_LEVEL")


@lru_cache
def get_agent_settings() -> AgentSettings:
    return AgentSettings()  # type: ignore[call-arg]
