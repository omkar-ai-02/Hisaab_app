"""
Live Probe 3(a): OpenRouter model verification + reasoning_effort benchmark.
Checks BOTH configured .env models and the Gate 1 target IDs
(google/gemini-3.5-flash-lite, google/gemini-3.5-flash, deepseek/deepseek-v4.1-flash),
lists active google/ & deepseek/ flash candidates, and probes reasoning_effort variants.
Never logs API keys.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "agent"))

from agent.config import load_agent_settings  # noqa: E402


async def check_models(client: httpx.AsyncClient, api_key: str, targets: list[str]) -> dict[str, dict]:
    resp = await client.get(
        "https://openrouter.ai/api/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=20.0,
    )
    print(f"GET /api/v1/models -> HTTP {resp.status_code}")
    resp.raise_for_status()
    data = resp.json().get("data", [])
    by_id = {m["id"]: m for m in data}

    print("\n=== Target Model Check ===")
    found: dict[str, dict] = {}
    for mid in targets:
        m = by_id.get(mid)
        if m:
            params = m.get("supported_parameters", [])
            pricing = m.get("pricing", {})
            print(
                f"  [OK] {mid:35s} | tools={'tools' in params} | "
                f"reasoning={'reasoning' in params or 'include_reasoning' in params} | "
                f"in=${pricing.get('prompt')}/tok out=${pricing.get('completion')}/tok"
            )
            found[mid] = m
        else:
            print(f"  [MISSING] {mid} NOT found in OpenRouter /models")

    print("\n=== Active Google & DeepSeek Candidates on OpenRouter ===")
    for k in sorted(by_id):
        if (k.startswith("google/") or k.startswith("deepseek/")) and (
            "flash" in k or "lite" in k or "3." in k or "2.5" in k or "v4" in k or "v3" in k or "chat" in k
        ):
            params = by_id[k].get("supported_parameters", [])
            pr = by_id[k].get("pricing", {})
            print(
                f"  {k:42s} | tools={'tools' in params!s:5s} | "
                f"reasoning={'reasoning' in params!s:5s} | in={pr.get('prompt')} out={pr.get('completion')}"
            )
    return found


async def probe_variant(
    client: httpx.AsyncClient,
    api_key: str,
    model: str,
    label: str,
    extra_payload: dict,
) -> dict:
    payload = {
        "model": model,
        "messages": [
            {"role": "user", "content": "Say namaste and ask how to help in Hindi (max 8 words)."}
        ],
        "max_tokens": 48,
        "temperature": 0.2,
        "stream": True,
        "stream_options": {"include_usage": True},
        **extra_payload,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://hisaab.app",
        "X-Title": "Hisaab-Probe",
    }

    t0 = time.perf_counter()
    ttft_ms: float | None = None
    content_parts: list[str] = []
    reasoning_tokens: int | None = None
    completion_tokens: int | None = None
    prompt_tokens: int | None = None

    async with client.stream(
        "POST",
        "https://openrouter.ai/api/v1/chat/completions",
        headers=headers,
        json=payload,
        timeout=30.0,
    ) as resp:
        status = resp.status_code
        if status != 200:
            raw = await resp.aread()
            total_ms = (time.perf_counter() - t0) * 1000
            return {
                "model": model,
                "label": label,
                "status": status,
                "ttft_ms": None,
                "total_ms": round(total_ms, 1),
                "reasoning_tokens": None,
                "completion_tokens": None,
                "error": raw.decode("utf-8", errors="replace")[:300],
            }

        async for line in resp.aiter_lines():
            if not line.startswith("data: "):
                continue
            chunk_str = line[6:].strip()
            if chunk_str == "[DONE]":
                break
            try:
                chunk = json.loads(chunk_str)
            except json.JSONDecodeError:
                continue

            usage = chunk.get("usage")
            if usage:
                prompt_tokens = usage.get("prompt_tokens")
                completion_tokens = usage.get("completion_tokens")
                details = usage.get("completion_tokens_details") or {}
                reasoning_tokens = details.get("reasoning_tokens")

            choices = chunk.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                txt = delta.get("content") or ""
                if txt:
                    if ttft_ms is None:
                        ttft_ms = (time.perf_counter() - t0) * 1000
                    content_parts.append(txt)

    total_ms = (time.perf_counter() - t0) * 1000
    return {
        "model": model,
        "label": label,
        "status": status,
        "ttft_ms": round(ttft_ms, 1) if ttft_ms is not None else None,
        "total_ms": round(total_ms, 1),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "reasoning_tokens": reasoning_tokens,
        "text": "".join(content_parts).strip(),
    }


async def run_three_variants(client: httpx.AsyncClient, api_key: str, model: str) -> None:
    print(f"\n=== Reasoning Effort Probe on {model} ===")
    variants = [
        ("reasoning_effort='minimal'", {"reasoning_effort": "minimal"}),
        ("extra_body={'reasoning':{'effort':'minimal'}}", {"reasoning": {"effort": "minimal"}}),
        ("neither (baseline)", {}),
    ]
    for label, extra in variants:
        res = await probe_variant(client, api_key, model, label, extra)
        print(json.dumps(res, ensure_ascii=False))


async def main() -> None:
    settings = load_agent_settings()
    targets = list(
        dict.fromkeys(
            [
                settings.openrouter_fast_model,
                settings.openrouter_quality_model,
                settings.openrouter_fallback_model,
                "google/gemini-3.5-flash-lite",
                "google/gemini-3.5-flash",
                "deepseek/deepseek-v4.1-flash",
            ]
        )
    )
    async with httpx.AsyncClient() as client:
        found = await check_models(client, settings.openrouter_api_key, targets)
        await run_three_variants(client, settings.openrouter_api_key, "google/gemini-3.5-flash-lite")


if __name__ == "__main__":
    asyncio.run(main())
