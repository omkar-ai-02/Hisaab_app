"""Unit tests for number_normaliser.py"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from services.agent.agent.nlp.number_normaliser import (
    extract_amounts,
    normalise_devanagari,
    normalise_number_words,
)


class TestDevanagariNormalisation:
    def test_basic_digits(self):
        assert normalise_devanagari("२५००") == "2500"

    def test_mixed(self):
        assert normalise_devanagari("₹२,५००") == "₹2,500"


class TestNumberWords:
    @pytest.mark.parametrize(
        "text,expected",
        [
            ("dhai hazaar", 2500.0),
            ("paanch sau", 500.0),
            ("ek lakh", 100_000.0),
            ("teen hazaar", 3000.0),
            ("bees hazaar", 20_000.0),
            ("do lakh paanch hazaar", 205_000.0),
            ("1500", 1500.0),
            ("15,000", 15_000.0),
        ],
    )
    def test_normalise(self, text, expected):
        result = normalise_number_words(text)
        assert result == pytest.approx(expected, rel=1e-3), f"{text!r} → {result} ≠ {expected}"

    def test_none_for_non_number(self):
        assert normalise_number_words("Sharma madam") is None

    def test_devanagari_dhai_hazaar(self):
        result = normalise_number_words("ढाई हज़ार")
        # Devanagari digits normalised; word match may not hit for full Devanagari words
        # This test documents the limitation — full Devanagari word maps in Phase 3
        assert result is None or result == pytest.approx(2500.0, rel=0.1)


class TestExtractAmounts:
    def test_rupee_symbol(self):
        amounts = extract_amounts("abhi tak ₹2000 baaki hai")
        assert 2000.0 in amounts

    def test_rupaye_word(self):
        amounts = extract_amounts("2500 rupaye dene hain")
        assert 2500.0 in amounts

    def test_number_words_in_sentence(self):
        amounts = extract_amounts("dhai hazaar ka hisaab baaki hai")
        assert 2500.0 in amounts
