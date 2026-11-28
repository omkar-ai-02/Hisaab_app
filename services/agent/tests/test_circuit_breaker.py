"""
Unit tests for the in-process circuit breaker (agent.circuit_breaker).
"""

from __future__ import annotations

import time

import pytest

from agent import circuit_breaker as cb


@pytest.fixture(autouse=True)
def reset_breakers():
    """Ensure a clean state before every test."""
    cb.reset_all()
    yield
    cb.reset_all()


class TestCircuitBreaker:
    def test_new_provider_is_closed(self):
        assert cb.is_open("groq:qwen/qwen3.8-27b", cooldown_sec=300.0) is False

    def test_record_failure_opens_circuit(self):
        cb.record_failure("groq:qwen/qwen3.8-27b")
        assert cb.is_open("groq:qwen/qwen3.8-27b", cooldown_sec=300.0) is True

    def test_record_success_closes_circuit(self):
        cb.record_failure("groq:qwen/qwen3.8-27b")
        cb.record_success("groq:qwen/qwen3.8-27b")
        assert cb.is_open("groq:qwen/qwen3.8-27b", cooldown_sec=300.0) is False

    def test_circuit_half_opens_after_cooldown(self, monkeypatch):
        """After cooldown expires the circuit is half-open (returns False → allow probe)."""
        cb.record_failure("sarvam:sarvam-105b-conversations")
        # Fake time: 301 seconds later
        fake_now = time.time() + 301.0
        monkeypatch.setattr(cb, "time", type("T", (), {"time": staticmethod(lambda: fake_now)})())
        # Re-import the module-level `time` reference
        import agent.circuit_breaker as _cb_mod

        orig_time = _cb_mod.time
        _cb_mod.time = type("T", (), {"time": staticmethod(lambda: fake_now)})()
        try:
            assert _cb_mod.is_open("sarvam:sarvam-105b-conversations", cooldown_sec=300.0) is False
        finally:
            _cb_mod.time = orig_time

    def test_multiple_providers_independent(self):
        cb.record_failure("groq:primary")
        assert cb.is_open("groq:primary", cooldown_sec=300.0) is True
        assert cb.is_open("groq:secondary", cooldown_sec=300.0) is False

    def test_filter_available_skips_open(self):
        cb.record_failure("bad_provider")
        providers = [("bad_provider", "pA"), ("good_provider", "pB")]
        result = list(cb.filter_available(providers, cooldown_sec=300.0))
        assert result == [("good_provider", "pB")]

    def test_filter_available_all_open_yields_nothing(self):
        cb.record_failure("p1")
        cb.record_failure("p2")
        providers = [("p1", "A"), ("p2", "B")]
        result = list(cb.filter_available(providers, cooldown_sec=300.0))
        assert result == []

    def test_reset_all_clears_state(self):
        cb.record_failure("x")
        cb.record_failure("y")
        cb.reset_all()
        assert cb.is_open("x", cooldown_sec=300.0) is False
        assert cb.is_open("y", cooldown_sec=300.0) is False

    def test_success_on_unknown_provider_is_noop(self):
        """record_success on a provider that never failed should not error."""
        cb.record_success("never_failed_provider")
        assert cb.is_open("never_failed_provider", cooldown_sec=300.0) is False
