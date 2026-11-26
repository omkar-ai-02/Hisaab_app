# Phase 2 SDK Notes — LiveKit Agents + Sarvam Plugin

> Verified: 2026-11-26  
> Environment: Windows 11, Python 3.13.4 (`services/agent/.venv` & `services/api/.venv`)

---

## Reference Documentation URLs

- **LiveKit Agents overview:** https://docs.livekit.io/agents/
- **LiveKit Docs MCP endpoint:** https://docs.livekit.io/mcp
- **LiveKit Explicit Agent Dispatch:** https://docs.livekit.io/agents/worker/agent-dispatch/
- **LiveKit Turn Detector:** https://docs.livekit.io/agents/build/turns/turn-detector/
- **LiveKit Metrics & Usage:** https://docs.livekit.io/agents/build/metrics/
- **Sarvam AI LLM-friendly docs index:** https://docs.sarvam.ai/llms.txt
- **Sarvam LiveKit plugin guide:** https://docs.sarvam.ai/api-reference-docs/sarvam-apis-in-livekit/livekit-plugin
- **OpenRouter Reasoning Tokens:** https://openrouter.ai/docs/guides/best-practices/reasoning-tokens

---

## Exact Installed Versions

| Package | `services/agent/.venv` | `services/api/.venv` | Notes |
|---|---|---|---|
| `livekit-agents` | `1.9.0` | — | Core framework (`requires livekit-api<2,>=1.2.2`) |
| `livekit-plugins-sarvam` | `1.9.0` | — | Sarvam STT, STTRealtime, TTS, LLM |
| `livekit-plugins-openai` | `1.9.0` | — | OpenAI-compatible LLM (used for OpenRouter) |
| `livekit-plugins-elevenlabs` | `1.9.0` | — | Fallback TTS |
| `livekit-plugins-silero` | `1.9.0` | — | Local CPU ONNX VAD |
| `livekit-api` | `1.2.3` | `1.2.3` | **Aligned** (API upgraded from `0.7.1` -> `1.2.3`; `1.9.0` agent bounds `<2,>=1.2.2`) |
| `livekit` | `1.2.1` | — | RTC client |
| `livekit-protocol` | `1.1.32` | `1.1.32` | Protobuf definitions |

---

## (a) `livekit-plugins-sarvam` (v1.9.0)

### Top-level exports (`livekit.plugins.sarvam`)
`STT`, `STTRealtime`, `STTStreaming` (alias: `STTStreaming is STTRealtime == True`), `TTS`, `LLM`, `SarvamPlugin`.

---

### 1. STT Classes (`livekit.plugins.sarvam.stt` & `stt_streaming`)

#### `STT` (`livekit.plugins.sarvam.stt.STT`)
- **Capabilities:** `STTCapabilities(streaming=True, interim_results=True, diarization=False, aligned_transcript=False, offline_recognize=True, keyterms=True, chat_context=False, manual_flush=False)`
- Supports **both** batch REST (`recognize()`) and WebSocket streaming (`stream()`).
- **Models (`SarvamSTTModels`):** `'saaras:v3'`, `'saaras:v4'` (default `'saaras:v4'`).
- **Modes (`SarvamSTTModes`):** `'transcribe'`, `'translate'`, `'verbatim'`, `'translit'`, `'codemix'` (default `'transcribe'`).
  - Use `mode="codemix"` for Hinglish / Marathi-English code-mixed speech.
- **Languages (`SAARAS_V3_LANGUAGES`, 24 entries = 22 Indian languages + `en-IN` + `unknown`):**
  `'hi-IN'`, `'mr-IN'`, `'en-IN'`, `'unknown'` (auto-detect), `'bn-IN'`, `'ta-IN'`, `'te-IN'`, `'gu-IN'`, `'kn-IN'`, `'ml-IN'`, `'pa-IN'`, `'od-IN'`, `'as-IN'`, `'ur-IN'`, `'ne-IN'`, `'kok-IN'`, `'ks-IN'`, `'sd-IN'`, `'mai-IN'`, `'brx-IN'`, `'doi-IN'`, `'mni-IN'`, `'sa-IN'`, `'sat-IN'`.
- **Sample rate:** `16000` default (`sample_rate: int = 16000`).
- **Keyterms:** `keyterms: list[str] | None = None` — **supported only on `saaras:v4`** (raises `ValueError` on `saaras:v3`; max 50 terms, 64 chars each).
- **VAD params (`supports_vad_params=True` on both `saaras:v3` & `saaras:v4`):**
  `high_vad_sensitivity`, `flush_signal`, `positive_speech_threshold`, `negative_speech_threshold`, `min_speech_frames`, `first_turn_min_speech_frames`, `negative_frames_count`, `negative_frames_window`, `start_speech_volume_threshold`, `interrupt_min_speech_frames`, `pre_speech_pad_frames`, `num_initial_ignored_frames`.

