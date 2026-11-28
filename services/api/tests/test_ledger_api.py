"""
Integration tests for FastAPI REST API — Phase 1.

These tests use httpx.AsyncClient against the real FastAPI app
with Supabase credentials from the environment.

Run: cd services/api && pytest tests/ -v
"""

from __future__ import annotations

import sys
from datetime import UTC
from pathlib import Path

import pytest

# Allow importing from repo root
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "services" / "api"))

# ── Fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="session")
def api_client():
    """Create a test client for the FastAPI app."""
    try:
        import httpx

        from app.main import app

        return httpx.AsyncClient(app=app, base_url="http://test")
    except Exception as e:
        pytest.skip(f"FastAPI app not loadable: {e}")


# ── Health check test (no auth required) ──────────────────────────────────


class TestHealth:
    def test_health_imports(self):
        """Verify the FastAPI app module imports without error."""
        try:
            from app.main import app

            assert app is not None
        except ImportError as e:
            pytest.skip(f"App imports unavailable: {e}")

    def test_config_loads(self):
        """Verify settings load from environment."""
        try:
            from app.config import get_settings

            s = get_settings()
            assert s.supabase_url.startswith("https://")
            assert len(s.supabase_anon_key) > 10
        except Exception as e:
            pytest.skip(f"Config not loadable: {e}")


# ── Schema validation tests (pure Python, no network) ─────────────────────


class TestSchemas:
    def test_ledger_entry_create(self):
        import uuid

        from packages.shared.schemas import LedgerEntryCreate

        entry = LedgerEntryCreate(
            employer_id=uuid.uuid4(),
            work_date="2026-11-25",
            hours=8.0,
            amount_earned=500.0,
        )
        assert entry.amount_earned == 500.0
        assert entry.hours == 8.0

    def test_dues_result(self):
        import uuid

        from packages.shared.schemas import DuesResult

        dues = DuesResult(
            employer_id=uuid.uuid4(),
            employer_name="Sharma Madam",
            total_earned=2500.0,
            total_paid=1000.0,
            total_pending=1500.0,
            entry_count=3,
        )
        assert dues.total_pending == 1500.0

    def test_propose_entry_input(self):
        from packages.shared.schemas import ProposeEntryInput

        entry = ProposeEntryInput(
            employer="Sharma madam",
            work_date="2026-11-25",
            hours=4.0,
            amount_earned=2500.0,
            amount_paid=0.0,
        )
        # ProposeEntryInput has no amount_pending — that lives on ProposeEntryResult
        assert entry.amount_paid == 0.0
        assert entry.employer == "Sharma madam"

    def test_minimum_wage_entry(self):
        from packages.shared.schemas import MinimumWageEntry

        mw = MinimumWageEntry(
            state="Maharashtra",
            sector="Domestic Worker",
            skill_level="unskilled",
            verified=False,
        )
        assert mw.daily_rate_inr is None  # not filled yet

    def test_budget_status(self):
        import uuid

        from packages.shared.schemas import BudgetStatus

        b = BudgetStatus(
            user_id=uuid.uuid4(),
            minutes_used_today=10.0,
            minutes_cap=30.0,
            minutes_remaining=20.0,
            global_sessions_active=1,
            global_sessions_cap=4,
            is_allowed=True,
        )
        assert b.is_allowed


# ── PDF service tests ──────────────────────────────────────────────────────


