# Hisaab — Key Architecture Decisions

> This document records decisions made during design so future contributors understand *why*, not just *what*.

---

## 1. Why Supabase?

**Decision:** Use Supabase (Postgres + pgvector + Auth + RLS + PostgREST) as the single backend data store.

**Alternatives considered:** Firebase, PlanetScale, raw Postgres on Railway.

**Rationale:**
- Postgres + pgvector in one service means no separate vector DB (Pinecone, Weaviate) needed
- RLS enforced at the database level — even if the application code has a bug, users cannot read each other's data
- Supabase Auth handles Google OAuth and phone-OTP without a separate auth service
- Free tier (500MB, 50K monthly active users) covers MVP and demo load
- PostgREST auto-generates a REST API from the schema, reducing boilerplate

**Tradeoffs:**
- Free project pauses after 7 days inactivity → mitigated with GitHub Actions cron keep-alive
- Tokyo region was initially chosen; migrated to ap-south-1 (Mumbai) for lower Indian latency
- pgvector HNSW index works well up to ~1M vectors; beyond that, consider dedicated vector DB

---

## 2. Why LiveKit Agents + LiveKit Cloud?

**Decision:** Use LiveKit Cloud for real-time voice (WebRTC) and deploy the agent worker via `lk agent deploy`.

**Alternatives considered:** Twilio Voice, Daily.co, Deepgram streaming + custom WebSocket.

**Rationale:**
- Native Python agent SDK with FallbackAdapter, VAD, and plugin ecosystem
- WebRTC handles mobile network variability better than WebSocket streaming
- `lk agent deploy` to LiveKit Cloud means no agent server to manage
- Free tier: 1,000 session minutes/month, 5 concurrent sessions — enough for demo

**Tradeoffs:**
- 1,000 minutes/month is tight for real usage → budget guard per user limits abuse
- LiveKit Cloud agent cold start: 10–20s → mitigated with pre-warm flow at login
- No telephony in MVP → roadmap: LiveKit SIP for feature phone access

---

## 3. Why Silero VAD locally?

**Decision:** Run Silero VAD as a local ONNX model in the agent worker, not via a cloud VAD API.

**Rationale:**
- Saves ~200ms round-trip vs cloud VAD call
- Silero is CPU-only, ~40MB, fits in 512MB worker RAM
- LiveKit agents plugin (`livekit-agents[silero]`) makes integration trivial

**Tradeoffs:**
- Consumes ~40MB RAM → profiled and logged at startup
- CPU inference adds ~5ms latency → negligible vs STT/LLM latency

---

## 4. Why LiveKit FallbackAdapter instead of custom provider ABCs?

**Decision:** Use `livekit.agents.FallbackAdapter` for STT, TTS, and LLM provider fallback, removing custom ABC classes from v1 plan.

**Rationale:**
- FallbackAdapter is battle-tested, handles retries and timeouts automatically
- Reduces ~200 lines of custom failover code
- Plugin ecosystem (livekit-plugins-sarvam, livekit-plugins-elevenlabs) already implement the right interfaces

**Tradeoffs:**
- Tied to LiveKit agent SDK versioning → pin exact version in requirements.txt
- If LiveKit changes FallbackAdapter API, all provider wiring needs updating

---

## 5. Why fastembed paraphrase-multilingual-MiniLM-L12-v2?

**Decision:** Default embedding model is `paraphrase-multilingual-MiniLM-L12-v2` (quantized, 384-dim) via fastembed.

**Alternatives:** multilingual-e5-small (OpenAI-compatible), Sarvam embed API, OpenAI text-embedding-3-small.

**Rationale:**
- Fits in ~90MB RSS (measured; budgeted under 512MB total)
- Multilingual: covers Hindi, Marathi, English without separate models
- fastembed handles quantized ONNX natively, no GPU needed
- Free (no API cost per embedding)

**Tradeoffs:**
- May underperform multilingual-e5-small on Hindi/Marathi recall → Phase 4 benchmark on a small retrieval set
- Lazy-loaded to avoid OOM on cold start; first query takes ~2s → document in latency dashboard

---

## 6. Why fpdf2 + uharfbuzz instead of ReportLab?

**Decision:** Generate Devanagari PDFs with fpdf2 (layout) + uharfbuzz (glyph shaping) + embedded Noto Sans Devanagari.

**Alternatives:** ReportLab, WeasyPrint, headless Chromium (via Playwright).

**Rationale:**
- ReportLab's Devanagari support does not handle conjunct consonants (mātrā + halant sequences) correctly — text renders as garbled
- WeasyPrint needs libcairo + libpango (adds ~80MB to Docker image)
- Headless Chromium is ~300MB and blows the 512MB RAM budget
- fpdf2 + uharfbuzz produces correct Devanagari shaping with just the font file; total image size impact: ~4MB

**Tradeoffs:**
- Complex shaping logic (Marathi, conjuncts) requires careful testing → Phase 1 adds Hindi + Marathi PDF render tests

---

## 7. Why agent never holds SUPABASE_SERVICE_KEY?

**Decision:** The LiveKit agent reads participant metadata for the user's Supabase JWT and builds a user-scoped client. It never receives or uses `SUPABASE_SERVICE_KEY`.

**Rationale:**
- Defense-in-depth: even if the agent is compromised, it cannot read other users' data
- RLS policies are the primary access control gate — the application code is a secondary layer
- The service key is restricted to Render (FastAPI) where it's needed for admin operations (ingest, PDF storage, auth management)

**Tradeoffs:**
- Agent must handle JWT refresh (1-hour expiry) → `jwt_client.py` monitors age and refreshes proactively
- Agent cannot perform admin operations (e.g., full-text search across all users) → by design

---

## 8. Why Phone-OTP behind a feature flag?

**Decision:** `PHONE_OTP_ENABLED=false` by default. Phone-OTP with Twilio requires Indian DLT (Distributed Ledger Technology) registration, which takes 1–2 weeks and needs a business entity.

**Rationale:**
- DLT registration is a compliance requirement for all Indian SMS providers since 2021
- Google OAuth + Email covers the demo/portfolio use case without this overhead
- The flag allows re-enabling when DLT registration is complete

**Tradeoffs:**
- Target users (domestic helpers, construction workers) may not have Google accounts
- Short-term fix: allow family member's Gmail; long-term fix: re-enable phone-OTP

---

## 9. Why minimum wage data from official notifications only?

**Decision:** `kb/minimum_wage.json` contains only rates sourced from official government notifications. Unverified entries are marked with `"verified": false`.

**Rationale:**
- Incorrect minimum wage information could lead workers to under-claim or over-claim
- The agent always cites the source URL and advises confirming with the labour office
- Better to show "data not available" than a wrong number

**Tradeoffs:**
- Initial JSON has all rates as `null` — requires manual research to fill
- Coverage is limited to 5 states (Maharashtra, Delhi, UP, Karnataka, Gujarat) for MVP

---

## 10. Why OpenRouter?

**Decision:** Use OpenRouter (OpenAI-compatible API) for LLM access with model-switching via env vars.

**Rationale:**
- Single API key, single endpoint, 100+ models available
- Free-tier models available (Gemini flash variants, DeepSeek)
- Model can be swapped without code changes — critical for Phase 7 eval comparing models
- Native function calling / structured outputs for entity extraction

**Tradeoffs:**
- OpenRouter adds ~20–50ms latency vs direct API (proxied)
- Model availability can change → pin specific model versions in env vars
- Rate limits are per-model, not per-account — monitor carefully
