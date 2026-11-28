# Phase 3 Text Eval Results

> Mode: `live` | Dataset: `54` utterances (`hi`, `mr`, `hi-mix`, `en`, including `8` adversarial cases).  
> Hindi and Marathi labels in `tests/eval/utterances.jsonl` are marked `needs_native_review: true`.

| Model | Language | N | Tool Acc | Field Exact | Amount Acc | Adversarial Gate | p50 (ms) | p95 (ms) | Avg Prompt Tokens |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `qwen/qwen3.8-27b` | `hi` | 17 | 88% | 71% | 90% | 100% | 396 | 589 | 1305 |
| `qwen/qwen3.8-27b` | `mr` | 15 | 80% | 67% | 75% | 100% | 302 | 658 | 1305 |
| `qwen/qwen3.8-27b` | `hi-mix` | 14 | 100% | 93% | 100% | 100% | 311 | 475 | 1305 |
| `qwen/qwen3.8-27b` | `en` | 8 | 100% | 75% | 100% | 100% | 336 | 463 | 1296 |
| **`qwen/qwen3.8-27b`** | **ALL** | **54** | **91%** | **76%** | **89%** | **100%** | **346** | **593** | **1304** |
| `openai/gpt-oss-20b` | `hi` | 17 | 88% | 53% | 80% | 100% | 479 | 725 | 712 |
| `openai/gpt-oss-20b` | `mr` | 15 | 80% | 53% | 62% | 100% | 443 | 560 | 714 |
| `openai/gpt-oss-20b` | `hi-mix` | 14 | 86% | 64% | 71% | 100% | 472 | 589 | 716 |
| `openai/gpt-oss-20b` | `en` | 8 | 100% | 88% | 100% | 100% | 427 | 477 | 708 |
| **`openai/gpt-oss-20b`** | **ALL** | **54** | **87%** | **61%** | **75%** | **100%** | **467** | **618** | **713** |
| `sarvam-105b-conversations` | `hi` | 17 | 94% | 59% | 80% | 100% | 185 | 248 | 1120 |
| `sarvam-105b-conversations` | `mr` | 15 | 93% | 53% | 75% | 100% | 181 | 216 | 1120 |
| `sarvam-105b-conversations` | `hi-mix` | 14 | 100% | 86% | 100% | 100% | 156 | 213 | 1125 |
| `sarvam-105b-conversations` | `en` | 8 | 100% | 100% | 100% | 100% | 194 | 238 | 1117 |
| **`sarvam-105b-conversations`** | **ALL** | **54** | **96%** | **70%** | **86%** | **100%** | **178** | **241** | **1121** |
