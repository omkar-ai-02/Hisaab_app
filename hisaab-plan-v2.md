# Hisaab — Revised Implementation Plan v2

> Voice-first wage ledger and rights assistant for India's informal workers.
> **Amended 2026-11-25 — ready for final approval before Phase 0 scaffold.**

---

## 1. Architecture (Revised)

```mermaid
flowchart TD
    subgraph Vercel["Vercel (PWA)"]
        UI["React + Tailwind\nMobile-first PWA\nVITE_* env vars only"]
        MIC["Mic Button\nlivekit-client SDK"]
    end

    subgraph LiveKit_Cloud["LiveKit Cloud (hisaab-viboy12n)"]
        ROOM["LiveKit Room\n(WebRTC)"]
        AGENT_DEPLOY["Agent Worker\nlk agent deploy\n(livekit.toml)"]
    end

    subgraph Agent["Agent Worker — deployed to LiveKit Cloud"]
        VAD["Silero VAD\n(local ONNX, profiled)"]
        STT["STT FallbackAdapter\nSarvam Saaras v3\n→ ElevenLabs (auto)"]
        LLM["LLM FallbackAdapter\ngemini-3.5-flash-lite (fast)\n→ gemini-3.5-flash (quality)\n→ deepseek-v4.1-flash (fallback)\n→ sarvam-30b (optional)"]
        TTS["TTS FallbackAdapter\nSarvam Bulbul v3\n→ ElevenLabs (auto)"]
        TOOLS["Agent Tools\npropose_entry · confirm_entry\nget_dues · list_entries\ndraft_reminder · draft_notice\ncheck_scheme_eligibility"]
        RAG["RAG Engine\nfastembed ONNX\n(lazy-loaded, profiled)\npgvector query"]
        NLP["NLP Helpers\nnumber_normaliser\nlanguage_detector\nfuzzy_employer_match"]
        SUPABASE_JWT["Supabase client\n(user JWT from token metadata)\nNO service key"]
        BUDGET["Budget Guard\nper-user voice-min cap\nglobal session cap"]
    end

    subgraph Render["Render Free (FastAPI)"]
        REST["FastAPI\n/ledger /employers\n/reminders /documents\n/schemes /token\n/admin/health"]
        PDF["PDF Generator\nfpdf2 + uharfbuzz\nNoto Sans Devanagari"]
        INGEST["KB Ingest Script\nchunk → embed → upsert"]
        SERVICE_KEY["SUPABASE_SERVICE_KEY\n(Render only, never agent)"]
    end

    subgraph Supabase["Supabase (ap-south-1 Mumbai)"]
        AUTH["Supabase Auth\nGoogle OAuth + Email\nPhone-OTP flag OFF"]
        PG["Postgres 17\n+ pgvector\n+ RLS on all tables\n+ explicit GRANTs"]
        KEEPALIVE["GitHub Actions cron\nkeep-alive ping\n(prevent free pause)"]
    end

    UI -->|"WebRTC"| ROOM
    MIC -->|"livekit-client"| ROOM
    ROOM <-->|"Agent SDK"| AGENT_DEPLOY
    AGENT_DEPLOY --> VAD --> STT --> LLM --> TOOLS --> TTS
    TOOLS --> SUPABASE_JWT -->|"user-scoped JWT"| PG
    TOOLS --> RAG --> PG
    UI -->|"REST (token from Supabase Auth)"| REST
    REST --> SERVICE_KEY -->|"admin ops only"| PG
    REST --> PDF
    UI -->|"login → mints LiveKit token\nwith Supabase JWT in metadata"| REST
    AUTH --> UI
    INGEST --> PG
    KEEPALIVE -.->|"ping"| PG
```

> **Key invariant:** The agent never holds `SUPABASE_SERVICE_KEY`. It operates entirely under the user's JWT (read from LiveKit participant metadata). The FastAPI service mints the LiveKit token and embeds the Supabase JWT there. The agent refreshes the JWT transparently.

---

## 2. Repo Layout

