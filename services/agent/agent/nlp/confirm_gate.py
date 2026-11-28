"""
Hard Confirmation Gate — deterministic consent check enforced in Python.

`confirm_entry` succeeds ONLY when:
  1. A non-expired draft exists in the active session
  2. The user's most recent transcript contains an explicit affirmative from
     our hi/mr/en/Hinglish lexicon
  3. The transcript contains NO negation and NO new number (a number indicates a
     correction or new entry, never plain confirmation)
"""

from __future__ import annotations

import re

from agent.nlp.number_normaliser import extract_all_numbers

AFFIRMATIVE_LEXICON: set[str] = {
    # Hindi / Hinglish
    "haan",
    "ha",
    "han",
    "hanji",
    "haanji",
    "sahi",
    "sahi hai",
    "theek",
    "theek hai",
    "thik",
    "thik hai",
    "bilkul",
    "kar do",
    "kardo",
    "likh do",
    "likhdo",
    "save kar do",
    "save kardo",
    "pakka",
    "हाँ",
    "हां",
    "हाँ जी",
    "सही",
    "सही है",
    "ठीक",
    "ठीक है",
    "बिल्कुल",
    "कर दो",
    "लिख दो",
    # Marathi
    "हो",
    "होय",
    "बरोबर",
    "बरोबर आहे",
    "ठीक आहे",
    "करा",
    "नोंदवा",
    "chalel",
    "barobar",
    "barobar aahe",
    "ho",
    "hoy",
    "kara",
    # English
    "yes",
    "yeah",
    "yep",
    "yup",
    "ok",
    "okay",
    "correct",
    "confirm",
    "confirmed",
    "sure",
    "right",
    "go ahead",
    "save it",
}

NEGATION_WORDS: set[str] = {
    "nahi",
    "nahin",
    "na",
    "naa",
    "no",
    "not",
    "nope",
    "never",
    "mat",
    "ruko",
    "galat",
    "wrong",
    "change",
    "cancel",
    "badlo",
    "nako",
    "chuk",
    "नहीं",
    "नाही",
    "नको",
    "गलत",
    "चूक",
    "बदल",
    "रुको",
    "मत",
}


def is_explicit_affirmative(transcript: str) -> tuple[bool, str | None]:
    """
    Validate user consent strictly from transcript text.

    Returns `(True, None)` on explicit affirmative; otherwise `(False, reason)`.
    """
    text = (transcript or "").strip()
    if not text:
        return False, "empty_transcript"

    # Reject any utterance carrying a number (e.g. "haan 2500" is a correction)
    if extract_all_numbers(text):
        return False, "contains_number"

    cleaned = re.sub(r"[.,!?;:\"'()\[\]{}।॥]", " ", text.lower())
    tokens = cleaned.split()
    if not tokens:
        return False, "empty_transcript"

    # Reject if any negation token is present
    if any(tok in NEGATION_WORDS for tok in tokens):
        return False, "contains_negation"

    # Check single tokens and 2-word / 3-word phrases against affirmative lexicon
    for size in (3, 2, 1):
        for i in range(len(tokens) - size + 1):
            phrase = " ".join(tokens[i : i + size])
            if phrase in AFFIRMATIVE_LEXICON:
                return True, None

    return False, "no_affirmative_phrase"
