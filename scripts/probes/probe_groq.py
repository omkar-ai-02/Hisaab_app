"""
Groq model probe — lists available models and measures TTFT/total time
for Hindi, Marathi, and Hinglish prompts with tool calling.

Usage:
    python scripts/probes/probe_groq.py

Reads GROQ_API_KEY from the repo-root .env.
No model IDs are assumed from memory — all candidates are verified live.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

# ── Load .env from repo root ──────────────────────────────────────────────────
_ROOT = Path(__file__).resolve().parents[2]
_ENV = _ROOT / ".env"
if _ENV.is_file():
    for line in _ENV.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip())

try:
    import httpx
except ImportError:
    sys.exit("httpx not installed. Run: pip install httpx")

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
if not GROQ_API_KEY:
    sys.exit("GROQ_API_KEY not set. Add it to the repo-root .env.")

BASE_URL = "https://api.groq.com/openai/v1"
HEADERS = {
    "Authorization": f"Bearer {GROQ_API_KEY}",
    "Content-Type": "application/json",
}

# Candidates to probe (names from Groq docs — verified live below)
CANDIDATE_IDS = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "llama3-70b-8192",
    "gemma2-9b-it",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "compound-beta",
    "compound-beta-mini",
]

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "log_wage_entry",
        "description": "Log a wage/work entry",
        "parameters": {
            "type": "object",
            "properties": {
                "employer": {"type": "string"},
                "hours": {"type": "number"},
                "amount_earned": {"type": "number"},
            },
            "required": ["employer", "hours", "amount_earned"],
        },
    },
}

PROMPTS = {
    "hindi": "आज Sharma madam के यहाँ 4 घंटे काम किया, 500 रुपये मिले।",
    "marathi": "आज Sharma bai kade 4 taas kaam kele, 500 rupaye milale.",
    "hinglish": "Aaj Sharma madam ke yahan 4 ghante kaam kiya, 500 rupaye mile.",
}

SYSTEM_PROMPT = (
    "You are Hisaab, a wage ledger assistant for Indian informal workers. "
    "Extract work entries from voice input and call log_wage_entry."
)


def list_models(client: httpx.Client) -> list[dict]:
    r = client.get(f"{BASE_URL}/models", headers=HEADERS, timeout=15)
    r.raise_for_status()
    return r.json().get("data", [])


def probe_model(client: httpx.Client, model_id: str, prompt_name: str, prompt: str) -> dict:
    payload = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "tools": [TOOL_SCHEMA],
        "tool_choice": "auto",
        "max_tokens": 128,
        "stream": False,
    }

    t0 = time.perf_counter()
    try:
        r = client.post(f"{BASE_URL}/chat/completions", headers=HEADERS, json=payload, timeout=30)
        total = time.perf_counter() - t0
        rl_headers = {
            k: v
            for k, v in r.headers.items()
            if k.lower().startswith("x-ratelimit")
        }
        if r.status_code != 200:
            return {
                "model": model_id,
                "prompt": prompt_name,
                "status": r.status_code,
                "error": r.text[:200],
                "total_sec": round(total, 3),
            }
        data = r.json()
        usage = data.get("usage", {})
        choice = data["choices"][0]
        tool_called = bool(
            choice.get("message", {}).get("tool_calls")
        )
        return {
            "model": model_id,
            "prompt": prompt_name,
            "status": 200,
            "total_sec": round(total, 3),
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "tool_called": tool_called,
            "finish_reason": choice.get("finish_reason"),
            "rate_limits": rl_headers,
        }
    except Exception as exc:
        return {
            "model": model_id,
            "prompt": prompt_name,
            "status": "ERROR",
            "error": str(exc),
            "total_sec": round(time.perf_counter() - t0, 3),
        }


def main() -> None:
    print(f"Groq Probe — {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Base URL: {BASE_URL}\n")

    with httpx.Client() as client:
        # 1. List all models
        print("── Available models ─────────────────────────────────────────")
        try:
            models = list_models(client)
        except Exception as exc:
            print(f"  ERROR listing models: {exc}")
            models = []

        available_ids = {m["id"] for m in models}
        for m in sorted(models, key=lambda x: x["id"]):
            supports_tools = m.get("supports_tool_use", False) or m.get(
                "capabilities", {}
            ).get("tool_use", False)
            owned = m.get("owned_by", "?")
            ctx = m.get("context_window", "?")
            print(f"  {m['id']:<50} owned_by={owned:<20} ctx={ctx}  tools={supports_tools}")
        print()

        # 2. Probe candidates that actually exist
        to_probe = [c for c in CANDIDATE_IDS if c in available_ids]
        missing = [c for c in CANDIDATE_IDS if c not in available_ids]
        if missing:
            print(f"  Not in catalog (skipping): {missing}\n")

        # Also probe first 2 non-candidate models for discovery
        extra_probes = [
            m["id"] for m in models if m["id"] not in CANDIDATE_IDS
        ][:2]
        to_probe += extra_probes

        if not to_probe:
            print("  No candidate models found — check API key or base URL")
            return

        print("── Tool-call probes ─────────────────────────────────────────")
        results = []
        for model_id in to_probe:
            for pname, prompt in PROMPTS.items():
                r = probe_model(client, model_id, pname, prompt)
                results.append(r)
                mark = "✓" if r.get("tool_called") else "✗" if r.get("status") == 200 else "!"
                err = r.get("error", "")[:60] if r.get("status") != 200 else ""
                print(
                    f"  [{mark}] {model_id:<45} {pname:<10} "
                    f"{r['total_sec']}s  "
                    f"tokens={r.get('prompt_tokens', '?')}+{r.get('completion_tokens', '?')}  "
                    f"{err}"
                )
        print()

        # Summary: pick fastest tool-calling models
        print("── Summary: models that called the tool ─────────────────────")
        ok = [r for r in results if r.get("tool_called")]
        by_model: dict[str, list[float]] = {}
        for r in ok:
            by_model.setdefault(r["model"], []).append(r["total_sec"])
        ranked = sorted(by_model.items(), key=lambda x: sum(x[1]) / len(x[1]))
        for model_id, times in ranked:
            avg = sum(times) / len(times)
            print(f"  {model_id:<50} avg={avg:.3f}s  n={len(times)}")

        # Rate-limit headers from first successful result
        rl = next((r.get("rate_limits", {}) for r in results if r.get("rate_limits")), {})
        if rl:
            print("\n── Rate-limit headers (from first response) ─────────────────")
            for k, v in rl.items():
                print(f"  {k}: {v}")

        # Save full results
        out_path = _ROOT / "scripts" / "probes" / "probe_groq_results.json"
        out_path.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
        print(f"\n  Full results saved → {out_path}")

        if ranked:
            rec = ranked[0][0]
            print(f"\n  RECOMMENDED primary model: {rec}")
            if len(ranked) > 1:
                print(f"  RECOMMENDED secondary model: {ranked[1][0]}")


if __name__ == "__main__":
    main()