```
hisaab/
├── apps/
│   └── web/                        # Vite + React PWA
│       ├── src/
│       │   ├── components/
│       │   │   ├── MicButton.tsx
│       │   │   ├── LedgerCard.tsx
│       │   │   ├── ConfirmEntryCard.tsx  # tap-to-confirm draft
│       │   │   ├── SchemeFinder.tsx
│       │   │   ├── ReminderPreview.tsx
│       │   │   └── LatencyDebug.tsx
│       │   ├── pages/
│       │   │   ├── Login.tsx
│       │   │   ├── Consent.tsx
│       │   │   ├── Home.tsx           # big mic, "Getting ready" pre-warm
│       │   │   ├── Ledger.tsx
│       │   │   ├── MonthlySummary.tsx
│       │   │   ├── ReminderPage.tsx
│       │   │   ├── SchemePage.tsx
│       │   │   └── Settings.tsx
│       │   ├── hooks/
│       │   │   ├── useVoice.ts
│       │   │   ├── useAuth.ts
│       │   │   ├── useLedger.ts
│       │   │   └── usePrewarm.ts      # connects agent at login
│       │   ├── lib/
│       │   │   ├── livekit.ts
│       │   │   └── supabase.ts        # anon key only
│       │   └── i18n/
│       │       ├── hi.json            # Hindi  [NEEDS NATIVE REVIEW]
│       │       ├── mr.json            # Marathi [NEEDS NATIVE REVIEW]
│       │       └── en.json
│       ├── public/
│       │   ├── manifest.json
│       │   └── icons/
│       ├── index.html
│       ├── vite.config.ts
│       └── tailwind.config.ts
│
├── services/
│   ├── api/                          # FastAPI REST service (Render)
│   │   ├── app/
│   │   │   ├── main.py
│   │   │   ├── routers/
│   │   │   │   ├── auth.py           # /token (mints LiveKit token + embeds JWT)
│   │   │   │   ├── ledger.py
│   │   │   │   ├── employers.py
│   │   │   │   ├── reminders.py
│   │   │   │   ├── documents.py
│   │   │   │   └── schemes.py
│   │   │   ├── services/
│   │   │   │   ├── pdf_service.py    # fpdf2 + uharfbuzz + Noto
│   │   │   │   ├── rag_service.py
│   │   │   │   └── token_service.py  # mints LK token w/ user JWT metadata
│   │   │   ├── middleware/
│   │   │   │   ├── rate_limit.py
│   │   │   │   ├── logging.py        # PII-redacted structured logs
│   │   │   │   └── cors.py
│   │   │   └── config.py             # pydantic-settings BaseSettings
│   │   ├── Dockerfile
│   │   ├── requirements.txt
│   │   └── tests/
│   │       ├── test_pdf_devanagari.py # Hindi + Marathi PDF render test (Phase 1)
│   │       └── test_ledger_api.py
│   │
│   └── agent/                        # LiveKit Agents worker (LiveKit Cloud)
│       ├── agent/
│       │   ├── worker.py             # entrypoint, livekit.toml target
│       │   ├── voice_pipeline.py     # FallbackAdapter wiring
│       │   ├── tools.py              # all agent tools (propose, confirm, etc.)
│       │   ├── jwt_client.py         # extracts + refreshes user JWT
│       │   ├── budget.py             # voice-minute cap + session guard
│       │   ├── providers/
│       │   │   ├── stt_sarvam.py
│       │   │   ├── tts_sarvam.py
│       │   │   └── llm_sarvam.py     # optional sarvam-30b/105b
│       │   ├── rag/
│       │   │   ├── retriever.py
│       │   │   └── embedder.py       # fastembed, lazy-loaded, RSS-profiled
│       │   └── nlp/
│       │       ├── number_normaliser.py
│       │       ├── language_detector.py
│       │       └── fuzzy_match.py    # rapidfuzz
│       ├── livekit.toml              # agent deploy config
│       ├── Dockerfile                # for local dev only
│       ├── requirements.txt
│       └── tests/
│           ├── test_number_parser.py
│           ├── test_fuzzy_match.py
│           └── test_agent_tools.py   # mocked providers
│
├── packages/
│   └── shared/
│       ├── schemas.py                # all Pydantic v2 models
│       └── __init__.py
│
├── infra/
│   ├── supabase/
│   │   ├── migrations/
│   │   │   ├── 001_extensions.sql    # uuid-ossp, pgvector
│   │   │   ├── 002_tables.sql        # all tables
│   │   │   ├── 003_rls.sql           # RLS policies
│   │   │   ├── 004_grants.sql        # explicit GRANTs to anon/authenticated
│   │   │   └── 005_indexes.sql       # perf indexes + vector index
│   │   └── seed.sql
│   ├── render.yaml                   # FastAPI only
│   ├── render-combined.yaml          # agent+API combined + keep-warm ping
│   └── vercel.json
│
├── kb/
│   ├── raw/
│   │   ├── e_shram.md
│   │   ├── pm_sym.md
│   │   ├── pmjjby.md
│   │   ├── pmsby.md
│   │   ├── ayushman_bharat.md
│   │   ├── bocw.md
│   │   └── minimum_wage_guide.md     # process only; actual rates in JSON
│   ├── minimum_wage.json             # state/sector/skill/rate — official only
│   └── ingest.py
│
├── tests/
│   ├── eval/
│   │   ├── utterances.jsonl          # 30-50 labelled utterances (Phase 7)
│   │   └── run_eval.py               # accuracy + latency report; compares all models
│   ├── unit/                         # symlinks to service test dirs
│   └── integration/
│       └── test_agent_tools.py
│
├── docs/
│   ├── decisions.md
│   ├── architecture.md
│   └── demo_script.md
│
├── fonts/
│   └── NotoSansDevanagari-Regular.ttf   # bundled for PDF
│
├── .env.example
├── .env                              # gitignored
├── .gitignore
├── docker-compose.yml                # local dev: api + agent + (local pg optional)
├── Makefile
├── livekit.toml                      # top-level (points into services/agent)
└── .github/
    └── workflows/
        ├── ci.yml                    # lint + test + docker build
        ├── deploy-agent.yml          # livekit/deploy-action on push to main
        └── keepalive.yml             # cron: ping Supabase to prevent free-tier pause
```

