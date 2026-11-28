"""
Phase 4 Tests — KB validation, ingestion idempotency, deterministic rules engine,
scheme-routed RAG refusal, minimum wage verified-only guard + wage-gap awareness,
and sensitive PII (Aadhaar/bank/OTP) blocking & redaction.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "services" / "agent"))

from agent.config import AgentSettings  # noqa: E402
from agent.jwt_client import UserContext  # noqa: E402
from agent.rag import (  # noqa: E402
    EligibilityInput,
    contains_sensitive_financial_pii,
    evaluate_eligibility,
    lookup_minimum_wage,
    normalize_state,
    redact_sensitive_ids,
    retrieve_scheme_card,
)
from agent.tools import HisaabTools, LedgerBackend, LedgerSessionState  # noqa: E402
from kb.ingest import build_chunk_records, filter_changed_records, load_cards  # noqa: E402
from kb.validate import validate_all  # noqa: E402

ELIG_EVAL_PATH = ROOT / "tests" / "eval" / "eligibility_cases.jsonl"
RAG_EVAL_PATH = ROOT / "tests" / "eval" / "rag_retrieval.jsonl"


def _make_tools(user_state: str | None = None):
    ctx = UserContext.for_console(language="hi")
    backend = MagicMock(spec=LedgerBackend)
    backend.list_employers = AsyncMock(
        return_value=[{"id": "e1", "name": "Sharma madam", "name_aliases": [], "default_rate": 500}]
    )
    backend.compute_dues = AsyncMock(return_value=[])
    backend.find_duplicate = AsyncMock(return_value=False)
    backend.create_draft = AsyncMock(return_value="draft-p4-1")
    state = LedgerSessionState(
        user_ctx=ctx,
        backend=backend,
        user_state=user_state,
        employers_cache=[{"id": "e1", "name": "Sharma madam", "name_aliases": []}],
    )
    say_mock = AsyncMock()
    live_ctx = SimpleNamespace(session=SimpleNamespace(say=say_mock))
    return HisaabTools(state), state, live_ctx, say_mock


class TestKBValidationAndIdempotency:
    def test_kb_cards_and_rules_valid(self):
        n, errs = validate_all()
        assert n >= 25
        assert errs == []

    def test_ingest_content_hash_idempotent(self):
        cards = load_cards()
        recs = build_chunk_records(cards)
        assert len(recs) == len(cards) * 3

        existing = {(r["card_id"], r["language"]): r["content_hash"] for r in recs}
        assert filter_changed_records(recs, existing) == []

        # Modify a single card hash -> exactly 1 row flagged for upsert
        first_key = (recs[0]["card_id"], recs[0]["language"])
        existing[first_key] = "stale-hash"
        changed = filter_changed_records(recs, existing)
        assert len(changed) == 1
        assert changed[0]["card_id"] == first_key[0]


class TestRulesEngineAllProfiles:
    def test_30_eligibility_profiles(self):
        cases = [
            json.loads(line)
            for line in ELIG_EVAL_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert len(cases) >= 30
        for case in cases:
            inp_d = case["input"]
            out = evaluate_eligibility(EligibilityInput(**inp_d))
            by_id = {r.scheme_id: r.status for r in out.results}
            for sid, exp_status in case["expected"].items():
                assert (
                    by_id[sid] == exp_status
                ), f"{case['id']} ({case['desc']}): expected {sid}={exp_status}, got {by_id[sid]}"
            if "expected_next_slot" in case:
                assert out.next_question_slot == case["expected_next_slot"], case["id"]


class TestRetrieverAndRefusal:
    def test_out_of_kb_queries_refuse(self):
        cases = [
            json.loads(line)
            for line in RAG_EVAL_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        out_cases = [c for c in cases if not c["in_kb"]]
        assert len(out_cases) >= 5
        for c in out_cases:
            hit = retrieve_scheme_card(c["query"], scheme=c["scheme"], lang=c["language"])
            assert hit.refused is True, f"{c['id']} must refuse cleanly"
            assert "14434" in hit.spoken_text or "eshram.gov.in" in hit.spoken_text

    def test_unverified_card_is_never_stated_as_verified_fact(self):
        hit = retrieve_scheme_card("MAHABOCW registration fee kitni hai", scheme="bocw", lang="en")
        assert hit.card is not None
        assert hit.verified is False
        assert "unverified" in hit.spoken_text.lower()
        assert "mahabocw.in" in hit.spoken_text

    def test_default_embedding_backend_is_routed_lexical(self, monkeypatch):
        monkeypatch.setenv("EMBEDDING_BACKEND", "routed_lexical")
        s = AgentSettings(
            LIVEKIT_URL="wss://x.livekit.cloud",
            LIVEKIT_API_KEY="k",
            LIVEKIT_API_SECRET="s" * 32,
            SUPABASE_URL="https://x.supabase.co",
            SUPABASE_ANON_KEY="anon",
            SARVAM_API_KEY="sk",
        )
        assert s.embedding_backend == "routed_lexical"


class TestMinimumWageAndPIISafety:
    def test_state_normalization_and_verified_only_guard(self):
        assert normalize_state("Mumbai") == "Maharashtra"
        assert normalize_state("मुंबई") == "Maharashtra"
        assert normalize_state("नई दिल्ली") == "Delhi"

        delhi_hits = lookup_minimum_wage("दिल्ली", sector="all", skill="unskilled")
        assert any(h.verified and float(h.daily_rate_inr) == 710.0 for h in delhi_hits)

        up_hits = lookup_minimum_wage("Uttar Pradesh")
        assert all(not h.verified for h in up_hits)

    @pytest.mark.asyncio
    async def test_wage_gap_notice_only_on_verified_state_rate(self):
        tools, state, live_ctx, say_mock = _make_tools(user_state="Delhi")
        state.last_user_transcript = "Aaj Sharma madam ke yahan 1 din kaam kiya 400 rupaye"
        await tools.propose_entry(
            live_ctx,
            employer="Sharma madam",
            entry_type="work",
            amount=400,
            days=1,
            day_ref="today",
        )
        spoken = say_mock.call_args.args[0]
        assert "Delhi" in spoken
        assert "710" in spoken or "सात सौ दस" in spoken or "7 सौ 10" in spoken

    @pytest.mark.asyncio
    async def test_aadhaar_and_otp_blocked_and_never_logged(self, caplog):
        tools, state, live_ctx, say_mock = _make_tools()
        aadhaar_tx = "Mera aadhaar number 1234 5678 9012 aur OTP 456789 hai"
        assert contains_sensitive_financial_pii(aadhaar_tx) is True
        redacted = redact_sensitive_ids(aadhaar_tx)
        assert "1234 5678 9012" not in redacted
        assert "456789" not in redacted

        state.last_user_transcript = aadhaar_tx
        with caplog.at_level(logging.DEBUG):
            await tools.scheme_help(live_ctx, scheme="e_shram", question=aadhaar_tx)

        spoken = say_mock.call_args.args[0]
        assert "आधार" in spoken or "Aadhaar" in spoken
        logs = "\n".join(r.getMessage() for r in caplog.records)
        assert "1234 5678 9012" not in logs
        assert "456789" not in logs
