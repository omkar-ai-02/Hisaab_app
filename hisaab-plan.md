# Hisaab — Implementation Plan & Phase 0 Deliverables

> Voice-first wage ledger and rights assistant for India's informal workers.
> Portfolio-grade · Production quality · Free-tier friendly

---

## 1. Architecture Overview

```mermaid
flowchart TD
    subgraph Client["Browser / PWA (Vercel)"]
        UI["React + Tailwind\nMobile-first PWA"]
        MIC["Big Mic Button\nlivekit-client SDK"]
    end

    subgraph LiveKit_Cloud["LiveKit Cloud (free tier)"]
        ROOM["LiveKit Room\n(WebRTC)"]
    end

    subgraph Agent_Worker["Agent Worker (Render / Fly.io)"]
        AGENT["LiveKit Agent\n(Python SDK)"]
        VAD["Silero VAD\n(local ONNX)"]
        STT_PLUG["STT Plugin\nSarvam Saaras v3\n↓ fallback ElevenLabs"]
        LLM_PLUG["LLM Plugin\nOpenRouter\nfast model (extract)\nquality model (draft)"]
        TTS_PLUG["TTS Plugin\nSarvam Bulbul v3\n↓ fallback ElevenLabs"]
        TOOLS["Agent Tools\nlog_entry · get_dues\nlist_entries · draft_reminder\ndraft_notice · check_scheme"]
        RAG["RAG Engine\nfastembed ONNX\npgvector query"]
        NUM["Number Normaliser\nHindi/Marathi → int"]
        FUZZY["Fuzzy Employer\nMatcher (rapidfuzz)"]
    end

    subgraph API["FastAPI Service (Render)"]
        REST["REST Endpoints\n/ledger /employers\n/reminders /documents\n/schemes /auth"]
        PDF["PDF Generator\nReportLab / WeasyPrint"]
        INGEST["KB Ingest Script\nchunk + embed + upsert"]
    end

    subgraph Supabase["Supabase (Tokyo ap-northeast-1)"]
        AUTH["Supabase Auth\nphone-OTP / email"]
        PG["Postgres 17\n+ pgvector"]
        RLS["Row Level Security\non every table"]
    end

    UI -->|"WebRTC"| ROOM
    MIC -->|"livekit-client"| ROOM
    ROOM <-->|"Agent SDK"| AGENT
    AGENT --> VAD --> STT_PLUG --> LLM_PLUG --> TOOLS --> TTS_PLUG
    TOOLS --> REST
    REST --> PG
    AUTH --> UI
    LLM_PLUG --> RAG --> PG
    UI -->|"REST / HTTPS"| REST
    REST --> PDF
    INGEST --> PG
```

---

## 2. Repo Layout