---

## 3. Database Schema

### Tables

| Table | Key columns | Notes |
|---|---|---|
| `profiles` | `id` (FK auth.users), `name`, `phone`, `language`, `state`, `daily_voice_minutes_used`, `daily_voice_reset_at` | Voice budget tracking |
| `employers` | `id`, `user_id`, `name`, `name_aliases text[]`, `phone`, `notes` | Fuzzy match uses aliases |
| `ledger_entries` | `id`, `user_id`, `employer_id`, `work_date`, `hours`, `amount_earned`, `status` (`draft`\|`confirmed`\|`deleted`) | **Only `confirmed` rows count toward dues** (DB CHECK constraint) |
| `payments` | `id`, `user_id`, `employer_id`, `ledger_entry_id`, `amount`, `paid_at` | Linked to confirmed entries only |
| `reminders` | `id`, `user_id`, `employer_id`, `message_hi`, `message_mr`, `message_en`, `wa_link`, `sent_at` | WhatsApp deep link |
| `documents` | `id`, `user_id`, `type` (`notice`\|`receipt`), `pdf_url`, `generated_at`, `disclaimer` | fpdf2 output |
| `kb_chunks` | `id`, `scheme`, `language`, `source_url`, `chunk_text`, `embedding vector(384)`, `verified bool` | pgvector |
| `conversations` | `id`, `user_id`, `room_name`, `transcript jsonb`, `latency_metrics jsonb`, `started_at`, `ended_at` | Latency dashboard |

### RLS pattern (all user tables)
```sql
-- Example for ledger_entries
ALTER TABLE ledger_entries ENABLE ROW LEVEL SECURITY;
CREATE POLICY "user_owns_entries" ON ledger_entries
  USING (user_id = auth.uid())
  WITH CHECK (user_id = auth.uid());
-- Explicit grant so Data API exposes the table
GRANT SELECT, INSERT, UPDATE, DELETE ON ledger_entries TO authenticated;
GRANT SELECT ON ledger_entries TO anon; -- only where appropriate
```

