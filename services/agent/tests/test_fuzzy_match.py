"""Unit tests for fuzzy_match.py"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from services.agent.agent.nlp.fuzzy_match import resolve_employer

CANDIDATES = [
    {"id": "uuid-1", "name": "Sharma Madam", "name_aliases": ["sharma mam", "sharma ji"]},
    {"id": "uuid-2", "name": "Verma Sir", "name_aliases": ["verma sahab"]},
    {"id": "uuid-3", "name": "Gupta Bhabhi", "name_aliases": ["gupta didi"]},
]


class TestFuzzyMatch:
    @pytest.mark.parametrize(
        "spoken,expected_id",
        [
            ("Sharma madam", "uuid-1"),
            ("sharma mam", "uuid-1"),
            ("sharma ji", "uuid-1"),
            ("Sharma", "uuid-1"),
            ("verma sahab", "uuid-2"),
            ("Verma Sir", "uuid-2"),
            ("gupta didi", "uuid-3"),
            ("Gupta Bhabhi", "uuid-3"),
        ],
    )
    def test_matches(self, spoken, expected_id):
        result = resolve_employer(spoken, CANDIDATES)
        assert result is not None, f"No match for {spoken!r}"
        assert (
            result.employer_id == expected_id
        ), f"{spoken!r} → {result.employer_id} (score={result.score:.1f}), expected {expected_id}"

    def test_no_match_for_unknown(self):
        result = resolve_employer("Chaudhary sahab", CANDIDATES)
        assert result is None

    def test_empty_candidates(self):
        assert resolve_employer("Sharma", []) is None

    def test_exact_match_flag(self):
        result = resolve_employer("Sharma Madam", CANDIDATES)
        assert result is not None
        assert result.is_exact  # score >= 95
