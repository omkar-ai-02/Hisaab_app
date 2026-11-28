"""
Voice Pipeline Factory — wires STT, LLM, and TTS providers behind LiveKit's
native `FallbackAdapter` classes from `AgentSettings`.

LLM provider chain (in order):
  1. Groq primary  (qwen/qwen3.8-27b, reasoning_effort="none") — GROQ_ENABLED=true
  2. Groq secondary (openai/gpt-oss-20b, reasoning_effort="low")
  3. Sarvam LLM    (sarvam-105b-conversations) — SARVAM_LLM_ENABLED=true
  4. OpenRouter    (fast -> quality -> fallback) — OPENROUTER_ENABLED=true (disabled by default)
  5. Google Gemini (gemini-2.0-flash)           — GEMINI_ENABLED=true (disabled by default;
                                                  free tier trains on data — synthetic data only!)

STT: Sarvam Saaras v4 primary (sarvam_vad endpointing) -> Sarvam REST -> ElevenLabs fallback
TTS: Sarvam Bulbul per-language primary -> ElevenLabs fallback

MOCK_PROVIDERS=true: returns lightweight stub providers for unit/integration tests
(no paid API calls; zero Sarvam cost).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from livekit.agents import llm, stt, tts, vad
from livekit.plugins import elevenlabs, openai, sarvam

from agent import circuit_breaker as cb
from agent._schemas import Language
from agent.config import AgentSettings
from agent.mock_providers import make_mock_llm, make_mock_stt, make_mock_tts

logger = logging.getLogger("hisaab.agent.pipeline")

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_HEADERS = {
    "HTTP-Referer": "https://hisaab.app",
    "X-Title": "Hisaab Voice Ledger",
}

GROQ_BASE_URL = "https://api.groq.com/openai/v1"

# Google AI Studio / Gemini OpenAI-compatible endpoint
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


def to_bcp47(lang: str | Language) -> str:
    """Normalize internal Language code ('hi', 'mr', 'en', 'hi-mix') to Sarvam BCP-47."""
    val = lang.value if isinstance(lang, Language) else str(lang).lower()
    if val in ("mr", "mr-in"):
        return "mr-IN"
    if val in ("en", "en-in"):
        return "en-IN"
    return "hi-IN"


def tts_profile_for_language(settings: AgentSettings, lang: str | Language) -> tuple[str, str, str]:
    """
    Return `(bcp47_lang, sarvam_tts_model, sarvam_tts_speaker)` for the given language.
    Marathi defaults to `bulbul:v4-flash` + `ishita_mr_conversational` per live probe results.
    """
    bcp = to_bcp47(lang)
    if bcp == "mr-IN":
        return bcp, settings.sarvam_tts_model_mr, settings.sarvam_tts_speaker_mr
    if bcp == "en-IN":
        return bcp, settings.sarvam_tts_model_en, settings.sarvam_tts_speaker_en
    return bcp, settings.sarvam_tts_model_hi, settings.sarvam_tts_speaker_hi


@dataclass
class PipelineComponents:
    stt: stt.FallbackAdapter
    llm: llm.FallbackAdapter
    tts: tts.FallbackAdapter
    primary_sarvam_stt: Any = None
    primary_sarvam_tts: Any = None
    fast_llm_model: str = "qwen/qwen3.8-27b"
    active_tts_model: str = "bulbul:v3"
    llm_provider_ids: list[str] = field(default_factory=list)


def build_stt_fallback(
    providers: list[Any],
    *,
    vad_instance: vad.VAD | None = None,
    attempt_timeout: float = 8.0,
) -> stt.FallbackAdapter:
    """Wrap ordered STT providers in LiveKit's stt.FallbackAdapter."""
    return stt.FallbackAdapter(
        stt=providers,
        vad=vad_instance,
        attempt_timeout=attempt_timeout,
        max_retry_per_stt=1,
        retry_interval=2.0,
    )