---

## 4. Provider Strategy (LiveKit FallbackAdapter)

```python
# services/agent/agent/voice_pipeline.py
from livekit.agents.pipeline import VoicePipelineAgent
from livekit.agents import FallbackAdapter

stt = FallbackAdapter([SarvamSTT(), ElevenLabsSTT()])
tts = FallbackAdapter([SarvamTTS(), ElevenLabsTTS()])
llm = FallbackAdapter([
    OpenRouterLLM(model=FAST_MODEL),     # gemini-3.5-flash-lite
    OpenRouterLLM(model=QUALITY_MODEL),  # gemini-3.5-flash
    OpenRouterLLM(model=FALLBACK_MODEL), # deepseek-v4.1-flash
    SarvamLLM(model="sarvam-30b"),       # optional, cfg flag
])
```

No custom ABC needed — FallbackAdapter handles retries, timeouts, and cascading.

---

## 5. Two-Step Entry Confirmation

```
User speaks → LLM extracts → propose_entry() → DB row (status='draft')
                                              → Agent reads back extracted data
User says "haan" / taps card → confirm_entry(draft_id) → status='confirmed'
User says "nahi, 2500 tha"  → LLM re-extracts → new draft replaces old
```

```sql
-- DB enforces the constraint
ALTER TABLE ledger_entries
  ADD CONSTRAINT only_confirmed_count
  CHECK (status IN ('draft', 'confirmed', 'deleted'));

-- View used for all due calculations (never touches drafts)
CREATE VIEW confirmed_entries AS
  SELECT * FROM ledger_entries WHERE status = 'confirmed';
```

---

## 6. JWT Flow (Agent ↔ Supabase)

```
1. User logs in → Supabase Auth → Supabase JWT (access + refresh tokens)
2. Browser calls POST /api/token → FastAPI verifies Supabase JWT
3. FastAPI mints LiveKit token; puts Supabase JWT in participant.metadata JSON
4. Browser joins LiveKit room with that token
5. Agent receives participant.joined → reads metadata → builds supabase-py client
6. Every agent tool call uses that user-scoped client → RLS enforced automatically
7. Agent monitors JWT expiry; calls Supabase refresh endpoint when needed
```

---

## 7. Secret Layout (per deploy target)

| Secret | Vercel | Render (API) | LiveKit Cloud (Agent) |
|---|---|---|---|
| `VITE_SUPABASE_URL` | ✅ | — | — |
| `VITE_SUPABASE_ANON_KEY` | ✅ | — | — |
| `VITE_LIVEKIT_URL` | ✅ | — | — |
| `VITE_API_URL` | ✅ | — | — |
| `SUPABASE_URL` | — | ✅ | — |
| `SUPABASE_SERVICE_KEY` | — | ✅ | ❌ NEVER |
| `SUPABASE_ANON_KEY` | — | ✅ | ✅ (agent uses anon key + user JWT) |
| `LIVEKIT_API_KEY` | — | ✅ (mints tokens) | ✅ |
| `LIVEKIT_API_SECRET` | — | ✅ | ✅ |
| `SARVAM_API_KEY` | — | — | ✅ (`lk agent secret`) |
| `OPENROUTER_API_KEY` | — | — | ✅ |
| `ELEVENLABS_API_KEY` | — | — | ✅ |
| `SARVAM_LLM_ENABLED` | — | — | ✅ (bool flag) |

---

## 8. Budget Guard

```python
# services/agent/agent/budget.py
DAILY_VOICE_MINUTES_CAP = 30      # per user (env-configurable)
GLOBAL_CONCURRENT_SESSIONS = 4   # leave 1 of 5 LiveKit free slots as buffer

async def check_and_consume_budget(user_id: str, supabase_client) -> None:
    """Raises BudgetExceededError if user is over cap or global cap hit."""
    ...
```

The agent checks budget at session start and emits a friendly voice message + graceful disconnect if exceeded.

---

## 9. Pre-warm Flow

