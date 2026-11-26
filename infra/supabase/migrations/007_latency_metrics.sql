-- Migration 007: Per-turn latency & session cost metrics
-- Privacy: stores timing, provider labels, token/audio usage counts, and cost estimates ONLY.
-- No raw transcripts or audio are stored unless transcript_consent is explicitly true (default false).
-- Agent inserts rows using the user's Supabase JWT (RLS enforced, no service key).

CREATE TABLE IF NOT EXISTS latency_metrics (
  id                     UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  user_id                UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  room_name              TEXT NOT NULL,
  session_id             TEXT NOT NULL,
  turn_id                TEXT,
  language               TEXT,
  eos_to_stt_ms          NUMERIC(10,2),
  llm_ttft_ms            NUMERIC(10,2),
  tts_ttfa_ms            NUMERIC(10,2),
  total_ttfa_ms          NUMERIC(10,2),
  stt_audio_seconds      NUMERIC(10,3) NOT NULL DEFAULT 0,
  tts_characters         INTEGER NOT NULL DEFAULT 0,
  llm_prompt_tokens      INTEGER NOT NULL DEFAULT 0,
  llm_completion_tokens  INTEGER NOT NULL DEFAULT 0,
  estimated_stt_cost_usd NUMERIC(12,8) NOT NULL DEFAULT 0,
  estimated_tts_cost_usd NUMERIC(12,8) NOT NULL DEFAULT 0,
  estimated_llm_cost_usd NUMERIC(12,8) NOT NULL DEFAULT 0,
  estimated_total_cost_usd NUMERIC(12,8) NOT NULL DEFAULT 0,
  stt_provider           TEXT,
  llm_provider           TEXT,
  tts_provider           TEXT,
  transcript_consent     BOOLEAN NOT NULL DEFAULT FALSE,
  created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_latency_metrics_user_id
  ON latency_metrics(user_id, created_at DESC);

ALTER TABLE latency_metrics ENABLE ROW LEVEL SECURITY;

-- Users can read only their own rows; agent (under user JWT) can insert only for auth.uid()
CREATE POLICY "latency_metrics_select_own" ON latency_metrics
  FOR SELECT USING (user_id = auth.uid());

CREATE POLICY "latency_metrics_insert_own" ON latency_metrics
  FOR INSERT WITH CHECK (user_id = auth.uid());

-- Explicit PostgREST GRANTs (no access for anon)
GRANT SELECT, INSERT ON latency_metrics TO authenticated;