```
hisaab/
├── apps/
│   └── web/                    # Vite + React PWA
│       ├── src/
│       │   ├── components/     # Mic, LedgerCard, SchemeFinder …
│       │   ├── pages/          # Login, Home, Ledger, Summary, Reminder, Schemes, Settings
│       │   ├── hooks/          # useVoice, useAuth, useLedger
│       │   ├── lib/            # livekit-client setup, supabase-js client
│       │   └── i18n/           # hi / mr / en JSON strings
│       ├── public/             # PWA manifest, icons
│       ├── index.html
│       ├── vite.config.ts
│       └── tailwind.config.ts
│
├── services/
│   ├── api/                    # FastAPI REST service
│   │   ├── app/
│   │   │   ├── main.py
│   │   │   ├── routers/        # auth, ledger, employers, reminders, documents, schemes
│   │   │   ├── models/         # SQLAlchemy / Supabase ORM stubs
│   │   │   ├── schemas/        # Pydantic v2 (shared import from packages/shared)
│   │   │   ├── services/       # pdf_service, rag_service, number_parser, fuzzy_match
│   │   │   ├── middleware/     # rate_limit, logging, cors
│   │   │   └── config.py       # pydantic-settings BaseSettings
│   │   ├── Dockerfile
│   │   ├── requirements.txt
│   │   └── tests/
│   │
│   └── agent/                  # LiveKit Agents worker
│       ├── agent/
│       │   ├── worker.py       # entrypoint
│       │   ├── voice_pipeline.py
│       │   ├── tools.py        # all 6 agent tools
│       │   ├── providers/
│       │   │   ├── stt/        # sarvam_stt.py, elevenlabs_stt.py, base.py
│       │   │   ├── tts/        # sarvam_tts.py, elevenlabs_tts.py, base.py
│       │   │   └── llm/        # openrouter_llm.py, base.py
│       │   ├── rag/            # retriever.py, embedder.py (fastembed)
│       │   ├── nlp/            # number_normaliser.py, language_detector.py
│       │   └── config.py
│       ├── Dockerfile
│       ├── requirements.txt
│       └── tests/
│
├── packages/
│   └── shared/                 # Pydantic schemas shared by API + Agent
│       ├── schemas.py          # LedgerEntry, Payment, Reminder, KBChunk …
│       └── __init__.py
│
├── infra/
│   ├── supabase/
│   │   ├── migrations/         # 001_init.sql, 002_rls.sql, 003_pgvector.sql …
│   │   └── seed.sql            # demo data for recruiter demo
│   ├── docker-compose.yml
│   ├── render.yaml
│   └── vercel.json
│
├── kb/                         # Knowledge base raw docs + ingestion
│   ├── raw/                    # PDF / markdown scheme docs
│   │   ├── e_shram.md
│   │   ├── pm_sym.md
│   │   ├── pmjjby.md
│   │   ├── pmsby.md
│   │   ├── ayushman_bharat.md
│   │   ├── bocw.md
│   │   └── minimum_wage.md
│   └── ingest.py               # chunk → embed → upsert to pgvector
│
├── tests/
│   ├── eval/
│   │   ├── utterances.jsonl    # 30-50 labelled test utterances
│   │   └── run_eval.py         # extraction + latency report
│   ├── unit/
│   │   ├── test_number_parser.py
│   │   ├── test_fuzzy_match.py
│   │   └── test_dues.py
│   └── integration/
│       └── test_agent_tools.py # mocked providers
│
├── docs/
│   ├── decisions.md
│   ├── architecture.md
│   └── demo_script.md          # 60-second recruiter demo
│
├── .env.example
├── .github/
│   └── workflows/
│       ├── ci.yml              # lint + test + build
│       └── deploy.yml          # on push to main
├── docker-compose.yml
├── Makefile
└── README.md
```

---

## 3. Database Schema (preview — full SQL in Phase 1)

| Table | Key columns | RLS |
|---|---|---|
| `profiles` | id (FK auth.users), name, phone, language, state, created_at | user = owner |
| `employers` | id, user_id, name, name_aliases[], phone, notes | user = owner |
| `ledger_entries` | id, user_id, employer_id, work_date, hours, amount_earned, notes, confirmed | user = owner |
| `payments` | id, user_id, employer_id, ledger_entry_id, amount, paid_at, payment_method | user = owner |
| `reminders` | id, user_id, employer_id, message_hi, message_mr, message_en, wa_link, sent_at | user = owner |
| `documents` | id, user_id, type (notice/receipt), content_pdf_url, generated_at | user = owner |
| `kb_chunks` | id, scheme, language, source_url, chunk_text, embedding (vector 384) | public read |
| `conversations` | id, user_id, room_name, transcript_jsonb, started_at, ended_at | user = owner |

---

## 4. Provider Abstraction Interfaces

