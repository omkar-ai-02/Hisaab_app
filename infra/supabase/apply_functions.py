"""
Apply Supabase PL/pgSQL functions & triggers that use dollar-quoting.
Run after apply_migrations.py.
"""

from __future__ import annotations

import sys

import psycopg2
from dotenv import load_dotenv

load_dotenv()

POOLER_URL = (
    "postgresql://postgres.cpfmleajvjhwjbyawzmb:"
    "oHmiks%40109%23"
    "@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
)

# Functions are sent as atomic blocks (dollar-quoting must NOT be split on $$)
FUNCTIONS = [
    # ── compute_dues (Cartesian-safe CTEs over CONFIRMED entries + payments) ─
    """
CREATE OR REPLACE FUNCTION compute_dues(
  p_user_id    UUID,
  p_employer_id UUID DEFAULT NULL,
  p_since      DATE DEFAULT NULL
)
RETURNS TABLE (
  employer_id        UUID,
  employer_name      TEXT,
  total_earned       NUMERIC,
  total_paid         NUMERIC,
  total_pending      NUMERIC,
  oldest_unpaid_date DATE,
  entry_count        BIGINT
)
LANGUAGE plpgsql SECURITY INVOKER AS $$
BEGIN
  RETURN QUERY
  WITH entry_agg AS (
    SELECT
      ce.employer_id,
      COALESCE(SUM(
        CASE
          WHEN ce.entry_type IN ('work', 'opening_balance', 'adjustment')
            THEN ce.amount_earned
          ELSE 0
        END
      ), 0) AS earned_sum,
      COALESCE(SUM(
        CASE
          WHEN ce.entry_type = 'payment' THEN ce.amount_earned
          ELSE 0
        END
      ), 0) AS ledger_paid_sum,
      MIN(
        CASE
          WHEN ce.entry_type IN ('work', 'opening_balance') THEN ce.work_date
        END
      ) AS oldest_date,
      COUNT(ce.id) AS entry_cnt
    FROM confirmed_entries ce
    WHERE ce.user_id = p_user_id
      AND (p_since IS NULL OR ce.work_date >= p_since)
    GROUP BY ce.employer_id
  ),
  payment_agg AS (
    SELECT
      p.employer_id,
      COALESCE(SUM(p.amount), 0) AS payment_sum
    FROM payments p
    WHERE p.user_id = p_user_id
      AND (p_since IS NULL OR (p.paid_at AT TIME ZONE 'Asia/Kolkata')::date >= p_since)
    GROUP BY p.employer_id
  )
  SELECT
    e.id                                                          AS employer_id,
    e.name                                                        AS employer_name,
    COALESCE(ea.earned_sum, 0)                                    AS total_earned,
    COALESCE(ea.ledger_paid_sum, 0) + COALESCE(pa.payment_sum, 0) AS total_paid,
    COALESCE(ea.earned_sum, 0)
      - (COALESCE(ea.ledger_paid_sum, 0) + COALESCE(pa.payment_sum, 0)) AS total_pending,
    CASE
      WHEN COALESCE(ea.earned_sum, 0)
           - (COALESCE(ea.ledger_paid_sum, 0) + COALESCE(pa.payment_sum, 0)) > 0
        THEN ea.oldest_date
      ELSE NULL
    END                                                           AS oldest_unpaid_date,
    COALESCE(ea.entry_cnt, 0)                                     AS entry_count
  FROM employers e
  LEFT JOIN entry_agg ea ON ea.employer_id = e.id
  LEFT JOIN payment_agg pa ON pa.employer_id = e.id
  WHERE e.user_id = p_user_id
    AND (e.status = 'active' OR ea.entry_cnt > 0)
    AND (p_employer_id IS NULL OR e.id = p_employer_id);
END;
$$
""",
    "GRANT EXECUTE ON FUNCTION compute_dues TO authenticated",
    # ── confirm_draft (RLS-enforced, idempotent, activates pending employer) ─
    """
CREATE OR REPLACE FUNCTION confirm_draft(
  p_draft_id UUID,
  p_source   TEXT DEFAULT 'tap'
)
RETURNS SETOF ledger_entries
LANGUAGE plpgsql SECURITY INVOKER AS $$
DECLARE
  v_uid   UUID := auth.uid();
  v_row   ledger_entries%ROWTYPE;
  v_src   TEXT;
BEGIN
  IF v_uid IS NULL THEN
    RAISE EXCEPTION 'UNAUTHENTICATED';
  END IF;

  v_src := CASE WHEN p_source IN ('voice', 'tap', 'system') THEN p_source ELSE 'tap' END;

  SELECT * INTO v_row
  FROM ledger_entries
  WHERE id = p_draft_id AND user_id = v_uid
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'DRAFT_NOT_FOUND';
  END IF;

  -- Idempotent: already confirmed -> no-op
  IF v_row.status = 'confirmed' THEN
    RETURN NEXT v_row;
    RETURN;
  END IF;

  IF v_row.status <> 'draft' THEN
    RAISE EXCEPTION 'DRAFT_NOT_ACTIVE';
  END IF;

  IF v_row.expires_at IS NOT NULL AND v_row.expires_at < NOW() THEN
    RAISE EXCEPTION 'DRAFT_EXPIRED';
  END IF;

  PERFORM set_config('hisaab.audit_write', '1', true);

  UPDATE ledger_entries
  SET status = 'confirmed',
      expires_at = NULL,
      updated_at = NOW()
  WHERE id = p_draft_id AND user_id = v_uid
  RETURNING * INTO v_row;

  UPDATE employers
  SET status = 'active'
  WHERE id = v_row.employer_id AND user_id = v_uid AND status = 'pending';

  INSERT INTO ledger_events (user_id, ledger_entry_id, event_type, actor, source, payload)
  VALUES (
    v_uid,
    v_row.id,
    'confirmed',
    v_uid::text,
    v_src,
    jsonb_build_object(
      'entry_type', v_row.entry_type,
      'amount_earned', v_row.amount_earned,
      'work_date', v_row.work_date
    )
  );

  RETURN NEXT v_row;
END;
$$
""",
    "GRANT EXECUTE ON FUNCTION confirm_draft TO authenticated",
    # ── correct_confirmed_entry (writes 'corrected' audit event atomically) ─
    """
CREATE OR REPLACE FUNCTION correct_confirmed_entry(
  p_entry_id      UUID,
  p_amount_earned NUMERIC DEFAULT NULL,
  p_hours         NUMERIC DEFAULT NULL,
  p_days          NUMERIC DEFAULT NULL,
  p_work_date     DATE DEFAULT NULL,
  p_notes         TEXT DEFAULT NULL,
  p_source        TEXT DEFAULT 'tap'
)
RETURNS SETOF ledger_entries
LANGUAGE plpgsql SECURITY INVOKER AS $$
DECLARE
  v_uid UUID := auth.uid();
  v_old ledger_entries%ROWTYPE;
  v_new ledger_entries%ROWTYPE;
  v_src TEXT;
BEGIN
  IF v_uid IS NULL THEN
    RAISE EXCEPTION 'UNAUTHENTICATED';
  END IF;

  v_src := CASE WHEN p_source IN ('voice', 'tap', 'system') THEN p_source ELSE 'tap' END;

  SELECT * INTO v_old
  FROM ledger_entries
  WHERE id = p_entry_id AND user_id = v_uid AND status = 'confirmed'
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'CONFIRMED_ENTRY_NOT_FOUND';
  END IF;

  PERFORM set_config('hisaab.audit_write', '1', true);

  UPDATE ledger_entries
  SET amount_earned = COALESCE(p_amount_earned, amount_earned),
      hours         = COALESCE(p_hours, hours),
      days          = COALESCE(p_days, days),
      work_date     = COALESCE(p_work_date, work_date),
      notes         = COALESCE(p_notes, notes),
      updated_at    = NOW()
  WHERE id = p_entry_id AND user_id = v_uid
  RETURNING * INTO v_new;

  INSERT INTO ledger_events (user_id, ledger_entry_id, event_type, actor, source, payload)
  VALUES (
    v_uid,
    v_new.id,
    'corrected',
    v_uid::text,
    v_src,
    jsonb_build_object(
      'old', jsonb_build_object(
        'amount_earned', v_old.amount_earned,
        'hours', v_old.hours,
        'days', v_old.days,
        'work_date', v_old.work_date,
        'notes', v_old.notes
      ),
      'new', jsonb_build_object(
        'amount_earned', v_new.amount_earned,
        'hours', v_new.hours,
        'days', v_new.days,
        'work_date', v_new.work_date,
        'notes', v_new.notes
      )
    )
  );

  RETURN NEXT v_new;
END;
$$
""",
    "GRANT EXECUTE ON FUNCTION correct_confirmed_entry TO authenticated",
    # ── soft_delete_entry (writes 'deleted' event atomically) ────────────────
    """
CREATE OR REPLACE FUNCTION soft_delete_entry(
  p_entry_id UUID,
  p_source   TEXT DEFAULT 'tap'
)
RETURNS SETOF ledger_entries
LANGUAGE plpgsql SECURITY INVOKER AS $$
DECLARE
  v_uid UUID := auth.uid();
  v_row ledger_entries%ROWTYPE;
  v_src TEXT;
BEGIN
  IF v_uid IS NULL THEN
    RAISE EXCEPTION 'UNAUTHENTICATED';
  END IF;

  v_src := CASE WHEN p_source IN ('voice', 'tap', 'system') THEN p_source ELSE 'tap' END;

  SELECT * INTO v_row
  FROM ledger_entries
  WHERE id = p_entry_id AND user_id = v_uid
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'ENTRY_NOT_FOUND';
  END IF;

  IF v_row.status = 'deleted' THEN
    RETURN NEXT v_row;
    RETURN;
  END IF;

  PERFORM set_config('hisaab.audit_write', '1', true);

  UPDATE ledger_entries
  SET status = 'deleted',
      updated_at = NOW()
  WHERE id = p_entry_id AND user_id = v_uid
  RETURNING * INTO v_row;

  INSERT INTO ledger_events (user_id, ledger_entry_id, event_type, actor, source, payload)
  VALUES (
    v_uid,
    v_row.id,
    'deleted',
    v_uid::text,
    v_src,
    jsonb_build_object('previous_status', 'confirmed')
  );

  RETURN NEXT v_row;
END;
$$
""",
    "GRANT EXECUTE ON FUNCTION soft_delete_entry TO authenticated",
    # ── Guard trigger: confirmed entries can only change via audited RPC ─────
    """
CREATE OR REPLACE FUNCTION guard_confirmed_ledger_entry()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status = 'confirmed'
     AND COALESCE(current_setting('hisaab.audit_write', true), '') <> '1' THEN
    RAISE EXCEPTION 'CONFIRMED_ENTRY_REQUIRES_AUDIT_EVENT';
  END IF;
  RETURN NEW;
END;
$$
""",
    """
DROP TRIGGER IF EXISTS ledger_entries_confirmed_guard ON ledger_entries;
CREATE TRIGGER ledger_entries_confirmed_guard
  BEFORE UPDATE ON ledger_entries
  FOR EACH ROW EXECUTE FUNCTION guard_confirmed_ledger_entry()
""",
    # ── increment_voice_minutes ──────────────────────────────────────────────
    """
CREATE OR REPLACE FUNCTION increment_voice_minutes(
  p_user_id UUID,
  p_minutes NUMERIC
)
RETURNS VOID
LANGUAGE plpgsql SECURITY INVOKER AS $$
BEGIN
  UPDATE profiles
  SET daily_voice_minutes_used = daily_voice_minutes_used + p_minutes,
      daily_voice_reset_at = COALESCE(daily_voice_reset_at, NOW())
  WHERE id = p_user_id;
END;
$$
""",
    "GRANT EXECUTE ON FUNCTION increment_voice_minutes TO authenticated",
    # ── set_updated_at trigger function ──────────────────────────────────────
    """
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$
""",
    # Triggers (idempotent via DROP IF EXISTS + CREATE)
    """
DROP TRIGGER IF EXISTS profiles_updated_at ON profiles;
CREATE TRIGGER profiles_updated_at
  BEFORE UPDATE ON profiles
  FOR EACH ROW EXECUTE FUNCTION set_updated_at()
""",
    """
DROP TRIGGER IF EXISTS ledger_entries_updated_at ON ledger_entries;
CREATE TRIGGER ledger_entries_updated_at
  BEFORE UPDATE ON ledger_entries
  FOR EACH ROW EXECUTE FUNCTION set_updated_at()
""",
    # ── Phase 4 KB vector search RPC ────────────────────────────────────────
    """
CREATE OR REPLACE FUNCTION match_kb_chunks(
  query_embedding VECTOR(384),
  filter_scheme   TEXT DEFAULT NULL,
  filter_lang     TEXT DEFAULT NULL,
  match_count     INT DEFAULT 5
)
RETURNS TABLE (
  id             UUID,
  card_id        TEXT,
  scheme         TEXT,
  intent         TEXT,
  language       TEXT,
  source_url     TEXT,
  chunk_text     TEXT,
  verified       BOOLEAN,
  last_verified  DATE,
  similarity     FLOAT
)
LANGUAGE plpgsql SECURITY INVOKER AS $$
BEGIN
  RETURN QUERY
  SELECT
    k.id,
    k.card_id,
    k.scheme,
    k.intent,
    k.language,
    k.source_url,
    k.chunk_text,
    k.verified,
    k.last_verified,
    1.0 - (k.embedding <=> query_embedding)::FLOAT AS similarity
  FROM kb_chunks k
  WHERE k.embedding IS NOT NULL
    AND (filter_scheme IS NULL OR k.scheme = filter_scheme)
    AND (filter_lang IS NULL OR k.language = filter_lang)
  ORDER BY k.embedding <=> query_embedding
  LIMIT match_count;
END;
$$
""",
    "GRANT EXECUTE ON FUNCTION match_kb_chunks TO authenticated, anon",
]


def apply_functions():
    print("Applying PL/pgSQL functions...")
    conn = psycopg2.connect(POOLER_URL)
    ok = 0
    warn = 0
    for sql in FUNCTIONS:
        sql = sql.strip()
        if not sql:
            continue
        preview = " ".join(sql.split())[:70]
        try:
            cur = conn.cursor()
            cur.execute(sql)
            conn.commit()
            cur.close()
            print(f"  OK  : {preview}")
            ok += 1
        except Exception as e:
            conn.rollback()
            msg = str(e).replace("\n", " ")
            print(f"  WARN: {preview}")
            print(f"        {msg[:120]}")
            warn += 1
    conn.close()
    print(f"\nFunctions: {ok} OK, {warn} warnings")
    if warn > 0:
        sys.exit(1)


if __name__ == "__main__":
    apply_functions()
