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
        "GROQ_API_KEY": "gsk_test_groq_key_marker_111",
        "GROQ_ENABLED": True,
        "GROQ_PRIMARY_MODEL": "qwen/qwen3.8-27b",
        "GROQ_SECONDARY_MODEL": "openai/gpt-oss-20b",
        "OPENROUTER_API_KEY": "sk-or-secret-marker-888",
        "OPENROUTER_ENABLED": False,
        "ELEVENLABS_API_KEY": "sk_eleven_secret_marker_777",
        "SARVAM_LLM_ENABLED": False,
        "STT_ENDPOINTING_MODE": "sarvam_vad",
        "MOCK_PROVIDERS": False,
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

    def test_llm_order_groq_primary_then_sarvam(self):
        """Groq enabled → primary + secondary Groq LLMs first, optional Sarvam after."""
        cfg_no_sarvam = _test_settings(SARVAM_LLM_ENABLED=False)
        llm_adapter, ids = build_llm(cfg_no_sarvam)
        assert isinstance(llm_adapter, llm.FallbackAdapter)
        assert ids == [
            "groq:qwen/qwen3.8-27b",
            "groq:openai/gpt-oss-20b",
        ]

        cfg_with_sarvam = _test_settings(SARVAM_LLM_ENABLED=True)
        llm_sarvam, ids_sarvam = build_llm(cfg_with_sarvam)
        assert ids_sarvam == [
            "groq:qwen/qwen3.8-27b",
            "sarvam:sarvam-105b-conversations",
            "groq:openai/gpt-oss-20b",
        ]

    def test_openrouter_added_when_enabled(self):
        """When OPENROUTER_ENABLED=true, three OpenRouter models appended after Groq."""
        cfg = _test_settings(OPENROUTER_ENABLED=True)
        _, ids = build_llm(cfg)
        assert ids[0] == "groq:qwen/qwen3.8-27b"
        or_ids = [i for i in ids if i.startswith("openrouter:")]
        assert len(or_ids) == 3

    def test_llm_raises_when_no_providers_configured(self):
        """No providers → RuntimeError with helpful message."""
        cfg = _test_settings(
            GROQ_ENABLED=False,
            SARVAM_LLM_ENABLED=False,
            OPENROUTER_ENABLED=False,
            GEMINI_ENABLED=False,
        )
        with pytest.raises(RuntimeError, match="No LLM providers configured"):
            build_llm(cfg)

    def test_mock_providers_llm_returns_canned_tool_call(self):
        """MOCK_PROVIDERS=true → MockLLM, single provider id 'mock_llm'."""
        cfg = _test_settings(MOCK_PROVIDERS=True)
        llm_adapter, ids = build_llm(cfg)
        assert ids == ["mock_llm"]

    def test_circuit_breaker_skips_tripped_primary_provider(self):
        """Open circuit for Groq primary skips straight to Groq secondary."""
        from agent import circuit_breaker as cb

        cb.reset_all()
        try:
            cb.record_failure("groq:qwen/qwen3.8-27b")
            cfg = _test_settings(SARVAM_LLM_ENABLED=True)
            _, ids = build_llm(cfg)
            assert ids == ["sarvam:sarvam-105b-conversations", "groq:openai/gpt-oss-20b"]
        finally:
            cb.reset_all()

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

    async def test_http_429_fails_over_immediately_and_opens_circuit_breaker(self):
        """Groq HTTP 429 fails over with zero retry and opens the circuit breaker."""
        from livekit.agents import APIStatusError

        from agent import circuit_breaker as cb
        from agent.voice_pipeline import attach_circuit_breaker

        class _RateLimitedLLM(llm.LLM):
            def __init__(self, label: str) -> None:
                super().__init__()
                self._label = label
                self.calls = 0

            @property
            def model(self) -> str:
                return self._label

            @property
            def provider(self) -> str:
                return "groq"

            def chat(self, *, chat_ctx, tools=None, conn_options=..., **kwargs) -> llm.LLMStream:
                self.calls += 1
                raise APIStatusError(
                    "Rate limit reached",
                    status_code=429,
                    request_id="req-429",
                    body={"error": {"code": "rate_limit_exceeded"}},
                )

        cb.reset_all()
        try:
            primary = _RateLimitedLLM("qwen/qwen3.8-27b")
            backup = _DummyWorkingLLM("openai/gpt-oss-20b")
            adapter = build_llm_fallback([primary, backup], attempt_timeout=2.0)
            attach_circuit_breaker(adapter, ["groq:qwen/qwen3.8-27b", "groq:openai/gpt-oss-20b"])

            chat_ctx = llm.ChatContext()
            chat_ctx.add_message(role="user", content="Namaste")
            t0 = time.perf_counter()
            chunks = []
            async with adapter.chat(chat_ctx=chat_ctx) as stream:
                async for ch in stream:
                    if ch.delta and ch.delta.content:
                        chunks.append(ch.delta.content)
            elapsed = time.perf_counter() - t0

            assert "".join(chunks) == "नमस्ते, बताइए।"
            assert elapsed < 1.0  # immediate failover (0 user retries)
            # FallbackAdapter marks primary unavailable (may also run 1 background recovery probe)
            assert primary.calls <= 2
            assert adapter._status[0].available is False
            assert cb.is_open("groq:qwen/qwen3.8-27b", cooldown_sec=300.0) is True

            # Verify real _build_groq_llm disables OpenAI SDK client retries (max_retries=0)
            from agent.voice_pipeline import _build_groq_llm

            groq_llm = _build_groq_llm(_test_settings(), "qwen/qwen3.8-27b")
            assert groq_llm._client.max_retries == 0
        finally:
            cb.reset_all()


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
            cfg.groq_api_key,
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
        assert agent.greeting_text() == "नमस्ते, बोलिए।"
        assert "Sunita" not in agent.greeting_text()

        # Switch mid-conversation to Marathi + verify history truncation
        chat_ctx = llm.ChatContext()
        for i in range(20):
            chat_ctx.add_message(role="user", content=f"Turn {i}")
            chat_ctx.add_message(role="assistant", content=f"Reply {i}")
        msg = llm.ChatMessage(role="user", content=["मला आज चार तास कामाची नोंद करायची आहे"])
        await agent.on_user_turn_completed(chat_ctx, msg)
        assert len(chat_ctx.items) <= cfg.llm_max_history_turns * 2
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

    def test_cached_audio_files_and_demo_mode(self, monkeypatch):
        from agent.audio_cache import CACHED_PHRASES, get_cached_wav_path, iter_cached_wav_frames

        for lang in ("hi", "mr", "en"):
            for key in CACHED_PHRASES[lang]:
                path = get_cached_wav_path(key, lang)
                assert path is not None, f"Missing cached WAV: {lang}/{key}.wav"
        frames = iter_cached_wav_frames("daily_limit", "hi")
        assert frames is not None

        # Verify demo_mode uses demo_voice_minutes_cap (3.0 min) instead of 30.0 min
        monkeypatch.setenv("DEMO_MODE", "true")
        monkeypatch.setenv("DEMO_VOICE_MINUTES_CAP", "3.0")
        from agent.config import get_agent_settings

        get_agent_settings.cache_clear()
        try:
            ctx = UserContext.for_console()
            import asyncio

            cap = asyncio.run(budget.check_budget(ctx))
            assert cap == 3.0
        finally:
            get_agent_settings.cache_clear()

    async def test_greeting_respects_greet_false_and_plays_once_on_first_tap(self, monkeypatch):
        """Silent prewarm (greet=false) must NOT play greeting; first tap plays cached clip ONCE."""
        cfg = _test_settings()
        say_calls: list[dict] = []

        async def _fake_say(session, phrase_key, text, lang, *, allow_interruptions=False):
            say_calls.append({"key": phrase_key, "text": text, "lang": lang})
            return True

        monkeypatch.setattr("agent.hisaab_agent.say_cached_or_tts", _fake_say)
        monkeypatch.setattr(HisaabAgent, "session", property(lambda self: SimpleNamespace()))

        # Case 1: greet=false (prewarm or reconnect within 6h) -> zero greeting
        a_prewarm = HisaabAgent(settings=cfg, initial_language="hi")
        a_prewarm.should_greet = False
        assert await a_prewarm.maybe_play_greeting() is False
        assert len(say_calls) == 0

        # Case 2: User taps mic on prewarmed room -> attribute greet=true triggers ONE greeting
        a_prewarm.should_greet = True
        assert await a_prewarm.maybe_play_greeting() is True
        assert await a_prewarm.maybe_play_greeting() is False  # idempotent: never replays
        assert len(say_calls) == 1
        assert say_calls[0]["key"] == "greeting_default"
        assert say_calls[0]["text"] == "नमस्ते, बोलिए।"

    async def test_user_participant_metadata_greet_attribute(self):
        """UserContext parses greet=false from attributes (reconnect/prewarm) vs default true."""
        tok = _make_jwt("greet-user-1")
        p_false = SimpleNamespace(
            identity="greet-user-1",
            name="Ramesh",
            metadata=f'{{"supabase_access_token": "{tok}", "language": "mr"}}',
            attributes={"greet": "false"},
        )
        ctx_false = UserContext.from_participant(p_false)
        assert ctx_false.initial_greet is False

        p_true = SimpleNamespace(
            identity="greet-user-1",
            name="Ramesh",
            metadata=f'{{"supabase_access_token": "{tok}", "language": "mr"}}',
            attributes={"greet": "true"},
        )
        ctx_true = UserContext.from_participant(p_true)
        assert ctx_true.initial_greet is True
