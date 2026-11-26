"""
Apply Supabase PL/pgSQL functions that use dollar-quoting.
Run after apply_migrations.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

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
    # ── compute_dues ────────────────────────────────────────────────────────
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
  SELECT
    e.id                                            AS employer_id,
    e.name                                          AS employer_name,
    COALESCE(SUM(ce.amount_earned), 0)              AS total_earned,
    COALESCE(SUM(p.amount), 0)                      AS total_paid,
    COALESCE(SUM(ce.amount_earned), 0)
      - COALESCE(SUM(p.amount), 0)                  AS total_pending,
    MIN(CASE WHEN COALESCE(p.amount, 0) = 0
             THEN ce.work_date END)                  AS oldest_unpaid_date,
    COUNT(ce.id)                                    AS entry_count
  FROM employers e
  LEFT JOIN confirmed_entries ce
    ON ce.employer_id = e.id
    AND ce.user_id = p_user_id
    AND (p_since IS NULL OR ce.work_date >= p_since)
  LEFT JOIN payments p
    ON p.employer_id = e.id
    AND p.user_id = p_user_id
  WHERE e.user_id = p_user_id
    AND (p_employer_id IS NULL OR e.id = p_employer_id)
  GROUP BY e.id, e.name;
END;
$$
""",
    "GRANT EXECUTE ON FUNCTION compute_dues TO authenticated",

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
