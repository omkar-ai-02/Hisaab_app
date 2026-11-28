# Hisaab — 60-Second Recruiter Demo Script

> Updated for **Phase 3 (Hard-Gated Voice Ledger + Mobile UI)**.

---

## Setup (before demo)

1. Open the deployed Vercel app on a phone (or `http://localhost:3000` locally)
2. Ensure LiveKit Cloud agent is deployed (`lk agent status`) and FastAPI on Render is warm
3. Log in with your test worker account and confirm consent on `/consent`

---

## Demo Flow (60 seconds)

### 00s — Context
> "Hisaab is a voice-first wage ledger for India's informal workers.
> Speaking in Hindi or Marathi is the primary interface — and the LLM never touches arithmetic or database writes directly."

### 05s — Log a wage entry in Hindi (voice)
Tap the saffron mic button and say (in Hindi):
> *"Aaj Sharma madam ke yahan 4 ghante kaam kiya, 500 rupaye"*

Expected:
- Agent resolves `"aaj"` in `Asia/Kolkata`, normalises `500`, matches `"Sharma madam"` (>=90% score), and stores a 10-minute `draft` row
- Agent reads back cleanly: *"शर्मा मैडम के लिए आज, 4 घंटे, ₹500 दर्ज कर रही हूँ। क्या यह सही है?"*
- A **Confirm / Edit / Cancel** card appears live on screen over LiveKit data packets

### 18s — Voice correction + Tap Confirm
Say:
> *"Nahi, 600 rupaye likho"*
Then tap **CONFIRM** (`✓`) on the on-screen card (or say *"Haan"*):

Expected:
- Draft updates to `₹600`
- Tapping **CONFIRM** calls `confirm_draft` RPC under user JWT (`source="tap"`), locks the confirmed row with a trigger, and records an append-only `ledger_events` audit entry

### 30s — Query dues in Marathi (spoken SQL truth)
Say (in Marathi):
> *"शर्मा मॅडमकडे एकूण किती बाकी आहे?"*

Expected:
- Agent runs SQL `compute_dues()` (`NUMERIC` exact, never LLM math) and speaks the updated balance

### 42s — Voice schemes & minimum wage lookup (Phase 4)
Say (Hindi):
> *"मुझे कौन-सी सरकारी योजना मिल सकती है?"* -> agent runs `check_eligibility` (deterministic rules engine) and asks missing age/income/EPFO slots.
Say (Marathi):
> *"महाराष्ट्रात किमान वेतन किती आहे?"* -> agent runs `minimum_wage_lookup` and speaks verified Maharashtra Shops Zone I rates with portal URL (`verified: true`, zero invented numbers).

### 50s — Open `/ledger`, `/schemes` & `/settings`
- Tap **Ledger (`📋`)** -> show per-employer dues card, monthly summary, tap **Sharma madam** -> show entry history + **Audit trail (`🕒`)** + Download Wages Notice PDF (**Code on Wages, 2019**)
- Tap **Schemes (`🛡️`)** -> show official eligibility check wizard, state minimum-wage lookup table (`Verified` vs `Needs official verification` badges), and official portal citations; note persistent mic bar stays live across routes without replaying greeting
- Tap **Settings (`⚙️`)** -> show language toggle + 30-day **Save voice transcripts** opt-in toggle + **Delete my data**

### 58s — Wrap
> "Every number is verified against the user's transcript and computed in Postgres `NUMERIC` under Row-Level Security, and every scheme rule and minimum-wage rate is sourced from deterministic verified cards. Even the agent worker never holds `SUPABASE_SERVICE_KEY`."

---

## Fallback (if voice fails)
If the worker cancels or edits manually, every confirmed entry can be viewed, edited, or soft-deleted directly in `/ledger` with full audit logging.
