-- Migration 009: Phase 4 KB metadata, content hashes, unique constraint & RLS hardening

ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS card_id TEXT;
ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS intent TEXT;
ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS content_hash TEXT;
ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS embedding_model TEXT NOT NULL DEFAULT 'intfloat/multilingual-e5-small';
ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS dimension INTEGER NOT NULL DEFAULT 384;
ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS last_verified DATE;
ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS fetched_at TIMESTAMPTZ;
ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS metadata JSONB NOT NULL DEFAULT '{}';

ALTER TABLE kb_chunks DROP CONSTRAINT IF EXISTS uq_kb_chunks_card_lang;
ALTER TABLE kb_chunks ADD CONSTRAINT uq_kb_chunks_card_lang UNIQUE (card_id, language);

CREATE INDEX IF NOT EXISTS idx_kb_chunks_scheme_lang ON kb_chunks (scheme, language);

-- Defense-in-depth: kb_chunks is public read, strictly no client writes
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON kb_chunks FROM authenticated, anon;
