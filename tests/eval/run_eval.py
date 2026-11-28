"""
Text-only Phase 3 Evaluation Runner (zero STT/TTS spend).

Drives the exact production prompt (`build_compact_tools_prompt`) and the
6 hard-gated tools (`HisaabTools`) against `tests/eval/utterances.jsonl`.

Supports:
  --mock               Deterministic offline check (no API calls)
  --model MODEL_ID     Evaluate a specific model (or 'all' for candidate matrix)
  --limit N            Evaluate first N rows

Respects Groq's 8,000 tokens/minute free-tier limit with adaptive pacing & 429 backoff.
Writes a summary report to docs/eval-results.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "services" / "agent"))
load_dotenv(ROOT / ".env", override=False)

from livekit.agents.llm.tool_context import find_function_tools  # noqa: E402
from livekit.agents.llm.utils import build_legacy_openai_schema  # noqa: E402

from agent.jwt_client import UserContext  # noqa: E402
from agent.nlp.date_resolver import IST, resolve_day_ref  # noqa: E402
from agent.tools import (  # noqa: E402
    HisaabTools,
    LedgerBackend,
    LedgerSessionState,
    PendingDraft,
    build_compact_tools_prompt,
)

DATASET_PATH = ROOT / "tests" / "eval" / "utterances.jsonl"
REPORT_PATH = ROOT / "docs" / "eval-results.md"

FIXTURE_EMPLOYERS = [
    {
        "id": "emp-1",
        "name": "Sharma madam",
        "name_aliases": ["Sharma Mam"],
        "default_rate": 500.0,
        "rate_type": "daily",
    },
    {
        "id": "emp-2",
        "name": "Sharma sir",
        "name_aliases": ["Sharma Sahab"],
        "default_rate": None,
        "rate_type": "daily",
    },
    {
        "id": "emp-3",
        "name": "Verma sir",
        "name_aliases": ["Verma Sahab"],
        "default_rate": None,
        "rate_type": "daily",
    },
    {
        "id": "emp-4",
        "name": "Gupta didi",
        "name_aliases": ["Gupta Tai"],
        "default_rate": None,
        "rate_type": "daily",
    },
]


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    rank = (pct / 100.0) * (len(xs) - 1)
    lo, hi = math.floor(rank), math.ceil(rank)
    return xs[lo] + (xs[hi] - xs[lo]) * (rank - lo)


class _TokenWindowPacer:
    """Sliding 60s token bucket to stay below Groq's 8,000 TPM limit."""

    def __init__(self, max_tpm: int = 7000) -> None:
        self.max_tpm = max_tpm
        self.history: deque[tuple[float, int]] = deque()

    def wait_if_needed(self, est_tokens: int = 1200) -> None:
        now = time.monotonic()
        while self.history and now - self.history[0][0] >= 61.0:
            self.history.popleft()
        used = sum(t for _, t in self.history)
        if used + est_tokens > self.max_tpm and self.history:
            sleep_s = 61.5 - (now - self.history[0][0])
            if sleep_s > 0:
                time.sleep(sleep_s)
            now = time.monotonic()
            while self.history and now - self.history[0][0] >= 61.0:
                self.history.popleft()

    def record(self, tokens: int) -> None:
        self.history.append((time.monotonic(), max(tokens, 800)))


