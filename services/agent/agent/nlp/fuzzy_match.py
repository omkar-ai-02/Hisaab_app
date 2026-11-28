"""
Fuzzy Employer Matcher — resolves spoken employer names to DB records.

Handles Devanagari <-> Roman transliteration and Indian honorific variants
(madam/mam/मैडम, sir/sahab/साहब, bai/बाई, ji/जी, sheth/शेठ, etc.), and enforces:
  - >= 90 : auto_matched
  - 70-89 : ambiguous (ask user e.g. "Sharma madam ya Sharma sir?")
  - < 70  : new_employer (proposed; created only upon draft confirmation)
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Literal

from rapidfuzz import fuzz

logger = logging.getLogger("hisaab.agent.fuzzy")

AUTO_MATCH_THRESHOLD = 90
MATCH_THRESHOLD = 70  # minimum score (0-100) to treat as a candidate match

# Lightweight Devanagari -> ASCII phonetic map for cross-script matching
_DEV_CONSONANTS: dict[str, str] = {
    "क": "k",
    "ख": "kh",
    "ग": "g",
    "घ": "gh",
    "ङ": "n",
    "च": "ch",
    "छ": "chh",
    "ज": "j",
    "झ": "jh",
    "ञ": "n",
    "ट": "t",
    "ठ": "th",
    "ड": "d",
    "ढ": "dh",
    "ण": "n",
    "त": "t",
    "थ": "th",
    "द": "d",
    "ध": "dh",
    "न": "n",
    "प": "p",
    "फ": "ph",
    "ब": "b",
    "भ": "bh",
    "म": "m",
    "य": "y",
    "र": "r",
    "ल": "l",
    "ळ": "l",
    "व": "v",
    "श": "sh",
    "ष": "sh",
    "स": "s",
    "ह": "h",
}
_DEV_VOWELS: dict[str, str] = {
    "अ": "a",
    "आ": "a",
    "इ": "i",
    "ई": "i",
    "उ": "u",
    "ऊ": "u",
    "ए": "e",
    "ऐ": "ai",
    "ओ": "o",
    "औ": "au",
    "अं": "an",
}
_DEV_MATRAS: dict[str, str] = {
    "ा": "a",
    "ि": "i",
    "ी": "i",
    "ु": "u",
    "ू": "u",
    "े": "e",
    "ै": "ai",
    "ो": "o",
    "ौ": "au",
    "ं": "n",
    "ँ": "n",
    "्": "",
    "ॉ": "o",
    "ॅ": "e",
}

_HONORIFIC_MAP: dict[str, str] = {
    "mam": "madam",
    "maam": "madam",
    "madam": "madam",
    "maadam": "madam",
    "maedam": "madam",
    "sahab": "sir",
    "sahib": "sir",
    "saheb": "sir",
    "sir": "sir",
    "sar": "sir",
    "bai": "bai",
    "ji": "ji",
    "jii": "ji",
    "bhai": "bhai",
    "bhau": "bhai",
    "didi": "didi",
    "bhabhi": "bhabhi",
    "sheth": "sheth",
    "seth": "sheth",
}


def _devanagari_to_latin(text: str) -> str:
    """Convert Devanagari characters to simple phonetic Latin for fuzzy matching."""
    out: list[str] = []
    n = len(text)
    for i, ch in enumerate(text):
        if ch in _DEV_CONSONANTS:
            out.append(_DEV_CONSONANTS[ch])
            nxt = text[i + 1] if i + 1 < n else ""
            # Inherent 'a' if not followed by a matra/virama/whitespace
            if nxt not in _DEV_MATRAS and nxt != "़" and nxt and nxt.strip() and i + 1 < n:
                out.append("a")
        elif ch in _DEV_VOWELS:
            out.append(_DEV_VOWELS[ch])
        elif ch in _DEV_MATRAS:
            out.append(_DEV_MATRAS[ch])
        elif ch in ("़", "ः"):
            continue
        else:
            out.append(ch)
    return "".join(out)


def normalize_employer_text(name: str) -> str:
    """Lowercase, transliterate Devanagari, and normalize honorific tokens."""
    latin = _devanagari_to_latin(name.lower().strip())
    latin = re.sub(r"[^a-z0-9\s]", " ", latin)
    tokens = [_HONORIFIC_MAP.get(tok, tok) for tok in latin.split() if tok]
    return " ".join(tokens)


_CANONICAL_HONORIFICS = set(_HONORIFIC_MAP.values())


def _strip_honorifics(norm_name: str) -> str:
    tokens = [t for t in norm_name.split() if t not in _CANONICAL_HONORIFICS]
    return " ".join(tokens)


@dataclass
class EmployerMatch:
    employer_id: str
    name: str
    score: float
    is_exact: bool
    default_rate: float | None = None
    rate_type: str = "daily"


@dataclass
class TieredEmployerMatch:
    tier: Literal["auto_matched", "ambiguous", "new_employer"]
    best: EmployerMatch | None
    candidates: list[EmployerMatch]


def _score_candidates(spoken_name: str, candidates: list[dict]) -> list[EmployerMatch]:
    spoken_norm = normalize_employer_text(spoken_name)
    spoken_base = _strip_honorifics(spoken_norm)
    best_by_id: dict[str, EmployerMatch] = {}

    for emp in candidates:
        eid = str(emp["id"])
        names = [emp["name"], *(emp.get("name_aliases") or [])]
        top_score = 0.0
        for cname in names:
            cnorm = normalize_employer_text(cname)
            score = float(fuzz.token_sort_ratio(spoken_norm, cnorm))
            # If full string has a different/missing honorific (e.g. "Sharma ji" vs
            # "Sharma madam" & "Sharma sir"), score base name in the 70-89 ambiguous band.
            cbase = _strip_honorifics(cnorm)
            if spoken_base and cbase and cnorm != spoken_norm:
                base_score = 0.82 * float(fuzz.token_sort_ratio(spoken_base, cbase))
                if base_score > score:
                    score = base_score
            if score > top_score:
                top_score = score

        rate_raw = emp.get("default_rate")
        match = EmployerMatch(
            employer_id=eid,
            name=emp["name"],
            score=top_score,
            is_exact=top_score >= 95,
            default_rate=float(rate_raw) if rate_raw is not None else None,
            rate_type=emp.get("rate_type") or "daily",
        )
        best_by_id[eid] = match

    return sorted(best_by_id.values(), key=lambda m: m.score, reverse=True)


def match_employer_tiered(spoken_name: str, candidates: list[dict]) -> TieredEmployerMatch:
    """
    Match spoken employer against user's employers with 3 confidence bands:
      - >= 90: auto_matched
      - 70..89: ambiguous (disambiguate between top matches)
      - < 70: new_employer
    """
    if not candidates or not spoken_name.strip():
        return TieredEmployerMatch(tier="new_employer", best=None, candidates=[])

    ranked = _score_candidates(spoken_name, candidates)
    top = ranked[0]
    if top.score >= AUTO_MATCH_THRESHOLD:
        # Check for near-tie above 90 (e.g. exact same base name, different honorifics)
        ties = [
            m for m in ranked if m.score >= AUTO_MATCH_THRESHOLD and abs(m.score - top.score) <= 2
        ]
        if len(ties) > 1 and not top.is_exact:
            return TieredEmployerMatch(tier="ambiguous", best=top, candidates=ties[:3])
        return TieredEmployerMatch(tier="auto_matched", best=top, candidates=[top])

    in_band = [m for m in ranked if m.score >= MATCH_THRESHOLD][:3]
    if in_band:
        return TieredEmployerMatch(tier="ambiguous", best=top, candidates=in_band)

    return TieredEmployerMatch(tier="new_employer", best=None, candidates=[])


def resolve_employer(
    spoken_name: str,
    candidates: list[dict],
    threshold: int = MATCH_THRESHOLD,
) -> EmployerMatch | None:
    """
    Backward-compatible best match resolver (>= threshold).
    Returns None if no match meets threshold.
    """
    if not candidates:
        return None
    ranked = _score_candidates(spoken_name, candidates)
    top = ranked[0]
    if top.score < threshold:
        logger.info("No employer match (best=%.1f < threshold=%d)", top.score, threshold)
        return None
    logger.info("Employer match resolved (score=%.1f)", top.score)
    return top
