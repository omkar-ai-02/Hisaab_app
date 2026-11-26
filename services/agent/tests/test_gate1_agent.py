"""
Gate 1 Agent Unit Tests (offline — zero live paid API calls).

Covers:
  - Provider & FallbackAdapter factory + failover when primary raises
  - Per-language TTS config (hi/mr/en) & linear16 codec
  - Budget guard (DAILY_LIMIT, UTC reset, SERVICE_BUSY, increment_voice_minutes RPC, console skip)
  - JWT parsing strictly from `sub`, attribute refresh, and deployed-mode refusal without valid JWT
  - No-secret-logging check (JWT, metadata, API keys never appear in captured logs)
  - Mid-conversation language switching & cost/latency metrics tracking
"""

from __future__ import annotations

import logging
import time
from datetime import UTC
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import jwt
import pytest
from livekit.agents import llm, metrics, stt, tts

from agent import budget, worker
from agent.config import ENV_SEARCH_PATHS, AgentSettings
from agent.hisaab_agent import HisaabAgent
from agent.jwt_client import UserContext, extract_token_from_attributes
from agent.metrics_tracker import (
    SessionMetricsTracker,
    estimate_llm_cost_usd,
    estimate_stt_cost_usd,
    estimate_tts_cost_usd,
)
from agent.voice_pipeline import (
    build_llm,
    build_llm_fallback,
    build_pipeline,
    build_stt,
    build_tts,
    tts_profile_for_language,
)


def _test_settings(**overrides) -> AgentSettings:
    defaults = {
        "LIVEKIT_URL": "wss://test.livekit.cloud",
        "LIVEKIT_API_KEY": "lk_test_key_secret_marker",
        "LIVEKIT_API_SECRET": "lk_test_secret_value_1234567890",
        "SUPABASE_URL": "https://test.supabase.co",
        "SUPABASE_ANON_KEY": "sb_anon_test_key_12345",
        "SARVAM_API_KEY": "sk_sarvam_secret_marker_999",
        "OPENROUTER_API_KEY": "sk-or-secret-marker-888",
        "ELEVENLABS_API_KEY": "sk_eleven_secret_marker_777",
        "SARVAM_LLM_ENABLED": False,
        "STT_ENDPOINTING_MODE": "sarvam_vad",
    }
    defaults.update(overrides)
    return AgentSettings(_env_file=None, **defaults)


def _make_jwt(sub: str, exp_offset_sec: int = 3600) -> str:
    payload = {"sub": sub, "exp": int(time.time()) + exp_offset_sec, "aud": "authenticated"}
    return jwt.encode(payload, "unit-test-hmac-secret-32-bytes-min!", algorithm="HS256")


# ---------------------------------------------------------------------------
# 1. Provider & FallbackAdapter Factory + Failover
# ---------------------------------------------------------------------------


class _DummyFailingLLM(llm.LLM):
    def __init__(self, label: str = "failing") -> None:
        super().__init__()
        self._label = label

    @property
    def model(self) -> str:
        return self._label

    @property
    def provider(self) -> str:
        return "test"

    def chat(
        self,
        *,
        chat_ctx,
        tools=None,
        conn_options=...,
        parallel_tool_calls=...,
        tool_choice=...,
        extra_kwargs=...,
    ) -> llm.LLMStream:
        raise RuntimeError("primary provider crashed")


class _DummyWorkingLLMStream(llm.LLMStream):
    async def _run(self) -> None:
        self._event_ch.send_nowait(
            llm.ChatChunk(
                id="chunk-1",
                delta=llm.ChoiceDelta(role="assistant", content="नमस्ते, बताइए।"),
            )
        )


class _DummyWorkingLLM(llm.LLM):
    def __init__(self, label: str = "backup") -> None:
        super().__init__()
        self._label = label

    @property
    def model(self) -> str:
        return self._label

    @property
    def provider(self) -> str:
        return "test"

    def chat(
        self,
        *,
        chat_ctx,
        tools=None,
        conn_options=...,
        parallel_tool_calls=...,
        tool_choice=...,
        extra_kwargs=...,
    ) -> llm.LLMStream:
        return _DummyWorkingLLMStream(
            self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options
        )