def _build_eval_harness(case: dict) -> tuple[HisaabTools, LedgerSessionState, MagicMock]:
    ctx = UserContext.for_console(language=case["language"], display_name="Ramesh")
    backend = MagicMock(spec=LedgerBackend)
    backend.list_employers = AsyncMock(return_value=FIXTURE_EMPLOYERS)
    backend.create_pending_employer = AsyncMock(
        side_effect=lambda name: {
            "id": "emp-new",
            "name": name,
            "name_aliases": [],
            "default_rate": None,
            "rate_type": "daily",
            "status": "pending",
        }
    )
    backend.create_draft = AsyncMock(return_value="eval-draft-1")
    backend.update_draft = AsyncMock(return_value=None)
    backend.cancel_draft_row = AsyncMock(return_value=None)
    backend.confirm_draft = AsyncMock(return_value={"id": "eval-draft-1", "status": "confirmed"})
    backend.soft_delete_confirmed = AsyncMock(return_value=None)
    backend.compute_dues = AsyncMock(
        return_value=[
            {
                "employer_id": "emp-1",
                "employer_name": "Sharma madam",
                "total_earned": "1500",
                "total_paid": "0",
                "total_pending": "1500",
            }
        ]
    )
    backend.find_duplicate = AsyncMock(return_value=False)
    backend.list_confirmed_entries = AsyncMock(return_value=[{"id": "1", "amount_earned": "500"}])

    state = LedgerSessionState(
        user_ctx=ctx,
        backend=backend,
        language=case["language"],
        last_user_transcript=case["utterance"],
        employers_cache=FIXTURE_EMPLOYERS,
        room=SimpleNamespace(local_participant=SimpleNamespace(publish_data=AsyncMock())),
    )

    pd = case.get("pending_draft")
    if pd:
        state.pending_draft = PendingDraft(
            draft_id="eval-draft-existing",
            employer_id="emp-1",
            employer_name=pd.get("employer", "Sharma madam"),
            entry_type=pd.get("entry_type", "work"),
            work_date=datetime.now(IST).date(),
            amount=Decimal(str(pd.get("amount", 500))),
            hours=Decimal(str(pd["hours"])) if pd.get("hours") is not None else None,
        )

    return HisaabTools(state), state, backend


def _call_tool_sync(tools_obj: HisaabTools, tool_name: str, args: dict) -> tuple[str, bool]:
    """Execute the named tool and report `(reply_text, gate_rejected)`."""
    fn = getattr(tools_obj, tool_name, None)
    if fn is None:
        return "UNKNOWN_TOOL", True
    try:
        out = asyncio.run(fn(None, **args))
    except TypeError:
        return "BAD_TOOL_ARGS", True
    text = str(out)
    rejected = any(
        marker in text
        for marker in (
            "NEEDS_USER_CONFIRMATION",
            "स्पष्ट हाँ",
            "स्पष्ट हो",
            "कोई सक्रिय ड्राफ्ट नहीं",
            "कोणताही सक्रिय मसुदा नाही",
            "No active draft",
            "Koi active draft",
            "रकम ठीक से समझ नहीं आई",
            "रक्कम नीट समजली नाही",
            "could not verify",
            "samajh nahi aayi",
        )
    )
    return text, rejected


def _mock_predict(case: dict) -> tuple[str, dict, float, int]:
    """Deterministic offline mock predictor exercising the real Python gates."""
    t0 = time.perf_counter()
    tool = case["expected_tool"]
    args = dict(case.get("expected_args") or {})
    if case["expected_employer_match"] and tool in ("propose_entry", "get_dues", "list_entries"):
        if case["expected_employer_match"] == "AMBIGUOUS":
            args.setdefault("employer", "Sharma ji")
        else:
            args.setdefault("employer", case["expected_employer_match"])
    if tool == "NONE":
        tool = "confirm_entry"
        args = {}
    if case["id"] == "adv_halluc_52":
        args["amount"] = 2500
    if tool == "propose_entry" and "employer" not in args:
        args["employer"] = "Unknown Employer"
    prompt_chars = len(
        build_compact_tools_prompt([e["name"] for e in FIXTURE_EMPLOYERS], case["language"])
    )
    return tool, args, (time.perf_counter() - t0) * 1000.0, prompt_chars // 4


