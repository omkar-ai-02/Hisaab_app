"""
Tests for API configuration loading, startup checks, and health/docs endpoints (Part A.6).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings, SettingsError, load_settings


class TestAPIConfig:
    def test_loads_from_explicit_temp_env_file(self, tmp_path: Path, clean_api_env: None) -> None:
        """(a) Settings loads cleanly from a temp .env file passed explicitly."""
        env_file = tmp_path / ".env.test"
        env_file.write_text(
            "\n".join(
                [
                    "SUPABASE_URL=https://example.supabase.co",
                    "SUPABASE_ANON_KEY=anon_test_123",
                    "SUPABASE_SERVICE_KEY=service_test_456",
                    "LIVEKIT_URL=wss://example.livekit.cloud",
                    "LIVEKIT_API_KEY=lk_key_123",
                    "LIVEKIT_API_SECRET=lk_secret_456",
                ]
            ),
            encoding="utf-8",
        )

        cfg = load_settings(env_file=env_file)
        assert cfg.supabase_url == "https://example.supabase.co"
        assert cfg.supabase_anon_key == "anon_test_123"
        assert cfg.supabase_service_key == "service_test_456"
        assert cfg.livekit_url == "wss://example.livekit.cloud"
        assert cfg.livekit_api_key == "lk_key_123"
        assert cfg.livekit_api_secret == "lk_secret_456"
        assert cfg.database_url is None
        assert cfg.elevenlabs_api_key is None

    def test_real_env_overrides_temp_env_file(
        self, tmp_path: Path, clean_api_env: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Real OS env vars (Render/Docker) must override .env file values."""
        env_file = tmp_path / ".env.test"
        env_file.write_text(
            "\n".join(
                [
                    "SUPABASE_URL=https://from-file.supabase.co",
                    "SUPABASE_ANON_KEY=anon_file",
                    "SUPABASE_SERVICE_KEY=service_file",
                    "LIVEKIT_URL=wss://from-file.livekit.cloud",
                    "LIVEKIT_API_KEY=lk_file",
                    "LIVEKIT_API_SECRET=lk_secret_file",
                ]
            ),
            encoding="utf-8",
        )
        monkeypatch.setenv("LIVEKIT_URL", "wss://from-env.livekit.cloud")

        cfg = load_settings(env_file=env_file)
        assert cfg.livekit_url == "wss://from-env.livekit.cloud"
        assert cfg.supabase_url == "https://from-file.supabase.co"

    def test_missing_required_var_produces_single_readable_error(
        self, tmp_path: Path, clean_api_env: None
    ) -> None:
        """(b) Missing required variable raises SettingsError with var NAMES and .env path."""
        env_file = tmp_path / ".env.missing"
        env_file.write_text(
            "SUPABASE_URL=https://example.supabase.co\n"
            "SUPABASE_ANON_KEY=super_secret_do_not_leak\n",
            encoding="utf-8",
        )

        with pytest.raises(SettingsError) as exc_info:
            load_settings(env_file=env_file)

        msg = str(exc_info.value)
        assert "SUPABASE_SERVICE_KEY" in msg
        assert "LIVEKIT_URL" in msg
        assert "LIVEKIT_API_KEY" in msg
        assert "LIVEKIT_API_SECRET" in msg
        assert str(env_file.resolve()) in msg
        # Secret values must NEVER appear in the error message
        assert "super_secret_do_not_leak" not in msg

    def test_api_does_not_require_optional_or_agent_keys(self) -> None:
        """(c) Audit check: SECRET_KEY removed, DATABASE_URL & ELEVENLABS_API_KEY optional."""
        assert "secret_key" not in Settings.model_fields
        assert "sarvam_api_key" not in Settings.model_fields
        assert "openrouter_api_key" not in Settings.model_fields
        assert Settings.model_fields["database_url"].is_required() is False
        assert Settings.model_fields["elevenlabs_api_key"].is_required() is False

    def test_api_starts_without_database_url_or_elevenlabs(
        self, tmp_path: Path, clean_api_env: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """(c) & (d) API starts with optional vars unset and serves /health & /docs."""
        monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
        monkeypatch.setenv("SUPABASE_ANON_KEY", "anon_test_1234567890")
        monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service_test_1234567890")
        monkeypatch.setenv("LIVEKIT_URL", "wss://example.livekit.cloud")
        monkeypatch.setenv("LIVEKIT_API_KEY", "lk_key")
        monkeypatch.setenv("LIVEKIT_API_SECRET", "lk_secret_123456789012345678901234")

        cfg = load_settings(env_file=tmp_path / "nonexistent.env")
        assert cfg.database_url is None
        assert cfg.elevenlabs_api_key is None

        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as client:
            health = client.get("/health")
            assert health.status_code == 200
            assert health.json() == {"status": "ok", "service": "hisaab-api"}

            docs = client.get("/docs")
            assert docs.status_code == 200
