"""
Idempotent KB Card Ingestion Script (Phase 4).

Reads `kb/cards/*.json`, hashes each `(card_id, language)` payload, skips unchanged
rows already present in Supabase `kb_chunks`, embeds changed rows using the
configured 384-d FastEmbed model, and upserts with full metadata (`scheme`,
`intent`, `source_url`, `last_verified`, `fetched_at`, `embedding_model`,
`dimension=384`, `verified`).

Uses `SUPABASE_SERVICE_KEY` ONLY locally/in CI admin runs (never imported by agent).
Usage:
    services/agent/.venv/Scripts/python.exe kb/ingest.py [--dry-run]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)

CARDS_DIR = ROOT / "kb" / "cards"
EMBEDDING_MODEL = "intfloat/multilingual-e5-small"
EMBEDDING_DIM = 384


def load_cards() -> list[dict]:
    cards: list[dict] = []
    for p in sorted(CARDS_DIR.glob("*.json")):
        cards.extend(json.loads(p.read_text(encoding="utf-8")))
    return cards


def build_chunk_records(cards: list[dict], *, model_name: str = EMBEDDING_MODEL) -> list[dict]:
    """Expand each card into `(en, hi, mr)` chunk records with deterministic sha256 hashes."""
    records: list[dict] = []
    now_iso = datetime.now(UTC).isoformat()

    for card in cards:
        qvars = card.get("question_variants") or {}
        for lang in ("en", "hi", "mr"):
            spoken = card.get(f"spoken_{lang}") or ""
            variants = " | ".join(qvars.get(lang) or [])
            chunk_text = f"{card['scheme']} ({card['intent']}): {variants}\n{spoken}"
            if lang == "en" and card.get("long_text_en"):
                chunk_text += f"\n{card['long_text_en']}"

            h_payload = json.dumps(
                {
                    "id": card["id"],
                    "lang": lang,
                    "text": chunk_text,
                    "source_url": card["source_url"],
                    "last_verified": card["last_verified"],
                    "verified": card["verified"],
                    "model": model_name,
                },
                sort_keys=True,
                ensure_ascii=False,
            )
            content_hash = hashlib.sha256(h_payload.encode("utf-8")).hexdigest()
            records.append(
                {
                    "card_id": card["id"],
                    "scheme": card["scheme"],
                    "intent": card["intent"],
                    "language": lang,
                    "source_url": card["source_url"],
                    "chunk_text": chunk_text,
                    "verified": bool(card["verified"]),
                    "last_verified": card["last_verified"],
                    "fetched_at": card.get("fetched_at") or now_iso,
                    "content_hash": content_hash,
                    "embedding_model": model_name,
                    "dimension": EMBEDDING_DIM,
                    "metadata": {
                        "needs_native_review": bool(card.get("needs_native_review", True)),
                        "question_variants": qvars.get(lang) or [],
                    },
                }
            )
    return records


def filter_changed_records(
    records: list[dict], existing_hashes: dict[tuple[str, str], str]
) -> list[dict]:
    """Return only records whose `(card_id, language)` hash changed or is new."""
    changed: list[dict] = []
    for rec in records:
        key = (rec["card_id"], rec["language"])
        if existing_hashes.get(key) != rec["content_hash"]:
            changed.append(rec)
    return changed


def ingest(*, dry_run: bool = False) -> tuple[int, int]:
    cards = load_cards()
    records = build_chunk_records(cards)

    if dry_run:
        print(f"DRY RUN: {len(cards)} cards -> {len(records)} chunk records prepared.")
        return len(records), 0

    from fastembed import TextEmbedding
    from fastembed.common.model_description import ModelSource, PoolingType
    from supabase import create_client

    url = os.environ["SUPABASE_URL"]
    svc_key = os.environ["SUPABASE_SERVICE_KEY"]
    sb = create_client(url, svc_key)

    existing_res = sb.table("kb_chunks").select("card_id, language, content_hash").execute()
    existing_hashes = {
        (str(r["card_id"]), str(r["language"])): str(r["content_hash"])
        for r in (existing_res.data or [])
        if r.get("card_id") and r.get("content_hash")
    }

    to_upsert = filter_changed_records(records, existing_hashes)
    skipped = len(records) - len(to_upsert)
    if not to_upsert:
        print(f"Ingest complete: 0 upserted, {skipped} unchanged skipped.")
        return 0, skipped

    known = {m["model"].lower() for m in TextEmbedding.list_supported_models()}
    if EMBEDDING_MODEL.lower() not in known:
        TextEmbedding.add_custom_model(
            model=EMBEDDING_MODEL,
            pooling=PoolingType.MEAN,
            normalization=True,
            sources=ModelSource(hf=EMBEDDING_MODEL),
            dim=EMBEDDING_DIM,
            model_file="onnx/model.onnx",
            description="Multilingual E5 Small ONNX",
            license="MIT",
        )
    emb = TextEmbedding(model_name=EMBEDDING_MODEL)
    passages = [f"passage: {r['chunk_text']}" for r in to_upsert]
    vectors = [list(map(float, v)) for v in emb.embed(passages)]
    for rec, vec in zip(to_upsert, vectors, strict=True):
        assert len(vec) == EMBEDDING_DIM, f"Dimension mismatch: {len(vec)} != {EMBEDDING_DIM}"
        rec["embedding"] = vec

    sb.table("kb_chunks").upsert(to_upsert, on_conflict="card_id,language").execute()
    print(f"Ingest complete: {len(to_upsert)} upserted, {skipped} unchanged skipped.")
    return len(to_upsert), skipped


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    ingest(dry_run=args.dry_run)
