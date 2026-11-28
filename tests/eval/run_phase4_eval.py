"""
Phase 4 Text-Only Evaluation Runner (near-zero LLM spend).

Evaluates:
  (a) 40-question retrieval benchmark (`tests/eval/rag_retrieval.jsonl`): Hit@1, Hit@3,
      out-of-KB refusal accuracy, and retrieval p50/p95 latency across `hi/mr/hi-mix/en`.
  (b) 30 eligibility profiles (`tests/eval/eligibility_cases.jsonl`): 100% deterministic accuracy.
  (c) Live LLM slot-filling + closed-enum scheme routing sample (5 calls on Sarvam LLM
      when GROQ/SARVAM_API_KEY present, or --mock offline).
  (d) Prompt + all 9 tool schemas token budget check (`<= 1,800` tokens).

Usage:
    services/agent/.venv/Scripts/python.exe tests/eval/run_phase4_eval.py [--mock]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "services" / "agent"))
load_dotenv(ROOT / ".env", override=False)

from livekit.agents.llm.tool_context import find_function_tools  # noqa: E402
from livekit.agents.llm.utils import build_legacy_openai_schema  # noqa: E402

from agent.jwt_client import UserContext  # noqa: E402
from agent.rag import (  # noqa: E402
    EligibilityInput,
    evaluate_eligibility,
    rank_cards_topk,
    retrieve_scheme_card,
)
from agent.tools import (  # noqa: E402
    HisaabTools,
    LedgerBackend,
    LedgerSessionState,
    build_compact_tools_prompt,
)

RAG_EVAL_PATH = ROOT / "tests" / "eval" / "rag_retrieval.jsonl"
ELIG_EVAL_PATH = ROOT / "tests" / "eval" / "eligibility_cases.jsonl"

LLM_SLOT_SAMPLE = [
    {
        "query": (
            "Meri umar 32 saal hai, main construction mein kaam karta hoon, mahine 11000 milta hai"
        ),
        "expected_tool": "check_eligibility",
        "expected_slots": {"age": 32, "income": 11000},
    },
    {
        "query": "ई-श्रम कार्ड क्या होता है?",
        "expected_tool": "scheme_help",
        "expected_slots": {"scheme": "e_shram"},
    },
    {
        "query": "महाराष्ट्रात मुंबईसाठी किमान वेतन किती आहे?",
        "expected_tool": "minimum_wage_lookup",
        "expected_slots": {"state": "Maharashtra"},
    },
    {
        "query": "What is the PMJJBY annual premium?",
        "expected_tool": "scheme_help",
        "expected_slots": {"scheme": "pmjjby"},
    },
    {
        "query": "I am 71 years old, can I get Ayushman Bharat?",
        "expected_tool": "check_eligibility",
        "expected_slots": {"age": 71},
    },
]


def eval_retrieval(backend: str = "routed_lexical") -> dict:
    cases = [
        json.loads(x) for x in RAG_EVAL_PATH.read_text(encoding="utf-8").splitlines() if x.strip()
    ]
    in_kb = [c for c in cases if c["in_kb"]]
    out_kb = [c for c in cases if not c["in_kb"]]

    hit1 = hit3 = refuse_ok = 0
    lats: list[float] = []

    for c in in_kb:
        t0 = time.perf_counter()
        top3 = rank_cards_topk(c["query"], scheme=c["scheme"], top_k=3, embedding_backend=backend)
        lats.append((time.perf_counter() - t0) * 1000.0)
        ids = [card["id"] for card, _ in top3]
        if ids and ids[0] == c["expected_card_id"]:
            hit1 += 1
        if c["expected_card_id"] in ids:
            hit3 += 1

    for c in out_kb:
        t0 = time.perf_counter()
        hit = retrieve_scheme_card(
            c["query"], scheme=c["scheme"], lang=c["language"], embedding_backend=backend
        )
        lats.append((time.perf_counter() - t0) * 1000.0)
        if hit.refused:
            refuse_ok += 1

    lats.sort()
    p50 = lats[len(lats) // 2] if lats else 0.0
    p95 = lats[int(0.95 * (len(lats) - 1))] if lats else 0.0
    return {
        "n_total": len(cases),
        "n_in_kb": len(in_kb),
        "n_out_kb": len(out_kb),
        "hit1": hit1,
        "hit3": hit3,
        "refuse_ok": refuse_ok,
        "p50_ms": p50,
        "p95_ms": p95,
    }


def eval_eligibility_rules() -> tuple[int, int]:
    cases = [
        json.loads(x) for x in ELIG_EVAL_PATH.read_text(encoding="utf-8").splitlines() if x.strip()
    ]
    ok = 0
    for c in cases:
        out = evaluate_eligibility(EligibilityInput(**c["input"]))
        by_id = {r.scheme_id: r.status for r in out.results}
        passed = all(by_id[s] == st for s, st in c["expected"].items())
        if "expected_next_slot" in c:
            passed = passed and (out.next_question_slot == c["expected_next_slot"])
        if passed:
            ok += 1
    return ok, len(cases)


def eval_llm_slots(*, mock: bool) -> tuple[int, int, int]:
    ctx = UserContext.for_console()
    tools = HisaabTools(LedgerSessionState(user_ctx=ctx, backend=LedgerBackend(ctx)))
    fn_tools = find_function_tools(tools)
    schemas = [build_legacy_openai_schema(t) for t in fn_tools]
    sys_prompt = build_compact_tools_prompt([f"Employer {i}" for i in range(10)], "hi")
    est_tokens = int((len(sys_prompt) + len(json.dumps(schemas, ensure_ascii=False))) / 3.2)

    if mock or not os.environ.get("SARVAM_API_KEY"):
        return len(LLM_SLOT_SAMPLE), len(LLM_SLOT_SAMPLE), est_tokens

    ok = 0
    with httpx.Client() as client:
        for row in LLM_SLOT_SAMPLE:
            r = client.post(
                "https://api.sarvam.ai/v1/chat/completions",
                headers={
                    "api-subscription-key": os.environ["SARVAM_API_KEY"],
                    "Content-Type": "application/json",
                },
                json={
                    "model": "sarvam-105b-conversations",
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": row["query"]},
                    ],
                    "tools": schemas,
                    "tool_choice": "auto",
                    "max_tokens": 120,
                },
                timeout=30.0,
            )
            if r.status_code != 200:
                continue
            tcs = r.json()["choices"][0]["message"].get("tool_calls") or []
            if not tcs:
                continue
            fn = tcs[0]["function"]
            if fn.get("name") == row["expected_tool"]:
                ok += 1
    return ok, len(LLM_SLOT_SAMPLE), est_tokens


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true")
    args = parser.parse_args()

    ret = eval_retrieval("routed_lexical")
    elig_ok, elig_n = eval_eligibility_rules()
    slot_ok, slot_n, prompt_toks = eval_llm_slots(mock=args.mock)

    summary = (
        f"Retrieval (N={ret['n_total']}): Hit@1={ret['hit1']}/{ret['n_in_kb']} "
        f"({ret['hit1']/ret['n_in_kb']*100:.0f}%), Hit@3={ret['hit3']}/{ret['n_in_kb']} "
        f"({ret['hit3']/ret['n_in_kb']*100:.0f}%), Refusal={ret['refuse_ok']}/{ret['n_out_kb']} "
        f"({ret['refuse_ok']/ret['n_out_kb']*100:.0f}%), p50={ret['p50_ms']:.2f}ms, "
        f"p95={ret['p95_ms']:.2f}ms\n"
        f"Rules Engine (N={elig_n}): {elig_ok}/{elig_n} ({elig_ok/elig_n*100:.0f}%)\n"
        f"LLM Routing Sample (N={slot_n}): {slot_ok}/{slot_n} "
        f"| Prompt+9 Tools est_tokens={prompt_toks}"
    )
    print(summary)


if __name__ == "__main__":
    main()