class TestPDFService:
    def test_pdf_import(self):
        """fpdf2 must be importable."""
        try:
            import fpdf

            assert fpdf is not None
        except ImportError:
            pytest.skip("fpdf2 not installed")

    def test_generate_dispute_notice_english(self, tmp_path):
        """Generate a wage dispute notice in English and verify it's a valid PDF."""
        try:
            from app.services.pdf_service import generate_dispute_notice
        except ImportError as e:
            pytest.skip(f"pdf_service not available: {e}")

        pdf_bytes = generate_dispute_notice(
            worker_name="Radha Devi",
            employer_name="Sharma Madam",
            total_earned=5000.0,
            total_paid=2000.0,
            work_entries=[
                {"date": "2026-11-01", "hours": 8, "amount": 500},
                {"date": "2026-11-02", "hours": 8, "amount": 500},
            ],
            language="en",
        )
        assert len(pdf_bytes) > 100
        assert pdf_bytes[:4] == b"%PDF", f"Not a valid PDF. First bytes: {pdf_bytes[:8]}"

        # Save for manual inspection
        out = tmp_path / "dispute_notice_en.pdf"
        out.write_bytes(pdf_bytes)
        assert out.exists()

    def test_generate_dispute_notice_hindi(self, tmp_path):
        """
        Generate a dispute notice attempting Devanagari rendering.
        Test passes even if font is missing (graceful fallback).
        """
        try:
            from app.services.pdf_service import generate_dispute_notice
        except ImportError as e:
            pytest.skip(f"pdf_service not available: {e}")

        pdf_bytes = generate_dispute_notice(
            worker_name="Radha Devi",
            employer_name="Sharma Madam",
            total_earned=5000.0,
            total_paid=2000.0,
            work_entries=[{"date": "2026-11-01", "hours": 8, "amount": 500}],
            language="hi",
        )
        assert len(pdf_bytes) > 100
        assert pdf_bytes[:4] == b"%PDF"
        (tmp_path / "dispute_notice_hi.pdf").write_bytes(pdf_bytes)

    def test_generate_wage_receipt(self, tmp_path):
        """Generate a wage receipt PDF."""
        try:
            from app.services.pdf_service import generate_wage_receipt
        except ImportError as e:
            pytest.skip(f"pdf_service not available: {e}")

        pdf_bytes = generate_wage_receipt(
            worker_name="Radha Devi",
            employer_name="Sharma Madam",
            amount=2500.0,
            work_date="2026-11-25",
            hours=8.0,
        )
        assert len(pdf_bytes) > 100
        assert pdf_bytes[:4] == b"%PDF"
        (tmp_path / "receipt.pdf").write_bytes(pdf_bytes)


# ── Token service tests ────────────────────────────────────────────────────


class TestTokenService:
    def test_mint_livekit_token(self):
        """Verify LiveKit token is minted and embeds user metadata."""
        try:
            from app.services.token_service import mint_livekit_token
        except ImportError as e:
            pytest.skip(f"token_service not available: {e}")

        import json
        import uuid

        user_id = str(uuid.uuid4())
        fake_jwt = "eyJ.test.jwt"

        token, room_name = mint_livekit_token(
            user_id=user_id,
            user_email="test@example.com",
            supabase_jwt=fake_jwt,
        )

        assert isinstance(token, str)
        assert len(token) > 50
        assert room_name.startswith(f"hisaab-{user_id[:8]}-")

        # Decode the JWT payload (no verification — just check structure)
        import base64

        parts = token.split(".")
        assert len(parts) == 3, "Not a valid JWT"
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        meta = json.loads(payload.get("metadata", "{}"))
        assert meta["user_id"] == user_id
        assert meta["supabase_access_token"] == fake_jwt
        assert payload["roomConfig"]["agents"][0]["agentName"] == "hisaab"


# ── HTTP endpoint integration tests (FastAPI + mocked Supabase) ──────────


