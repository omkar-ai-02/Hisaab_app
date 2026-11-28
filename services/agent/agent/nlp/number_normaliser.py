"""
Number Normaliser — Hindi, Marathi, Hinglish, and English number words -> Decimal.

Used both for parsing amounts/hours from transcripts and for hard-gating LLM
tool arguments (every number passed by the LLM must come from the user's
transcript or be computed in Python).
"""

from __future__ import annotations

import re
from contextlib import suppress
from decimal import Decimal, InvalidOperation

# ── Digit mappings ────────────────────────────────────────────────────────────
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Word -> numeric value (Romanised + Devanagari Hindi/Marathi + English)
WORD_VALUES: dict[str, float] = {
    # Units (Hindi / Hinglish)
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "che": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    # Teens & tens (Hindi / Hinglish)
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
    "bees": 20,
    "tees": 30,
    "chaalees": 40,
    "chalis": 40,
    "pachaas": 50,
    "pachas": 50,
    "saath": 60,
    "sattar": 70,
    "assi": 80,
    "nabbe": 90,
    # Multipliers
    "sau": 100,
    "hazaar": 1_000,
    "hajar": 1_000,
    "lakh": 100_000,
    "crore": 10_000_000,
    # Special fractions (standalone or multiplier base)
    "dhai": 2.5,
    "dedh": 1.5,
    "aadha": 0.5,
    "adha": 0.5,
    "paune": -0.25,
    "sawa": 0.25,
    # Marathi Romanised variants
    "don": 2,
    "tin": 3,
    "pach": 5,
    "saha": 6,
    "sat": 7,
    "nav": 9,
    "daha": 10,
    "vis": 20,
    "tis": 30,
    "pannas": 50,
    "shambhar": 100,
    "deed": 1.5,
    "adich": 2.5,
    "ardha": 0.5,
    "pavne": -0.25,
    "savva": 0.25,
    # Devanagari Hindi + Marathi
    "एक": 1,
    "दो": 2,
    "दोन": 2,
    "तीन": 3,
    "चार": 4,
    "पांच": 5,
    "पाँच": 5,
    "छह": 6,
    "सहा": 6,
    "सात": 7,
    "आठ": 8,
    "नौ": 9,
    "नऊ": 9,
    "दस": 10,
    "दहा": 10,
    "ग्यारह": 11,
    "बारह": 12,
    "तेरह": 13,
    "चौदह": 14,
    "पंद्रह": 15,
    "पंधरा": 15,
    "सोलह": 16,
    "सत्रह": 17,
    "अठारह": 18,
    "उन्नीस": 19,
    "बीस": 20,
    "वीस": 20,
    "तीस": 30,
    "चालीस": 40,
    "चाळीस": 40,
    "पचास": 50,
    "पन्नास": 50,
    "साठ": 60,
    "सत्तर": 70,
    "अस्सी": 80,
    "नब्बे": 90,
    "सौ": 100,
    "शंभर": 100,
    "हजार": 1_000,
    "हज़ार": 1_000,
    "लाख": 100_000,
    "करोड़": 10_000_000,
    "कोटी": 10_000_000,
    "ढाई": 2.5,
    "अडीच": 2.5,
    "डेढ़": 1.5,
    "डेढ": 1.5,
    "दीड": 1.5,
    "आधा": 0.5,
    "अर्धा": 0.5,
    "पौने": -0.25,
    "पावणे": -0.25,
    "सवा": 0.25,
    "सव्वा": 0.25,
    "दीडशे": 150,
    "अडीचशे": 250,
    # English words
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "hundred": 100,
    "thousand": 1_000,
    "half": 0.5,
}

MULTIPLIERS = {
    "hazaar",
    "hajar",
    "lakh",
    "crore",
    "sau",
    "shambhar",
    "हजार",
    "हज़ार",
    "लाख",
    "करोड़",
    "कोटी",
    "सौ",
    "शंभर",
    "hundred",
    "thousand",
}

FRACTION_PREFIXES: dict[str, float] = {
    "sawa": 0.25,
    "savva": 0.25,
    "सवा": 0.25,
    "सव्वा": 0.25,
    "sadhe": 0.5,
    "saadhe": 0.5,
    "साढ़े": 0.5,
    "साडे": 0.5,
    "paune": -0.25,
    "pavne": -0.25,
    "पौने": -0.25,
    "पावणे": -0.25,
}


def normalise_devanagari(text: str) -> str:
    """Convert Devanagari digit characters to ASCII digits."""
    return text.translate(DEVANAGARI_DIGITS)


def _strip_punct(token: str) -> str:
    return token.strip(".,!?;:\"'()[]{}।॥₹")