```python
# Base interface (services/agent/agent/providers/base.py)
class STTProvider(ABC):
    async def transcribe(self, audio: AudioFrame) -> STTResult: ...
    async def stream(self, audio_stream: AsyncIterator[AudioFrame]) -> AsyncIterator[STTResult]: ...

class TTSProvider(ABC):
    async def synthesize(self, text: str, language: str) -> AudioFrame: ...
    async def stream(self, text_stream: AsyncIterator[str], language: str) -> AsyncIterator[AudioFrame]: ...

class LLMProvider(ABC):
    async def complete(self, messages: list[Message], tools: list[Tool]) -> LLMResult: ...
    async def stream(self, messages: list[Message]) -> AsyncIterator[str]: ...
```

Failover wraps each provider:
```
SarvamSTT ──(error/timeout)──▶ ElevenLabsSTT
SarvamTTS ──(error/timeout)──▶ ElevenLabsTTS
OpenRouterFast ──(error)──▶ OpenRouterQuality (same key, different model)
```

---

## 5. Agent Tool Signatures

```python
@tool
async def log_entry(employer: str, date: str, hours: float,
                    amount_earned: float, amount_paid: float,
                    notes: str = "") -> LogResult: ...

@tool
async def get_dues(employer: str | None = None,
                   period: str | None = None) -> DuesResult: ...

@tool
async def list_entries(employer: str | None = None,
                       limit: int = 10) -> list[LedgerEntry]: ...

@tool
async def draft_reminder(employer: str, language: str = "hi") -> ReminderDraft: ...

@tool
async def draft_notice(employer: str) -> NoticeDraft: ...

@tool
async def check_scheme_eligibility(age: int, occupation: str,
                                   state: str, income: float,
                                   existing_cards: list[str]) -> EligibilityResult: ...
```

---

## 6. Phase Breakdown & Timeline

| Phase | What gets built | Key outputs |
|---|---|---|
| **P0** | Plan, scaffold, env, Docker, CI | This doc + repo skeleton |
| **P1** | Supabase schema, RLS, FastAPI CRUD, auth | SQL migrations, REST API, Pytest |
| **P2** | LiveKit agent, Sarvam STT/TTS, hello-world voice loop, mic UI | Agent worker, React mic component |
| **P3** | Entity extraction, number normaliser, confirmation loop, ledger tools | Tools, unit tests, eval baseline |
| **P4** | RAG pipeline, KB ingestion, scheme Q&A with citations | Embeddings, ingest.py, retriever |
| **P5** | Reminders (WhatsApp deeplink), PDF dispute notice | PDF gen, reminder router |
| **P6** | PWA polish, multilingual UI, latency dashboard, deploy configs | render.yaml, vercel.json, CI/CD |
| **P7** | Eval suite, 30-50 utterances, accuracy/latency report, full README | eval results, docs |

---

## 7. Environment Variables (.env.example)

```bash
# --- Sarvam ---
SARVAM_API_KEY=sk_...

# --- OpenRouter ---
OPENROUTER_API_KEY=sk-or-v1-...
OPENROUTER_FAST_MODEL=mistralai/mistral-nemo           # extraction / tools
OPENROUTER_QUALITY_MODEL=google/gemini-flash-1.5       # drafts / notices

# --- LiveKit ---
LIVEKIT_URL=..
LIVEKIT_API_KEY=..
LIVEKIT_API_SECRET=...

# --- Supabase ---
SUPABASE_URL=...
SUPABASE_ANON_KEY=...
SUPABASE_SERVICE_KEY=...
DATABASE_URL=....

# --- ElevenLabs (fallback) ---
ELEVENLABS_API_KEY=sk_your_elevenlabs_key_here

# --- FastAPI ---
API_PORT=8000
CORS_ORIGINS=http://localhost:3000,https://hisaab.vercel.app
SECRET_KEY=...                   # JWT signing

# --- Feature flags ---
STT_PROVIDER=sarvam              # sarvam | elevenlabs
TTS_PROVIDER=sarvam              # sarvam | elevenlabs
DUES_NOTICE_THRESHOLD_INR=500    # trigger dispute notice
DUES_AGE_DAYS_THRESHOLD=30       # trigger dispute notice

# --- Observability ---
LOG_LEVEL=INFO
ENABLE_LATENCY_DASHBOARD=true
```