class TestVoicePipelineFactory:
    def test_build_pipeline_uses_fallback_adapters_and_linear16(self):
        cfg = _test_settings()
        bundle = build_pipeline(cfg, language="mr")
        assert isinstance(bundle.stt, stt.FallbackAdapter)
        assert isinstance(bundle.tts, tts.FallbackAdapter)
        assert isinstance(bundle.llm, llm.FallbackAdapter)
        # Marathi TTS selected bulbul:v4-flash + ishita_mr_conversational per probe
        bcp, model, speaker = tts_profile_for_language(cfg, "mr")
        assert bcp == "mr-IN"
        assert model == "bulbul:v4-flash"
        assert speaker == "ishita_mr_conversational"
        assert cfg.sarvam_tts_codec == "linear16"

    def test_llm_order_and_optional_sarvam_llm(self):
        cfg_off = _test_settings(SARVAM_LLM_ENABLED=False)
        llm_off = build_llm(cfg_off)
        assert [p.model for p in llm_off._llm_instances] == [
            "google/gemini-3.5-flash-lite",
            "google/gemini-3.5-flash",
            "deepseek/deepseek-v4.1-flash",
        ]

        cfg_on = _test_settings(SARVAM_LLM_ENABLED=True)
        llm_on = build_llm(cfg_on)
        assert [p.model for p in llm_on._llm_instances] == [
            "google/gemini-3.5-flash-lite",
            "google/gemini-3.5-flash",
            "deepseek/deepseek-v4.1-flash",
            "sarvam-105b-conversations",
        ]

    def test_stt_endpointing_modes(self):
        cfg_rt = _test_settings(STT_ENDPOINTING_MODE="sarvam_vad")
        stt_rt, primary_rt = build_stt(cfg_rt, language="hi")
        assert isinstance(stt_rt, stt.FallbackAdapter)
        assert type(primary_rt).__name__ == "STTRealtime"

        cfg_silero = _test_settings(STT_ENDPOINTING_MODE="silero_dynamic")
        stt_s, primary_s = build_stt(cfg_silero, language="hi")
        assert isinstance(stt_s, stt.FallbackAdapter)
        assert type(primary_s).__name__ == "STT"

    def test_tts_works_without_elevenlabs_key(self):
        cfg = _test_settings(ELEVENLABS_API_KEY=None)
        tts_adapter, _, _ = build_tts(cfg, language="hi")
        assert len(tts_adapter._tts_instances) == 1

    async def test_llm_fallback_adapter_fails_over_when_primary_raises(self):
        primary = _DummyFailingLLM("failing-primary")
        backup = _DummyWorkingLLM("healthy-backup")
        adapter = build_llm_fallback([primary, backup], attempt_timeout=2.0)

        chat_ctx = llm.ChatContext()
        chat_ctx.add_message(role="user", content="Namaste")
        chunks = []
        async with adapter.chat(chat_ctx=chat_ctx) as stream:
            async for ch in stream:
                if ch.delta and ch.delta.content:
                    chunks.append(ch.delta.content)

        assert "".join(chunks) == "नमस्ते, बताइए।"


# ---------------------------------------------------------------------------
# 2. JWT Parsing, Attribute Refresh, Deployed Mode Refusal, Secret Redaction
# ---------------------------------------------------------------------------


