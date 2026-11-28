"""Validate all KB cards, rules, and minimum wage JSON files."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CARDS_DIR = ROOT / "kb" / "cards"
RULES_PATH = ROOT / "kb" / "rules" / "schemes_rules.json"
MIN_WAGE_PATH = ROOT / "kb" / "minimum_wage.json"

VALID_SCHEMES = {
    "e_shram",
    "pm_sym",
    "pmjjby",
    "pmsby",
    "ayushman_bharat",
    "bocw",
    "minimum_wage",
}
VALID_INTENTS = {
    "what_is",
    "eligibility",
    "benefits",
    "how_to_apply",
    "documents",
    "cost",
    "helpline",
    "exclusions",
}
MAX_SPOKEN_WORDS = 45


def word_count(text: str) -> int:
    return len([w for w in text.strip().split() if w])


def validate_all() -> tuple[int, list[str]]:
    errors: list[str] = []
    seen_ids: set[str] = set()
    card_files = sorted(CARDS_DIR.glob("*.json"))
    if not card_files:
        errors.append(f"No card files found in {CARDS_DIR}")

    total_cards = 0
    for cf in card_files:
        try:
            cards = json.loads(cf.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{cf.name}: invalid JSON ({exc})")
            continue
        if not isinstance(cards, list):
            errors.append(f"{cf.name}: top-level must be a list")
            continue

        for card in cards:
            total_cards += 1
            cid = card.get("id", "<missing>")
            if cid in seen_ids:
                errors.append(f"{cf.name}: duplicate id '{cid}'")
            seen_ids.add(cid)

            if card.get("scheme") not in VALID_SCHEMES:
                errors.append(f"{cid}: invalid scheme '{card.get('scheme')}'")
            if card.get("intent") not in VALID_INTENTS:
                errors.append(f"{cid}: invalid intent '{card.get('intent')}'")

            for req_key in ("source_url", "fetched_at", "last_verified"):
                if not card.get(req_key):
                    errors.append(f"{cid}: missing required '{req_key}'")
            if not isinstance(card.get("verified"), bool):
                errors.append(f"{cid}: 'verified' must be boolean")

            for lang_field in ("spoken_en", "spoken_hi", "spoken_mr"):
                txt = card.get(lang_field, "")
                if not txt or not isinstance(txt, str):
                    errors.append(f"{cid}: missing '{lang_field}'")
                elif word_count(txt) > MAX_SPOKEN_WORDS:
                    errors.append(
                        f"{cid}: '{lang_field}' exceeds {MAX_SPOKEN_WORDS} words "
                        f"({word_count(txt)})"
                    )

    if not RULES_PATH.is_file():
        errors.append(f"Missing rules file: {RULES_PATH}")
    else:
        rules = json.loads(RULES_PATH.read_text(encoding="utf-8"))
        if not rules.get("schemes"):
            errors.append("schemes_rules.json must contain non-empty 'schemes'")

    if not MIN_WAGE_PATH.is_file():
        errors.append(f"Missing minimum_wage file: {MIN_WAGE_PATH}")
    else:
        rows = json.loads(MIN_WAGE_PATH.read_text(encoding="utf-8"))
        for i, row in enumerate(rows):
            if not row.get("source_url"):
                errors.append(f"minimum_wage[{i}]: missing source_url")
            if not isinstance(row.get("verified"), bool):
                errors.append(f"minimum_wage[{i}]: 'verified' must be boolean")

    return total_cards, errors


if __name__ == "__main__":
    n, errs = validate_all()
    if errs:
        print("KB VALIDATION FAILED:")
        for e in errs:
            print(f"  - {e}")
        sys.exit(1)
    print(f"KB VALIDATION OK: {n} cards validated across {len(VALID_SCHEMES)} schemes.")
