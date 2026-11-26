# Hisaab — 60-Second Recruiter Demo Script

> Run this after completing Phase 3+ to show the full voice-to-ledger flow.

---

## Setup (before demo)

1. `make dev-web` → Vite running at http://localhost:3000
2. `make dev-agent` → agent connected to LiveKit Cloud
3. `make dev-api` → FastAPI at http://localhost:8000
4. Load seed data: `make seed-db`
5. Open http://localhost:3000 in Chrome on mobile or mobile emulator
6. Log in as the demo user

---

## Demo Flow (60 seconds)

### 00s — Context
> "Hisaab is a voice-first wage ledger for India's 450 million informal workers.
> Most can't read or type easily. Speaking is the only practical interface.
> I'm going to show a domestic worker logging her wages in Hindi."

### 05s — Log a wage entry (voice)
Press the mic button and say (in Hindi):
> *"Aaj Sharma madam ke yahan 4 ghante kaam kiya, dhai hazaar rupaye milne chahiye."*

Expected:
- Agent extracts: employer=Sharma Madam, hours=4, amount_earned=2500
- Reads back: "Sharma madam ke liye aaj 4 ghante, ₹2,500 — kya sahi hai?"
- A confirmation card appears on screen

### 20s — Confirm
Say *"Haan"* or tap the "Yes" card

Expected:
- Entry saved as `confirmed`
- Card updates to show pending balance

### 25s — Query dues
Say:
> *"Sharma madam ke yahan is mahine kitna baaki hai?"*

Expected:
- Agent queries SQL (not LLM): "Sharma madam ne is mahine ₹7,500 mein se ₹5,000 diye. ₹2,500 baaki hain."

### 35s — Draft a WhatsApp reminder
Say:
> *"Sharma madam ko reminder bhejein"*

Expected:
- Reminder preview screen appears
- WhatsApp deeplink button visible
- Tap to open wa.me link with pre-filled message

### 45s — Check scheme eligibility
Navigate to Schemes tab, tap the voice button and say:
> *"Meri umar 32 saal hai, main Delhi mein kaam karti hoon, construction mein"*

Expected:
- Agent asks follow-up: "Kya aapke paas e-Shram card hai?"
- After Q&A: lists BOCW welfare board, PM-SYM with source citations

### 55s — Wrap
> "All of this runs on free tiers — LiveKit Cloud, Supabase, OpenRouter.
> The agent never stores its own keys. RLS in Postgres means users can only
> see their own data, even if the agent is compromised."

---

## Fallback (if voice fails)
The UI degrades to a text input — demo continues without voice.
