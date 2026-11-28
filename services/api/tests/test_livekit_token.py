"""
Tests for /api/auth/livekit-token endpoint (hardened) and GET /api/wake.

Checks:
- room_name is unique per call (hisaab-<uid8>-<ts> format)
- metadata contains supabase_access_token and non-sensitive hints (language, display_name)
  and does NOT contain the legacy 'supabase_jwt' key
- roomConfig.agents dispatch is set to agentName="hisaab" in the JWT claims
- TTL is 15 minutes (900 s ± 60 s)
- pre-mint guards:
  - DAILY_LIMIT (429) when remaining daily voice minutes <= 0
  - daily budget resets across UTC day boundary
  - ALREADY_ACTIVE (409) when user already has an active LiveKit room
  - SERVICE_BUSY (503) when LiveKit concurrent session limit reached or LiveKit rejects capacity
  - RATE_LIMITED (429) via slowapi per-user rate limit
- missing or bad Authorization header is rejected (422 / 401)
- GET /api/wake returns 200 {"status": "ok"} without auth
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest
from fastapi.testclient import TestClient


def _make_fake_auth(
    user_id: str = "aaaabbbb-cccc-dddd-eeee-ffffffffffff",
    email: str = "test@example.com",
) -> dict:
    """Return an auth_data dict shaped like verify_supabase_jwt returns."""
    return {
        "user": SimpleNamespace(id=user_id, email=email, role="authenticated"),
        "jwt": "fake.supabase.jwt",
    }


def _mock_profile_supabase(minutes_used: float, reset_at: datetime | None = None):
    """Build a mock Supabase client returning the given profile voice usage."""
    client = MagicMock()
    row = {
        "daily_voice_minutes_used": minutes_used,
        "daily_voice_reset_at": reset_at.isoformat() if reset_at else None,
    }
    chain = MagicMock()
    chain.select.return_value = chain
    chain.eq.return_value = chain
    chain.maybe_single.return_value = chain
    chain.execute.return_value = SimpleNamespace(data=row)
    client.table.return_value = chain
    return client


@pytest.fixture()
def client(monkeypatch):
    """TestClient with FastAPI app, mocked env vars, reset rate limiter, and clean guards."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon_test_1234567890")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service_test_1234567890")
    monkeypatch.setenv("LIVEKIT_URL", "wss://example.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "lktest_key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "lktest_secret_123456789012345678901234")

    from app.config import get_settings
    from app.middleware.rate_limit import limiter

    get_settings.cache_clear()
    limiter.reset()

    from app.main import app

    with TestClient(app) as c:
        yield c

    limiter.reset()
    get_settings.cache_clear()


class TestWakeEndpoint:
    def test_wake_returns_200_no_auth_required(self, client):
        """GET /api/wake must return 200 {"status": "ok"} without auth."""
        resp = client.get("/api/wake")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}


