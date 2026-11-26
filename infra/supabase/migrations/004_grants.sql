-- Migration 004: Explicit GRANTs
-- Supabase does NOT auto-expose new tables to the Data API.
-- These GRANTs are required for PostgREST (anon + authenticated roles).

-- ── authenticated role (logged-in users via JWT) ──────────────────────────
GRANT SELECT, INSERT, UPDATE, DELETE ON profiles        TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON employers       TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON ledger_entries  TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON payments        TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON reminders       TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON documents       TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON conversations   TO authenticated;
GRANT SELECT                          ON kb_chunks       TO authenticated;
GRANT SELECT                          ON confirmed_entries TO authenticated;

-- ── anon role (unauthenticated — only kb_chunks for public scheme info) ───
GRANT SELECT ON kb_chunks TO anon;

-- ── sequence GRANTs (for uuid_generate_v4 on insert) ─────────────────────
-- uuid-ossp uses no sequences; uuid_generate_v4() is a function.
-- No sequence grants needed.

-- ── Function GRANTs ───────────────────────────────────────────────────────
-- RPC functions (defined in 005_functions.sql) will get their own grants there.
