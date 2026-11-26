"""
Number Normaliser — Hindi/Marathi/Hinglish number words → int/float
Phase 3 will expand this significantly.
"""

from __future__ import annotations

import re

# ── Digit mappings ────────────────────────────────────────────────────────────
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Word → value maps (Hindi + Marathi shared)
WORD_VALUES: dict[str, float] = {
    # Units
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "paanch": 5,
    "chhe": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    # Teens
    "das": 10,
    "gyarah": 11,
    "barah": 12,
    "terah": 13,
    "chaudah": 14,
    "pandrah": 15,
    "solah": 16,
    "satrah": 17,
    "atharah": 18,
    "unnees": 19,
    # Tens
    "bees": 20,
    "tees": 30,
    "chaalees": 40,
    "pachaas": 50,
    "saath": 60,
    "sattar": 70,
    "assi": 80,
    "nabbe": 90,
    # Hundreds / thousands
    "sau": 100,
    "hazaar": 1_000,
    "lakh": 100_000,
    "crore": 10_000_000,
    # Special forms
    "dhai": 2.5,  # ढाई = 2.5
    "dedh": 1.5,  # डेढ़ = 1.5
    "aadha": 0.5,  # आधा = 0.5
    "paune": -0.25,  # पौने (prefix: 3 paune = 2.75)
    "sawa": 0.25,  # सवा  (prefix: sawa teen = 3.25)
    # Marathi variants
    "tin": 3,
    "char": 4,
    "pach": 5,
    "saha": 6,
    "sat": 7,
    "aath": 8,
    "nav": 9,
    "daha": 10,
    "shambhar": 100,
    "hajar": 1_000,
    "lakh": 100_000,
}

MULTIPLIERS = {"hazaar", "hajar", "lakh", "crore", "sau", "shambhar"}


def normalise_devanagari(text: str) -> str:
    """Convert Devanagari digit characters to ASCII digits."""
    return text.translate(DEVANAGARI_DIGITS)


def normalise_number_words(text: str) -> float | None:
    """
    Try to parse a Hindi/Marathi number phrase to a float.
    Returns None if the text does not look like a number phrase.

    Examples:
      "dhai hazaar"   → 2500.0
      "paanch sau"    → 500.0
      "ek lakh"       → 100000.0
      "15 hazaar"     → 15000.0
    """
    text = text.strip().lower()
    text = normalise_devanagari(text)

    # If it's already a plain number (possibly with commas)
    plain = re.sub(r"[,\s]", "", text)
    if re.fullmatch(r"\d+(\.\d+)?", plain):
        return float(plain)

    # Tokenise and fold
    tokens = re.split(r"\s+", text)
    total: float = 0.0
    current: float = 0.0
    for token in tokens:
        # Try numeric token first
        clean = re.sub(r"[,]", "", token)
        if re.fullmatch(r"\d+(\.\d+)?", clean):
            current = float(clean)
            continue
        val = WORD_VALUES.get(token)
        if val is None:
            continue
        if token in MULTIPLIERS:
            if current == 0:
                current = 1
            current *= val
            total += current
            current = 0.0
        else:
            current += val

    total += current
    return total if total > 0 else None


def extract_amounts(text: str) -> list[float]:
    """
    Extract all monetary amounts from a mixed text string.
    Handles: "₹2500", "2500 rupaye", "dhai hazaar rupaye", "15,000"
    """
    results: list[float] = []
    text = normalise_devanagari(text)

    # Pattern 1: explicit ₹ or Rs. followed by number
    for m in re.finditer(r"(?:₹|rs\.?|rupees?|rupaye?)\s*([\d,]+(?:\.\d+)?)", text, re.IGNORECASE):
        results.append(float(m.group(1).replace(",", "")))

    # Pattern 2: bare numbers (e.g., "2500 baaki hai")
    for m in re.finditer(r"\b([\d,]+)\b", text):
        val = float(m.group(1).replace(",", ""))
        if val >= 10:  # ignore single digits (likely hours or days)
            results.append(val)

    # Pattern 3: number words
    # Try sliding window of 1-4 tokens
    tokens = text.split()
    for size in range(4, 0, -1):
        for i in range(len(tokens) - size + 1):
            phrase = " ".join(tokens[i : i + size])
            val = normalise_number_words(phrase)
            if val and val >= 10:
                results.append(val)

    # Deduplicate while preserving order
    seen: set[float] = set()
    unique: list[float] = []
    for v in results:
        if v not in seen:
            seen.add(v)
            unique.append(v)
    return unique
