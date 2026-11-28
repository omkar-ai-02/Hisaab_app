# Measuring LiveKit Cloud Cold Start & Turn Latency on a Phone

Use this quick checklist to capture real end-to-end latency numbers for the **Measured Performance** table in `README.md`.

## 1. Cold Start (First Dispatch After Idle)

Because `min_instances = 0` in LiveKit Cloud free tier, the agent container scales to zero after ~15 minutes of inactivity.

1. Wait at least 15 minutes with no active rooms (or check `lk agent status` until active replicas = `0`).
2. Open Chrome DevTools (Remote Debugging via USB on Android, or Safari Web Inspector on iOS) connected to your phone browser, on the **Network** + **Console** tabs.
3. Make sure `VITE_PREWARM_MODE=on_tap` temporarily if you want to measure raw mic-tap cold start, or `on_home` to measure login/consent-hidden warm-up.
4. Start a stopwatch (or note `performance.now()` timestamps):
   - **T0 (Tap / Home load):** User opens `/` (`on_home`) or taps the mic button (`on_tap`).
   - **T1 (`POST /api/auth/livekit-token` HTTP 200):** Measures Render FastAPI warm/cold wake time (already pre-pinged by `GET /api/wake`).
   - **T2 (`AGENT_JOINED`):** Remote participant with `kind = AGENT` joins the room — UI leaves `"Connecting assistant (10–20s)…"` (`agent_joining` -> `active`).
   - **T3 (First Audio):** First greeting audio frame plays on phone speaker.
5. Record:
   - **Cold dispatch time** = `T2 - T1` (expected ~10–20s when cold; <1.5s when already warm).
   - **Warm join time** = repeat step 4 within 2 minutes (`T2 - T1`).

## 2. Per-Turn Latency & INR / Minute

1. Complete 5–10 natural turns across Hindi, Marathi, Hinglish, and English on your phone.
2. Run the local metrics aggregator from the repo root:
   ```powershell
   services\api\.venv\Scripts\python.exe scripts\latency_report.py
   ```
3. Copy the printed `p50` / `p95` (`eos_to_stt`, `llm_ttft`, `tts_ttfa`, `total_ttfa`) and `Est. INR / audio min` values into the **Measured Performance** table in `README.md`.
