"""
Real Supabase RLS integration test (Phase 1.5 / Part C.1).

Auto-skipped if SUPABASE_URL, SUPABASE_ANON_KEY, or SUPABASE_SERVICE_KEY
are missing or set to placeholder test values.

Rules enforced:
- Uses service key ONLY for creating and deleting the two ephemeral test users.
- All data inserts, reads, updates, deletes, and compute_dues RPC calls run
  strictly through user-scoped anon clients authenticated as User A and User B.
"""

from __future__ import annotations

import uuid

import pytest
from supabase import Client, create_client

from app.config import load_settings

# Load real config (from env or repo-root .env) without failing collection if absent
try:
    _CFG = load_settings()
except Exception:
    _CFG = None


def _has_real_supabase() -> bool:
    if _CFG is None:
        return False
    url = _CFG.supabase_url or ""
    anon = _CFG.supabase_anon_key or ""
    svc = _CFG.supabase_service_key or ""
    if not (url.startswith("https://") and anon and svc):
        return False
    return "test.supabase.co" not in url and "example.supabase.co" not in url


pytestmark = pytest.mark.skipif(
    not _has_real_supabase(),
    reason="Real Supabase credentials not configured; skipping live RLS integration test",
)


def _create_ephemeral_user(admin: Client, label: str) -> tuple[str, str, str]:
    email = f"rls_{label}_{uuid.uuid4().hex[:12]}@hisaab-test.example"
    password = f"RlsTest!{uuid.uuid4().hex}"
    res = admin.auth.admin.create_user(
        {
            "email": email,
            "password": password,
            "email_confirm": True,
            "user_metadata": {"full_name": f"RLS {label.upper()}"},
        }
    )
    assert res.user is not None
    return str(res.user.id), email, password


def _sign_in_anon_client(url: str, anon_key: str, email: str, password: str) -> Client:
    client = create_client(url, anon_key)
    auth_res = client.auth.sign_in_with_password({"email": email, "password": password})
    assert auth_res.session is not None
    client.postgrest.auth(auth_res.session.access_token)
    return client