```
User logs in + consents
  → usePrewarm hook calls POST /api/token → joins LiveKit room (muted)
  → UI shows "Getting ready…" / spinner (Hindi: "तैयार हो रहे हैं…")
  → Agent worker cold-starts (10-20s hidden behind UI)
  → Agent emits "ready" data message → UI switches to mic-active state
```

---

## 10. Model Roster

| Role | Model | Env var |
|---|---|---|
| Fast extraction / tool-calling | `google/gemini-3.5-flash-lite` | `OPENROUTER_FAST_MODEL` |
| Quality drafts / notices | `google/gemini-3.5-flash` | `OPENROUTER_QUALITY_MODEL` |
| Primary fallback | `deepseek/deepseek-v4.1-flash` | `OPENROUTER_FALLBACK_MODEL` |
| Optional Indian-language LLM | `sarvam-30b` or `sarvam-105b` | `SARVAM_LLM_MODEL` + `SARVAM_LLM_ENABLED=false` |

Phase 7 eval **compares all candidates** on extraction accuracy and latency using 30-50 Hindi/Marathi/Hinglish utterances.

---

## 11. Embedding Backend

| Backend | Model | Dim | RAM | Notes |
|---|---|---|---|---|
| **local** (default) | `paraphrase-multilingual-MiniLM-L12-v2` (quantized) | 384 | ~90MB | lazy-loaded, RSS logged |
| **local-e5** | `multilingual-e5-small` (custom via `TextEmbedding.add_custom_model`) | 384 | ~90MB | "query: "/"passage: " prefixes; benchmarked in Phase 4 |
| **hosted** | Sarvam embed or OpenAI | 1536 | 0 | switchable via `EMBEDDING_BACKEND=hosted` |

Memory is profiled and logged at startup:
```
INFO  [embedder] loaded paraphrase-multilingual-MiniLM-L12-v2 rss_mb=91.4 load_ms=1823
INFO  [silero_vad] loaded rss_mb=42.1 load_ms=340
```

---

## 12. Minimum Wage Data

`kb/minimum_wage.json` structure:
```json
[
  {
    "state": "Maharashtra",
    "sector": "Domestic Worker",
    "skill_level": "unskilled",
    "daily_rate_inr": null,
    "monthly_rate_inr": null,
    "effective_from": null,
    "source_url": "https://labour.maharashtra.gov.in/...",
    "verified": false,
    "note": "FILL IN from official notification"
  }
]
```

Agent always says: *"Maharashtra mein domestic workers ka minimum wage <date> ke notification ke anusar ₹X/day hai. Kripya apne local labour office se confirm karein."*

---

## 13. Phase Breakdown (Updated)

| Phase | Deliverables |
|---|---|
| **P0** | Repo scaffold, all placeholder files, .env.example, docker-compose, Makefile, CI skeleton, livekit.toml, shared schemas |
| **P1** | Supabase migrations (001–005) with RLS + GRANTs, FastAPI CRUD + auth router, token minting, Devanagari PDF test, keepalive cron |
| **P2** | LiveKit agent worker, Sarvam STT/TTS plugins, FallbackAdapter wiring, Silero VAD, hello-world voice loop, React mic UI + pre-warm, "Getting ready" state |
| **P3** | propose_entry/confirm_entry tools, number normaliser, fuzzy employer match, language detector, due queries, budget guard, unit tests |
| **P4** | KB ingestion, fastembed embedder (lazy + profiled), pgvector retrieval, scheme Q&A with citations, e5-small benchmark, minimum_wage.json seeded |
| **P5** | draft_reminder (WhatsApp deeplink), draft_notice, fpdf2+uharfbuzz PDF with Noto Devanagari, disclaimer |
| **P6** | PWA polish, multilingual UI strings (hi/mr/en flagged for review), latency dashboard, render.yaml + render-combined.yaml + vercel.json + deploy-agent.yml |
| **P7** | 30-50 utterance eval set, run_eval.py comparing all 4 models, accuracy + latency percentile report, full README with Mermaid diagram, decisions.md, demo_script.md, seed.sql |