class TestHTTPEndpoints:
    def test_health_endpoint(self):
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as client:
            resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "service": "hisaab-api"}

    def test_ledger_requires_auth(self):
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as client:
            resp = client.get("/api/ledger/entries")
        assert resp.status_code == 422  # Missing Authorization header

    def test_ledger_crud_and_token_mint_with_override(self):
        import uuid
        from datetime import datetime
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch

        from fastapi.testclient import TestClient

        from app.main import app
        from app.middleware.rate_limit import limiter
        from app.routers.auth import verify_supabase_jwt
        from app.routers.ledger import get_user_supabase

        limiter.reset()

        user_id = str(uuid.uuid4())
        emp_id = str(uuid.uuid4())
        entry_id = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()

        mock_client = MagicMock()
        draft_row = {
            "id": entry_id,
            "user_id": user_id,
            "employer_id": emp_id,
            "work_date": "2026-11-25",
            "hours": 4.0,
            "amount_earned": 2000.0,
            "notes": "Test work",
            "status": "draft",
            "created_at": now,
            "updated_at": now,
        }
        confirmed_row = {**draft_row, "status": "confirmed"}

        # Chain mocks for insert / update / rpc
        insert_chain = MagicMock()
        insert_chain.execute.return_value = SimpleNamespace(data=[draft_row])
        mock_client.table.return_value.insert.return_value = insert_chain

        update_chain = MagicMock()
        update_chain.eq.return_value = update_chain
        update_chain.execute.return_value = SimpleNamespace(data=[confirmed_row])
        mock_client.table.return_value.update.return_value = update_chain

        rpc_chain = MagicMock()
        rpc_chain.execute.return_value = SimpleNamespace(
            data=[
                {
                    "employer_id": emp_id,
                    "employer_name": "Sharma Madam",
                    "total_earned": 2000.0,
                    "total_paid": 0.0,
                    "total_pending": 2000.0,
                    "oldest_unpaid_date": "2026-11-25",
                    "entry_count": 1,
                }
            ]
        )
        mock_client.rpc.return_value = rpc_chain

        app.dependency_overrides[verify_supabase_jwt] = lambda: {
            "user": SimpleNamespace(id=user_id, email="worker@example.com"),
            "jwt": "fake.supabase.jwt",
        }
        app.dependency_overrides[get_user_supabase] = lambda: (mock_client, user_id)

        try:
            with (
                patch("app.routers.auth.check_daily_voice_budget", return_value=30.0),
                patch(
                    "app.routers.auth.check_active_session_and_capacity",
                    return_value=None,
                ),
                TestClient(app) as client,
            ):
                # 1. Create draft entry
                r1 = client.post(
                    "/api/ledger/entries",
                    json={
                        "employer_id": emp_id,
                        "work_date": "2026-11-25",
                        "hours": 4.0,
                        "amount_earned": 2000.0,
                        "notes": "Test work",
                    },
                )
                assert r1.status_code == 201
                assert r1.json()["status"] == "draft"

                # 2. Confirm draft entry
                r2 = client.post(f"/api/ledger/entries/{entry_id}/confirm")
                assert r2.status_code == 200
                assert r2.json()["status"] == "confirmed"

                # 3. Compute dues via SQL RPC
                r3 = client.get("/api/ledger/dues")
                assert r3.status_code == 200
                assert r3.json()["total_pending"] == 2000.0

                # 4. Mint LiveKit token with embedded Supabase JWT
                r4 = client.post("/api/auth/livekit-token", json={})
                assert r4.status_code == 200
                assert r4.json()["room_name"].startswith(f"hisaab-{user_id[:8]}-")
                assert len(r4.json()["token"]) > 50
        finally:
            app.dependency_overrides.clear()

    def test_phase3_draft_confirm_dues_events_and_settings(self):
        """Phase 3: /drafts/{id}/confirm, /dues/by-employer, /entries/{id}/events, /settings."""
        import uuid
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from fastapi.testclient import TestClient

        from app.main import app
        from app.routers.auth import verify_supabase_jwt
        from app.routers.ledger import get_user_supabase

        user_id = str(uuid.uuid4())
        emp_id = str(uuid.uuid4())
        draft_id = str(uuid.uuid4())

        mock_client = MagicMock()

        def rpc_side_effect(fn_name, params=None):
            chain = MagicMock()
            if fn_name == "confirm_draft":
                chain.execute.return_value = SimpleNamespace(
                    data=[
                        {
                            "id": draft_id,
                            "user_id": user_id,
                            "employer_id": emp_id,
                            "work_date": "2026-11-29",
                            "entry_type": "work",
                            "hours": 4.0,
                            "days": None,
                            "amount_earned": 2000.0,
                            "amount_paid": 0.0,
                            "notes": None,
                            "status": "confirmed",
                            "is_confirmed": True,
                            "created_at": "2026-11-29T10:00:00Z",
                            "updated_at": "2026-11-29T10:00:00Z",
                        }
                    ]
                )
            elif fn_name == "compute_dues":
                chain.execute.return_value = SimpleNamespace(
                    data=[
                        {
                            "employer_id": emp_id,
                            "employer_name": "Sharma madam",
                            "total_earned": 2000.0,
                            "total_paid": 0.0,
                            "total_pending": 2000.0,
                            "oldest_unpaid_date": "2026-11-29",
                            "entry_count": 1,
                        }
                    ]
                )
            else:
                chain.execute.return_value = SimpleNamespace(data=[])
            return chain

        mock_client.rpc.side_effect = rpc_side_effect

        # Configure table queries for events and profile settings
        def table_side_effect(name):
            t_mock = MagicMock()
            if name == "ledger_events":
                q = MagicMock()
                q.select.return_value = q
                q.eq.return_value = q
                q.order.return_value = q
                q.execute.return_value = SimpleNamespace(
                    data=[
                        {
                            "id": str(uuid.uuid4()),
                            "ledger_entry_id": draft_id,
                            "user_id": user_id,
                            "event_type": "confirmed",
                            "actor": "tap",
                            "source": "tap",
                            "payload": {},
                            "created_at": "2026-11-29T10:01:00Z",
                        }
                    ]
                )
                return q
            if name == "profiles":
                q = MagicMock()
                q.select.return_value = q
                q.update.return_value = q
                q.eq.return_value = q
                single_q = MagicMock()
                single_q.execute.return_value = SimpleNamespace(
                    data={
                        "id": user_id,
                        "language": "mr",
                        "transcript_consent": False,
                    }
                )
                q.maybe_single.return_value = single_q
                q.execute.return_value = SimpleNamespace(
                    data=[
                        {
                            "id": user_id,
                            "language": "mr",
                            "transcript_consent": False,
                        }
                    ]
                )
                return q
            return t_mock

        mock_client.table.side_effect = table_side_effect

        app.dependency_overrides[verify_supabase_jwt] = lambda: {
            "user": SimpleNamespace(id=user_id, email="worker@example.com"),
            "jwt": "fake.supabase.jwt",
        }
        app.dependency_overrides[get_user_supabase] = lambda: (mock_client, user_id)

        from unittest.mock import patch

        try:
            with (
                patch("app.routers.auth.create_client", return_value=mock_client),
                TestClient(app) as client,
            ):
                c_resp = client.post(
                    f"/api/ledger/drafts/{draft_id}/confirm", json={"source": "tap"}
                )
                assert c_resp.status_code == 200
                assert c_resp.json()["status"] == "confirmed"

                d_resp = client.get("/api/ledger/dues/by-employer")
                assert d_resp.status_code == 200
                assert len(d_resp.json()) == 1
                assert d_resp.json()[0]["total_pending"] == 2000.0

                e_resp = client.get(f"/api/ledger/entries/{draft_id}/events")
                assert e_resp.status_code == 200
                assert e_resp.json()[0]["event_type"] == "confirmed"

                s_get = client.get("/api/auth/settings")
                assert s_get.status_code == 200
                assert s_get.json()["transcript_consent"] is False

                s_patch = client.patch(
                    "/api/auth/settings",
                    json={"language": "mr", "transcript_consent": False},
                )
                assert s_patch.status_code == 200
                assert s_patch.json()["language"] == "mr"
        finally:
            app.dependency_overrides.clear()
