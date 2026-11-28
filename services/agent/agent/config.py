"""
Hisaab Agent Worker — Configuration
Resolves the root .env file via Path(__file__), never cwd-relative.
Loaded from environment in production (secrets via `lk agent secret set`).
NEVER reads or requires SUPABASE_SERVICE_KEY.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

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


@dataclass(frozen=True)
class PricingMetadata:
    """
    Documented provider rates for per-session cost estimation.
    Sarvam rates source: https://www.sarvam.ai/api-pricing (checked 2026-11-26)
    OpenRouter rates source: https://openrouter.ai/api/v1/models (checked 2026-11-26)
    """

    source_sarvam: str = "https://www.sarvam.ai/api-pricing (2026-11-26)"
    source_openrouter: str = "https://openrouter.ai/api/v1/models (2026-11-26)"
    source_groq: str = "https://console.groq.com/docs/openai (2026-11-28)"
    usd_inr_rate: float = 85.0
    # Sarvam STT: ₹30 / hour (streaming + REST) -> ₹0.008333 / sec
    sarvam_stt_inr_per_hour: float = 30.0
    # Sarvam TTS: Bulbul v3 = ₹3.00 / 1,000 chars; Bulbul v4-flash = ₹2.00 / 1,000 chars
    sarvam_tts_v3_inr_per_1k_chars: float = 3.00
    sarvam_tts_v4_flash_inr_per_1k_chars: float = 2.00
    # ElevenLabs fallback TTS estimate (~$0.18 / 1,000 chars Starter/Creator baseline)
    elevenlabs_tts_usd_per_1k_chars: float = 0.18


# (input_usd_per_1m_tokens, output_usd_per_1m_tokens) — verified 2026-11-26/28 via provider APIs
LLM_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    # Groq — rates from https://console.groq.com/docs/openai (2026-11-28)
    # qwen/qwen3.8-27b: free tier / preview — treat as $0 during preview; update when GA
    "qwen/qwen3.8-27b": (0.0, 0.0),
    "openai/gpt-oss-20b": (0.0, 0.0),  # Groq preview pricing
    "openai/gpt-oss-120b": (0.0, 0.0),  # Groq preview pricing
    # OpenRouter — verified 2026-11-26
    "google/gemini-3.5-flash-lite": (0.30, 2.50),
    "google/gemini-3.5-flash": (1.50, 9.00),
    "deepseek/deepseek-v4.1-flash": (0.0507, 0.2028),
    "deepseek/deepseek-chat": (0.2574, 1.0287),
    # Sarvam LLM Token Factory intro pricing (checked 2026-11-29 via docs.sarvam.ai):
    # ₹10.00 / 1M input (₹0.25 cached), ₹25.00 / 1M output -> ~$0.118 / $0.294 at ₹85/USD
    "sarvam-105b": (0.118, 0.294),
    "sarvam-105b-conversations": (0.118, 0.294),
}

PRICING = PricingMetadata()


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
    sarvam_llm_model: str = Field("sarvam-105b-conversations", alias="SARVAM_LLM_MODEL")

    # Endpointing strategy benchmarked in docs/decisions.md: "sarvam_vad" | "silero_dynamic"
    stt_endpointing_mode: Literal["sarvam_vad", "silero_dynamic"] = Field(
        "sarvam_vad", alias="STT_ENDPOINTING_MODE"
    )
    sarvam_stt_model: str = Field("saaras:v4", alias="SARVAM_STT_MODEL")
    sarvam_stt_mode: str = Field("codemix", alias="SARVAM_STT_MODE")

    # Per-language Sarvam TTS model & speaker config (lowest-TTFA codec: linear16)
    sarvam_tts_codec: str = Field("linear16", alias="SARVAM_TTS_CODEC")
    sarvam_tts_model_hi: str = Field("bulbul:v3", alias="SARVAM_TTS_MODEL_HI")
    sarvam_tts_speaker_hi: str = Field("pooja", alias="SARVAM_TTS_SPEAKER_HI")
    sarvam_tts_model_mr: str = Field("bulbul:v4-flash", alias="SARVAM_TTS_MODEL_MR")
    sarvam_tts_speaker_mr: str = Field("ishita_mr_conversational", alias="SARVAM_TTS_SPEAKER_MR")
    sarvam_tts_model_en: str = Field("bulbul:v3", alias="SARVAM_TTS_MODEL_EN")
    sarvam_tts_speaker_en: str = Field("pooja", alias="SARVAM_TTS_SPEAKER_EN")

    # ── Groq (primary LLM — OpenAI-compatible, no livekit-plugins-groq pkg) ─
    groq_api_key: str | None = Field(None, alias="GROQ_API_KEY")
    groq_primary_model: str = Field("qwen/qwen3.8-27b", alias="GROQ_PRIMARY_MODEL")
    groq_secondary_model: str = Field("openai/gpt-oss-20b", alias="GROQ_SECONDARY_MODEL")
    groq_enabled: bool = Field(True, alias="GROQ_ENABLED")

    # ── OpenRouter (disabled until credits restored) ──────────────────────
    openrouter_enabled: bool = Field(False, alias="OPENROUTER_ENABLED")
    openrouter_api_key: str | None = Field(None, alias="OPENROUTER_API_KEY")
    openrouter_fast_model: str = Field(
        "google/gemini-3.5-flash-lite", alias="OPENROUTER_FAST_MODEL"
    )
    openrouter_quality_model: str = Field(
        "google/gemini-3.5-flash", alias="OPENROUTER_QUALITY_MODEL"
    )
    openrouter_fallback_model: str = Field(
        "deepseek/deepseek-v4.1-flash", alias="OPENROUTER_FALLBACK_MODEL"
    )
    openrouter_reasoning_effort: str = Field("minimal", alias="OPENROUTER_REASONING_EFFORT")

    # ── Google AI Studio / Gemini (off by default — free tier trains on data) ─
    gemini_api_key: str | None = Field(None, alias="GEMINI_API_KEY")
    gemini_enabled: bool = Field(False, alias="GEMINI_ENABLED")
    gemini_model: str = Field("gemini-2.0-flash", alias="GEMINI_MODEL")

    # ── LLM generation limits ─────────────────────────────────────────────
    llm_max_tokens: int = Field(120, alias="LLM_MAX_TOKENS")
    llm_max_history_turns: int = Field(6, alias="LLM_MAX_HISTORY_TURNS")
    circuit_breaker_cooldown_sec: float = Field(300.0, alias="CIRCUIT_BREAKER_COOLDOWN_SEC")

    # ── ElevenLabs (optional STT/TTS fallback) ──────────────────────────
    elevenlabs_api_key: str | None = Field(None, alias="ELEVENLABS_API_KEY")
    elevenlabs_tts_voice_id: str = Field("hpp4J3VqNfWAUOO0d1Us", alias="ELEVENLABS_TTS_VOICE_ID")

    # ── Embedding ────────────────────────────────────────────────────────
    # Selected routed_lexical (<155MB RSS w/ Silero vs >825MB OOM on 512Mi container)
    embedding_backend: str = Field("routed_lexical", alias="EMBEDDING_BACKEND")
    enable_rag_tier2: bool = Field(False, alias="ENABLE_RAG_TIER2")

    # ── Sarvam cost control ───────────────────────────────────────────────
    tts_chars_per_session_cap: int = Field(2000, alias="TTS_CHARS_PER_SESSION_CAP")
    demo_mode: bool = Field(False, alias="DEMO_MODE")
    demo_voice_minutes_cap: float = Field(3.0, alias="DEMO_VOICE_MINUTES_CAP")
    mock_providers: bool = Field(False, alias="MOCK_PROVIDERS")

    # ── Budget & Session Guard ───────────────────────────────────────────
    daily_voice_minutes_cap: float = Field(30.0, alias="DAILY_VOICE_MINUTES_CAP")
    global_concurrent_sessions: int = Field(4, alias="GLOBAL_CONCURRENT_SESSIONS")
    idle_timeout_initial_sec: float = Field(30.0, alias="IDLE_TIMEOUT_INITIAL_SEC")
    idle_timeout_after_speech_sec: float = Field(60.0, alias="IDLE_TIMEOUT_AFTER_SPEECH_SEC")
    max_session_length_sec: float = Field(900.0, alias="MAX_SESSION_LENGTH_SEC")

    # ── Privacy / Observability ──────────────────────────────────────────
    transcript_consent_default: bool = Field(False, alias="TRANSCRIPT_CONSENT_DEFAULT")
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
        env_name = field_info.alias if field_info and field_info.alias else field_name.upper()
        err_type = err.get("type", "invalid")
        reason = "missing" if err_type == "missing" else err.get("msg", "invalid")
        missing_lines.append(f"  - {env_name} ({reason})")

    searched_lines = [
        f"  - {p} ({'found' if p.is_file() else 'not found'})" for p in searched_paths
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