def build_tts_fallback(
    providers: list[Any],
    *,
    sample_rate: int | None = None,
) -> tts.FallbackAdapter:
    """Wrap ordered TTS providers in LiveKit's tts.FallbackAdapter."""
    return tts.FallbackAdapter(
        tts=providers,
        max_retry_per_tts=1,
        sample_rate=sample_rate,
    )


def build_llm_fallback(
    providers: list[Any],
    *,
    attempt_timeout: float = 8.0,
) -> llm.FallbackAdapter:
    """Wrap ordered LLM providers in LiveKit's llm.FallbackAdapter."""
    return llm.FallbackAdapter(
        llm=providers,
        attempt_timeout=attempt_timeout,
        max_retry_per_llm=0,
        retry_interval=0.5,
        retry_on_chunk_sent=False,
        sticky=False,
    )


def build_stt(
    settings: AgentSettings,
    language: str | Language = "hi",
    *,
    vad_instance: vad.VAD | None = None,
    keyterms: list[str] | None = None,
) -> tuple[stt.FallbackAdapter, Any]:
    """
    Build STT FallbackAdapter according to `settings.stt_endpointing_mode`:
      - "sarvam_vad": Sarvam STTRealtime (server-side endpointing="vad") -> REST/WS fallback
      - "silero_dynamic": Sarvam STT streaming paired with Silero VAD
    Passes up to 10 employer keyterms (<=64 chars each) to `saaras:v4` STTRealtime.
    """
    if settings.mock_providers:
        mock = make_mock_stt()
        adapter = build_stt_fallback([mock], vad_instance=vad_instance)
        return adapter, mock

    bcp = to_bcp47(language)
    providers: list[stt.STT] = []
    clean_keyterms: list[str] | None = None
    if keyterms and "v4" in settings.sarvam_stt_model:
        clean_keyterms = [k.strip()[:64] for k in keyterms if k and k.strip()][:10] or None

    if settings.stt_endpointing_mode == "silero_dynamic":
        primary: sarvam.STTRealtime | sarvam.STT = sarvam.STT(
            language=bcp,
            model=settings.sarvam_stt_model,
            mode=settings.sarvam_stt_mode,
            api_key=settings.sarvam_api_key,
        )
        providers.append(primary)
    else:
        primary = sarvam.STTRealtime(
            language=bcp,
            model=settings.sarvam_stt_model,
            mode=settings.sarvam_stt_mode,
            endpointing="vad",
            stream_type="balanced",
            keyterms=clean_keyterms,
            api_key=settings.sarvam_api_key,
        )
        providers.append(primary)
        providers.append(
            sarvam.STT(
                language=bcp,
                model=settings.sarvam_stt_model,
                mode=settings.sarvam_stt_mode,
                api_key=settings.sarvam_api_key,
            )
        )

    if settings.elevenlabs_api_key:
        providers.append(
            elevenlabs.STT(
                api_key=settings.elevenlabs_api_key,
                model_id="scribe_v2_realtime",
            )
        )

    adapter = build_stt_fallback(providers, vad_instance=vad_instance)
    return adapter, primary


def build_tts(
    settings: AgentSettings,
    language: str | Language = "hi",
) -> tuple[tts.FallbackAdapter, Any, str]:
    """
    Build TTS FallbackAdapter with per-language Sarvam model/speaker and `linear16` codec
    (lowest streaming TTFA: ~248ms vs ~845ms for mp3).

    When MOCK_PROVIDERS=true, returns a MockTTS that emits silence.
    """
    if settings.mock_providers:
        mock = make_mock_tts()
        adapter = build_tts_fallback([mock])
        return adapter, mock, "mock"

    bcp, model, speaker = tts_profile_for_language(settings, language)
    primary = sarvam.TTS(
        target_language_code=bcp,
        model=model,
        speaker=speaker,
        output_audio_codec=settings.sarvam_tts_codec,
        api_key=settings.sarvam_api_key,
    )
    providers: list[tts.TTS] = [primary]

    if settings.elevenlabs_api_key:
        providers.append(
            elevenlabs.TTS(
                api_key=settings.elevenlabs_api_key,
                voice_id=settings.elevenlabs_tts_voice_id,
                model="eleven_turbo_v2_5",
            )
        )

    adapter = build_tts_fallback(providers)
    return adapter, primary, model