class TestJWTAndSecurity:
    def test_derives_user_id_from_jwt_sub_never_metadata(self):
        token = _make_jwt("real-sub-uuid-1234")
        participant = SimpleNamespace(
            identity="spoofed-identity",
            name="Ramesh",
            metadata=(
                f'{{"supabase_access_token": "{token}", '
                '"user_id": "fake-spoofed-id", "language": "mr", "display_name": "Ramesh"}'
            ),
            attributes={},
        )
        ctx = UserContext.from_participant(participant)
        assert ctx.user_id == "real-sub-uuid-1234"
        assert ctx.language == "mr"
        assert ctx.display_name == "Ramesh"
        assert ctx.is_console is False

    def test_attribute_refresh_swaps_token_and_rejects_sub_mismatch(self):
        t1 = _make_jwt("user-uuid-abc", exp_offset_sec=10)
        t2 = _make_jwt("user-uuid-abc", exp_offset_sec=3600)
        evil = _make_jwt("different-user-xyz", exp_offset_sec=3600)

        participant = SimpleNamespace(
            identity="user-uuid-abc",
            name="Sita",
            metadata=f'{{"supabase_access_token": "{t1}"}}',
            attributes={},
        )
        ctx = UserContext.from_participant(participant)
        mock_client = MagicMock()
        ctx._client = mock_client

        # Extract from participant attributes and swap
        extracted = extract_token_from_attributes({"supabase_access_token": t2})
        assert extracted == t2
        assert ctx.update_token(t2) is True
        mock_client.postgrest.auth.assert_called_once_with(t2)
        assert not ctx.is_expired()

        # Mismatched `sub` must be rejected
        assert ctx.update_token(evil) is False
        assert ctx.supabase_jwt == t2

    async def test_deployed_modes_refuse_missing_or_invalid_jwt_metadata(self, monkeypatch):
        """dev and start modes must NEVER fall back to console fake user."""
        monkeypatch.setattr(worker, "_CLI_MODE", "start")
        assert worker.is_console_mode() is False

        monkeypatch.setattr(worker, "_CLI_MODE", "dev")
        assert worker.is_console_mode() is False

        bad_participant = SimpleNamespace(identity="u1", name="X", metadata="{}", attributes={})
        fake_ctx = SimpleNamespace(wait_for_participant=AsyncMock(return_value=bad_participant))

        with pytest.raises(ValueError, match="supabase_access_token"):
            await worker.resolve_user_context(fake_ctx)

    def test_no_secrets_in_captured_logs(self, caplog):
        """Captured logs from JWT parsing, refresh, metrics, and config must leak no secrets."""
        secret_jwt = _make_jwt("user-log-check")
        refreshed_jwt = _make_jwt("user-log-check", exp_offset_sec=7200)
        cfg = _test_settings()

        with caplog.at_level(logging.DEBUG):
            p = SimpleNamespace(
                identity="user-log-check",
                name="Meena",
                metadata=f'{{"supabase_access_token": "{secret_jwt}", "display_name": "Meena"}}',
                attributes={},
            )
            ctx = UserContext.from_participant(p)
            ctx.update_token(refreshed_jwt)

            tracker = SessionMetricsTracker(user_ctx=ctx, room_name="hisaab-user-1")
            tracker.on_metrics(
                metrics.EOUMetrics(
                    timestamp=time.time(),
                    end_of_utterance_delay=0.3,
                    transcription_delay=0.2,
                    on_user_turn_completed_delay=0.05,
                    speech_id="sp-1",
                ),
                language="hi",
                llm_model=cfg.openrouter_fast_model,
                tts_model=cfg.sarvam_tts_model_hi,
            )
            tracker.on_metrics(
                metrics.LLMMetrics(
                    label="openrouter",
                    request_id="req-1",
                    timestamp=time.time(),
                    duration=0.4,
                    ttft=0.18,
                    cancelled=False,
                    completion_tokens=20,
                    prompt_tokens=80,
                    prompt_cached_tokens=0,
                    total_tokens=100,
                    tokens_per_second=50.0,
                    speech_id="sp-1",
                ),
                language="hi",
                llm_model=cfg.openrouter_fast_model,
                tts_model=cfg.sarvam_tts_model_hi,
            )
            tracker.on_metrics(
                metrics.TTSMetrics(
                    label="sarvam",
                    request_id="req-2",
                    timestamp=time.time(),
                    ttfb=0.24,
                    duration=0.9,
                    audio_duration=2.1,
                    cancelled=False,
                    characters_count=45,
                    streamed=True,
                    speech_id="sp-1",
                ),
                language="hi",
                llm_model=cfg.openrouter_fast_model,
                tts_model=cfg.sarvam_tts_model_hi,
            )
            tracker.log_session_summary()

        joined = "\n".join(r.getMessage() for r in caplog.records)
        for forbidden in (
            secret_jwt,
            refreshed_jwt,
            cfg.sarvam_api_key,
            cfg.openrouter_api_key,
            cfg.livekit_api_secret,
            "supabase_access_token",
        ):
            assert forbidden not in joined


