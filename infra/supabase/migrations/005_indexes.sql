-- Migration 005: Performance indexes + pgvector index + RPC functions

-- ── pgvector HNSW index for similarity search ─────────────────────────────
-- HNSW is faster than IVFFlat for small-to-medium datasets (< 1M chunks)
CREATE INDEX IF NOT EXISTS idx_kb_chunks_embedding
  ON kb_chunks USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);

-- ── Trigram index on employer name_aliases array ─────────────────────────
-- Allows fast ILIKE on any alias
CREATE INDEX IF NOT EXISTS idx_employers_aliases_gin
  ON employers USING GIN (name_aliases);

-- ════════════════════════════════════════════════════════════════════════════
-- RPC: compute_dues
-- Computes dues entirely in SQL — never delegated to LLM.
-- Uses confirmed_entries view.
-- ════════════════════════════════════════════════════════════════════════════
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
$$;

GRANT EXECUTE ON FUNCTION compute_dues TO authenticated;

-- ════════════════════════════════════════════════════════════════════════════
-- RPC: increment_voice_minutes
-- ════════════════════════════════════════════════════════════════════════════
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
$$;

GRANT EXECUTE ON FUNCTION increment_voice_minutes TO authenticated;

-- ════════════════════════════════════════════════════════════════════════════
-- Auto-update updated_at triggers
-- ════════════════════════════════════════════════════════════════════════════
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$;

CREATE TRIGGER profiles_updated_at
  BEFORE UPDATE ON profiles
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER ledger_entries_updated_at
  BEFORE UPDATE ON ledger_entries
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();