def _build_groq_llm(settings: AgentSettings, model: str) -> openai.LLM:
    """Return an openai.LLM pointed at Groq with zero client retries (immediate 429 failover)."""
    kwargs: dict[str, Any] = {
        "model": model,
        "api_key": settings.groq_api_key or "",
        "base_url": GROQ_BASE_URL,
        "max_completion_tokens": settings.llm_max_tokens,
        "max_retries": 0,
    }
    lower = model.lower()
    if "qwen3" in lower:
        kwargs["reasoning_effort"] = "none"
    elif "gpt-oss" in lower:
        kwargs["reasoning_effort"] = "low"
    return openai.LLM(**kwargs)


def attach_circuit_breaker(adapter: llm.FallbackAdapter, provider_ids: list[str]) -> None:
    """Wire FallbackAdapter availability events into the process-wide circuit breaker."""

    def _on_llm_availability(ev: Any) -> None:
        ev_model = getattr(getattr(ev, "llm", None), "model", None)
        matched_id = next(
            (pid for pid in provider_ids if ev_model and pid.endswith(ev_model)),
            None,
        )
        if not matched_id:
            return
        if getattr(ev, "available", True):
            cb.record_success(matched_id)
        else:
            cb.record_failure(matched_id)

    adapter.on("llm_availability_changed", _on_llm_availability)