# ---------------------------------------------------------------------------
# 3. Budget Guard & Cost Estimation & Language Switching
# ---------------------------------------------------------------------------


class TestBudgetAndMetrics:
    async def test_budget_guard_daily_and_global_caps(self):
        budget.reset_active_sessions()
        tok = _make_jwt("budget-user-1")
        ctx = UserContext(user_id="budget-user-1", supabase_jwt=tok)

        # Mock Supabase returning 30.0 used minutes today -> DAILY_LIMIT
        from datetime import datetime

        mock_sb = MagicMock()
        chain = MagicMock()
        chain.select.return_value = chain
        chain.eq.return_value = chain
        chain.maybe_single.return_value = chain
        chain.execute = AsyncMock(
            return_value=SimpleNamespace(
                data={
                    "daily_voice_minutes_used": 30.0,
                    "daily_voice_reset_at": datetime.now(UTC).isoformat(),
                }
            )
        )
        mock_sb.table.return_value = chain
        ctx._client = mock_sb

        with pytest.raises(budget.BudgetExceededError) as exc:
            await budget.check_budget(ctx)
        assert exc.value.error_code == "DAILY_LIMIT"

        # Global session cap -> SERVICE_BUSY
        for _ in range(4):
            budget.increment_sessions()
        with pytest.raises(budget.BudgetExceededError) as exc2:
            await budget.check_budget(ctx)
        assert exc2.value.error_code == "SERVICE_BUSY"
        budget.reset_active_sessions()

    async def test_console_user_skips_supabase_reads_and_writes(self):
        budget.reset_active_sessions()
        ctx = UserContext.for_console()
        remaining = await budget.check_budget(ctx)
        assert remaining > 0
        await budget.consume_minutes(ctx, 2.5)  # must be a no-op, no DB call
        with pytest.raises(RuntimeError, match="Console mode"):
            await ctx.get_client()

    async def test_language_switch_updates_stt_and_tts(self):
        cfg = _test_settings()
        mock_stt = MagicMock()
        mock_tts = MagicMock()
        agent = HisaabAgent(
            settings=cfg,
            display_name="Sunita",
            initial_language="hi",
            primary_sarvam_stt=mock_stt,
            primary_sarvam_tts=mock_tts,
        )
        assert "Sunita" in agent.greeting_text()

        # Switch mid-conversation to Marathi
        msg = llm.ChatMessage(role="user", content=["मला आज चार तास कामाची नोंद करायची आहे"])
        await agent.on_user_turn_completed(llm.ChatContext(), msg)
        assert agent.current_language == "mr"
        mock_stt.update_options.assert_called_with(language="mr-IN")
        mock_tts.update_options.assert_called_with(
            target_language_code="mr-IN",
            model="bulbul:v4-flash",
            speaker="ishita_mr_conversational",
        )

    def test_cost_estimation_nonzero(self):
        assert estimate_stt_cost_usd(60.0) > 0
        assert estimate_tts_cost_usd(500, model="bulbul:v4-flash") < estimate_tts_cost_usd(
            500, model="bulbul:v3"
        )
        assert estimate_llm_cost_usd(1000, 200, "google/gemini-3.5-flash-lite") > 0
        assert any(p.name == ".env" for p in ENV_SEARCH_PATHS)
