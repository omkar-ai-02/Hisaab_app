"""
Deterministic Minimum Wage Lookup & Wage-Gap Checker (Phase 4).

Reads `kb/minimum_wage.json` (fallback: bundled `agent/kb_data/minimum_wage.json`).
NEVER states an unverified rate as fact.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

from .rules_engine import resolve_kb_path

_STATE_ALIASES: dict[str, str] = {
    "maharashtra": "Maharashtra",
    "mumbai": "Maharashtra",
    "pune": "Maharashtra",
    "thane": "Maharashtra",
    "nagpur": "Maharashtra",
    "nashik": "Maharashtra",
    "महाराष्ट्र": "Maharashtra",
    "मुंबई": "Maharashtra",
    "पुणे": "Maharashtra",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "ncr": "Delhi",
    "दिल्ली": "Delhi",
    "नई दिल्ली": "Delhi",
    "uttar pradesh": "Uttar Pradesh",
    "up": "Uttar Pradesh",
    "noida": "Uttar Pradesh",
    "lucknow": "Uttar Pradesh",
    "kanpur": "Uttar Pradesh",
    "ghaziabad": "Uttar Pradesh",
    "उत्तर प्रदेश": "Uttar Pradesh",
    "लखनऊ": "Uttar Pradesh",
    "karnataka": "Karnataka",
    "bengaluru": "Karnataka",
    "bangalore": "Karnataka",
    "कर्नाटक": "Karnataka",
    "बेंगलुरु": "Karnataka",
    "gujarat": "Gujarat",
    "ahmedabad": "Gujarat",
    "surat": "Gujarat",
    "vadodara": "Gujarat",
    "गुजरात": "Gujarat",
    "अहमदाबाद": "Gujarat",
}


def normalize_state(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    low = raw.strip().lower()
    for alias, canon in _STATE_ALIASES.items():
        if alias in low:
            return canon
    return raw.strip().title()


@lru_cache(maxsize=1)
def load_minimum_wages() -> list[dict]:
    p = resolve_kb_path("minimum_wage.json")
    return json.loads(p.read_text(encoding="utf-8"))


@dataclass
class MinimumWageHit:
    state: str
    sector: str
    skill_level: str
    daily_rate_inr: Decimal | None
    monthly_rate_inr: Decimal | None
    effective_from: str | None
    last_verified: str | None
    source_url: str
    verified: bool
    note: str


def lookup_minimum_wage(
    state: str,
    sector: str = "all",
    skill: str = "unskilled",
) -> list[MinimumWageHit]:
    canon_state = normalize_state(state) or state
    sk = (skill or "unskilled").strip().lower().replace("_", "-")
    if sk in ("semi skilled", "semiskilled"):
        sk = "semi-skilled"

    sec_low = (sector or "all").strip().lower()
    rows = load_minimum_wages()
    state_rows = [r for r in rows if r["state"].lower() == canon_state.lower()]
    if not state_rows:
        return []

    filtered = [r for r in state_rows if r.get("skill_level", "unskilled").lower() == sk]
    if not filtered:
        filtered = state_rows

    if sec_low not in ("all", "", "general", "any"):
        sec_matches = [r for r in filtered if sec_low in r["sector"].lower()]
        if sec_matches:
            filtered = sec_matches

    # Prefer verified rows first
    filtered.sort(key=lambda r: (not bool(r.get("verified")), r["sector"]))

    return [
        MinimumWageHit(
            state=r["state"],
            sector=r["sector"],
            skill_level=r.get("skill_level", "unskilled"),
            daily_rate_inr=(
                Decimal(str(r["daily_rate_inr"])) if r.get("daily_rate_inr") is not None else None
            ),
            monthly_rate_inr=(
                Decimal(str(r["monthly_rate_inr"]))
                if r.get("monthly_rate_inr") is not None
                else None
            ),
            effective_from=r.get("effective_from"),
            last_verified=r.get("last_verified"),
            source_url=r.get("source_url") or "",
            verified=bool(r.get("verified")),
            note=r.get("note") or "",
        )
        for r in filtered
    ]


def check_wage_gap(
    *,
    state: str,
    logged_daily_rate: Decimal,
    sector: str = "all",
    skill: str = "unskilled",
) -> MinimumWageHit | None:
    """
    Compare a user's logged per-day rate ONLY against VERIFIED minimum wage rows
    for that state and sector. Returns the benchmark hit if under-paid, else None.
    """
    if logged_daily_rate <= 0:
        return None
    hits = lookup_minimum_wage(state, sector=sector, skill=skill)
    verified_hits = [h for h in hits if h.verified and h.daily_rate_inr is not None]
    if not verified_hits:
        return None
    best = verified_hits[0]
    if best.daily_rate_inr is not None and logged_daily_rate < best.daily_rate_inr:
        return best
    return None