def build_llm(settings: AgentSettings) -> tuple[llm.FallbackAdapter, list[str]]:
    """
    Build LLM FallbackAdapter in strict priority order, filtering out any provider
    currently tripped in the in-process circuit breaker (unless all are open):
      1. Groq primary   (GROQ_ENABLED=true, GROQ_PRIMARY_MODEL)
      2. Groq secondary (GROQ_SECONDARY_MODEL)
      3. Sarvam LLM     (SARVAM_LLM_ENABLED=true)
      4. OpenRouter     (OPENROUTER_ENABLED=true)  — fast -> quality -> fallback
      5. Gemini         (GEMINI_ENABLED=true; synthetic data only on free tier)

    Returns (FallbackAdapter, ordered_provider_ids) for circuit breaker integration.
    When MOCK_PROVIDERS=true, returns a single MockLLM that returns canned tool calls.
    """
    if settings.mock_providers:
        mock = make_mock_llm()
        return build_llm_fallback([mock]), ["mock_llm"]

    candidates: list[tuple[str, llm.LLM]] = []

    # ── 1. Groq primary (qwen/qwen3.8-27b — highest field & amount acc) ──
    if settings.groq_enabled and settings.groq_api_key:
        candidates.append(
            (
                f"groq:{settings.groq_primary_model}",
                _build_groq_llm(settings, settings.groq_primary_model),
            )
        )

    # ── 2. Sarvam LLM (sarvam-105b-conversations — best tool acc & p50) ───
    if settings.sarvam_llm_enabled:
        candidates.append(
            (
                f"sarvam:{settings.sarvam_llm_model}",
                sarvam.LLM(
                    model=settings.sarvam_llm_model,
                    api_key=settings.sarvam_api_key,
                ),
            )
        )

    # ── 3. Groq secondary (openai/gpt-oss-20b — lowest eval score, last) ─
    if settings.groq_enabled and settings.groq_api_key:
        sec = settings.groq_secondary_model
        if sec and sec != settings.groq_primary_model:
            candidates.append((f"groq:{sec}", _build_groq_llm(settings, sec)))

    # ── 3. OpenRouter ────────────────────────────────────────────────────
    if settings.openrouter_enabled and settings.openrouter_api_key:
        fast_extra = (
            {"reasoning": {"effort": settings.openrouter_reasoning_effort}}
            if settings.openrouter_reasoning_effort
            else {}
        )
        candidates.extend(
            [
                (
                    f"openrouter:{settings.openrouter_fast_model}",
                    openai.LLM(
                        model=settings.openrouter_fast_model,
                        api_key=settings.openrouter_api_key,
                        base_url=OPENROUTER_BASE_URL,
                        extra_headers=OPENROUTER_HEADERS,
                        extra_body=fast_extra,
                        max_completion_tokens=settings.llm_max_tokens,
                    ),
                ),
                (
                    f"openrouter:{settings.openrouter_quality_model}",
                    openai.LLM(
                        model=settings.openrouter_quality_model,
                        api_key=settings.openrouter_api_key,
                        base_url=OPENROUTER_BASE_URL,
                        extra_headers=OPENROUTER_HEADERS,
                        max_completion_tokens=settings.llm_max_tokens,
                    ),
                ),
                (
                    f"openrouter:{settings.openrouter_fallback_model}",
                    openai.LLM(
                        model=settings.openrouter_fallback_model,
                        api_key=settings.openrouter_api_key,
                        base_url=OPENROUTER_BASE_URL,
                        extra_headers=OPENROUTER_HEADERS,
                        max_completion_tokens=settings.llm_max_tokens,
                    ),
                ),
            ]
        )

    # ── 4. Gemini (Google AI Studio) — SYNTHETIC DATA ONLY on free tier ──
    if settings.gemini_enabled and settings.gemini_api_key:
        logger.info(
            "LLM chain | gemini enabled model=%s "
            "(WARNING: free tier trains on data — synthetic data only)",
            settings.gemini_model,
        )
        candidates.append(
            (
                f"gemini:{settings.gemini_model}",
                openai.LLM(
                    model=settings.gemini_model,
                    api_key=settings.gemini_api_key,
                    base_url=GEMINI_BASE_URL,
                    max_completion_tokens=settings.llm_max_tokens,
                ),
            )
        )

    if not candidates:
        raise RuntimeError(
            "No LLM providers configured. Set GROQ_ENABLED=true and GROQ_API_KEY, "
            "or enable SARVAM_LLM_ENABLED / OPENROUTER_ENABLED."
        )

    healthy = list(cb.filter_available(candidates, settings.circuit_breaker_cooldown_sec))
    if not healthy:
        # All circuits tripped — reset/use full chain as last-resort probe rather than crashing.
        logger.warning("All LLM circuits open; probing full chain anyway")
        healthy = candidates

    provider_ids = [pid for pid, _ in healthy]
    providers = [pobj for _, pobj in healthy]
    logger.info("LLM chain | active order: %s", provider_ids)
    adapter = build_llm_fallback(providers)
    attach_circuit_breaker(adapter, provider_ids)
    return adapter, provider_ids


def build_pipeline(
    settings: AgentSettings,
    language: str | Language = "hi",
    *,
    vad_instance: vad.VAD | None = None,
    keyterms: list[str] | None = None,
) -> PipelineComponents:
    """Build complete STT/LLM/TTS FallbackAdapter bundle from AgentSettings."""
    stt_adapter, primary_stt = build_stt(
        settings, language, vad_instance=vad_instance, keyterms=keyterms
    )
    tts_adapter, primary_tts, tts_model = build_tts(settings, language)
    llm_adapter, provider_ids = build_llm(settings)

    first_id = provider_ids[0] if provider_ids else ""
    fast_model = (
        first_id.split(":", 1)[1]
        if ":" in first_id
        else (
            settings.groq_primary_model
            if (settings.groq_enabled and settings.groq_api_key)
            else settings.openrouter_fast_model
        )
    )

    return PipelineComponents(
        stt=stt_adapter,
        llm=llm_adapter,
        tts=tts_adapter,
        primary_sarvam_stt=primary_stt if not settings.mock_providers else None,
        primary_sarvam_tts=primary_tts if not settings.mock_providers else None,
        fast_llm_model=fast_model,
        active_tts_model=tts_model,
        llm_provider_ids=provider_ids,
    )
