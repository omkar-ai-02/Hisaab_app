-- Migration 008: Phase 3 Domain Model
-- Entry types: work, payment, opening_balance, adjustment
-- Appends ledger_events (immutable audit trail), draft TTL (expires_at),
-- employer default rates + pending status, transcript_consent on profiles,
-- and llm_model on latency_metrics.

-- ── Profiles: transcript consent toggle (default OFF) ───────────────────────
ALTER TABLE profiles
  ADD COLUMN IF NOT EXISTS transcript_consent BOOLEAN NOT NULL DEFAULT FALSE;

-- ── Employers: default rate + pending activation until first confirm ────────
ALTER TABLE employers
  ADD COLUMN IF NOT EXISTS default_rate NUMERIC(12,2) CHECK (default_rate >= 0);

ALTER TABLE employers
  ADD COLUMN IF NOT EXISTS rate_type TEXT NOT NULL DEFAULT 'daily'
    CHECK (rate_type IN ('daily', 'hourly'));

ALTER TABLE employers
  ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'active'
    CHECK (status IN ('pending', 'active'));

CREATE INDEX IF NOT EXISTS idx_employers_user_status
  ON employers(user_id, status);

-- ── Ledger Entries: unified entry types, days, draft expiry, session_id ─────
ALTER TABLE ledger_entries
  ADD COLUMN IF NOT EXISTS entry_type TEXT NOT NULL DEFAULT 'work'
    CHECK (entry_type IN ('work', 'payment', 'opening_balance', 'adjustment'));

ALTER TABLE ledger_entries
  ADD COLUMN IF NOT EXISTS days NUMERIC(5,2) CHECK (days >= 0 AND days <= 366);

ALTER TABLE ledger_entries
  ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;

ALTER TABLE ledger_entries
  ADD COLUMN IF NOT EXISTS session_id TEXT;

-- Allow signed adjustments while keeping work/payment/opening_balance >= 0
ALTER TABLE ledger_entries
  DROP CONSTRAINT IF EXISTS ledger_entries_amount_earned_check;

ALTER TABLE ledger_entries
  DROP CONSTRAINT IF EXISTS ledger_entries_amount_check;

ALTER TABLE ledger_entries
  ADD CONSTRAINT ledger_entries_amount_check
    CHECK ((entry_type = 'adjustment' AND amount_earned <> 0)
        OR (entry_type <> 'adjustment' AND amount_earned >= 0));

-- Refresh view so new columns (entry_type, days, etc.) are exposed
DROP VIEW IF EXISTS confirmed_entries;
CREATE VIEW confirmed_entries AS
  SELECT * FROM ledger_entries WHERE status = 'confirmed';

GRANT SELECT ON confirmed_entries TO authenticated;

-- ── Latency Metrics: explicit llm_model column ──────────────────────────────
ALTER TABLE latency_metrics
  ADD COLUMN IF NOT EXISTS llm_model TEXT;

-- ── Append-only Audit Trail: ledger_events ──────────────────────────────────
CREATE TABLE IF NOT EXISTS ledger_events (
  id               UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  user_id          UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  ledger_entry_id  UUID NOT NULL REFERENCES ledger_entries(id) ON DELETE CASCADE,
  event_type       TEXT NOT NULL CHECK (event_type IN ('created', 'confirmed', 'corrected', 'deleted')),
  actor            TEXT NOT NULL,
  source           TEXT NOT NULL CHECK (source IN ('voice', 'tap', 'system')),
  payload          JSONB NOT NULL DEFAULT '{}',
  created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ledger_events_entry_id
  ON ledger_events(ledger_entry_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_ledger_events_user_id
  ON ledger_events(user_id, created_at DESC);

ALTER TABLE ledger_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "ledger_events_select_own" ON ledger_events;
CREATE POLICY "ledger_events_select_own" ON ledger_events
  FOR SELECT USING (user_id = auth.uid());

DROP POLICY IF EXISTS "ledger_events_insert_own" ON ledger_events;
CREATE POLICY "ledger_events_insert_own" ON ledger_events
  FOR INSERT WITH CHECK (user_id = auth.uid());

-- Append-only: explicitly grant SELECT + INSERT only (revoke UPDATE/DELETE, no anon)
REVOKE ALL ON ledger_events FROM anon;
REVOKE UPDATE, DELETE, TRUNCATE ON ledger_events FROM authenticated;
GRANT SELECT, INSERT ON ledger_events TO authenticated;
