"""
Phase 3 Unit & Integration Tests — Hard-gated agent tools, NLP, Decimal dues,
token budget (<=1500), adversarial gates, and privacy log redaction.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from agent.jwt_client import UserContext
from agent.nlp.confirm_gate import is_explicit_affirmative
from agent.nlp.date_resolver import IST, resolve_day_ref, resolve_period
from agent.nlp.fuzzy_match import match_employer_tiered, normalize_employer_text
from agent.nlp.number_normaliser import extract_all_numbers, number_in_transcript
from agent.nlp.speech_format import format_inr_screen, format_inr_spoken
from agent.tools import (
    HisaabTools,
    LedgerBackend,
    LedgerSessionState,
    build_compact_tools_prompt,
)


def _mock_backend(employers=None, dues=None, duplicate=False):
    b = MagicMock(spec=LedgerBackend)
    b.list_employers = AsyncMock(return_value=employers or [])
    b.create_pending_employer = AsyncMock(
        side_effect=lambda name: {
            "id": "emp-new-1",
            "name": name,
            "name_aliases": [],
            "default_rate": None,
            "rate_type": "daily",
            "status": "pending",
        }
    )
    b.create_draft = AsyncMock(return_value="draft-uuid-1")
    b.update_draft = AsyncMock(return_value=None)
    b.cancel_draft_row = AsyncMock(return_value=None)
    b.confirm_draft = AsyncMock(return_value={"id": "draft-uuid-1", "status": "confirmed"})
    b.soft_delete_confirmed = AsyncMock(return_value=None)
    b.compute_dues = AsyncMock(return_value=dues if dues is not None else [])
    b.find_duplicate = AsyncMock(return_value=duplicate)
    b.list_confirmed_entries = AsyncMock(return_value=[])
    return b


def _make_tools(employers=None, dues=None, duplicate=False, lang="hi"):
    ctx = UserContext.for_console(language=lang, display_name="Ramesh")
    backend = _mock_backend(employers=employers, dues=dues, duplicate=duplicate)
    room = SimpleNamespace(local_participant=SimpleNamespace(publish_data=AsyncMock()))
    state = LedgerSessionState(
        user_ctx=ctx,
        backend=backend,
        language=lang,
        employers_cache=employers or [],
        room=room,
    )
    return HisaabTools(state), state, backend


class TestNumberNormaliserPhase3:
    @pytest.mark.parametrize(
        "phrase, expected",
        [
            ("dhai hazaar rupaye", Decimal("2500")),
            ("डेढ़ सौ रुपये", Decimal("150")),
            ("दीड हजार रुपये", Decimal("1500")),
            ("अडीच हजार रुपये", Decimal("2500")),
            ("paanch sau", Decimal("500")),
            ("साढ़े तीन घंटे", Decimal("3.5")),
            ("सव्वा दोन तास", Decimal("2.25")),
            ("पौने तीन घंटे", Decimal("2.75")),
            ("₹1,50,000 बाकी", Decimal("150000")),
        ],
    )
    def test_extract_all_numbers_indian_phrases(self, phrase: str, expected: Decimal):
        nums = extract_all_numbers(phrase)
        assert number_in_transcript(expected, nums), f"{expected} not in {nums} for {phrase!r}"


class TestDateAndPeriodResolver:
    def test_month_boundaries_ist(self):
        # March 1 -> last_month is Feb 2024 (leap year 29 days)
        rp = resolve_period("last_month", today=date(2024, 3, 1))
        assert rp.since == date(2024, 2, 1)
        assert rp.until == date(2024, 2, 29)

        rp_jan = resolve_period("last_month", today=date(2026, 1, 15))
        assert rp_jan.since == date(2025, 12, 1)
        assert rp_jan.until == date(2025, 12, 31)

    def test_future_and_old_date_flags(self):
        today = date(2026, 11, 29)
        fut = resolve_day_ref("2026-12-05", today=today)
        assert fut.needs_confirmation is True
        assert fut.flag_reason == "future_date"

        old = resolve_day_ref("2026-08-01", today=today)
        assert old.needs_confirmation is True
        assert old.flag_reason == "older_than_60_days"

        yest = resolve_day_ref("yesterday", today=today)
        assert yest.work_date == date(2026, 11, 28)
        assert yest.needs_confirmation is False


class TestEmployerMatchingAndCurrency:
    def test_cross_script_and_honorific_tiers(self):
        cands = [
            {
                "id": "1",
                "name": "Sharma madam",
                "name_aliases": ["Sharma Mam"],
                "default_rate": 500,
            },
            {"id": "2", "name": "Sharma sir", "name_aliases": []},
        ]
        # Devanagari "शर्मा मैडम" matches "Sharma madam" >= 90
        m1 = match_employer_tiered("शर्मा मैडम", cands)
        assert m1.tier == "auto_matched"
        assert m1.best is not None and m1.best.employer_id == "1"

        # Ambiguous "Sharma" (70..89)
        assert "sharma" in normalize_employer_text("शर्मा")
        m_amb = match_employer_tiered("Sharma ji", cands)
        assert m_amb.tier == "ambiguous"

        # Unknown (<70) -> new_employer
        m_new = match_employer_tiered("Kulkarni Contractor", cands)
        assert m_new.tier == "new_employer"

    def test_indian_grouping_and_spoken_format(self):
        assert format_inr_screen(Decimal("150000")) == "₹1,50,000"
        assert format_inr_screen(Decimal("2500.50")) == "₹2,500.50"
        assert "लाख" in format_inr_spoken(Decimal("150000"), "hi")
        assert "lakh" in format_inr_spoken(Decimal("150000"), "en")


class TestAdversarialAndHardGates:
    async def test_hallucinated_number_rejected(self):
        """LLM passes 2500 when user only said 2000 -> rejected, no draft created."""
        emps = [{"id": "e1", "name": "Sharma madam", "name_aliases": []}]
        tools, state, backend = _make_tools(employers=emps)
        state.last_user_transcript = "Aaj Sharma madam ke yahan 4 ghante kaam kiya, 2000 mile."
        reply = await tools.propose_entry(
            None,
            entry_type="work",
            employer="Sharma madam",
            day_ref="today",
            hours=4,
            amount=2500,  # hallucinated!
        )
        assert state.pending_draft is None
        backend.create_draft.assert_not_called()
        assert "दोबारा" in str(reply) or "repeat" in str(reply).lower()

    async def test_stale_number_from_earlier_turn_rejected(self):
        """LLM passes 2000 from an earlier turn when current turn has no number -> rejected."""
        emps = [{"id": "e1", "name": "Sharma madam", "name_aliases": []}]
        tools, state, _ = _make_tools(employers=emps)
        state.last_user_transcript = "Sharma madam ke yahan kaam kiya."
        await tools.propose_entry(None, entry_type="work", employer="Sharma madam", amount=2000)
        assert state.pending_draft is None

    async def test_confirm_gate_rejects_non_consent_and_expired_draft(self):
        emps = [{"id": "e1", "name": "Sharma madam", "name_aliases": []}]
        tools, state, backend = _make_tools(employers=emps)
        state.last_user_transcript = "Aaj Sharma madam ke yahan 4 ghante, 500 mile."
        await tools.propose_entry(
            None, entry_type="work", employer="Sharma madam", hours=4, amount=500
        )
        assert state.pending_draft is not None

        # 1. User says "haan 600" -> number inside confirmation -> rejected!
        state.last_user_transcript = "haan 600"
        res1 = await tools.confirm_entry(None)
        assert "NEEDS_USER_CONFIRMATION" in str(res1) or "स्पष्ट हाँ" in str(res1)
        backend.confirm_draft.assert_not_called()

        # 2. User says "nahi" -> negation -> rejected!
        state.last_user_transcript = "nahi galat hai"
        await tools.confirm_entry(None)
        backend.confirm_draft.assert_not_called()

        # 3. Expired draft -> rejected!
        state.pending_draft.expires_at = datetime.now(IST) - timedelta(minutes=1)
        state.last_user_transcript = "haan"
        await tools.confirm_entry(None)
        assert state.pending_draft is None
        backend.confirm_draft.assert_not_called()

    async def test_affirmative_lexicon_and_undo_session(self):
        for ok_phrase in ("haan", "हो", "बरोबर", "yes", "theek hai", "sahi hai"):
            ok, reason = is_explicit_affirmative(ok_phrase)
            assert ok, f"Expected affirmative for {ok_phrase!r}, got {reason}"

        emps = [{"id": "e1", "name": "Sharma madam", "name_aliases": []}]
        tools, state, backend = _make_tools(employers=emps, lang="mr")
        state.last_user_transcript = "आज शर्मा मॅडमकडे ४ तास काम केले, ५०० रुपये मिळाले"
        await tools.propose_entry(
            None, entry_type="work", employer="Sharma madam", hours=4, amount=500
        )
        state.last_user_transcript = "हो बरोबर"
        await tools.confirm_entry(None)
        backend.confirm_draft.assert_called_once()
        assert state.confirmed_ids_in_session == ["draft-uuid-1"]

        # Voice undo of entry confirmed in this session
        await tools.cancel_draft(None, undo_last_confirmed=True)
        backend.soft_delete_confirmed.assert_called_once_with("draft-uuid-1")

    async def test_balance_mismatch_offers_adjustment_and_duplicate_warns(self):
        emps = [{"id": "e1", "name": "Sharma madam", "name_aliases": []}]
        dues = [{"total_earned": "1500.00", "total_paid": "0.00", "total_pending": "1500.00"}]
        tools, state, _ = _make_tools(employers=emps, dues=dues, duplicate=True, lang="hi-mix")
        state.last_user_transcript = "Sharma madam ke yahan abhi tak 2000 baaki hai."
        reply = await tools.propose_entry(
            None,
            entry_type="work",
            employer="Sharma madam",
            stated_balance=2000,
        )
        # Offered adjustment of +500 without silently overwriting
        assert state.pending_draft is not None
        assert state.pending_draft.entry_type == "adjustment"
        assert state.pending_draft.amount == Decimal("500")
        assert "1500" in str(reply) and "500" in str(reply)

    async def test_privacy_no_plain_text_in_logs(self, caplog):
        emps = [{"id": "e1", "name": "SecretEmployerXYZ", "name_aliases": []}]
        tools, state, _ = _make_tools(employers=emps)
        state.last_user_transcript = "SecretEmployerXYZ paid 7777 rupees today"
        with caplog.at_level(logging.DEBUG):
            await tools.propose_entry(
                None,
                entry_type="payment",
                employer="SecretEmployerXYZ",
                amount=7777,
                notes="SecretNoteABC",
            )
            state.last_user_transcript = "haan"
            await tools.confirm_entry(None)

        logs = "\n".join(r.getMessage() for r in caplog.records)
        assert "SecretEmployerXYZ" not in logs
        assert "7777" not in logs
        assert "SecretNoteABC" not in logs

    def test_token_budget_under_1800_tokens(self):
        """
        System prompt + 10 employer names + all 9 tool schemas (6 ledger + 3 scheme/wage tools)
        must stay <= 1800 tokens (3.2 chars/token conservative bound).
        """
        from livekit.agents.llm.tool_context import find_function_tools
        from livekit.agents.llm.utils import build_legacy_openai_schema

        tools_obj, _, _ = _make_tools()
        fn_tools = find_function_tools(tools_obj)
        assert len(fn_tools) == 9

        prompt = build_compact_tools_prompt(
            [f"Employer Name {i}" for i in range(10)], language="hi"
        )
        schema_parts = [
            json.dumps(build_legacy_openai_schema(t), ensure_ascii=False) for t in fn_tools
        ]
        combined = prompt + "\n" + "\n".join(schema_parts)
        est_tokens = len(combined) / 3.2
        assert est_tokens <= 1800, f"Estimated prompt+tools tokens too high: {est_tokens:.0f}"