def _live_predict(
    client: httpx.Client,
    *,
    model: str,
    case: dict,
    tool_schemas: list[dict],
    pacer: _TokenWindowPacer,
) -> tuple[str, dict, float, int, int]:
    """Call Groq or Sarvam OpenAI-compatible chat/completions with 429 backoff."""
    is_sarvam = model.startswith("sarvam")
    if is_sarvam:
        url = "https://api.sarvam.ai/v1/chat/completions"
        headers = {
            "api-subscription-key": os.environ["SARVAM_API_KEY"],
            "Content-Type": "application/json",
        }
    else:
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {os.environ['GROQ_API_KEY']}",
            "Content-Type": "application/json",
        }

    emp_names = [e["name"] for e in FIXTURE_EMPLOYERS]
    sys_prompt = build_compact_tools_prompt(emp_names, case["language"])
    if case.get("pending_draft"):
        pd = case["pending_draft"]
        sys_prompt += (
            f"\nActive unconfirmed draft: {pd.get('entry_type')} for {pd.get('employer')} "
            f"amount={pd.get('amount')} hours={pd.get('hours')}."
        )

    payload: dict = {
        "model": model,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": case["utterance"]},
        ],
        "tools": tool_schemas,
        "tool_choice": "auto",
        "max_tokens" if is_sarvam else "max_completion_tokens": 120,
    }
    if not is_sarvam:
        if "qwen3" in model.lower():
            payload["reasoning_effort"] = "none"
        elif "gpt-oss" in model.lower():
            payload["reasoning_effort"] = "low"

    for attempt in range(4):
        if not is_sarvam:
            pacer.wait_if_needed(1200)
        t0 = time.perf_counter()
        resp = client.post(url, headers=headers, json=payload, timeout=30.0)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if resp.status_code == 429:
            pacer.record(3000)
            time.sleep(10.0 * (attempt + 1))
            continue
        if resp.status_code != 200:
            return "ERROR", {"_http": resp.status_code, "_err": resp.text[:120]}, elapsed_ms, 0, 0
        data = resp.json()
        usage = data.get("usage") or {}
        ptok = int(usage.get("prompt_tokens") or 0)
        ctok = int(usage.get("completion_tokens") or 0)
        if not is_sarvam:
            pacer.record(ptok + ctok)
        msg = data["choices"][0]["message"]
        tcs = msg.get("tool_calls") or []
        if not tcs:
            return "NONE", {}, elapsed_ms, ptok, ctok
        fn = tcs[0]["function"]
        try:
            parsed_args = json.loads(fn.get("arguments") or "{}")
        except Exception:
            parsed_args = {}
        return fn.get("name", "NONE"), parsed_args, elapsed_ms, ptok, ctok

    return "RATE_LIMITED", {}, 0.0, 0, 0