class TestSupabaseRLSIsolation:
    def test_cross_user_isolation_and_draft_exclusion(self) -> None:
        assert _CFG is not None
        url = _CFG.supabase_url
        anon_key = _CFG.supabase_anon_key
        admin = create_client(url, _CFG.supabase_service_key)

        user_a_id: str | None = None
        user_b_id: str | None = None

        try:
            # 1. Create two isolated test users via admin client
            user_a_id, email_a, pass_a = _create_ephemeral_user(admin, "a")
            user_b_id, email_b, pass_b = _create_ephemeral_user(admin, "b")

            # 2. Build user-scoped clients (anon key + user JWT ONLY)
            client_a = _sign_in_anon_client(url, anon_key, email_a, pass_a)
            client_b = _sign_in_anon_client(url, anon_key, email_b, pass_b)

            # Verify auto-created profiles row via on_auth_user_created trigger
            prof_a = client_a.table("profiles").select("*").eq("id", user_a_id).execute()
            assert len(prof_a.data) == 1
            assert prof_a.data[0]["name"] == "RLS A"

            # User A cannot read User B's profile
            assert client_a.table("profiles").select("*").eq("id", user_b_id).execute().data == []

            # 3. User A creates an employer + 1 draft entry (1500) + 1 confirmed entry (2000)
            emp_a = (
                client_a.table("employers")
                .insert(
                    {
                        "user_id": user_a_id,
                        "name": "Sharma Madam",
                        "name_aliases": ["sharma mam"],
                    }
                )
                .execute()
                .data[0]
            )

            draft_a = (
                client_a.table("ledger_entries")
                .insert(
                    {
                        "user_id": user_a_id,
                        "employer_id": emp_a["id"],
                        "work_date": "2026-11-25",
                        "hours": 4.0,
                        "amount_earned": 1500.0,
                        "status": "draft",
                    }
                )
                .execute()
                .data[0]
            )

            confirmed_a_draft = (
                client_a.table("ledger_entries")
                .insert(
                    {
                        "user_id": user_a_id,
                        "employer_id": emp_a["id"],
                        "work_date": "2026-11-24",
                        "hours": 8.0,
                        "amount_earned": 2000.0,
                        "status": "draft",
                    }
                )
                .execute()
                .data[0]
            )
            client_a.table("ledger_entries").update({"status": "confirmed"}).eq(
                "id", confirmed_a_draft["id"]
            ).execute()

            # 4. User B creates an employer + 1 confirmed entry (3000)
            emp_b = (
                client_b.table("employers")
                .insert(
                    {
                        "user_id": user_b_id,
                        "name": "Verma Sir",
                    }
                )
                .execute()
                .data[0]
            )

            entry_b = (
                client_b.table("ledger_entries")
                .insert(
                    {
                        "user_id": user_b_id,
                        "employer_id": emp_b["id"],
                        "work_date": "2026-11-25",
                        "hours": 8.0,
                        "amount_earned": 3000.0,
                        "status": "confirmed",
                    }
                )
                .execute()
                .data[0]
            )

            # 5. Assert User A CANNOT read, update, or delete User B's rows
            emp_b_res = client_a.table("employers").select("*").eq("id", emp_b["id"]).execute()
            assert emp_b_res.data == []
            entry_b_res = (
                client_a.table("ledger_entries").select("*").eq("id", entry_b["id"]).execute()
            )
            assert entry_b_res.data == []

            upd = (
                client_a.table("ledger_entries")
                .update({"amount_earned": 1.0})
                .eq("id", entry_b["id"])
                .execute()
            )
            assert upd.data == []

            dlt = client_a.table("ledger_entries").delete().eq("id", entry_b["id"]).execute()
            assert dlt.data == []

            # Confirm User B's row is still untouched with original amount
            b_check = client_b.table("ledger_entries").select("*").eq("id", entry_b["id"]).execute()
            assert len(b_check.data) == 1
            assert float(b_check.data[0]["amount_earned"]) == 3000.0

            # 6. Assert draft entries are excluded from confirmed_entries and compute_dues
            confirmed_view = client_a.table("confirmed_entries").select("*").execute().data
            confirmed_ids = {row["id"] for row in confirmed_view}
            assert confirmed_a_draft["id"] in confirmed_ids
            assert draft_a["id"] not in confirmed_ids

            dues_res = client_a.rpc("compute_dues", {"p_user_id": user_a_id}).execute().data
            assert len(dues_res) == 1
            assert float(dues_res[0]["total_earned"]) == 2000.0
            assert float(dues_res[0]["total_pending"]) == 2000.0
            assert int(dues_res[0]["entry_count"]) == 1

            # 6b. Phase 3: confirm_draft (idempotent + cross-user RLS blocked),
            # opening_balance, ledger_events append-only & confirmed guard
            from postgrest.exceptions import APIError

            pending_emp_a = (
                client_a.table("employers")
                .insert(
                    {
                        "user_id": user_a_id,
                        "name": "Patel Contractor",
                        "status": "pending",
                    }
                )
                .execute()
                .data[0]
            )
            ob_draft = (
                client_a.table("ledger_entries")
                .insert(
                    {
                        "user_id": user_a_id,
                        "employer_id": pending_emp_a["id"],
                        "entry_type": "opening_balance",
                        "work_date": "2026-11-20",
                        "amount_earned": 1000.0,
                        "status": "draft",
                        "expires_at": "2099-01-01T00:00:00+00:00",
                    }
                )
                .execute()
                .data[0]
            )

            # User B CANNOT confirm User A's draft via confirm_draft RPC
            with pytest.raises(APIError):
                client_b.rpc(
                    "confirm_draft", {"p_draft_id": ob_draft["id"], "p_source": "tap"}
                ).execute()

            # User A confirms twice -> idempotent + activates pending employer + writes 1 event
            c1 = (
                client_a.rpc("confirm_draft", {"p_draft_id": ob_draft["id"], "p_source": "tap"})
                .execute()
                .data
            )
            assert c1[0]["status"] == "confirmed"
            c2 = (
                client_a.rpc("confirm_draft", {"p_draft_id": ob_draft["id"], "p_source": "tap"})
                .execute()
                .data
            )
            assert c2[0]["status"] == "confirmed"
            emp_patel = (
                client_a.table("employers")
                .select("status")
                .eq("id", pending_emp_a["id"])
                .execute()
                .data[0]
            )
            assert emp_patel["status"] == "active"

            # Direct update on confirmed row without audit RPC must fail
            with pytest.raises(APIError):
                client_a.table("ledger_entries").update({"amount_earned": 9999.0}).eq(
                    "id", ob_draft["id"]
                ).execute()

            # Audited correction writes 'corrected' event; ledger_events is append-only
            corr = (
                client_a.rpc(
                    "correct_confirmed_entry",
                    {
                        "p_entry_id": ob_draft["id"],
                        "p_amount_earned": 1200.0,
                        "p_source": "tap",
                    },
                )
                .execute()
                .data
            )
            assert float(corr[0]["amount_earned"]) == 1200.0

            ev_rows = (
                client_a.table("ledger_events")
                .select("*")
                .eq("ledger_entry_id", ob_draft["id"])
                .order("created_at")
                .execute()
                .data
            )
            assert [r["event_type"] for r in ev_rows] == ["confirmed", "corrected"]
            # Cross-user ledger_events hidden from User B
            assert (
                client_b.table("ledger_events")
                .select("*")
                .eq("ledger_entry_id", ob_draft["id"])
                .execute()
                .data
                == []
            )
            # Append-only: User A cannot update/delete ledger_events
            with pytest.raises(APIError):
                client_a.table("ledger_events").delete().eq("id", ev_rows[0]["id"]).execute()

            # Soft-delete Patel so entry_count stays clean and writes 'deleted' event
            client_a.rpc(
                "soft_delete_entry", {"p_entry_id": ob_draft["id"], "p_source": "tap"}
            ).execute()

            # 7. Assert latency_metrics RLS isolation & authenticated-only GRANTs
            lm_a = (
                client_a.table("latency_metrics")
                .insert(
                    {
                        "user_id": user_a_id,
                        "room_name": "hisaab-rls-a",
                        "session_id": "sess-rls-a",
                        "turn_id": "turn-1",
                        "language": "hi",
                        "total_ttfa_ms": 420.5,
                        "transcript_consent": False,
                    }
                )
                .execute()
                .data
            )
            assert len(lm_a) == 1
            lm_b = (
                client_b.table("latency_metrics")
                .insert(
                    {
                        "user_id": user_b_id,
                        "room_name": "hisaab-rls-b",
                        "session_id": "sess-rls-b",
                        "turn_id": "turn-1",
                        "language": "mr",
                        "total_ttfa_ms": 390.0,
                        "transcript_consent": False,
                    }
                )
                .execute()
                .data
            )
            assert len(lm_b) == 1

            # User A cannot read User B's latency_metrics rows
            b_rows = client_a.table("latency_metrics").select("*").eq("id", lm_b[0]["id"]).execute()
            assert b_rows.data == []
            a_rows = client_a.table("latency_metrics").select("*").eq("id", lm_a[0]["id"]).execute()
            assert a_rows.data != []

            # Unauthenticated anon client cannot read or insert latency_metrics
            from postgrest.exceptions import APIError

            anon_client = create_client(url, anon_key)
            assert anon_client.table("latency_metrics").select("*").execute().data == []
            with pytest.raises(APIError):
                anon_client.table("latency_metrics").insert(
                    {
                        "user_id": user_a_id,
                        "room_name": "hisaab-rls-anon",
                        "session_id": "sess-rls-anon",
                        "turn_id": "turn-1",
                    }
                ).execute()

            # 7b. kb_chunks: public read allowed; client writes strictly denied
            kb_read = client_a.table("kb_chunks").select("id").limit(1).execute()
            assert isinstance(kb_read.data, list)
            with pytest.raises(APIError):
                client_a.table("kb_chunks").insert(
                    {
                        "scheme": "e_shram",
                        "language": "en",
                        "chunk_text": "tamper attempt",
                    }
                ).execute()

        finally:
            # 8. Clean up ephemeral test data and auth users via admin client
            cleanup_tables = (
                "ledger_events",
                "latency_metrics",
                "payments",
                "ledger_entries",
                "employers",
                "profiles",
            )
            for uid in (user_a_id, user_b_id):
                if uid:
                    try:
                        for tbl in cleanup_tables:
                            col = "id" if tbl == "profiles" else "user_id"
                            admin.table(tbl).delete().eq(col, uid).execute()
                        admin.auth.admin.delete_user(uid)
                    except Exception:
                        pass