---

## 14. `.env.example` (Sanitised — no real keys)

```bash
# ── Sarvam ──────────────────────────────────────────
SARVAM_API_KEY=sk_your_sarvam_key_here
SARVAM_LLM_ENABLED=false
SARVAM_LLM_MODEL=sarvam-30b

# ── OpenRouter ──────────────────────────────────────
OPENROUTER_API_KEY=sk-or-v1-your_openrouter_key_here
OPENROUTER_FAST_MODEL=google/gemini-3.5-flash-lite
OPENROUTER_QUALITY_MODEL=google/gemini-3.5-flash
OPENROUTER_FALLBACK_MODEL=deepseek/deepseek-v4.1-flash

# ── LiveKit ─────────────────────────────────────────
LIVEKIT_URL=wss://your-project.livekit.cloud
LIVEKIT_API_KEY=your_livekit_api_key
LIVEKIT_API_SECRET=your_livekit_api_secret

# ── Supabase ────────────────────────────────────────
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_ANON_KEY=your_anon_key_here
SUPABASE_SERVICE_KEY=your_service_role_key_here   # Render only

# ── ElevenLabs (STT/TTS fallback) ──────────────────
ELEVENLABS_API_KEY=sk_your_elevenlabs_key_here

# ── FastAPI ─────────────────────────────────────────
API_PORT=8000
SECRET_KEY=generate_a_long_random_string_here
CORS_ORIGINS=http://localhost:3000,https://hisaab.vercel.app
DATABASE_URL=postgresql://postgres:password@db.your-ref.supabase.co:5432/postgres

# ── Frontend (Vite public vars) ─────────────────────
VITE_SUPABASE_URL=https://your-project-ref.supabase.co
VITE_SUPABASE_ANON_KEY=your_anon_key_here
VITE_LIVEKIT_URL=wss://your-project.livekit.cloud
VITE_API_URL=https://your-render-service.onrender.com

# ── Feature flags ───────────────────────────────────
PHONE_OTP_ENABLED=false           # Twilio DLT required; OFF by default
EMBEDDING_BACKEND=local           # local | local-e5 | hosted
DUES_NOTICE_THRESHOLD_INR=500
DUES_AGE_DAYS_THRESHOLD=30
DAILY_VOICE_MINUTES_CAP=30
GLOBAL_CONCURRENT_SESSIONS=4

# ── Observability ───────────────────────────────────
LOG_LEVEL=INFO
ENABLE_LATENCY_DASHBOARD=true
```

---

## 15. Key Decisions Recorded

| # | Decision | Rationale |
|---|---|---|
| 1 | LiveKit FallbackAdapter instead of custom ABCs | Less code, battle-tested, automatic retries and cascading |
| 2 | Agent never holds service key | Defense-in-depth: RLS is the only gate for agent writes |
| 3 | propose → confirm two-step | Prevents silent wrong entries; enforced at DB level |
| 4 | fpdf2 + uharfbuzz + Noto | ReportLab has weak Devanagari shaping; uharfbuzz handles conjuncts |
| 5 | Silero VAD local | Saves ~200ms vs cloud VAD; CPU-only ONNX fits 512MB |
| 6 | fastembed paraphrase-MiniLM | Quantized, 90MB, multilingual, no GPU; benchmarked against e5-small |
| 7 | Lazy embedding load | Avoid OOM on cold start; profile actual RSS |
| 8 | Supabase ap-south-1 | Closest region to Indian users; lower latency for auth + DB queries |
| 9 | Agent deployed to LiveKit Cloud | Native integration, no Render slot wasted; keep-warm via pre-warm flow |
| 10 | Phone-OTP behind feature flag | DLT registration blocks rapid prototyping; re-enable when registered |
| 11 | Minimum wage from official notifications only | Prevents incorrect legal advice; every rate must have source_url + verified flag |

---

> **⚠️ FLAGGED FOR REVIEW**
> Hindi and Marathi UI strings in `apps/web/src/i18n/hi.json` and `mr.json` are
> written by the AI and **must be reviewed by a native speaker before production use**.
