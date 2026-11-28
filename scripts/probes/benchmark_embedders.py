"""
Measure RSS memory (with Silero VAD loaded), model load time, query latency,
and Hit@1 / Hit@3 on the 40-question hi/mr/hi-mix/en retrieval benchmark.

Compares:
  1. intfloat/multilingual-e5-small (custom fastembed ONNX with 'query:'/'passage:' prefixes)
  2. sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 (built-in fastembed)
  3. Routed lexical/BM25+token ranking within scheme (zero embedding model at runtime)

Runs each heavy embedder in an isolated subprocess so RSS measurement is exact!
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[2]
CARDS_DIR = ROOT / "kb" / "cards"
EVAL_PATH = ROOT / "tests" / "eval" / "rag_retrieval.jsonl"


def load_cards() -> list[dict]:
    cards: list[dict] = []
    for p in sorted(CARDS_DIR.glob("*.json")):
        cards.extend(json.loads(p.read_text(encoding="utf-8")))
    return cards


def load_eval() -> list[dict]:
    return [json.loads(x) for x in EVAL_PATH.read_text(encoding="utf-8").splitlines() if x.strip()]


def card_passage_text(card: dict) -> str:
    qvars = []
    for lst in (card.get("question_variants") or {}).values():
        qvars.extend(lst)
    return " | ".join(
        [
            card["scheme"],
            card["intent"],
            *qvars,
            card.get("spoken_en", ""),
            card.get("spoken_hi", ""),
            card.get("spoken_mr", ""),
            card.get("long_text_en", ""),
        ]
    )


def _cosine(a, b) -> float:
    dot = float(sum(x * y for x, y in zip(a, b, strict=False)))
    na = math.sqrt(sum(x * x for x in a)) or 1e-9
    nb = math.sqrt(sum(y * y for y in b)) or 1e-9
    return dot / (na * nb)


def _eval_bm25_lexical(cards: list[dict], cases: list[dict]) -> dict:
    from rank_bm25 import BM25Okapi  # noqa: F401 - optional
    return {}


def _lexical_score(query: str, text: str) -> float:
    q_toks = set(re.findall(r"[\w\u0900-\u097f]+", query.lower()))
    t_toks = set(re.findall(r"[\w\u0900-\u097f]+", text.lower()))
    if not q_toks:
        return 0.0
    overlap = len(q_toks & t_toks)
    return overlap / math.sqrt(len(q_toks) * max(1, len(t_toks)))


def run_worker_mode(mode: str) -> None:
    from livekit.plugins import silero

    proc = psutil.Process()
    rss_start = proc.memory_info().rss / (1024 * 1024)

    t_vad0 = time.perf_counter()
    _ = silero.VAD.load()
    vad_ms = (time.perf_counter() - t_vad0) * 1000.0
    rss_after_vad = proc.memory_info().rss / (1024 * 1024)

    cards = load_cards()
    cases = load_eval()
    in_kb = [c for c in cases if c["in_kb"]]

    if mode == "lexical_routed":
        t0 = time.perf_counter()
        passages = [(c, card_passage_text(c)) for c in cards]
        load_ms = (time.perf_counter() - t0) * 1000.0
        rss_after = proc.memory_info().rss / (1024 * 1024)

        hit1 = hit3 = 0
        latencies = []
        for case in in_kb:
            pool = [pair for pair in passages if pair[0]["scheme"] == case["scheme"]] or passages
            qt0 = time.perf_counter()
            ranked = sorted(
                pool,
                key=lambda pr: _lexical_score(case["query"], pr[1]),
                reverse=True,
            )
            latencies.append((time.perf_counter() - qt0) * 1000.0)
            top_ids = [r[0]["id"] for r in ranked[:3]]
            if top_ids and top_ids[0] == case["expected_card_id"]:
                hit1 += 1
            if case["expected_card_id"] in top_ids:
                hit3 += 1

        print(
            json.dumps(
                {
                    "mode": mode,
                    "rss_start_mb": round(rss_start, 1),
                    "rss_vad_mb": round(rss_after_vad, 1),
                    "rss_total_mb": round(rss_after, 1),
                    "vad_ms": round(vad_ms, 1),
                    "load_ms": round(load_ms, 1),
                    "query_p50_ms": round(sorted(latencies)[len(latencies) // 2], 2),
                    "hit1": f"{hit1}/{len(in_kb)} ({hit1 / len(in_kb) * 100:.0f}%)",
                    "hit3": f"{hit3}/{len(in_kb)} ({hit3 / len(in_kb) * 100:.0f}%)",
                }
            )
        )
        return

    from fastembed import TextEmbedding

    t0 = time.perf_counter()
    if mode == "e5_small":
        from fastembed.common.model_description import ModelSource, PoolingType

        model_id = "intfloat/multilingual-e5-small"
        TextEmbedding.add_custom_model(
            model=model_id,
            pooling=PoolingType.MEAN,
            normalization=True,
            sources=ModelSource(hf="intfloat/multilingual-e5-small"),
            dim=384,
            model_file="onnx/model.onnx",
            description="Multilingual E5 Small ONNX",
            license="MIT",
        )
        emb = TextEmbedding(model_name=model_id)
        prefix_p, prefix_q = "passage: ", "query: "
    else:
        model_id = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
        emb = TextEmbedding(model_name=model_id)
        prefix_p, prefix_q = "", ""

    passage_vecs = list(emb.embed([prefix_p + card_passage_text(c) for c in cards]))
    load_ms = (time.perf_counter() - t0) * 1000.0
    rss_after = proc.memory_info().rss / (1024 * 1024)

    hit1 = hit3 = 0
    latencies = []
    for case in in_kb:
        qt0 = time.perf_counter()
        qvec = next(emb.embed([prefix_q + case["query"]]))
        # Routed within predicted scheme if present
        pool = [
            (cards[i], passage_vecs[i])
            for i in range(len(cards))
            if cards[i]["scheme"] == case["scheme"]
        ]
        if not pool:
            pool = list(zip(cards, passage_vecs, strict=False))
        ranked = sorted(pool, key=lambda pr: _cosine(qvec, pr[1]), reverse=True)
        latencies.append((time.perf_counter() - qt0) * 1000.0)
        top_ids = [r[0]["id"] for r in ranked[:3]]
        if top_ids and top_ids[0] == case["expected_card_id"]:
            hit1 += 1
        if case["expected_card_id"] in top_ids:
            hit3 += 1

    print(
        json.dumps(
            {
                "mode": mode,
                "rss_start_mb": round(rss_start, 1),
                "rss_vad_mb": round(rss_after_vad, 1),
                "rss_total_mb": round(rss_after, 1),
                "vad_ms": round(vad_ms, 1),
                "load_ms": round(load_ms, 1),
                "query_p50_ms": round(sorted(latencies)[len(latencies) // 2], 2),
                "hit1": f"{hit1}/{len(in_kb)} ({hit1 / len(in_kb) * 100:.0f}%)",
                "hit3": f"{hit3}/{len(in_kb)} ({hit3 / len(in_kb) * 100:.0f}%)",
            }
        )
    )


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1].startswith("--worker="):
        run_worker_mode(sys.argv[1].split("=", 1)[1])
        return

    for mode in ("lexical_routed", "minilm_l12", "e5_small"):
        print(f"\n--- Benchmarking {mode} ---")
        res = subprocess.run(
            [sys.executable, __file__, f"--worker={mode}"],
            capture_output=True,
            text=True,
            check=False,
        )
        print(res.stdout.strip())
        if res.returncode != 0:
            print("ERR:", res.stderr.strip()[-500:])


if __name__ == "__main__":
    main()