def normalise_number_words(text: str) -> float | None:
    """
    Parse a Hindi/Marathi/Hinglish/English number phrase to a float.
    Handles compound fractions ("साढ़े तीन", "सव्वा दोन", "पौने तीन", "अडीच हजार", "डेढ़ सौ").
    """
    text = normalise_devanagari(text.strip().lower())
    plain = re.sub(r"[,\s]", "", text)
    if re.fullmatch(r"\d+(\.\d+)?", plain):
        return float(plain)

    raw_tokens = [_strip_punct(t) for t in re.split(r"\s+", text)]
    tokens = [t for t in raw_tokens if t]
    if not tokens:
        return None

    total: float = 0.0
    current: float = 0.0
    pending_frac: float | None = None
    matched_any = False

    for token in tokens:
        clean = token.replace(",", "")
        if re.fullmatch(r"\d+(\.\d+)?", clean):
            val = float(clean)
            if pending_frac is not None:
                val = val + pending_frac
                pending_frac = None
            current = val
            matched_any = True
            continue

        if token in FRACTION_PREFIXES:
            pending_frac = FRACTION_PREFIXES[token]
            matched_any = True
            continue

        val = WORD_VALUES.get(token)
        if val is None:
            # Non-number token breaks partial phrase unless we haven't started
            if matched_any:
                break
            return None

        matched_any = True
        if token in MULTIPLIERS:
            if pending_frac is not None:
                # e.g. "sawa sau" -> 125, "sadhe teen" handled before, "paune hazaar" -> 750
                base = 1.0 + pending_frac if current == 0 else current + pending_frac
                pending_frac = None
                current = base * val
            else:
                if current == 0:
                    current = 1.0
                current *= val
            total += current
            current = 0.0
        else:
            if pending_frac is not None:
                val = val + pending_frac
                pending_frac = None
            current += val

    if pending_frac is not None and current == 0 and total == 0 and pending_frac > 0:
        current = 1.0 + pending_frac

    total += current
    return total if (matched_any and total > 0) else None


def extract_amounts(text: str) -> list[float]:
    """
    Extract monetary amounts (>= 10) from mixed Hindi/Marathi/Hinglish text.
    Preserved for compatibility with existing callers/tests.
    """
    results: list[float] = []
    text_norm = normalise_devanagari(text)

    for m in re.finditer(
        r"(?:₹|rs\.?|rupees?|rupaye?)\s*([\d,]+(?:\.\d+)?)", text_norm, re.IGNORECASE
    ):
        results.append(float(m.group(1).replace(",", "")))

    for m in re.finditer(r"\b([\d,]+(?:\.\d+)?)\b", text_norm):
        val = float(m.group(1).replace(",", ""))
        if val >= 10:
            results.append(val)

    tokens = [_strip_punct(t) for t in text_norm.split()]
    tokens = [t for t in tokens if t]
    for size in range(4, 0, -1):
        for i in range(len(tokens) - size + 1):
            phrase = " ".join(tokens[i : i + size])
            if not any(_is_number_token(t) for t in tokens[i : i + size]):
                continue
            if not all(_is_number_token(t) for t in tokens[i : i + size]):
                continue
            val = normalise_number_words(phrase)
            if val is not None and val >= 10:
                results.append(val)

    seen: set[float] = set()
    unique: list[float] = []
    for v in results:
        if v not in seen:
            seen.add(v)
            unique.append(v)
    return unique


def _is_number_token(tok: str) -> bool:
    t = _strip_punct(tok).lower().replace(",", "")
    if not t:
        return False
    if re.fullmatch(r"\d+(\.\d+)?", t):
        return True
    return t in WORD_VALUES or t in FRACTION_PREFIXES


def _to_decimal(val: float | int | str | Decimal) -> Decimal:
    try:
        d = Decimal(str(val)).normalize()
        # Avoid scientific notation mismatch like Decimal('2E+3') vs Decimal('2000')
        return d
    except InvalidOperation:
        return Decimal("0")


def extract_all_numbers(text: str) -> set[Decimal]:
    """
    Extract ALL numbers (including single-digit hours/days, decimals, fractions,
    and Hindi/Marathi/Hinglish number phrases) as normalized Decimals.

    Used as the strict source-of-truth set for validating LLM tool arguments.
    """
    found: set[Decimal] = set()
    norm = normalise_devanagari(text)

    # 1. Explicit currency or numeric literals (including decimals like 3.5 or 1,50,000)
    for m in re.finditer(r"(?<![A-Za-z])(\d[\d,]*(?:\.\d+)?)(?![A-Za-z])", norm):
        raw = m.group(1).replace(",", "")
        with suppress(InvalidOperation):
            found.add(Decimal(raw))

    # 2. Pure number-word spans (maximal contiguous runs + sub-spans)
    tokens = [_strip_punct(t) for t in norm.split()]
    tokens = [t for t in tokens if t]

    # Maximal contiguous number runs so "do lakh paanch hazaar" yields 205000, not just parts
    i = 0
    while i < len(tokens):
        if not _is_number_token(tokens[i]):
            i += 1
            continue
        j = i
        while j < len(tokens) and _is_number_token(tokens[j]):
            j += 1
        span = tokens[i:j]
        full_val = normalise_number_words(" ".join(span))
        if full_val is not None:
            found.add(_to_decimal(full_val))
        # Also evaluate 1..4 token sub-windows in case two separate numbers sit adjacent
        for size in range(min(4, len(span)), 0, -1):
            for k in range(len(span) - size + 1):
                sub_val = normalise_number_words(" ".join(span[k : k + size]))
                if sub_val is not None:
                    found.add(_to_decimal(sub_val))
        i = j

    return found


def number_in_transcript(value: Decimal | float | int | str, allowed: set[Decimal]) -> bool:
    """Return True if `value` matches any Decimal in `allowed` (handles -value for adjustments)."""
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return False
    if not dec.is_finite():
        return False
    target = _to_decimal(abs(dec))
    return any(a == target for a in allowed)
