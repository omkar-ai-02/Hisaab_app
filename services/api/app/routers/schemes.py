"""
Schemes & Minimum Wage router (Phase 4) — deterministic, zero LLM calls.

Uses the exact same Python rules engine, minimum wage table, and hybrid card
retriever as the voice agent (`packages.shared.rag` in container / `agent.rag` locally).
"""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

_AGENT_DIR = Path(__file__).resolve().parents[4] / "services" / "agent"
if _AGENT_DIR.exists() and str(_AGENT_DIR) not in sys.path:
    sys.path.append(str(_AGENT_DIR))

try:
    from packages.shared.rag import (
        EligibilityInput,
        evaluate_eligibility,
        load_all_cards,
        lookup_minimum_wage,
        retrieve_scheme_card,
    )
except ImportError:
    from agent.rag import (
        EligibilityInput,
        evaluate_eligibility,
        load_all_cards,
        lookup_minimum_wage,
        retrieve_scheme_card,
    )

router = APIRouter()


class EligibilityRequest(BaseModel):
    age: int | None = Field(None, ge=0, le=120)
    monthly_income: float | None = Field(None, ge=0)
    occupation: str | None = None
    state: str | None = None
    epfo_esic_nps_member: bool | None = None
    tax_payer: bool | None = None
    has_bank_aadhaar: bool | None = None
    bocw_days_worked: int | None = Field(None, ge=0, le=366)
    secc_listed: bool | None = None


@router.get("/")
async def list_schemes(lang: str = Query(default="en")):
    """Group verified & unverified KB cards per scheme for the mobile /schemes page."""
    cards = load_all_cards()
    by_scheme: dict[str, dict] = {}
    lang_key = "mr" if lang.startswith("mr") else ("hi" if lang.startswith("hi") else "en")

    for card in cards:
        sid = card["scheme"]
        bucket = by_scheme.setdefault(
            sid,
            {
                "scheme": sid,
                "source_url": card["source_url"],
                "last_verified": card["last_verified"],
                "verified": bool(card.get("verified", False)),
                "cards": [],
            },
        )
        bucket["cards"].append(
            {
                "id": card["id"],
                "intent": card["intent"],
                "spoken": card.get(f"spoken_{lang_key}") or card.get("spoken_en"),
                "long_text_en": card.get("long_text_en"),
                "source_url": card["source_url"],
                "last_verified": card["last_verified"],
                "verified": bool(card.get("verified", False)),
                "needs_native_review": bool(card.get("needs_native_review", True)),
            }
        )
    return list(by_scheme.values())


@router.post("/eligibility")
async def check_eligibility_http(body: EligibilityRequest):
    """Run the deterministic Phase 4 rules engine (zero LLM calls, zero persistence)."""
    outcome = evaluate_eligibility(
        EligibilityInput(
            age=body.age,
            monthly_income=body.monthly_income,
            occupation=body.occupation,
            state=body.state,
            epfo_esic_nps_member=body.epfo_esic_nps_member,
            tax_payer=body.tax_payer,
            has_bank_aadhaar=body.has_bank_aadhaar,
            bocw_days_worked=body.bocw_days_worked,
            secc_listed=body.secc_listed,
        )
    )
    return {
        "next_question_slot": outcome.next_question_slot,
        "next_question_text": outcome.next_question_text,
        "disclaimer": (
            "Based on public government guidelines. Confirm eligibility at a CSC or official portal."  # noqa: E501
        ),
        "results": [
            {
                "scheme_id": r.scheme_id,
                "scheme_name": r.scheme_name,
                "status": r.status,
                "reason_en": r.reason_en,
                "reason_hi": r.reason_hi,
                "reason_mr": r.reason_mr,
                "missing_slots": r.missing_slots,
                "official_portal": r.official_portal,
                "helpline": r.helpline,
                "last_verified": r.last_verified,
                "verified": r.verified,
            }
            for r in outcome.results
        ],
    }


@router.get("/minimum-wages")
async def get_minimum_wages(
    state: str = Query(...),
    sector: str = Query(default="all"),
    skill: str = Query(default="unskilled"),
):
    """Deterministic state minimum-wage lookup with explicit verified flags."""
    hits = lookup_minimum_wage(state=state, sector=sector, skill=skill)
    return [
        {
            "state": h.state,
            "sector": h.sector,
            "skill_level": h.skill_level,
            "daily_rate_inr": float(h.daily_rate_inr) if h.daily_rate_inr is not None else None,
            "monthly_rate_inr": (
                float(h.monthly_rate_inr) if h.monthly_rate_inr is not None else None
            ),
            "effective_from": h.effective_from,
            "last_verified": h.last_verified,
            "source_url": h.source_url,
            "verified": h.verified,
            "note": h.note,
        }
        for h in hits
    ]


@router.get("/search")
async def search_scheme_cards(
    q: str = Query(...),
    scheme: str | None = Query(default=None),
    lang: str = Query(default="en"),
):
    """Hybrid scheme-routed card search with refusal threshold."""
    hit = retrieve_scheme_card(q, scheme=scheme, lang=lang)
    return {
        "refused": hit.refused,
        "score": hit.score,
        "spoken_text": hit.spoken_text,
        "citation": hit.citation,
        "source_url": hit.source_url,
        "last_verified": hit.last_verified,
        "verified": hit.verified,
        "card_id": hit.card["id"] if hit.card else None,
        "scheme": hit.card["scheme"] if hit.card else None,
    }
