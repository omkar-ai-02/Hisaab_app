"""Phase 4 deterministic RAG, rules engine, and minimum-wage lookup package."""

from .minimum_wage import (
    MinimumWageHit,
    check_wage_gap,
    lookup_minimum_wage,
    normalize_state,
)
from .retriever import (
    VALID_SCHEMES,
    RetrievalHit,
    contains_sensitive_financial_pii,
    load_all_cards,
    rank_cards_topk,
    redact_sensitive_ids,
    retrieve_scheme_card,
)
from .rules_engine import (
    EligibilityInput,
    EligibilityOutcome,
    SchemeMatch,
    evaluate_eligibility,
)

__all__ = [
    "VALID_SCHEMES",
    "EligibilityInput",
    "EligibilityOutcome",
    "MinimumWageHit",
    "RetrievalHit",
    "SchemeMatch",
    "check_wage_gap",
    "contains_sensitive_financial_pii",
    "evaluate_eligibility",
    "load_all_cards",
    "lookup_minimum_wage",
    "normalize_state",
    "rank_cards_topk",
    "redact_sensitive_ids",
    "retrieve_scheme_card",
]