#### `STTRealtime` / `STTStreaming` (`livekit.plugins.sarvam.stt_streaming`)
- **Capabilities:** `STTCapabilities(streaming=True, interim_results=True, diarization=False, aligned_transcript=False, offline_recognize=False, keyterms=False, chat_context=False, manual_flush=False)`
- Connects to `wss://api.sarvam.ai/speech-to-text-realtime/ws`.
- **Models (`RealtimeModel`):** `'saaras:v3-realtime'` (default), `'saaras:v4'`.
- **Stream types (`RealtimeStreamType`):** `'fast'`, `'balanced'` (default), `'simulated'`.
- **Modes (`RealtimeMode`):** `'transcribe'`, `'translate'`, `'verbatim'`, `'translit'`, `'codemix'`.
- **Endpointing (`RealtimeEndpointing`):** `'vad'` (default, server-side VAD) or `'manual'` (caller-driven turn boundaries).
- **VAD tuning:** `vad_sot_threshold`, `vad_min_speech_ms`, `vad_min_silence_ms`, `vad_prefix_padding_ms`.
- **Encoding & sample rate:** `encoding: str = "linear16"`, `sample_rate: int = 16000`.
- **Marathi STT:** `'mr-IN'` is present in `SAARAS_V3_LANGUAGES` and both `MODEL_CONFIGS['saaras:v3']` and `MODEL_CONFIGS['saaras:v4']`.
  > ⚠️ **Flagged assumption:** Real audio transcription accuracy for `'mr-IN'` and `'hi-IN'` + `mode="codemix"` has **not** been tested against the live Sarvam API yet — verify in Gate 1.

---

### 2. TTS Class (`livekit.plugins.sarvam.TTS`)
- **Capabilities:** `TTSCapabilities(streaming=True, aligned_transcript=False)` (supports both REST `base_url` and WebSocket `ws_url`).
- **Models (`SarvamTTSModels`):** `'bulbul:v3'` (default), `'bulbul:v4-flash'`.
- **Languages (`SarvamTTSLanguages`, 23 Indian/English BCP-47 codes):**
  Includes both `'hi-IN'` and `'mr-IN'` (plus `'en-IN'`, `'gu-IN'`, `'bn-IN'`, `'ta-IN'`, `'te-IN'`, `'kn-IN'`, `'ml-IN'`, `'pa-IN'`, `'od-IN'`, etc.).
- **Sample rate & audio:** `speech_sample_rate: int = 22050` default, `num_channels: int = 1`, `output_audio_codec: str = "mp3"`, `output_audio_bitrate: str = "128k"`.
- **Speakers (`MODEL_SPEAKER_COMPATIBILITY`):**
  - `bulbul:v3`: 30 short-name speakers:
    - Female: `ritu`, `pooja`, `simran`, `kavya`, `ishita`, `shreya`, `priya`, `neha`, `roopa`, `amelia`, `sophia`, `suhani`, `rupali`, `tanya`, `shruti`, `kavitha`
    - Male: `shubh`, `rahul`, `amit`, `ratan`, `rohan`, `dev`, `manan`, `sumit`, `aditya`, `kabir`, `varun`, `aayan`, `ashutosh`, `advait`
  - `bulbul:v4-flash`: 170+ style-tagged speakers (`BULBUL_V4_FLASH_SPEAKERS`), including Marathi-specific voices:
    `ishita_mr_conversational`, `mrunal_mr_narration`, `neha_mr_narration`, `nilesh_mr_conversation`, `ritu_mr_insurance`, `ritu_mr_narration`, `rupali_mr_stories`, `soham_mr_narration`, `mukul_mr_stories`.
- **Model-specific parameters:**
  - `pace` (`0.3–3.0` on `bulbul:v3`; `0.5–2.0` on `bulbul:v4-flash`).
  - `pitch`, `loudness`, `enable_preprocessing` only apply on `bulbul:v4-flash` (logged as warning and ignored on `bulbul:v3`).
  - `min_buffer_size` (30–200, default 50) & `max_chunk_length` (50–500, default 150) control streaming sentence flushing.

---

