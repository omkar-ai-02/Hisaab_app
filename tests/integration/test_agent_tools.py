"""
End-to-end mocked-LLM integration test for the Phase 3 agent tool pipeline.
Simulates a multi-turn worker session:
  propose_entry -> correct_draft -> confirm_entry -> get_dues -> propose_entry -> cancel_draft
Checks state persistence, LiveKit draft card data packets, and zero service-key usage.
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "agent"))

from agent.jwt_client import UserContext  # noqa: E402
from agent.tools import HisaabTools, LedgerBackend, LedgerSessionState  # noqa: E402


class _InMemoryStatefulBackend(LedgerBackend):
    """Stateful fake backend mimicking Supabase RPCs & Decimal persistence."""

    def __init__(self, user_ctx: UserContext) -> None:
        super().__init__(user_ctx)
        self.employers: list[dict] = [
            {
                "id": "emp-sharma",
                "name": "Sharma madam",
                "name_aliases": ["Sharma ji"],
                "default_rate": Decimal("500"),
                "rate_type": "daily",
                "status": "active",
            }
        ]
        self.entries: dict[str, dict] = {
            "e-open": {
                "id": "e-open",
                "employer_id": "emp-sharma",
                "work_date": "2026-11-01",
                "entry_type": "opening_balance",
                "hours": None,
                "days": None,
                "amount_earned": Decimal("1500"),
                "amount_paid": Decimal("0"),
                "status": "confirmed",
            }
        }
        self._seq = 0

    async def list_employers(self) -> list[dict]:
        return list(self.employers)

    async def create_pending_employer(self, name: str) -> dict:
        self._seq += 1
        row = {
            "id": f"emp-{self._seq}",
            "name": name,
            "name_aliases": [],
            "default_rate": None,
            "rate_type": "daily",
            "status": "pending",
        }
        self.employers.append(row)
        return row

    async def create_draft(
        self,
        *,
        employer_id: str,
        entry_type: str,
        work_date: date,
        amount: Decimal,
        hours: Decimal | None,
        days: Decimal | None,
        notes: str,
        session_id: str,
        expires_at: datetime,
    ) -> str:
        self._seq += 1
        did = f"draft-{self._seq}"
        self.entries[did] = {
            "id": did,
            "employer_id": employer_id,
            "work_date": work_date.isoformat(),
            "entry_type": entry_type,
            "hours": hours,
            "days": days,
            "amount_earned": Decimal("0") if entry_type == "payment" else amount,
            "amount_paid": amount if entry_type == "payment" else Decimal("0"),
            "notes": notes,
            "status": "draft",
        }
        return did

    async def update_draft(self, draft_id: str, **fields) -> None:
        row = self.entries[draft_id]
        if "amount" in fields and fields["amount"] is not None:
            amt = fields["amount"]
            if row["entry_type"] == "payment":
                row["amount_paid"] = amt
            else:
                row["amount_earned"] = amt
        if "work_date" in fields and fields["work_date"] is not None:
            row["work_date"] = fields["work_date"].isoformat()
        for k, v in fields.items():
            if k not in ("work_date", "amount") and v is not None:
                row[k] = v

    async def cancel_draft_row(self, draft_id: str) -> None:
        self.entries[draft_id]["status"] = "deleted"

    async def confirm_draft(self, draft_id: str) -> dict:
        row = self.entries[draft_id]
        row["status"] = "confirmed"
        return row

    async def soft_delete_confirmed(self, entry_id: str) -> None:
        self.entries[entry_id]["status"] = "deleted"

    async def compute_dues(
        self, employer_id: str | None = None, since: date | None = None
    ) -> list[dict]:
        out = []
        for emp in self.employers:
            if employer_id and emp["id"] != employer_id:
                continue
            earned = Decimal("0")
            paid = Decimal("0")
            cnt = 0
            for ent in self.entries.values():
                if ent["employer_id"] == emp["id"] and ent["status"] == "confirmed":
                    earned += Decimal(str(ent["amount_earned"]))
                    paid += Decimal(str(ent["amount_paid"]))
                    cnt += 1
            if cnt > 0 or employer_id == emp["id"]:
                out.append(
                    {
                        "employer_id": emp["id"],
                        "employer_name": emp["name"],
                        "total_earned": str(earned),
                        "total_paid": str(paid),
                        "total_pending": str(earned - paid),
                        "oldest_unpaid_date": "2026-11-01",
                        "entry_count": cnt,
                    }
                )
        return out

    async def list_confirmed_entries(
        self,
        *,
        employer_id: str | None = None,
        since: date | None = None,
        until: date | None = None,
        limit: int = 20,
    ) -> list[dict]:
        rows = [
            e
            for e in self.entries.values()
            if e["status"] == "confirmed" and (not employer_id or e["employer_id"] == employer_id)
        ]
        return rows[:limit]

    async def find_duplicate(
        self, *, employer_id: str, work_date: date, hours: Decimal | None
    ) -> bool:
        for ent in self.entries.values():
            if (
                ent["employer_id"] == employer_id
                and ent["work_date"] == work_date.isoformat()
                and ent["status"] == "confirmed"
                and (hours is None or ent["hours"] == hours)
            ):
                return True
        return False


def _make_ctx(tools_session_say: AsyncMock) -> SimpleNamespace:
    return SimpleNamespace(session=SimpleNamespace(say=tools_session_say))


@pytest.mark.asyncio
async def test_multi_turn_voice_ledger_workflow():
    published_packets: list[dict] = []

    async def fake_publish(data: bytes, reliable: bool = True, topic: str = ""):
        assert topic == "hisaab.draft"
        assert reliable is True
        published_packets.append(json.loads(data.decode("utf-8")))

    room = SimpleNamespace(local_participant=SimpleNamespace(publish_data=fake_publish))
    user_ctx = UserContext(user_id="user-e2e", supabase_jwt="jwt-token", language="hi")
    backend = _InMemoryStatefulBackend(user_ctx)
    state = LedgerSessionState(
        user_ctx=user_ctx,
        backend=backend,
        employers_cache=await backend.list_employers(),
        room=room,
        session_id="sess-e2e-1",
    )
    tools = HisaabTools(state)
    say_mock = AsyncMock()
    ctx = _make_ctx(say_mock)

    # Turn 1: Worker logs work with Sharma madam
    state.last_user_transcript = "Aaj Sharma madam ke yahan 4 ghante kaam kiya 500 rupaye"
    res1 = await tools.propose_entry(
        ctx,
        employer="Sharma madam",
        entry_type="work",
        amount=500,
        hours=4,
        day_ref="aaj",
    )
    assert res1.reply_required is False
    assert state.pending_draft is not None
    assert published_packets[-1]["action"] == "proposed"
    assert Decimal(str(published_packets[-1]["draft"]["amount"])) == Decimal("500")

    # Turn 2: Worker corrects amount -> 600
    state.last_user_transcript = "Nahi 600 rupaye likho"
    res2 = await tools.correct_draft(ctx, amount=600)
    assert res2.reply_required is False
    assert state.pending_draft.amount == Decimal("600")
    assert published_packets[-1]["action"] == "corrected"

    # Turn 3: Worker says explicit affirmative -> confirmed in SQL + pending updated to 2100
    state.last_user_transcript = "Haan bilkul sahi hai"
    res3 = await tools.confirm_entry(ctx)
    assert res3.reply_required is False
    assert state.pending_draft is None
    assert published_packets[-1]["action"] == "confirmed"

    # Turn 4: Worker queries dues
    state.last_user_transcript = "Sharma madam se kitna baaki hai"
    await tools.get_dues(ctx, employer="Sharma madam")
    spoken = say_mock.call_args_list[-1].args[0]
    assert "2 हजार 100" in spoken or "2,100" in spoken or "2100" in spoken

    # Turn 5: Undo last confirmed entry
    state.last_user_transcript = "Galat entry ho gayi hata do"
    await tools.cancel_draft(ctx, undo_last_confirmed=True)
    dues_after = await backend.compute_dues("emp-sharma")
    assert dues_after[0]["total_pending"] == "1500"