---

## 8. Key Architectural Decisions

| Decision | Choice | Rationale |
|---|---|---|
| DB + Auth | Supabase | Postgres + pgvector + RLS + Auth in one free-tier service. Beats Firebase for SQL queries and pgvector for RAG. |
| Voice infra | LiveKit Cloud | Real-time WebRTC, Python Agent SDK, free tier. Avoids telephony complexity for MVP. |
| STT/TTS | Sarvam (Indian languages first) | Native Hindi/Marathi support, low latency for Indian networks. ElevenLabs as fallback for reliability. |
| VAD | Silero ONNX (local) | Avoids round-trip to cloud for VAD; reduces TTFA by ~200ms; CPU-only, fits 512MB RAM. |
| Embeddings | fastembed multilingual-e5-small | 384-dim ONNX model, ~90MB, runs in RAM, multilingual, no GPU needed. |
| LLM routing | OpenRouter | Single API key, model-switchable via env, supports function calling across providers. |
| PDF | ReportLab | Pure Python, no headless browser, fits in Render free tier RAM. |
| Frontend | Vite + React + Tailwind | Fast builds, wide ecosystem, Vercel zero-config deploy. |
| Numbers | Custom normaliser | LLMs hallucinate amounts; arithmetic MUST be in Python/SQL. |

---

## 9. Questions Before Coding

> These are the **blockers** I need you to answer before I write the first line of code.

### Q1 — Auth method
The spec says "phone-OTP or email/Google". Which do you prefer for MVP?
- **A) Phone-OTP** (best for field workers with no email, but needs Twilio/MSG91 — adds a dependency)
- **B) Email + Google OAuth** (zero extra cost, works for demo/portfolio; workers could use a family member's Gmail)
- **C) Both** (more work, Phase 1 scope risk)

### Q2 — Supabase anon + service keys
I have your project ID and DB password but I need the **anon key** and **service_role key** from your Supabase dashboard.
👉 Go to: Supabase Dashboard → Project Settings → API → "Project API keys"
Can you paste them here?

### Q3 — OpenRouter model preference
I'll default to:
- Fast model (extraction): `google/gemini-flash-1.5` (free tier on OpenRouter)
- Quality model (drafts): `google/gemini-flash-1.5` (same, or bump to Gemini Pro?)

Is that okay, or do you have a preferred model?

### Q4 — Deployment target
The spec says Render or Fly.io for the backend. Which do you want?
- **A) Render** (simpler, great free tier, cold starts ~30s)
- **B) Fly.io** (faster cold starts, slightly more config)

### Q5 — Hindi/Marathi UI copy
Do you want me to write the UI strings in Hindi + Marathi from scratch, or should I leave placeholders and you'll fill them in?

### Q6 — Minimum wage data
The KB will cover e-Shram, PM-SYM, PMJJBY, PMSBY, Ayushman Bharat, BOCW, and minimum wage basics.
For minimum wage, should I use a **generic national floor** (₹176/day unskilled) or do you want **state-specific tables** (Maharashtra, Delhi, UP, etc.)?

---

## 10. What Gets Built in This Phase (P0)

After you answer the questions above I will immediately scaffold:

1. Full repo directory tree with all placeholder files
2. `.env.example` with all variables
3. `docker-compose.yml` (api + agent services, Postgres for local dev)
4. `Makefile` (dev, test, lint, build targets)
5. GitHub Actions CI skeleton (lint + test + docker build)
6. `README.md` skeleton with architecture diagram
7. `docs/decisions.md` skeleton
8. `packages/shared/schemas.py` — all Pydantic v2 models

**No API keys will be committed to the repo.**
