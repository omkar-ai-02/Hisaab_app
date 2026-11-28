"""
Per-turn Latency & Cost Metrics Tracker.

Records stage latencies from LiveKit `metrics_collected` events:
  - End-of-speech to STT final (`eos_to_stt_ms`)
  - LLM time-to-first-token (`llm_ttft_ms`)
  - TTS time-to-first-audio (`tts_ttfa_ms`)
  - Total end-of-speech to first audio (`total_ttfa_ms`)
Plus per-turn/session STT, TTS, and LLM cost estimates using documented rates
in `agent.config.PRICING` and `LLM_PRICING_USD_PER_1M`.

Privacy: NEVER writes transcripts, audio, or JWTs.
In `console` mode (`ctx.is_console=True`), logs to stdout only and skips Supabase.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field

from livekit.agents import metrics

from agent.config import LLM_PRICING_USD_PER_1M, PRICING
from agent.jwt_client import UserContext

logger = logging.getLogger("hisaab.agent.metrics")


def estimate_stt_cost_usd(audio_seconds: float) -> float:
    """Sarvam Saaras STT: ₹30/hour converted using PRICING.usd_inr_rate."""
    if audio_seconds <= 0:
        return 0.0
    inr = (audio_seconds / 3600.0) * PRICING.sarvam_stt_inr_per_hour
    return inr / PRICING.usd_inr_rate


def estimate_tts_cost_usd(
    characters: int, model: str = "bulbul:v3", provider: str = "sarvam"
) -> float:
    """Estimate TTS cost in USD for Sarvam Bulbul v3/v4-flash or ElevenLabs fallback."""
    if characters <= 0:
        return 0.0
    if "elevenlabs" in provider.lower():
        return (characters / 1000.0) * PRICING.elevenlabs_tts_usd_per_1k_chars
    rate_inr = (
        PRICING.sarvam_tts_v4_flash_inr_per_1k_chars
        if "v4" in model
        else PRICING.sarvam_tts_v3_inr_per_1k_chars
    )
    return ((characters / 1000.0) * rate_inr) / PRICING.usd_inr_rate


def estimate_llm_cost_usd(prompt_tokens: int, completion_tokens: int, model: str) -> float:
    """Estimate LLM cost in USD from OpenRouter/Sarvam rate table."""
    in_rate, out_rate = LLM_PRICING_USD_PER_1M.get(model, (0.30, 2.50))
    return (max(0, prompt_tokens) * in_rate + max(0, completion_tokens) * out_rate) / 1_000_000.0


@dataclass
class TurnAccumulator:
    speech_id: str
    eos_to_stt_ms: float | None = None
    llm_ttft_ms: float | None = None
    tts_ttfa_ms: float | None = None
    stt_audio_seconds: float = 0.0
    tts_characters: int = 0
    llm_prompt_tokens: int = 0
    llm_completion_tokens: int = 0
    stt_provider: str = "sarvam"
    llm_provider: str = "openrouter"
    tts_provider: str = "sarvam"
    tts_model: str = "bulbul:v3"
    llm_model: str = "google/gemini-3.5-flash-lite"


@dataclass
class SessionMetricsTracker:
    user_ctx: UserContext
    room_name: str
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    transcript_consent: bool = False
    started_at: float = field(default_factory=time.monotonic)
    turns: dict[str, TurnAccumulator] = field(default_factory=dict)
    total_stt_cost_usd: float = 0.0
    total_tts_cost_usd: float = 0.0
    total_llm_cost_usd: float = 0.0
    total_tts_characters: int = 0
    _last_eou_ms: float | None = None
    _last_stt_dur_s: float = 0.0
    _last_stt_label: str = "sarvam"

    def _turn(self, speech_id: str | None) -> TurnAccumulator:
        key = speech_id or f"turn-{len(self.turns) + 1}"
        if key not in self.turns:
            self.turns[key] = TurnAccumulator(speech_id=key)
        return self.turns[key]

    def on_metrics(
        self,
        m: metrics.AgentMetrics,
        *,
        language: str,
        llm_model: str,
        tts_model: str,
    ) -> dict | None:
        """
        Ingest one LiveKit metrics object.
        Returns a completed turn summary dict when TTSMetrics arrives for a speech_id.
        """
        if isinstance(m, metrics.EOUMetrics):
            eou_ms = round((m.end_of_utterance_delay + m.transcription_delay) * 1000.0, 2)
            self._last_eou_ms = eou_ms
            t = self._turn(m.speech_id)
            t.eos_to_stt_ms = eou_ms
            return None

        if isinstance(m, metrics.STTMetrics):
            self._last_stt_dur_s += float(m.audio_duration or 0.0)
            self._last_stt_label = m.label or "sarvam"
            return None

        if isinstance(m, metrics.LLMMetrics):
            t = self._turn(m.speech_id)
            t.llm_ttft_ms = round(float(m.ttft or 0.0) * 1000.0, 2)
            t.llm_prompt_tokens += int(m.prompt_tokens or 0)
            t.llm_completion_tokens += int(m.completion_tokens or 0)
            t.llm_provider = m.label or "openrouter"
            t.llm_model = llm_model
            if t.eos_to_stt_ms is None and self._last_eou_ms is not None:
                t.eos_to_stt_ms = self._last_eou_ms
            if self._last_stt_dur_s > 0:
                t.stt_audio_seconds += self._last_stt_dur_s
                t.stt_provider = self._last_stt_label
                self._last_stt_dur_s = 0.0
            return None

        if isinstance(m, metrics.TTSMetrics):
            t = self._turn(m.speech_id)
            t.tts_ttfa_ms = round(float(m.ttfb or 0.0) * 1000.0, 2)
            t.tts_characters += int(m.characters_count or 0)
            t.tts_provider = m.label or "sarvam"
            t.tts_model = tts_model

            total_ttfa_ms = round(
                (t.eos_to_stt_ms or 0.0) + (t.llm_ttft_ms or 0.0) + (t.tts_ttfa_ms or 0.0),
                2,
            )
            stt_cost = estimate_stt_cost_usd(t.stt_audio_seconds)
            tts_cost = estimate_tts_cost_usd(
                t.tts_characters, model=t.tts_model, provider=t.tts_provider
            )
            llm_cost = estimate_llm_cost_usd(
                t.llm_prompt_tokens, t.llm_completion_tokens, model=t.llm_model
            )
            turn_total = stt_cost + tts_cost + llm_cost

            self.total_stt_cost_usd += stt_cost
            self.total_tts_cost_usd += tts_cost
            self.total_llm_cost_usd += llm_cost
            self.total_tts_characters += int(m.characters_count or 0)

            record = {
                "user_id": self.user_ctx.user_id,
                "room_name": self.room_name,
                "session_id": self.session_id,
                "turn_id": t.speech_id,
                "language": language,
                "eos_to_stt_ms": t.eos_to_stt_ms,
                "llm_ttft_ms": t.llm_ttft_ms,
                "tts_ttfa_ms": t.tts_ttfa_ms,
                "total_ttfa_ms": total_ttfa_ms,
                "stt_audio_seconds": round(t.stt_audio_seconds, 3),
                "tts_characters": t.tts_characters,
                "llm_prompt_tokens": t.llm_prompt_tokens,
                "llm_completion_tokens": t.llm_completion_tokens,
                "estimated_stt_cost_usd": round(stt_cost, 8),
                "estimated_tts_cost_usd": round(tts_cost, 8),
                "estimated_llm_cost_usd": round(llm_cost, 8),
                "estimated_total_cost_usd": round(turn_total, 8),
                "stt_provider": t.stt_provider,
                "llm_provider": t.llm_provider,
                "llm_model": t.llm_model,
                "tts_provider": t.tts_provider,
                "transcript_consent": self.transcript_consent,
            }
            logger.info("turn_metrics=%s", json.dumps(record))
            return record

        return None

    async def persist_turn(self, record: dict) -> None:
        """Write one turn's latency + cost row to Supabase (skipped in console mode)."""
        if self.user_ctx.is_console:
            return
        try:
            client = await self.user_ctx.get_client()
            await client.table("latency_metrics").insert(record).execute()
        except Exception as exc:
            logger.warning("Failed to persist latency_metrics (%s)", type(exc).__name__)

    def log_session_summary(self) -> dict:
        """Log structured INR/USD cost breakdown including INR per conversation minute."""
        elapsed_s = max(0.01, round(time.monotonic() - self.started_at, 2))
        elapsed_min = elapsed_s / 60.0
        rate = PRICING.usd_inr_rate
        stt_inr = self.total_stt_cost_usd * rate
        tts_inr = self.total_tts_cost_usd * rate
        llm_inr = self.total_llm_cost_usd * rate
        total_usd = self.total_stt_cost_usd + self.total_tts_cost_usd + self.total_llm_cost_usd
        total_inr = total_usd * rate
        cost_per_min_inr = total_inr / elapsed_min if elapsed_min > 0 else 0.0

        summary = {
            "session_id": self.session_id,
            "duration_seconds": elapsed_s,
            "turns": len(self.turns),
            "total_tts_characters": self.total_tts_characters,
            "estimated_stt_cost_usd": round(self.total_stt_cost_usd, 6),
            "estimated_tts_cost_usd": round(self.total_tts_cost_usd, 6),
            "estimated_llm_cost_usd": round(self.total_llm_cost_usd, 6),
            "estimated_total_cost_usd": round(total_usd, 6),
            "estimated_stt_cost_inr": round(stt_inr, 4),
            "estimated_tts_cost_inr": round(tts_inr, 4),
            "estimated_llm_cost_inr": round(llm_inr, 4),
            "estimated_total_cost_inr": round(total_inr, 4),
            "estimated_cost_per_minute_inr": round(cost_per_min_inr, 4),
            "pricing_sources": [
                PRICING.source_sarvam,
                PRICING.source_groq,
                PRICING.source_openrouter,
            ],
        }
        logger.info("session_summary=%s", json.dumps(summary))
        return summary
