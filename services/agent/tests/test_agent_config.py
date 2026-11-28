"""
Tests for Agent configuration — Part A.3.
Verifies path resolution, optional keys, readable error,
and that SUPABASE_SERVICE_KEY is NEVER read or required by the agent.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from services.agent.agent.config import (
    AgentSettings,
    AgentSettingsError,
    load_agent_settings,
)


@pytest.fixture
def clean_agent_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "LIVEKIT_URL",
        "LIVEKIT_API_KEY",
        "LIVEKIT_API_SECRET",
        "SUPABASE_URL",
        "SUPABASE_ANON_KEY",
        "SUPABASE_SERVICE_KEY",
        "SARVAM_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "ELEVENLABS_API_KEY",
        "GEMINI_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)


class TestAgentConfig:
    def test_agent_never_reads_or_requires_supabase_service_key(
        self, tmp_path: Path, clean_agent_env: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Agent must NEVER define, read, or require SUPABASE_SERVICE_KEY."""
        assert "supabase_service_key" not in AgentSettings.model_fields
        for field_info in AgentSettings.model_fields.values():
            assert field_info.alias != "SUPABASE_SERVICE_KEY"

        monkeypatch.setenv("SUPABASE_SERVICE_KEY", "should_be_ignored")
        env_file = tmp_path / ".env.agent"
        env_file.write_text(
            "\n".join(
                [
                    "LIVEKIT_URL=wss://example.livekit.cloud",
                    "LIVEKIT_API_KEY=lk_key",
                    "LIVEKIT_API_SECRET=lk_secret",
                    "SUPABASE_URL=https://example.supabase.co",
                    "SUPABASE_ANON_KEY=anon_key",
                    "SARVAM_API_KEY=sarvam_key",
                    "GROQ_API_KEY=groq_key",
                ]
            ),
            encoding="utf-8",
        )

        cfg = load_agent_settings(env_file=env_file)
        assert cfg.elevenlabs_api_key is None
        assert cfg.openrouter_api_key is None
        assert cfg.openrouter_enabled is False
        assert not hasattr(cfg, "supabase_service_key")
        assert "supabase_service_key" not in cfg.model_dump()

    def test_agent_missing_var_raises_readable_error(
        self, tmp_path: Path, clean_agent_env: None
    ) -> None:
        env_file = tmp_path / ".env.missing"
        env_file.write_text("SARVAM_API_KEY=secret_sarvam_value\n", encoding="utf-8")

        with pytest.raises(AgentSettingsError) as exc_info:
            load_agent_settings(env_file=env_file)

        msg = str(exc_info.value)
        assert "LIVEKIT_URL" in msg
        assert "SUPABASE_URL" in msg
        assert "SUPABASE_ANON_KEY" in msg
        assert str(env_file.resolve()) in msg
        assert "secret_sarvam_value" not in msg
