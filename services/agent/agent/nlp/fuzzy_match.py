"""
Fuzzy Employer Matcher — resolves spoken employer names to DB records.
Uses rapidfuzz for token-sort ratio to handle "Sharma madam" ~ "Sharma Mam".
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from rapidfuzz import fuzz

logger = logging.getLogger("hisaab.agent.fuzzy")

MATCH_THRESHOLD = 70  # minimum score (0-100) to accept a match


@dataclass
class EmployerMatch:
    employer_id: str
    name: str
    score: float
    is_exact: bool


def resolve_employer(
    spoken_name: str,
    candidates: list[dict],  # list of {"id": ..., "name": ..., "name_aliases": [...]}
    threshold: int = MATCH_THRESHOLD,
) -> EmployerMatch | None:
    """
    Given a spoken employer name, find the best matching employer from the user's list.
    Checks both canonical name and all aliases.

    Returns None if no match above threshold.
    """
    if not candidates:
        return None

    spoken_lower = spoken_name.lower().strip()

    # Build flat (id, candidate_name) pairs including aliases
    flat: list[tuple[str, str]] = []
    id_map: dict[str, dict] = {}
    for emp in candidates:
        eid = str(emp["id"])
        id_map[eid] = emp
        flat.append((eid, emp["name"]))
        for alias in emp.get("name_aliases") or []:
            flat.append((eid, alias))

    # Find best match using token_sort_ratio (handles word order differences)
    best_score = 0.0
    best_id = None
    best_candidate_name = None

    for eid, cname in flat:
        score = fuzz.token_sort_ratio(spoken_lower, cname.lower())
        if score > best_score:
            best_score = score
            best_id = eid
            best_candidate_name = cname

    if best_score < threshold or best_id is None:
        logger.info(
            "No employer match for '%s' (best=%.1f < threshold=%d)",
            spoken_name,
            best_score,
            threshold,
        )
        return None

    emp = id_map[best_id]
    logger.info(
        "Employer match: '%s' → '%s' (score=%.1f)",
        spoken_name,
        emp["name"],
        best_score,
    )
    return EmployerMatch(
        employer_id=best_id,
        name=emp["name"],
        score=best_score,
        is_exact=best_score >= 95,
    )
