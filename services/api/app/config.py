"""
Hisaab FastAPI — Configuration
Resolves the root .env file via Path(__file__), never cwd-relative.
Real environment variables always take precedence over .env (Render / Docker).
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("hisaab.api.config")

_THIS_FILE = Path(__file__).resolve()


def _candidate_env_paths() -> list[Path]:
    """Return candidate .env paths relative to this file (never cwd-relative)."""
    paths: list[Path] = []
    # Local repo layout: services/api/app/config.py -> <repo_root>/.env
    if len(_THIS_FILE.parents) > 3:
        paths.append(_THIS_FILE.parents[3] / ".env")
    # Docker runtime layout: /app/app/config.py -> /app/.env
    if len(_THIS_FILE.parents) > 1:
        candidate = _THIS_FILE.parents[1] / ".env"
        if candidate not in paths:
            paths.append(candidate)
    return paths


ENV_SEARCH_PATHS: list[Path] = _candidate_env_paths()


class SettingsError(RuntimeError):
    """Raised when required configuration variables are missing or invalid."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── FastAPI ──────────────────────────────────────────────────────────
    api_port: int = Field(8000, alias="API_PORT")
    cors_origins: str = Field("http://localhost:3000", alias="CORS_ORIGINS")
    log_level: str = Field("INFO", alias="LOG_LEVEL")
    enable_docs: bool = Field(True, alias="ENABLE_DOCS")
    enable_latency_dashboard: bool = Field(True, alias="ENABLE_LATENCY_DASHBOARD")

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    # ── Supabase (runtime required) ──────────────────────────────────────
    supabase_url: str = Field(..., alias="SUPABASE_URL")
    supabase_anon_key: str = Field(..., alias="SUPABASE_ANON_KEY")
    supabase_service_key: str = Field(..., alias="SUPABASE_SERVICE_KEY")
    # Optional: API uses Supabase REST/RPC; DATABASE_URL is only for migration scripts
    database_url: str | None = Field(None, alias="DATABASE_URL")

    # ── LiveKit (for token minting) ──────────────────────────────────────
    livekit_url: str = Field(..., alias="LIVEKIT_URL")
    livekit_api_key: str = Field(..., alias="LIVEKIT_API_KEY")
    livekit_api_secret: str = Field(..., alias="LIVEKIT_API_SECRET")

    # ── Optional provider keys (API itself does not call ElevenLabs/Sarvam/LLM)
    elevenlabs_api_key: str | None = Field(None, alias="ELEVENLABS_API_KEY")

    # ── Feature flags & Voice Session Guard ──────────────────────────────
    phone_otp_enabled: bool = Field(False, alias="PHONE_OTP_ENABLED")
    dues_notice_threshold_inr: float = Field(500.0, alias="DUES_NOTICE_THRESHOLD_INR")
    dues_age_days_threshold: int = Field(30, alias="DUES_AGE_DAYS_THRESHOLD")
    daily_voice_minutes_cap: float = Field(30.0, alias="DAILY_VOICE_MINUTES_CAP")
    global_concurrent_sessions: int = Field(4, alias="GLOBAL_CONCURRENT_SESSIONS")
    livekit_token_rate_limit: str = Field("5/minute", alias="LIVEKIT_TOKEN_RATE_LIMIT")


def _format_validation_error(
    exc: ValidationError,
    searched_paths: list[Path],
) -> str:
    """Format a single readable message listing missing var NAMES (never values)."""
    missing_lines: list[str] = []
    for err in exc.errors():
        loc = err.get("loc", ())
        field_name = str(loc[0]) if loc else "UNKNOWN"
        field_info = Settings.model_fields.get(field_name)
        env_name = field_info.alias if field_info and field_info.alias else field_name.upper()
        err_type = err.get("type", "invalid")
        reason = "missing" if err_type == "missing" else err.get("msg", "invalid")
        missing_lines.append(f"  - {env_name} ({reason})")

    searched_lines = [
        f"  - {p} ({'found' if p.is_file() else 'not found'})" for p in searched_paths
    ]
    return (
        "Hisaab API configuration error — missing or invalid environment variables:\n"
        + "\n".join(missing_lines)
        + "\nSearched .env path(s):\n"
        + "\n".join(searched_lines)
        + "\nSet these variables in your environment or in the repo-root .env file."
    )


def load_settings(env_file: Path | str | None = None) -> Settings:
    """
    Load API settings from real environment variables and an explicit or repo-root .env.
    Real OS environment variables always override .env values.
    """
    if env_file is not None:
        searched = [Path(env_file).resolve()]
        existing = [str(p) for p in searched if p.is_file()]
    else:
        searched = ENV_SEARCH_PATHS
        existing = [str(p) for p in searched if p.is_file()]

    try:
        cfg = Settings(_env_file=existing if existing else None)
    except ValidationError as exc:
        raise SettingsError(_format_validation_error(exc, searched)) from exc

    if cfg.livekit_url.startswith("ws://localhost") and any(p.is_file() for p in searched):
        logger.warning(
            "LIVEKIT_URL is set to '%s' (likely from an OS/User environment variable "
            "overriding .env). Clear LIVEKIT_URL/LIVEKIT_API_KEY/LIVEKIT_API_SECRET "
            "from your shell/Windows environment to use .env values.",
            cfg.livekit_url,
        )
    return cfg


@lru_cache
def get_settings() -> Settings:
    return load_settings()
