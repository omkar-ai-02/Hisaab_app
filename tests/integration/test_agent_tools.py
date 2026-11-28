"""
Integration tests for agent tools — uses mocked Supabase and providers.
Implemented fully in Phase 3.
"""

# Phase 3 will add:
# - test_propose_entry_creates_draft()
# - test_confirm_entry_changes_status()
# - test_get_dues_uses_sql_not_llm()
# - test_correction_flow_replaces_draft()


class TestAgentToolStubs:
    def test_tools_module_importable(self):
        from services.agent.agent.tools import __all__

        assert "propose_entry" in __all__
        assert "confirm_entry" in __all__
        assert "get_dues" in __all__

    def test_schemas_importable(self):
        from packages.shared.schemas import ConfirmEntryResult, DuesResult, ProposeEntryInput

        # Verify Pydantic v2 models are valid
        entry = ProposeEntryInput(
            employer="Sharma madam",
            work_date="2026-11-25",
            hours=4.0,
            amount_earned=500.0,
            amount_paid=0.0,
        )
        assert entry.amount_earned == 500.0
        assert ConfirmEntryResult is not None
        assert DuesResult is not None