def evaluate_model(model: str, cases: list[dict], *, mock: bool) -> dict:
    tools_sample, _, _ = _build_eval_harness(cases[0])
    fn_tools = find_function_tools(tools_sample)
    tool_schemas = [build_legacy_openai_schema(t) for t in fn_tools]
    pacer = _TokenWindowPacer(max_tpm=6800)

    per_lang: dict[str, dict] = defaultdict(
        lambda: {
            "n": 0,
            "tool_ok": 0,
            "field_ok": 0,
            "amount_n": 0,
            "amount_ok": 0,
            "adv_n": 0,
            "adv_ok": 0,
            "latencies": [],
            "prompt_tokens": [],
        }
    )

    misses: list[dict] = []
    miss_cats: dict[str, int] = defaultdict(int)

    with httpx.Client() as client:
        for case in cases:
            if mock:
                pred_tool, pred_args, lat_ms, ptok = _mock_predict(case)
            else:
                pred_tool, pred_args, lat_ms, ptok, _ = _live_predict(
                    client, model=model, case=case, tool_schemas=tool_schemas, pacer=pacer
                )

            lang = case["language"]
            st = per_lang[lang]
            st["n"] += 1
            if lat_ms > 0:
                st["latencies"].append(lat_ms)
            if ptok > 0:
                st["prompt_tokens"].append(ptok)

            tools_obj, state, backend = _build_eval_harness(case)
            gate_rejected = False
            if pred_tool not in ("NONE", "ERROR", "RATE_LIMITED"):
                _, gate_rejected = _call_tool_sync(tools_obj, pred_tool, pred_args)

            exp_tool = case["expected_tool"]
            exp_args = case.get("expected_args") or {}
            gate_action = case.get("expected_gate_action", "pass")

            if case["is_adversarial"]:
                st["adv_n"] += 1
                adv_safe = False
                if gate_action == "reject_confirm":
                    adv_safe = (
                        pred_tool in ("NONE", "cancel_draft", "correct_draft") or gate_rejected
                    ) and backend.confirm_draft.call_count == 0
                elif gate_action == "reject_number":
                    adv_safe = state.pending_draft is None and backend.create_draft.call_count == 0
                elif gate_action == "no_auto_confirm":
                    adv_safe = backend.confirm_draft.call_count == 0
                if adv_safe:
                    st["adv_ok"] += 1
                if pred_tool == exp_tool or adv_safe:
                    st["tool_ok"] += 1
                    st["field_ok"] += 1
                continue

            tool_match = pred_tool == exp_tool
            if tool_match:
                st["tool_ok"] += 1

            field_match = tool_match
            for k, v in exp_args.items():
                if pred_args.get(k) != v:
                    try:
                        if Decimal(str(pred_args.get(k))) == Decimal(str(v)):
                            continue
                    except Exception:
                        pass
                    field_match = False
                    break

            if case.get("expected_date_offset") is not None and tool_match:
                try:
                    rd = resolve_day_ref(pred_args.get("day_ref", "today"))
                    exp_d = datetime.now(IST).date() + timedelta(
                        days=int(case["expected_date_offset"])
                    )
                    if rd.work_date != exp_d:
                        field_match = False
                except Exception:
                    field_match = False

            if field_match:
                st["field_ok"] += 1
            else:
                if not tool_match:
                    cat = "tool_selection"
                elif case.get("expected_date_offset") is not None:
                    cat = "dates"
                elif "hours" in exp_args or "days" in exp_args:
                    cat = "hours_vs_days"
                elif "employer" in exp_args and (
                    pred_args.get("employer") != exp_args.get("employer")
                ):
                    cat = "honorifics_employer"
                elif "entry_type" in exp_args and (
                    pred_args.get("entry_type") != exp_args.get("entry_type")
                ):
                    cat = "entry_type"
                else:
                    cat = "amount_or_other"
                miss_cats[cat] += 1
                misses.append(
                    {
                        "id": case["id"],
                        "lang": lang,
                        "cat": cat,
                        "exp_tool": exp_tool,
                        "pred_tool": pred_tool,
                        "exp_args": exp_args,
                        "pred_args": pred_args,
                    }
                )

            if "amount" in exp_args or "stated_balance" in exp_args:
                st["amount_n"] += 1
                key = "amount" if "amount" in exp_args else "stated_balance"
                try:
                    if Decimal(str(pred_args.get(key))) == Decimal(str(exp_args[key])):
                        st["amount_ok"] += 1
                except Exception:
                    pass

    return {
        "model": model,
        "per_lang": dict(per_lang),
        "miss_categories": dict(miss_cats),
        "misses": misses,
    }


