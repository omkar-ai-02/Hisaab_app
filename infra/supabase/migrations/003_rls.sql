-- Migration 003: Row Level Security policies
-- All user tables are protected so users only see their own data.
-- kb_chunks is public read (no PII).

-- ── Enable RLS on all user tables ────────────────────────────────────────
ALTER TABLE profiles        ENABLE ROW LEVEL SECURITY;
ALTER TABLE employers       ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger_entries  ENABLE ROW LEVEL SECURITY;
ALTER TABLE payments        ENABLE ROW LEVEL SECURITY;
ALTER TABLE reminders       ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents       ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversations   ENABLE ROW LEVEL SECURITY;
ALTER TABLE kb_chunks       ENABLE ROW LEVEL SECURITY;

-- ── profiles ─────────────────────────────────────────────────────────────
CREATE POLICY "profiles_self" ON profiles
  FOR ALL USING (id = auth.uid()) WITH CHECK (id = auth.uid());

-- ── employers ─────────────────────────────────────────────────────────────
CREATE POLICY "employers_owner" ON employers
  FOR ALL USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());

-- ── ledger_entries ────────────────────────────────────────────────────────
CREATE POLICY "ledger_owner" ON ledger_entries
  FOR ALL USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());

-- ── payments ──────────────────────────────────────────────────────────────
CREATE POLICY "payments_owner" ON payments
  FOR ALL USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());

-- ── reminders ─────────────────────────────────────────────────────────────
CREATE POLICY "reminders_owner" ON reminders
  FOR ALL USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());

-- ── documents ─────────────────────────────────────────────────────────────
CREATE POLICY "documents_owner" ON documents
  FOR ALL USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());

-- ── conversations ─────────────────────────────────────────────────────────
CREATE POLICY "conversations_owner" ON conversations
  FOR ALL USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());

-- ── kb_chunks: public read, no write for regular users ────────────────────
CREATE POLICY "kb_chunks_public_read" ON kb_chunks
  FOR SELECT USING (TRUE);

-- Service role (Render API) can insert/update kb_chunks via ingest script
-- (service_role bypasses RLS by default in Supabase)
