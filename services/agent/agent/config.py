"""
Hisaab Agent Worker — Configuration
Resolves the root .env file via Path(__file__), never cwd-relative.
Loaded from environment in production (secrets via `lk agent secret set`).
NEVER reads or requires SUPABASE_SERVICE_KEY.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

_THIS_FILE = Path(__file__).resolve()


def _candidate_env_paths() -> list[Path]:
    """Return candidate .env paths relative to this file (never cwd-relative)."""
    paths: list[Path] = []
    # Local repo layout: services/agent/agent/config.py -> <repo_root>/.env
    if len(_THIS_FILE.parents) > 3:
        paths.append(_THIS_FILE.parents[3] / ".env")
    # Docker runtime layout: /app/agent/config.py -> /app/.env
    if len(_THIS_FILE.parents) > 1:
        candidate = _THIS_FILE.parents[1] / ".env"
        if candidate not in paths:
            paths.append(candidate)
    return paths


ENV_SEARCH_PATHS: list[Path] = _candidate_env_paths()


class AgentSettingsError(RuntimeError):
    """Raised when required agent configuration variables are missing or invalid."""


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── LiveKit ──────────────────────────────────────────────────────────
    livekit_url: str = Field(..., alias="LIVEKIT_URL")
    livekit_api_key: str = Field(..., alias="LIVEKIT_API_KEY")
    livekit_api_secret: str = Field(..., alias="LIVEKIT_API_SECRET")

    # ── Supabase (anon only — SUPABASE_SERVICE_KEY must NEVER exist here) ─
    supabase_url: str = Field(..., alias="SUPABASE_URL")
    supabase_anon_key: str = Field(..., alias="SUPABASE_ANON_KEY")

    # ── Sarvam (STT + TTS + optional LLM) ───────────────────────────────
    sarvam_api_key: str = Field(..., alias="SARVAM_API_KEY")
    sarvam_llm_enabled: bool = Field(False, alias="SARVAM_LLM_ENABLED")
    sarvam_llm_model: str = Field("sarvam-30b", alias="SARVAM_LLM_MODEL")

    # ── OpenRouter ───────────────────────────────────────────────────────
    openrouter_api_key: str = Field(..., alias="OPENROUTER_API_KEY")
    openrouter_fast_model: str = Field(
        "google/gemini-3.5-flash-lite", alias="OPENROUTER_FAST_MODEL"
    )
    openrouter_quality_model: str = Field(
        "google/gemini-3.5-flash", alias="OPENROUTER_QUALITY_MODEL"
    )
    openrouter_fallback_model: str = Field(
        "deepseek/deepseek-v4.1-flash", alias="OPENROUTER_FALLBACK_MODEL"
    )

    # ── ElevenLabs (optional STT/TTS fallback) ──────────────────────────
    elevenlabs_api_key: str | None = Field(None, alias="ELEVENLABS_API_KEY")

    # ── Embedding ────────────────────────────────────────────────────────
    embedding_backend: str = Field("local", alias="EMBEDDING_BACKEND")

    # ── Budget ───────────────────────────────────────────────────────────
    daily_voice_minutes_cap: float = Field(30.0, alias="DAILY_VOICE_MINUTES_CAP")
    global_concurrent_sessions: int = Field(4, alias="GLOBAL_CONCURRENT_SESSIONS")

    # ── Feature flags ────────────────────────────────────────────────────
    dues_notice_threshold_inr: float = Field(500.0, alias="DUES_NOTICE_THRESHOLD_INR")
    dues_age_days_threshold: int = Field(30, alias="DUES_AGE_DAYS_THRESHOLD")
    enable_latency_dashboard: bool = Field(True, alias="ENABLE_LATENCY_DASHBOARD")

    # ── Logging ──────────────────────────────────────────────────────────
    log_level: str = Field("INFO", alias="LOG_LEVEL")


def _format_validation_error(
    exc: ValidationError,
    searched_paths: list[Path],
) -> str:
    """Format a single readable message listing missing var NAMES (never values)."""
    missing_lines: list[str] = []
    for err in exc.errors():
        loc = err.get("loc", ())
        field_name = str(loc[0]) if loc else "UNKNOWN"
        field_info = AgentSettings.model_fields.get(field_name)
        env_name = (
            field_info.alias
            if field_info and field_info.alias
            else field_name.upper()
        )
        err_type = err.get("type", "invalid")
        reason = "missing" if err_type == "missing" else err.get("msg", "invalid")
        missing_lines.append(f"  - {env_name} ({reason})")

    searched_lines = [
        f"  - {p} ({'found' if p.is_file() else 'not found'})"
        for p in searched_paths
    ]
    return (
        "Hisaab Agent configuration error — missing or invalid environment variables:\n"
        + "\n".join(missing_lines)
        + "\nSearched .env path(s):\n"
        + "\n".join(searched_lines)
        + "\nSet these variables in your environment (or `lk agent secret set`) or root .env."
    )


def load_agent_settings(env_file: Path | str | None = None) -> AgentSettings:
    """Load agent settings from environment and explicit or repo-root .env."""
    if env_file is not None:
        searched = [Path(env_file).resolve()]
        existing = [str(p) for p in searched if p.is_file()]
    else:
        searched = ENV_SEARCH_PATHS
        existing = [str(p) for p in searched if p.is_file()]

    try:
        return AgentSettings(_env_file=existing if existing else None)
    except ValidationError as exc:
        raise AgentSettingsError(_format_validation_error(exc, searched)) from exc


@lru_cache
def get_agent_settings() -> AgentSettings:
    return load_agent_settings()