class TestLiveKitToken:
    _ENDPOINT = "/api/auth/livekit-token"
    _FAKE_USER_ID = "aaaabbbb-cccc-dddd-eeee-ffffffffffff"

    def _post(
        self,
        client: TestClient,
        body: dict | None = None,
        *,
        minutes_used: float = 0.0,
        reset_at: datetime | None = None,
        rooms: list | None = None,
        list_rooms_exc: Exception | None = None,
        delete_room_mock: AsyncMock | None = None,
        headers: dict | None = None,
    ):
        """POST with mocked verify_supabase_jwt + Supabase profile + LiveKit room service."""
        from app.main import app
        from app.routers.auth import verify_supabase_jwt

        auth_data = _make_fake_auth(self._FAKE_USER_ID)
        app.dependency_overrides[verify_supabase_jwt] = lambda: auth_data

        mock_sb = _mock_profile_supabase(minutes_used, reset_at=reset_at)
        list_rooms = AsyncMock(
            side_effect=list_rooms_exc if list_rooms_exc else None,
            return_value=SimpleNamespace(rooms=rooms if rooms is not None else []),
        )
        lkapi = SimpleNamespace(
            room=SimpleNamespace(
                list_rooms=list_rooms,
                delete_room=delete_room_mock or AsyncMock(),
            ),
            aclose=AsyncMock(),
        )
        try:
            with (
                patch("app.services.token_service._get_user_supabase", return_value=mock_sb),
                patch("app.services.token_service.LiveKitAPI", return_value=lkapi),
            ):
                return client.post(
                    self._ENDPOINT,
                    json=body or {},
                    headers=headers or {"Authorization": "Bearer fake.jwt.for.ratelimit"},
                )
        finally:
            app.dependency_overrides.clear()

    def test_returns_200_with_token_and_room(self, client):
        resp = self._post(client)
        assert resp.status_code == 200
        data = resp.json()
        assert "token" in data
        assert "room_name" in data
        assert data["livekit_url"] == "wss://example.livekit.cloud"

    def test_room_name_format(self, client):
        """Room name must be hisaab-<first8chars_of_uid>-<unix_ts>."""
        before = int(time.time())
        resp = self._post(client)
        after = int(time.time())

        room = resp.json()["room_name"]
        assert room.startswith("hisaab-aaaabbbb-"), f"unexpected room: {room}"
        ts_part = int(room.split("-")[-1])
        assert before <= ts_part <= after + 1

    def test_room_names_differ_per_call(self, client):
        """Two calls without explicit room_name must produce different rooms."""
        r1 = self._post(client)
        time.sleep(1.1)
        r2 = self._post(client)
        assert r1.json()["room_name"] != r2.json()["room_name"]

    def test_explicit_room_name_honoured(self, client):
        """If body.room_name is supplied it must be used as-is."""
        resp = self._post(client, body={"room_name": "my-custom-room"})
        assert resp.json()["room_name"] == "my-custom-room"

    def test_jwt_metadata_keys_and_language_hint(self, client):
        """
        Decoded JWT participant metadata must contain:
          supabase_access_token, user_id, language, display_name, issued_at
        and must NOT contain the old 'supabase_jwt' key.
        """
        resp = self._post(client, body={"language": "mr"})
        raw_token = resp.json()["token"]

        decoded = jwt.decode(raw_token, options={"verify_signature": False})
        meta = json.loads(decoded.get("metadata", "{}"))

        assert meta["supabase_access_token"] == "fake.supabase.jwt"
        assert meta["user_id"] == self._FAKE_USER_ID
        assert meta["language"] == "mr"
        assert meta["display_name"] == "test@example.com"
        assert isinstance(meta["issued_at"], int)
        assert "supabase_jwt" not in meta

    def test_jwt_explicit_agent_dispatch_in_room_config(self, client):
        """
        Decoded JWT claims must include roomConfig.agents with agentName='hisaab'
        for explicit dispatch via AccessToken.with_room_config(RoomConfiguration(...)).
        """
        resp = self._post(client)
        raw_token = resp.json()["token"]
        decoded = jwt.decode(raw_token, options={"verify_signature": False})

        room_config = decoded.get("roomConfig")
        assert room_config is not None, f"roomConfig missing from token claims: {decoded}"
        agents = room_config.get("agents", [])
        assert len(agents) == 1
        assert agents[0].get("agentName") == "hisaab"

        video_grants = decoded.get("video", {})
        assert video_grants.get("roomJoin") is True
        assert video_grants.get("room") == resp.json()["room_name"]

    def test_jwt_ttl_is_fifteen_minutes(self, client):
        """Token TTL must be ~15 min (900 s ± 60 s)."""
        resp = self._post(client)
        raw_token = resp.json()["token"]
        decoded = jwt.decode(raw_token, options={"verify_signature": False})
        ttl = decoded["exp"] - time.time()
        assert 840 <= ttl <= 960, f"TTL out of range: {ttl:.0f}s (expected ~900)"

    def test_daily_limit_returns_error_code(self, client):
        """Exhausted daily voice minutes must return 429 with error_code='DAILY_LIMIT'."""
        now = datetime.now(UTC)
        resp = self._post(client, minutes_used=30.0, reset_at=now)
        assert resp.status_code == 429
        assert resp.json()["error_code"] == "DAILY_LIMIT"

    def test_daily_limit_resets_next_day(self, client):
        """Usage from yesterday resets today and allows token minting."""
        yesterday = datetime.now(UTC) - timedelta(days=1, hours=1)
        resp = self._post(client, minutes_used=30.0, reset_at=yesterday)
        assert resp.status_code == 200

    def test_same_user_room_takeover_deletes_old_room_and_mints_new(self, client):
        """A second token request for the same user deletes the old room and succeeds (takeover)."""
        existing = SimpleNamespace(name="hisaab-aaaabbbb-1700000000", num_participants=1)
        delete_mock = AsyncMock()
        resp = self._post(client, rooms=[existing], delete_room_mock=delete_mock)
        assert resp.status_code == 200
        delete_mock.assert_awaited_once()
        assert resp.json()["room_name"] != existing.name

    def test_stale_empty_rooms_not_counted_toward_capacity(self, client):
        """Empty rooms (`num_participants == 0`) do not count toward GLOBAL_CONCURRENT_SESSIONS."""
        stale_rooms = [
            SimpleNamespace(name=f"hisaab-other{i}-1700000000", num_participants=0)
            for i in range(6)
        ]
        resp = self._post(client, rooms=stale_rooms)
        assert resp.status_code == 200

    def test_room_config_sets_empty_timeout_and_greet_attribute(self, client):
        """Token sets emptyTimeout=20 and attributes.greet matching body.greet."""
        resp = self._post(client, body={"language": "hi-mix", "greet": False})
        assert resp.status_code == 200
        decoded = jwt.decode(resp.json()["token"], options={"verify_signature": False})
        assert decoded["roomConfig"].get("emptyTimeout") == 20
        assert decoded.get("attributes", {}).get("greet") == "false"

    def test_global_capacity_full_returns_service_busy(self, client):
        """When global concurrent sessions hit cap, return 503 SERVICE_BUSY."""
        busy_rooms = [
            SimpleNamespace(name=f"hisaab-other{i}-1700000000", num_participants=1)
            for i in range(4)
        ]
        resp = self._post(client, rooms=busy_rooms)
        assert resp.status_code == 503
        assert resp.json()["error_code"] == "SERVICE_BUSY"

    def test_livekit_capacity_error_maps_to_service_busy(self, client):
        """If LiveKit Cloud returns concurrent/limit error, surface 503 SERVICE_BUSY."""
        resp = self._post(
            client,
            list_rooms_exc=RuntimeError("429 concurrent session limit exceeded"),
        )
        assert resp.status_code == 503
        assert resp.json()["error_code"] == "SERVICE_BUSY"

    def test_per_user_rate_limit_returns_rate_limited(self, client):
        """Exceeding 5 token requests/min for a user returns 429 RATE_LIMITED."""
        user_jwt = jwt.encode({"sub": self._FAKE_USER_ID}, "k", algorithm="HS256")
        hdrs = {"Authorization": f"Bearer {user_jwt}"}
        for _ in range(5):
            r = self._post(client, headers=hdrs)
            assert r.status_code == 200
        blocked = self._post(client, headers=hdrs)
        assert blocked.status_code == 429
        assert blocked.json()["error_code"] == "RATE_LIMITED"

    def test_unauthenticated_returns_422(self, client):
        """POST without Authorization header must be rejected."""
        resp = client.post(self._ENDPOINT, json={})
        assert resp.status_code == 422

    def test_bad_bearer_returns_401(self, client):
        """POST with invalid Bearer token must return 401."""
        resp = client.post(
            self._ENDPOINT,
            json={},
            headers={"Authorization": "Bearer notavalidtoken"},
        )
        assert resp.status_code == 401
