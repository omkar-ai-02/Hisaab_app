-- Migration 002: Core tables
-- All user-facing tables include user_id FK to auth.users.
-- Only confirmed ledger_entries count toward dues (enforced by constraint + view).

-- ── Profiles ──────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS profiles (
  id                        UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
  name                      TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
  phone                     TEXT CHECK (phone ~ '^\+?[0-9]{10,15}$'),
  language                  TEXT NOT NULL DEFAULT 'hi' CHECK (language IN ('hi','mr','en','hi-mix')),
  state                     TEXT CHECK (char_length(state) <= 50),
  daily_voice_minutes_used  NUMERIC(8,2) NOT NULL DEFAULT 0,
  daily_voice_reset_at      TIMESTAMPTZ,
  created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at                TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── Employers ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS employers (
  id            UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  user_id       UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  name          TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 150),
  name_aliases  TEXT[] NOT NULL DEFAULT '{}',
  phone         TEXT CHECK (phone ~ '^\+?[0-9]{10,15}$'),
  notes         TEXT CHECK (char_length(notes) <= 500),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_employers_user_id ON employers(user_id);
CREATE INDEX IF NOT EXISTS idx_employers_name_trgm ON employers USING GIN (name gin_trgm_ops);

-- ── Ledger Entries ────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS ledger_entries (
  id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  user_id         UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  employer_id     UUID NOT NULL REFERENCES employers(id) ON DELETE RESTRICT,
  work_date       DATE NOT NULL,
  hours           NUMERIC(5,2) CHECK (hours >= 0 AND hours <= 24),
  amount_earned   NUMERIC(12,2) NOT NULL CHECK (amount_earned >= 0),
  notes           TEXT CHECK (char_length(notes) <= 500),
  status          TEXT NOT NULL DEFAULT 'draft'
                  CHECK (status IN ('draft', 'confirmed', 'deleted')),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_ledger_user_id ON ledger_entries(user_id);
CREATE INDEX IF NOT EXISTS idx_ledger_employer_id ON ledger_entries(employer_id);
CREATE INDEX IF NOT EXISTS idx_ledger_status ON ledger_entries(status);
CREATE INDEX IF NOT EXISTS idx_ledger_work_date ON ledger_entries(work_date);

-- View: only confirmed entries — used for all dues calculations
CREATE OR REPLACE VIEW confirmed_entries AS
  SELECT * FROM ledger_entries WHERE status = 'confirmed';

-- ── Payments ──────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS payments (
  id               UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  user_id          UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  employer_id      UUID NOT NULL REFERENCES employers(id) ON DELETE RESTRICT,
  ledger_entry_id  UUID REFERENCES ledger_entries(id) ON DELETE SET NULL,
  amount           NUMERIC(12,2) NOT NULL CHECK (amount > 0),
  paid_at          TIMESTAMPTZ NOT NULL,
  payment_method   TEXT CHECK (char_length(payment_method) <= 50),
  created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_payments_user_id ON payments(user_id);
CREATE INDEX IF NOT EXISTS idx_payments_employer_id ON payments(employer_id);

-- ── Reminders ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS reminders (
  id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  user_id      UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  employer_id  UUID NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
  message_hi   TEXT NOT NULL CHECK (char_length(message_hi) <= 1000),
  message_mr   TEXT NOT NULL CHECK (char_length(message_mr) <= 1000),
  message_en   TEXT NOT NULL CHECK (char_length(message_en) <= 1000),
  wa_link      TEXT NOT NULL,
  sent_at      TIMESTAMPTZ,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_reminders_user_id ON reminders(user_id);

-- ── Documents ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS documents (
  id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  user_id      UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  type         TEXT NOT NULL CHECK (type IN ('notice', 'receipt')),
  pdf_url      TEXT NOT NULL,
  disclaimer   TEXT NOT NULL,
  generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_documents_user_id ON documents(user_id);

-- ── Knowledge Base Chunks ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS kb_chunks (
  id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  scheme      TEXT NOT NULL,
  language    TEXT NOT NULL CHECK (language IN ('hi','mr','en','hi-mix')),
  source_url  TEXT,
  chunk_text  TEXT NOT NULL,
  embedding   VECTOR(384),
  verified    BOOLEAN NOT NULL DEFAULT FALSE,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── Conversations ─────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS conversations (
  id               UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  user_id          UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  room_name        TEXT NOT NULL,
  transcript       JSONB NOT NULL DEFAULT '[]',
  latency_metrics  JSONB NOT NULL DEFAULT '[]',
  started_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ended_at         TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_conversations_user_id ON conversations(user_id);