### 3. LLM Class (`livekit.plugins.sarvam.LLM`)
- Extends `livekit.plugins.openai.llm.LLM`.
- Docstring-supported models: `'sarvam-105b'` (default, `/v2`), `'sarvam-105b-conversations'` (`/v1`), `'gemma4'` (`/v2`), `'glm5.2'` (`/v2`).
  - `sarvam-105b` reasons before every answer unless `reasoning_effort="none"` (the plugin defaults to `"none"` on `/v2` to avoid seconds of TTFT latency).
  - Note: `sarvam-30b` is **not** listed in the `livekit-plugins-sarvam==1.9.0` docstring (may still be passable as a string if Sarvam's `/v1` endpoint serves it, or via OpenRouter).
  - Additional param: `wiki_grounding: bool`.
  > ⚠️ **Flagged assumption:** Whether `sarvam-30b` is accepted by Sarvam's API with `livekit-plugins-sarvam==1.9.0` (which resolves `/v1` vs `/v2` from model name) has not been tested live.

---

## (b) LiveKit `FallbackAdapter` Semantics

| Domain | Class | Signature | Key Semantics |
|---|---|---|---|
| **STT** | `livekit.agents.stt.FallbackAdapter` | `(stt: list[STT], *, vad: VAD \| None = None, attempt_timeout: float = 10.0, max_retry_per_stt: int = 1, retry_interval: float = 5)` | Prewarms primary STT only. Falls through list on error or `attempt_timeout`. If wrapping non-streaming STT alongside streaming, pass `vad` so `stream()` can segment audio. |
| **TTS** | `livekit.agents.tts.FallbackAdapter` | `(tts: list[TTS], *, max_retry_per_tts: int = 2, sample_rate: int \| None = None)` | Validates all TTS instances have matching `num_channels`. Resamples if needed to `sample_rate` (defaults to max across providers). Retries `max_retry_per_tts` before failing over. |
| **LLM** | `livekit.agents.llm.FallbackAdapter` | `(llm: list[LLM], *, attempt_timeout: float = 5.0, max_retry_per_llm: int = 0, retry_interval: float = 0.5, retry_on_chunk_sent: bool = False, sticky: bool = False)` | `max_retry_per_llm=0` fails over immediately. `retry_on_chunk_sent=False` prevents mid-sentence restarts after audio chunks begin streaming. `sticky=False` tries primary again on next turn. |

---

## (c) Explicit Agent Dispatch via Access Token

- **Mechanism:** Attach `RoomConfiguration(agents=[RoomAgentDispatch(agent_name="hisaab")])` to the participant `AccessToken` via `.with_room_config(...)`.
  - When the participant joins and creates the room, LiveKit dispatches the registered worker matching `agent_name="hisaab"`.
  - **Important:** `VideoGrants.agent` is a `bool` flag (marks worker tokens), **not** the dispatch field; explicit room-creation dispatch lives in `AccessToken.with_room_config(...)` (`roomConfig.agents` JWT claim).
  - Note from LiveKit docs: token-embedded `roomConfig` only triggers dispatch when the room is **newly created** — hence unique per-session room names `hisaab-<user_short_id>-<unix_ts>`.
- **Minimum `livekit-api` version:** `>= 1.2.2` (per `livekit-agents==1.9.0` requirement `livekit-api<2,>=1.2.2`; `0.7.1` lacked `RoomAgentDispatch`). Both `services/api` and `services/agent` are aligned on **`livekit-api==1.2.3`**.
- **Verified JWT payload (`livekit-api==1.2.3`):**
  ```json
  {
    "video": {"roomJoin": true, "room": "hisaab-...", "canPublish": true, "canSubscribe": true, "canPublishData": true},
    "roomConfig": {"agents": [{"agentName": "hisaab"}]},
    "metadata": "{\"supabase_access_token\": \"...\", \"user_id\": \"...\", \"language\": \"hi\", \"display_name\": \"...\", \"issued_at\": 1795697434}",
    "sub": "<user_id>"
  }
  ```

---

## (d) CLI Modes (`livekit.agents.cli`)

- `python -m agent console` (`console`): local interactive terminal session (`ConsoleMode = "text" | "audio"`), no LiveKit Cloud room required. Note: metadata from an access token is absent in `console`, so the agent must support a local dev/CLI fallback or explicit CLI test env/user context when testing `console` mode.
- `python -m agent dev` (`dev`): connects to LiveKit Cloud / local server with hot reload and dev log level (`DEBUG`), accepts dispatched jobs.
- `python -m agent start` (`start`): production worker (`INFO` logs, prewarms idle processes), deployed via `lk agent deploy`.
- Note: `livekit.agents.cli.run_app(...)` emits a `DeprecationWarning` in `1.9.0` noting the Python CLI is being superseded by Go `lk agent ...` / `python -m livekit.agents`, while still supporting `console`, `dev`, and `start`.

---

## (e) Turn Detection & Endpointing (Hindi / Marathi)

- **`AgentSession` options (`1.9.0`):**
  `TurnDetectionMode = Literal['stt', 'vad', 'realtime_llm', 'manual'] | _TurnDetector | _StreamingTurnDetector`
  `AgentSession` accepts `turn_handling={"turn_detection": ..., "endpointing": ...}` (or `turn_detection`, `min_endpointing_delay`, `max_endpointing_delay`) and `vad=silero.VAD.load(...)`.
- **LiveKit Turn Detector (`livekit-plugins-turn-detector`, not installed by default):**
  Per LiveKit docs, `MultilingualModel` supports **14 languages including Hindi (`hi`)**, but **does NOT support Marathi (`mr`)** (falls back to VAD/endpointing).
- **Recommended path for Hisaab (Hindi + Marathi + Hinglish):**
  1. When using `sarvam.STTRealtime` / `sarvam.STT`: Sarvam supports `endpointing="vad"` (server-side turn boundaries) or `turn_detection="stt"` (per Sarvam docs, pass `vad=None` or coordinate carefully with `silero.VAD` to avoid double-endpointing).
  2. When using `silero.VAD` + `DynamicEndpointing` (LiveKit's built-in audio-energy/timing endpointing): language-agnostic, works identically for Hindi, Marathi, and Hinglish without an extra turn-detector model download.
  > ⚠️ **Flagged assumption:** Whether `turn_detection="stt"` (Sarvam server-side VAD alone) vs `silero.VAD` + `STT.stream()` gives lower false-interruptions and better end-of-turn latency on Hindi/Marathi/Hinglish has not been measured yet — benchmark in Gate 1 (`console` & `dev`).

---

## (f) Metrics Events for Per-Turn Latency

`AgentSession` emits `MetricsCollectedEvent` (register via `@session.on("metrics_collected")`), carrying `event.metrics` (`AgentMetrics` union), plus `UsageCollector` / `ModelUsageCollector` and `metrics.log_metrics(...)`.

Verified Pydantic fields per metric class (`livekit.agents.metrics`):
- **`EOUMetrics`:** `end_of_utterance_delay`, `transcription_delay`, `on_user_turn_completed_delay`, `speech_id`, `timestamp`
- **`STTMetrics`:** `duration`, `audio_duration`, `streamed`, `acquire_time`, `connection_reused`, `label`, `request_id`
- **`LLMMetrics`:** `ttft` (time to first token), `duration`, `tokens_per_second`, `prompt_tokens`, `completion_tokens`, `reasoning_tokens`, `total_tokens`, `prompt_cached_tokens`, `cancelled`, `speech_id`
- **`TTSMetrics`:** `ttfb` (time to first byte), `duration`, `audio_duration`, `characters_count`, `streamed`, `acquire_time`, `connection_reused`, `segment_id`, `speech_id`
- **`VADMetrics`:** `idle_time`, `inference_duration_total`, `inference_count`

Total per-turn voice latency formula:
`total_turn_ms ≈ (EOUMetrics.end_of_utterance_delay + LLMMetrics.ttft + TTSMetrics.ttfb) * 1000` (logged without transcripts or secrets).

---

## (g) OpenRouter `reasoning_effort` via `livekit.plugins.openai.LLM`

- `livekit.plugins.openai.LLM` accepts **both**:
  1. `reasoning_effort="minimal"` — verified in `llm.LLM.chat()` source: `if is_given(self._opts.reasoning_effort): extra["reasoning_effort"] = self._opts.reasoning_effort`.
  2. `extra_body={"reasoning": {"effort": "minimal"}}` — OpenRouter's native unified reasoning schema (`"max" | "xhigh" | "high" | "medium" | "low" | "minimal" | "none"`).
- **Gemini 3.5 Flash Lite (`google/gemini-3.5-flash-lite`) via OpenRouter:**
  > ⚠️ **Flagged assumption (cannot verify offline without a live API call):** OpenRouter documents unified `extra_body={"reasoning": {"effort": "minimal"}}` and also OpenAI-style `reasoning_effort` passthrough, and Gemini Flash Lite models support thinking control via OpenRouter, **however** exact HTTP 200 acceptance and latency impact of `reasoning_effort="minimal"` vs `extra_body={"reasoning": {"effort": "minimal"}}` on `google/gemini-3.5-flash-lite` **must be verified with a live OpenRouter call in Gate 1 / Phase 7 eval** (do not ship `reasoning_effort` blindly without testing one live request first).
