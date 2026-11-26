"""
Language Detector — per-turn language detection for Hindi/Marathi/English/Hinglish.
Phase 2 will integrate this into the voice pipeline.
"""

from __future__ import annotations

import re

from packages.shared.schemas import Language

# Simple script-based heuristics (fast, no model needed for MVP)
DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

# Marathi-specific words not common in Hindi
MARATHI_MARKERS = {
    "आहे",
    "नाही",
    "काय",
    "कसे",
    "मला",
    "तुम्हाला",
    "हे",
    "ते",
    "मी",
    "aahe",
    "nahi",
    "mala",
    "tumhala",
    "kay",
    "kase",
}

HINDI_MARKERS = {
    "है",
    "हैं",
    "नहीं",
    "मैं",
    "आप",
    "हम",
    "वो",
    "यह",
    "वह",
    "hai",
    "hain",
    "nahi",
    "main",
    "aap",
    "hum",
    "wo",
    "yeh",
}


def detect_language(text: str) -> Language:
    """
    Detect the primary language of a voice turn.
    Returns: Language.HINDI | Language.MARATHI | Language.ENGLISH | Language.HINGLISH
    """
    text_lower = text.lower()
    words = set(text_lower.split())

    has_devanagari = bool(DEVANAGARI_RE.search(text))
    has_latin = bool(re.search(r"[a-zA-Z]", text))

    marathi_score = len(words & MARATHI_MARKERS)
    hindi_score = len(words & HINDI_MARKERS)

    if has_devanagari and has_latin:
        return Language.HINGLISH
    if has_devanagari:
        if marathi_score > hindi_score:
            return Language.MARATHI
        return Language.HINDI
    if has_latin:
        # Romanised Hindi/Marathi vs English
        if marathi_score > 0:
            return Language.MARATHI
        if hindi_score > 0 or any(w in text_lower for w in ["hai", "hain", "baaki", "kaam"]):
            return Language.HINGLISH
        return Language.ENGLISH
    return Language.HINDI  # default for Indian users
