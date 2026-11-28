# Phase 3 & Phase 4 Eval Results

## Phase 3 Text Eval (9-Tool Prompt Budget: `1671` avg tokens / `1711` est max)

> Mode: `live` | Dataset: `54` utterances (`hi`, `mr`, `hi-mix`, `en`, including `8` adversarial cases).  
> Hindi and Marathi labels in `tests/eval/utterances.jsonl` are marked `needs_native_review: true`.

| Model | Language | N | Tool Acc | Field Exact | Amount Acc | Adversarial Gate | p50 (ms) | p95 (ms) | Avg Prompt Tokens |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `sarvam-105b-conversations` | `hi` | 17 | 100% | 94% | 90% | 100% | 207 | 250 | 1670 |
| `sarvam-105b-conversations` | `mr` | 15 | 100% | 93% | 88% | 100% | 183 | 236 | 1670 |
| `sarvam-105b-conversations` | `hi-mix` | 14 | 93% | 86% | 86% | 75% | 262 | 398 | 1675 |
| `sarvam-105b-conversations` | `en` | 8 | 100% | 100% | 100% | 100% | 364 | 394 | 1667 |
| **`sarvam-105b-conversations`** | **ALL** | **54** | **98%** | **93%** | **89%** | **88%** | **209** | **374** | **1671** |

---

## Phase 4 Schemes, Eligibility & Embedder Eval (`tests/eval/run_phase4_eval.py`)

> Mode: `live` (`sarvam-105b-conversations`) + offline KB retrieval / rules engine (`needs_native_review: true` on Hindi/Marathi QA cards & rules).

| Component | Dataset | Result | Latency | Notes |
|---|---|---|---|---|
| Scheme Retrieval (`routed_lexical`) | `N=40` (`35` in-KB + `5` out-of-KB) | **Hit@1 `30/35` (`86%`)**, **Hit@3 `35/35` (`100%`)**, **Refusal `5/5` (`100%`)** | p50 `5.63 ms`, p95 `6.41 ms` | Zero wrong citations on out-of-KB prompts |
| Deterministic Rules Engine | `N=30` worker profiles | **`30/30` (`100%`)** | <1 ms | Covers e-Shram, PM-SYM, PMJJBY, PMSBY, Ayushman 70+, MAHABOCW |
| Live Tool Routing (`sarvam-105b-conversations`) | `N=5` multilingual scheme/wage queries | **`4/5` (`80%`)** | Live API | Prompt + all `9` schemas = `1711` est tokens (`<= 1800` limit) |

### Embedder RSS Benchmark (Windows worker process + Silero VAD baseline)

| Backend | VAD RSS | Total RSS | Fits `512Mi` Container | Model Load | Query p50 | Hit@1 / Hit@3 |
|---|---:|---:|:---:|---:|---:|---:|
| `lexical_routed` (`routed_lexical`, **selected**) | 153.7 MB | **153.8 MB** | **Yes** | **0.2 ms** | **0.58 ms** | `86%` / **`100%`** |
| `fastembed` (`paraphrase-multilingual-MiniLM-L12-v2`) | 153.7 MB | 825.5 MB | No (>512Mi) | 34,598 ms | 22.53 ms | `77%` / `97%` |
| `fastembed` (`intfloat/multilingual-e5-small`) | 153.7 MB | 1178.8 MB | No (>512Mi) | 45,130 ms | 24.13 ms | `89%` / `100%` |
