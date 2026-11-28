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

---

## 11. Gate 1 Voice Decisions (Measured Benchmarks, 2026-11-26)

### 11a. Endpointing: Sarvam `STTRealtime(endpointing="vad")` vs Silero + `DynamicEndpointing`
**Benchmark setup:** Real-time paced 16kHz PCM audio for Hindi (`5.10s`), Marathi (`5.39s`), and Hinglish (`4.30s`) with a `650ms` mid-sentence pause spliced in and `1500ms` trailing silence (`scripts/probes/bench_endpointing.py`):

| Utterance | (1) Sarvam `STTRealtime` (`vad`) Splits | (1) EOS → Final | (2) Silero + `STT.stream()` Splits | (2) VAD Trigger After Speech |
|---|---|---|---|---|
| Hindi (`hi-IN`) | **0 splits (1 seg)** | 1559.5 ms *(~60ms after 1.5s tail)* | 1 premature split (2 segs, duplicated `"4 4"`) | 1104.7 ms |
| Marathi (`mr-IN`) | **0 splits (1 seg)** | 1572.7 ms *(~73ms after 1.5s tail)* | 1 premature split (2 segs, garbled `"4 तारीख"`) | 1192.5 ms |
| Hinglish (`hi-IN`) | **0 splits (1 seg)** | 1793.9 ms *(~294ms after 1.5s tail)* | 1 premature split (2 segs, split mid-clause) | 1066.6 ms |

**Decision:** Default to `STT_ENDPOINTING_MODE=sarvam_vad` (`turn_detection="stt"` on `AgentSession`), while still loading `silero.VAD` in `prewarm` for fast local barge-in interruption detection. Expose `silero_dynamic` via `STT_ENDPOINTING_MODE` env config.
**Tradeoff:** Sarvam's server-side VAD tolerates natural 650ms thinking pauses in Indian languages cleanly without corrupting transcripts across chunks, at the cost of waiting ~1.5s trailing silence before closing the turn.

### 11b. TTS Streaming Codec: `linear16` vs `mp3` vs `wav`
**Measured TTFA (`bulbul:v3`, `hi-IN`, speaker `pooja`):**
- `mp3`: **844.6 ms** TTFA (total `1472.2 ms`)
- `wav`: **244.6 ms** TTFA (total `1212.9 ms`)
- `linear16` (raw PCM): **248.4 ms** TTFA (total `1144.1 ms`), Marathi `bulbul:v4-flash` (`ishita_mr_conversational`): **246.5 ms** TTFA (`nilesh_mr_conversation`: **230.8 ms** TTFA)

**Decision:** Use `linear16` as `SARVAM_TTS_CODEC` default (~600ms faster first audio than `mp3` because LiveKit's `AudioEmitter` consumes raw PCM frames immediately without waiting for MP3 frame decoding).

### 11c. OpenRouter / Sarvam LLM Notes
- `google/gemini-3.5-flash-lite`, `google/gemini-3.5-flash`, and `deepseek/deepseek-v4.1-flash` all exist in OpenRouter `/api/v1/models` with `tools=True` and `reasoning=True`.
- `sarvam-30b` is deprecated on Sarvam API (`HTTP 400`); default `SARVAM_LLM_MODEL` updated to `sarvam-105b-conversations` (`HTTP 200`, `126 ms` round-trip in live probe).
- `google/gemini-flash-1.5` is retired on OpenRouter (`HTTP 404`).

---

## 12. LLM Switch to Groq (2026-11-28, `scripts/probes/probe_groq.py`)

**Context:** OpenRouter account returned HTTP 402 (0 credits). We switched the primary LLM chain to Groq (via `livekit.plugins.openai.LLM(base_url="https://api.groq.com/openai/v1")`, since `livekit-plugins-groq` is not packaged in `livekit-agents==1.9.0`).

**Live catalog & tool-calling probe results on this Groq account:**
- Classic Llama models (`llama-3.3-70b-versatile`, `llama-3.1-8b-instant`) are not available (`HTTP 404`); `llama3-70b-8192` is decommissioned (`HTTP 400`).
- Available chat/tool candidates probed across Hindi, Marathi, and Hinglish:
  - `qwen/qwen3.8-27b`: **3/3 tool calls succeeded** (`0.954s` hi, `0.930s` mr, `0.854s` hinglish). Streaming TTFT dropped from `1.260s` (default) to **`0.860s`** with `reasoning_effort="none"`.
  - `openai/gpt-oss-20b`: 2/3 tool calls succeeded (failed tool call on Marathi; `TTFT=0.917s`, total `1.018s` with `reasoning_effort="low"`).
  - `openai/gpt-oss-120b`: 1/3 tool calls succeeded (`HTTP 400` malformed tool JSON on Hindi; skipped tool on Marathi).
- Account rate limits observed in headers: `1000 req/min`, `8000 tokens/min`.

**Decision:**
- Fallback chain: `groq:qwen/qwen3.8-27b` (`reasoning_effort="none"`) -> `groq:openai/gpt-oss-20b` (`reasoning_effort="low"`) -> `sarvam-105b-conversations` (`SARVAM_LLM_ENABLED=true` in production).
- OpenRouter kept disabled behind `OPENROUTER_ENABLED=false`.
- Google AI Studio (`GEMINI_ENABLED=false`) optional only for synthetic/non-PII testing because the free tier trains on prompts.
- Token discipline: `LLM_MAX_TOKENS=120`, concise system prompt (<150 tokens), `ChatContext.truncate` to `LLM_MAX_HISTORY_TURNS=6` turns, plus an in-process circuit breaker (`300s` cooldown).

---

## 13. Sarvam Cost Control & STT Billing Verification (2026-11-28)

- **Sarvam STT keepalive silence verified** (`livekit/plugins/sarvam/stt_streaming.py`): `STTRealtime` tracks billed duration on its audio clock (`_audio_duration_collector.push`). When input audio stops (muted), it sends only a 50ms silence chunk every `KEEPALIVE_INTERVAL_S = 30.0s` (`~0.1s/min`) to avoid Sarvam's 60s `inactivity_timeout`. Unmuted browser mics still stream ambient frames unless gated, so idle timeouts (`30s` initial / `60s` post-speech), `TTS_CHARS_PER_SESSION_CAP=2000`, and `DEMO_MODE` (`3.0` min cap) protect credits.
- **Pre-generated WAV cache**: 27 static phrases (`9` keys × `hi`/`mr`/`en`, `1,688` chars one-time) saved to `services/agent/agent/audio_cache/` via `scripts/generate_cached_audio.py` and played via `session.say(text, audio=...)` with zero runtime Sarvam TTS cost.
- **Offline test mode (`MOCK_PROVIDERS=true`)**: `services/agent/agent/mock_providers.py` stubs STT, TTS (50ms silence), and LLM (`log_wage_entry` canned call) so tests run with zero paid API calls.