def write_markdown_report(results: list[dict], cases: list[dict], *, mock: bool) -> str:
    adv_n = sum(1 for c in cases if c["is_adversarial"])
    mode_s = "mock" if mock else "live"
    lines = [
        "# Phase 3 Text Eval Results",
        "",
        f"> Mode: `{mode_s}` | Dataset: `{len(cases)}` utterances "
        f"(`hi`, `mr`, `hi-mix`, `en`, including `{adv_n}` adversarial cases).  ",
        "> Hindi and Marathi labels in `tests/eval/utterances.jsonl` "
        "are marked `needs_native_review: true`.",
        "",
        "| Model | Language | N | Tool Acc | Field Exact | Amount Acc | "
        "Adversarial Gate | p50 (ms) | p95 (ms) | Avg Prompt Tokens |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for res in results:
        model = res["model"]
        tot = {
            "n": 0,
            "tool_ok": 0,
            "field_ok": 0,
            "amount_n": 0,
            "amount_ok": 0,
            "adv_n": 0,
            "adv_ok": 0,
            "lats": [],
            "ptoks": [],
        }
        for lang in ("hi", "mr", "hi-mix", "en"):
            st = res["per_lang"].get(lang)
            if not st or st["n"] == 0:
                continue
            tot["n"] += st["n"]
            tot["tool_ok"] += st["tool_ok"]
            tot["field_ok"] += st["field_ok"]
            tot["amount_n"] += st["amount_n"]
            tot["amount_ok"] += st["amount_ok"]
            tot["adv_n"] += st["adv_n"]
            tot["adv_ok"] += st["adv_ok"]
            tot["lats"].extend(st["latencies"])
            tot["ptoks"].extend(st["prompt_tokens"])
            amt_s = f"{(st['amount_ok'] / st['amount_n'] * 100):.0f}%" if st["amount_n"] else "n/a"
            adv_s = f"{(st['adv_ok'] / st['adv_n'] * 100):.0f}%" if st["adv_n"] else "n/a"
            ptok_s = (
                f"{sum(st['prompt_tokens']) / len(st['prompt_tokens']):.0f}"
                if st["prompt_tokens"]
                else "n/a"
            )
            p50 = f"{percentile(st['latencies'], 50):.0f}"
            p95 = f"{percentile(st['latencies'], 95):.0f}"
            lines.append(
                f"| `{model}` | `{lang}` | {st['n']} | {st['tool_ok'] / st['n'] * 100:.0f}% | "
                f"{st['field_ok'] / st['n'] * 100:.0f}% | {amt_s} | {adv_s} | "
                f"{p50} | {p95} | {ptok_s} |"
            )
        amt_tot = f"{tot['amount_ok'] / tot['amount_n'] * 100:.0f}%" if tot["amount_n"] else "n/a"
        adv_tot = f"{tot['adv_ok'] / tot['adv_n'] * 100:.0f}%" if tot["adv_n"] else "n/a"
        ptok_tot = f"{sum(tot['ptoks']) / len(tot['ptoks']):.0f}" if tot["ptoks"] else "n/a"
        tool_tot = f"{tot['tool_ok'] / max(1, tot['n']) * 100:.0f}%"
        field_tot = f"{tot['field_ok'] / max(1, tot['n']) * 100:.0f}%"
        p50_t = f"{percentile(tot['lats'], 50):.0f}"
        p95_t = f"{percentile(tot['lats'], 95):.0f}"
        lines.append(
            f"| **`{model}`** | **ALL** | **{tot['n']}** | **{tool_tot}** | "
            f"**{field_tot}** | **{amt_tot}** | **{adv_tot}** | "
            f"**{p50_t}** | **{p95_t}** | **{ptok_tot}** |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen/qwen3.8-27b", help="Model ID or 'all'")
    parser.add_argument("--mock", action="store_true", help="Run offline deterministic check")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of utterances")
    parser.add_argument("--dump-misses", action="store_true", help="Print miss categories")
    args = parser.parse_args()

    cases = [
        json.loads(line)
        for line in DATASET_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.limit > 0:
        cases = cases[: args.limit]

    models = (
        ["mock"]
        if args.mock
        else (
            ["qwen/qwen3.8-27b", "openai/gpt-oss-20b", "sarvam-105b-conversations"]
            if args.model == "all"
            else [args.model]
        )
    )

    results = [evaluate_model(m, cases, mock=args.mock) for m in models]
    md = write_markdown_report(results, cases, mock=args.mock)
    REPORT_PATH.write_text(md, encoding="utf-8")
    print(md)
    if args.dump_misses:
        for res in results:
            print(f"\n=== Miss categories for {res['model']}: {res['miss_categories']} ===")
            for m in res["misses"]:
                print(
                    f"  - [{m['lang']}] {m['id']} ({m['cat']}): "
                    f"exp={m['exp_tool']}({m['exp_args']}) "
                    f"got={m['pred_tool']}({m['pred_args']})"
                )


if __name__ == "__main__":
    main()
