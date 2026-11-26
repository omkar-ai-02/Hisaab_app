"""
Tests for /api/auth/livekit-token endpoint and GET /api/wake.

Checks:
- room_name is unique per call (hisaab-<uid8>-<ts> format)
- metadata contains supabase_access_token and non-sensitive hints (language, display_name)
  and does NOT contain the legacy 'supabase_jwt' key
- roomConfig.agents dispatch is set to agentName="hisaab" in the JWT claims
- TTL is 2 hours (± 60 s)
- missing or bad Authorization header is rejected (422 / 401)
- GET /api/wake returns 200 {"status": "ok"} without auth
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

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


@pytest.fixture()
def client(monkeypatch):
    """TestClient with the FastAPI app and env vars mocked."""
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon_test_1234567890")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service_test_1234567890")
    monkeypatch.setenv("LIVEKIT_URL", "wss://example.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "lktest_key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "lktest_secret_123456789012345678901234")

    from app.config import get_settings

    get_settings.cache_clear()

    from app.main import app

    with TestClient(app) as c:
        yield c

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

    def _post(self, client: TestClient, body: dict | None = None):
        """POST with mocked verify_supabase_jwt dependency."""
        from app.main import app
        from app.routers.auth import verify_supabase_jwt

        auth_data = _make_fake_auth(self._FAKE_USER_ID)
        app.dependency_overrides[verify_supabase_jwt] = lambda: auth_data
        try:
            return client.post(self._ENDPOINT, json=body or {})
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

    def test_jwt_ttl_is_two_hours(self, client):
        """Token TTL must be ~2 h (7200 s ± 60 s)."""
        resp = self._post(client)
        raw_token = resp.json()["token"]
        decoded = jwt.decode(raw_token, options={"verify_signature": False})
        ttl = decoded["exp"] - time.time()
        assert 7140 <= ttl <= 7260, f"TTL out of range: {ttl:.0f}s (expected ~7200)"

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
