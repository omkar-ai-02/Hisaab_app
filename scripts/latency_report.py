"""
Local latency & cost report for Hisaab (`latency_metrics` table).

Uses `SUPABASE_SERVICE_KEY` ONLY in this local CLI script (never in the agent
or deployed frontend/worker) so it can summarize anonymized timing/cost rows
across sessions.

Usage:
    services/api/.venv/Scripts/python.exe scripts/latency_report.py
"""

from __future__ import annotations

import math
import os
import sys
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv
from supabase import create_client

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)

USD_INR_RATE = 85.0


def percentile(values: list[float], pct: float) -> float | None:
    """Compute linear-interpolated percentile (0..100) for a non-empty float list."""
    if not values:
        return None
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    rank = (pct / 100.0) * (len(xs) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return xs[lo]
    return xs[lo] + (xs[hi] - xs[lo]) * (rank - lo)


def fmt(val: float | None, unit: str = "ms") -> str:
    if val is None:
        return "n/a"
    return f"{val:.1f}{unit}"


def print_group_table(title: str, groups: dict[str, list[dict]]) -> None:
    print(f"\n=== {title} ===")
    header = (
        f"{'Group':<28} {'N':>4}  "
        f"{'EOS->STT p50/p95':>18}  "
        f"{'LLM TTFT p50/p95':>18}  "
        f"{'TTS TTFA p50/p95':>18}  "
        f"{'Total TTFA p50/p95':>20}"
    )
    print(header)
    print("-" * len(header))
    for key in sorted(groups):
        rows = groups[key]
        eos = [float(r["eos_to_stt_ms"]) for r in rows if r.get("eos_to_stt_ms") is not None]
        llm = [float(r["llm_ttft_ms"]) for r in rows if r.get("llm_ttft_ms") is not None]
        tts = [float(r["tts_ttfa_ms"]) for r in rows if r.get("tts_ttfa_ms") is not None]
        tot = [float(r["total_ttfa_ms"]) for r in rows if r.get("total_ttfa_ms") is not None]
        print(
            f"{key:<28} {len(rows):>4}  "
            f"{fmt(percentile(eos, 50)) + '/' + fmt(percentile(eos, 95)):>18}  "
            f"{fmt(percentile(llm, 50)) + '/' + fmt(percentile(llm, 95)):>18}  "
            f"{fmt(percentile(tts, 50)) + '/' + fmt(percentile(tts, 95)):>18}  "
            f"{fmt(percentile(tot, 50)) + '/' + fmt(percentile(tot, 95)):>20}"
        )


def main() -> None:
    url = os.environ.get("SUPABASE_URL")
    service_key = os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not service_key:
        sys.exit("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in root .env")

    client = create_client(url, service_key)
    res = (
        client.table("latency_metrics")
        .select(
            "session_id,language,llm_provider,llm_model,"
            "eos_to_stt_ms,llm_ttft_ms,tts_ttfa_ms,total_ttfa_ms,"
            "stt_audio_seconds,estimated_total_cost_usd,created_at"
        )
        .order("created_at", desc=True)
        .limit(1000)
        .execute()
    )
    rows = res.data or []
    if not rows:
        print("No rows found in latency_metrics yet.")
        return

    by_lang: dict[str, list[dict]] = defaultdict(list)
    by_model: dict[str, list[dict]] = defaultdict(list)
    total_cost_usd = 0.0
    total_audio_sec = 0.0
    sessions: set[str] = set()

    for r in rows:
        by_lang[r.get("language") or "unknown"].append(r)
        model_key = r.get("llm_model") or r.get("llm_provider") or "unknown"
        by_model[model_key].append(r)
        total_cost_usd += float(r.get("estimated_total_cost_usd") or 0.0)
        total_audio_sec += float(r.get("stt_audio_seconds") or 0.0)
        if r.get("session_id"):
            sessions.add(str(r["session_id"]))

    print(f"Hisaab Latency Report — {len(rows)} turns across {len(sessions)} sessions")
    print_group_table("By Language", by_lang)
    print_group_table("By LLM Model / Provider", by_model)

    total_inr = total_cost_usd * USD_INR_RATE
    audio_min = total_audio_sec / 60.0 if total_audio_sec > 0 else 0.0
    inr_per_min = (total_inr / audio_min) if audio_min > 0 else 0.0
    print("\n=== Estimated Cost ===")
    print(f"Total estimated cost : ₹{total_inr:.4f} (${total_cost_usd:.6f})")
    print(f"Total STT audio time : {audio_min:.2f} min")
    print(f"Est. INR / audio min : ₹{inr_per_min:.4f} / min")


if __name__ == "__main__":
    main()
