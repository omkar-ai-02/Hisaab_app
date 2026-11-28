# Hisaab (हिसाब)

> **Voice-first wage ledger and rights assistant for India's informal workers.**
> Built for domestic helpers, construction labourers, drivers, and street vendors.

[![CI](https://github.com/YOUR_USERNAME/hisaab/actions/workflows/ci.yml/badge.svg)](https://github.com/YOUR_USERNAME/hisaab/actions/workflows/ci.yml)

---

## The Problem

450 million informal workers in India are paid in cash with no records.
Wage theft is rampant and goes unproven — *"I worked 22 days, they paid for 15."*
Most workers can't comfortably read or type. **Speaking is the only practical interface.**

## Solution

Hisaab lets workers log wages, query dues, and generate dispute notices entirely by voice —
in Hindi, Marathi, or Hinglish. No smartphone literacy required.

**Impact metric:** % of logged dues recovered within 30 days (tracked in Phase 7 eval).

---

## Architecture

```mermaid
flowchart TD
    subgraph Vercel["Vercel (PWA)"]
        UI["React + Tailwind\nMobile-first PWA"]
    end
    subgraph LiveKit["LiveKit Cloud"]
        ROOM["WebRTC Room"]
        AGENT["Agent Worker\n(lk agent deploy)"]
    end
    subgraph Render["Render (FastAPI)"]
        API["REST API\nToken minting"]
    end
    subgraph Supabase["Supabase ap-south-1"]
        PG["Postgres + pgvector\nRLS on all tables"]
        AUTH["Auth\nGoogle OAuth"]
    end
    UI -->|WebRTC| ROOM
    ROOM <-->|Agent SDK| AGENT
    AGENT -->|user JWT from metadata| PG
    UI -->|REST| API
    API -->|service key| PG
    UI -->|login| API
    API -->|mint LK token + embed JWT| UI
    AUTH --> UI
```

---

## Demo

> 🎬 *Demo GIF coming in Phase 6*

---

## Setup (< 10 minutes)

### Prerequisites
- Python 3.13, Node.js 20, pnpm 9, Docker
- Accounts: Supabase (free), LiveKit Cloud (free), OpenRouter (free), Sarvam AI, ElevenLabs (free)

### 1. Clone & install
```bash
git clone https://github.com/YOUR_USERNAME/hisaab.git
cd hisaab
cp .env.example .env
# Fill in your keys in .env
make setup
```

### Windows PowerShell Local Setup (per-service venvs)
Each service uses its own Python 3.13 virtual environment (`services/api/.venv` and `services/agent/.venv`) so dependency versions never collide:

```powershell
# 1. API service
cd services\api
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000   # always use python -m uvicorn

# 2. Agent service (separate terminal)
cd services\agent
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# Run agent locally:
# - console mode (headset/mic + speakers, skips Supabase DB/RPC, logs metrics to stdout):
python -m agent.worker console
# - dev mode (connects to LiveKit Cloud, requires real JWT metadata from API):
python -m agent.worker dev
# - start mode (production worker, agent_name="hisaab"):
python -m agent.worker start
```

> **Note on `cli.run_app` deprecation warning:** `livekit-agents==1.9.0` prints a `DeprecationWarning` for `cli.run_app(...)` because LiveKit's new entrypoint (`python -m livekit.agents console`) delegates the TUI to the Go `lk` CLI (`--connect-addr`). On Windows without the `lk` binary installed, `python -m agent.worker console|dev|start` via `cli.run_app` with `agent_name="hisaab"` is the working standalone entrypoint.

> **Troubleshooting (Windows PowerShell):**
> - **Wrong interpreter / `ModuleNotFoundError`:** Never run bare `uvicorn` — it can pick up a global Python install outside your `.venv`. Always run `python -m uvicorn app.main:app --reload --port 8000` after activating `.\.venv\Scripts\Activate.ps1` (verify with `python -c "import sys; print(sys.executable)"`).
> - **`.env` not found / dummy `LIVEKIT_URL` (`ws://localhost`):** Both `services/api/app/config.py` and `services/agent/agent/config.py` resolve the repo-root `.env` via `Path(__file__)` automatically regardless of your working directory. However, OS/User environment variables always override `.env` — if you previously ran a local LiveKit server, clear stale variables in PowerShell:
>   ```powershell
>   Remove-Item Env:LIVEKIT_URL, Env:LIVEKIT_API_KEY, Env:LIVEKIT_API_SECRET -ErrorAction SilentlyContinue
>   # And to remove permanently from Windows User env vars:
>   [Environment]::SetEnvironmentVariable("LIVEKIT_URL", $null, "User")
>   [Environment]::SetEnvironmentVariable("LIVEKIT_API_KEY", $null, "User")
>   [Environment]::SetEnvironmentVariable("LIVEKIT_API_SECRET", $null, "User")
>   ```

### 2. Apply Supabase migrations
```bash
supabase login
supabase link --project-ref YOUR_PROJECT_REF
make push-db
```

### 3. Run locally
```bash
make dev        # starts api + agent via docker-compose
make dev-web    # in a separate terminal: Vite at :3000
```

### 4. Set LiveKit agent secrets
```bash
lk agent secret set SARVAM_API_KEY "sk_..."
lk agent secret set OPENROUTER_API_KEY "sk-or-v1-..."
lk agent secret set ELEVENLABS_API_KEY "sk_..."
lk agent secret set SUPABASE_URL "https://..."
lk agent secret set SUPABASE_ANON_KEY "..."
```

### 5. Test
```bash
make test       # API + agent tests
make test-unit  # number parser + fuzzy match only
```

---

## Environment Variables

| Variable | Where | Description |
|---|---|---|
| `SARVAM_API_KEY` | Agent (lk secret) | Sarvam STT/TTS |
| `OPENROUTER_API_KEY` | Agent | LLM access |
| `OPENROUTER_FAST_MODEL` | Agent | Extraction model (default: gemini-3.5-flash-lite) |
| `OPENROUTER_QUALITY_MODEL` | Agent | Draft/notice model (default: gemini-3.5-flash) |
| `OPENROUTER_FALLBACK_MODEL` | Agent | Fallback LLM (default: deepseek-v4.1-flash) |
| `ELEVENLABS_API_KEY` | Agent | STT/TTS fallback |
| `LIVEKIT_URL` | All | wss://... |
| `LIVEKIT_API_KEY` | Render + Agent | LiveKit API key |
| `LIVEKIT_API_SECRET` | Render + Agent | LiveKit secret |
| `SUPABASE_URL` | Render + Agent | Project URL |
| `SUPABASE_ANON_KEY` | Vercel + Render + Agent | Public anon key |
| `SUPABASE_SERVICE_KEY` | **Render only** | Admin key — never the agent |
| `DATABASE_URL` | Migration scripts (optional) | Postgres direct URL |
| `ENABLE_DOCS` | Render / local | Expose `/docs` Swagger UI (default `true`) |
| `VITE_SUPABASE_URL` | Vercel | Public Supabase URL |
| `VITE_SUPABASE_ANON_KEY` | Vercel | Public anon key |
| `VITE_LIVEKIT_URL` | Vercel | LiveKit URL |
| `VITE_API_URL` | Vercel | FastAPI URL |
| `VITE_PREWARM_MODE` | Vercel | `on_home` \| `on_tap` (invalid values warn and default to `on_home`) |
| `PHONE_OTP_ENABLED` | Render | default `false` (needs DLT) |
| `EMBEDDING_BACKEND` | Agent | `routed_lexical` (default, 154MB) / `fastembed-e5` / `fastembed-minilm` |
| `ENABLE_RAG_TIER2` | Agent | `false` (`true` enables Supabase `match_kb_chunks` vector RPC) |
| `DAILY_VOICE_MINUTES_CAP` | Agent | Per-user cap (default: 30) |

---

## Deployment

### Frontend → Vercel
```bash
# Connect GitHub repo in Vercel dashboard
# Set VITE_* env vars in Vercel project settings
# vercel.json is pre-configured
```

### Backend → Render
```bash
# Connect GitHub repo in Render dashboard
# Point to infra/render.yaml
# Set secrets in Render dashboard (not render.yaml)
```

### Agent → LiveKit Cloud
```bash
# Automated via GitHub Actions on push to main
# See .github/workflows/deploy-agent.yml
# Manual: lk agent deploy --config livekit.toml
```

---

## Cost Breakdown (all free tier)

| Service | Free Tier / Intro Pricing | Usage |
|---|---|---|
| Supabase | 500MB DB, 50K MAU | Schema + pgvector (`kb_chunks`) |
| LiveKit Cloud | 1,000 session-min/mo | Voice sessions (`empty_timeout=20s`) |
| Groq | Free tier (`qwen3.8-27b`, `gpt-oss-20b`) | Primary + last-resort LLM |
| Sarvam AI | `₹10/₹25` per 1M in/out tokens (`sarvam-105b-conversations`, check `dashboard.sarvam.ai`) | STT (`saaras:v3`), TTS (`bulbul:v3`), secondary LLM |
| Render | 512MB, sleeps after 15min | FastAPI |
| Vercel | Unlimited static | PWA |
| ElevenLabs | 10K chars/mo | STT/TTS fallback |
| **Total** | **~₹0/mo MVP** | Cached greetings (`45` chars prebuilt), free tiers + metered Sarvam |

---

## Evaluation Results

> Measured across `54` live utterances (`hi`, `mr`, `hi-mix`, `en`, including `8` adversarial cases) plus Phase 4 retrieval (`N=40`) and rules-engine (`N=30`) suites. Full breakdown in [docs/eval-results.md](docs/eval-results.md). Hindi/Marathi labels carry `needs_native_review: true`.

| Model / Module | Tool / Hit Acc | Field / Refusal Acc | Amount / Rules Acc | Adversarial Gate | p50 / p95 Latency | Prompt Tokens |
|---|---:|---:|---:|---:|---:|---:|
| `qwen/qwen3.8-27b` (6-tool baseline) | 91% | 76% | 89% | 100% | 346ms / 593ms | 1304 |
| `openai/gpt-oss-20b` (6-tool baseline) | 87% | 61% | 75% | 100% | 467ms / 618ms | 713 |
| `sarvam-105b-conversations` (9-tool Phase 4) | **98%** | **93%** | **89%** | 88% | **209ms / 374ms** | 1671 (`1711` max) |
| Phase 4 Scheme RAG + Rules (`routed_lexical`) | **86% Hit@1 / 100% Hit@3** | **100% Refusal** (`5/5`) | **100% Rules** (`30/30`) | — | **5.63ms / 6.41ms** | 153.8 MB RSS |

---

## Measured Performance

> Run `services/api/.venv/Scripts/python.exe scripts/latency_report.py` after phone tests (see [docs/measure.md](docs/measure.md) for cold-start instructions).

| Metric | Hindi (`hi`) | Marathi (`mr`) | Hinglish (`hi-mix`) | English (`en`) |
|---|---|---|---|---|
| Cold Start (first dispatch after idle) | TBD | TBD | TBD | TBD |
| Warm Join (`agent_joining -> active`) | TBD | TBD | TBD | TBD |
| `eos_to_stt` (p50 / p95) | TBD / TBD | TBD / TBD | TBD / TBD | TBD / TBD |
| `llm_ttft` (p50 / p95) | TBD / TBD | TBD / TBD | TBD / TBD | TBD / TBD |
| `tts_ttfa` (p50 / p95) | TBD / TBD | TBD / TBD | TBD / TBD | TBD / TBD |
| `total_ttfa` (p50 / p95) | TBD / TBD | TBD / TBD | TBD / TBD | TBD / TBD |
| Est. Cost (INR / conversation min) | TBD | TBD | TBD | TBD |

---

## Known Limitations

- Voice requires a network connection (no offline mode in MVP)
- Phone-OTP disabled pending DLT registration
- Minimum wage data is incomplete; all rates need official verification
- Hindi/Marathi UI strings need native speaker review
- LiveKit Cloud free tier: 1,000 session-minutes/month total

---

## Roadmap

- [ ] WhatsApp voice note ingestion (Phase 8)
- [ ] LiveKit SIP integration for feature phone / IVR access
- [ ] Offline mode (Service Worker + local queue)
- [ ] Gujarati, Tamil, Telugu language support
- [ ] Government scheme application tracking
- [ ] Employer wage history (read-only sharing link)
- [ ] Re-enable phone-OTP after DLT registration
