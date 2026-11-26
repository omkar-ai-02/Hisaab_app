"""
Voice Pipeline Factory — wires STT, LLM, and TTS providers behind LiveKit's
native `FallbackAdapter` classes from `AgentSettings`.

Primary:  Sarvam Saaras STT (`linear16` Bulbul TTS)
Fallback: ElevenLabs STT / TTS (when ELEVENLABS_API_KEY is configured)
LLM order: OpenRouter fast -> quality -> fallback (+ optional Sarvam LLM)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from livekit.agents import llm, stt, tts, vad
from livekit.plugins import elevenlabs, openai, sarvam

from agent.config import AgentSettings
from packages.shared.schemas import Language

logger = logging.getLogger("hisaab.agent.pipeline")

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_HEADERS = {
    "HTTP-Referer": "https://hisaab.app",
    "X-Title": "Hisaab Voice Ledger",
}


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
    primary_sarvam_stt: sarvam.STTRealtime | sarvam.STT | None = None
    primary_sarvam_tts: sarvam.TTS | None = None
    fast_llm_model: str = "google/gemini-3.5-flash-lite"
    active_tts_model: str = "bulbul:v3"


def build_stt_fallback(
    providers: list[stt.STT],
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
    providers: list[tts.TTS],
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
    providers: list[llm.LLM],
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
) -> tuple[stt.FallbackAdapter, sarvam.STTRealtime | sarvam.STT]:
    """
    Build STT FallbackAdapter according to `settings.stt_endpointing_mode`:
      - "sarvam_vad": Sarvam STTRealtime (server-side endpointing="vad") -> REST/WS fallback
      - "silero_dynamic": Sarvam STT streaming paired with Silero VAD
    Plus ElevenLabs STT fallback when ELEVENLABS_API_KEY is configured.
    """
    bcp = to_bcp47(language)
    providers: list[stt.STT] = []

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
            api_key=settings.sarvam_api_key,
        )
        providers.append(primary)
        # Secondary Sarvam streaming endpoint in case realtime WS drops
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
) -> tuple[tts.FallbackAdapter, sarvam.TTS, str]:
    """
    Build TTS FallbackAdapter with per-language Sarvam model/speaker and `linear16` codec
    (lowest streaming TTFA: ~248ms vs ~845ms for mp3).
    """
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


def build_llm(settings: AgentSettings) -> llm.FallbackAdapter:
    """
    Build LLM FallbackAdapter in strict order:
      1. OPENROUTER_FAST_MODEL    (google/gemini-3.5-flash-lite, minimal reasoning effort)
      2. OPENROUTER_QUALITY_MODEL (google/gemini-3.5-flash)
      3. OPENROUTER_FALLBACK_MODEL (deepseek/deepseek-v4.1-flash)
      4. Optional Sarvam LLM (`sarvam-105b-conversations`) if SARVAM_LLM_ENABLED=true
    """
    fast_extra = (
        {"reasoning": {"effort": settings.openrouter_reasoning_effort}}
        if settings.openrouter_reasoning_effort
        else None
    )
    fast = openai.LLM(
        model=settings.openrouter_fast_model,
        api_key=settings.openrouter_api_key,
        base_url=OPENROUTER_BASE_URL,
        extra_headers=OPENROUTER_HEADERS,
        extra_body=fast_extra if fast_extra else {},
    )
    quality = openai.LLM(
        model=settings.openrouter_quality_model,
        api_key=settings.openrouter_api_key,
        base_url=OPENROUTER_BASE_URL,
        extra_headers=OPENROUTER_HEADERS,
    )
    fallback = openai.LLM(
        model=settings.openrouter_fallback_model,
        api_key=settings.openrouter_api_key,
        base_url=OPENROUTER_BASE_URL,
        extra_headers=OPENROUTER_HEADERS,
    )
    providers: list[llm.LLM] = [fast, quality, fallback]

    if settings.sarvam_llm_enabled:
        providers.append(
            sarvam.LLM(
                model=settings.sarvam_llm_model,
                api_key=settings.sarvam_api_key,
            )
        )

    return build_llm_fallback(providers)


def build_pipeline(
    settings: AgentSettings,
    language: str | Language = "hi",
    *,
    vad_instance: vad.VAD | None = None,
) -> PipelineComponents:
    """Build complete STT/LLM/TTS FallbackAdapter bundle from AgentSettings."""
    stt_adapter, primary_stt = build_stt(settings, language, vad_instance=vad_instance)
    tts_adapter, primary_tts, tts_model = build_tts(settings, language)
    llm_adapter = build_llm(settings)
    return PipelineComponents(
        stt=stt_adapter,
        llm=llm_adapter,
        tts=tts_adapter,
        primary_sarvam_stt=primary_stt,
        primary_sarvam_tts=primary_tts,
        fast_llm_model=settings.openrouter_fast_model,
        active_tts_model=tts_model,
    )
