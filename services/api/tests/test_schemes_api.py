"""API unit tests for /api/schemes/* (Phase 4, zero LLM calls)."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services" / "api"))


def test_schemes_endpoints_deterministic_zero_llm(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon_test_1234567890")
    monkeypatch.setenv("LIVEKIT_URL", "wss://example.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "lktest_key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "lktest_secret_123456789012345678901234")

    from app.config import get_settings
    from app.main import app

    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            r_list = client.get("/api/schemes/?lang=hi")
            assert r_list.status_code == 200
            schemes = r_list.json()
            assert len(schemes) >= 7
            assert any(s["scheme"] == "e_shram" for s in schemes)

            r_elig = client.post(
                "/api/schemes/eligibility",
                json={
                    "age": 32,
                    "monthly_income": 12000,
                    "occupation": "construction",
                    "epfo_esic_nps_member": False,
                    "has_bank_aadhaar": True,
                    "bocw_days_worked": 100,
                },
            )
            assert r_elig.status_code == 200
            by_id = {x["scheme_id"]: x["status"] for x in r_elig.json()["results"]}
            assert by_id["e_shram"] == "likely_eligible"
            assert by_id["pm_sym"] == "likely_eligible"
            assert by_id["bocw"] == "likely_eligible"

            r_mw = client.get("/api/schemes/minimum-wages?state=Mumbai&skill=unskilled")
            assert r_mw.status_code == 200
            rows = r_mw.json()
            assert any(r["verified"] and r["state"] == "Maharashtra" for r in rows)

            r_refuse = client.get("/api/schemes/search?q=how+to+get+dubai+passport&lang=en")
            assert r_refuse.status_code == 200
            assert r_refuse.json()["refused"] is True
    finally:
        get_settings.cache_clear()
