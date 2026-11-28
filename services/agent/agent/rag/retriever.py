"""
Scheme-Routed Hybrid KB Retriever & Sensitive-PII Guard (Phase 4).

Supports:
  - Closed-enum scheme routing first (`e_shram`, `pm_sym`, `pmjjby`, `pmsby`,
    `ayushman_bharat`, `bocw`, `minimum_wage`, `unknown`)
  - Hybrid lexical (IDF + token overlap) + optional lazy-loaded local embeddings
    controlled by `EMBEDDING_BACKEND` (`routed_lexical` | `local` | `local-e5`)
  - Strict similarity threshold refusal (never improvises outside verified KB cards)
  - Tier 2 chunk fallback strictly behind `enable_rag_tier2=False` (default OFF)
  - Aadhaar / Bank Account / OTP detection & redaction (never logged)
"""

from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from .rules_engine import resolve_kb_path

VALID_SCHEMES = (
    "e_shram",
    "pm_sym",
    "pmjjby",
    "pmsby",
    "ayushman_bharat",
    "bocw",
    "minimum_wage",
    "unknown",
)

# Conservative refusal threshold so out-of-domain questions (PM-Kisan, ITR, passport) refuse
MIN_LEXICAL_CONFIDENCE = 0.22
MIN_DENSE_CONFIDENCE = 0.52

_AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_BANK_ACCT_RE = re.compile(r"(?<!\d)\d{11,18}(?!\d)")
_IFSC_RE = re.compile(r"\b[A-Za-z]{4}0[A-Za-z0-9]{6}\b")
_OTP_CONTEXT_RE = re.compile(r"(?i)\b(?:otp|pin|ओटीपी)\b[^\d]{0,12}\d{4,8}\b")

_STOPWORDS = {
    "what",
    "is",
    "the",
    "how",
    "to",
    "can",
    "i",
    "for",
    "get",
    "of",
    "on",
    "with",
    "a",
    "in",
    "my",
    "kya",
    "hai",
    "ka",
    "ki",
    "ke",
    "ko",
    "mein",
    "kaise",
    "क्या",
    "है",
    "का",
    "की",
    "के",
    "को",
    "में",
    "कैसे",
    "काय",
    "आहे",
    "कसे",
    "साठी",
    "मी",
}

_SCHEME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "e_shram": ("e-shram", "eshram", "nduw", "uan", "ई-श्रम", "श्रम कार्ड"),
    "pm_sym": ("pm-sym", "pmsym", "maandhan", "shram yogi", "मानधन", "पेन्शन", "पेंशन"),
    "pmjjby": ("pmjjby", "jeevan jyoti", "436", "जीवन ज्योति", "जीवन ज्योती"),
    "pmsby": ("pmsby", "suraksha bima", "सुरक्षा बीमा", "सुरक्षा विमा", "20"),
    "ayushman_bharat": ("ayushman", "pm-jay", "pmjay", "vay vandana", "आयुष्मान", "5 lakh", "5 लाख"),
    "bocw": ("bocw", "mahabocw", "construction", "bandhkam", "बांधकाम", "निर्माण", "लेबर कार्ड"),
    "minimum_wage": ("minimum wage", "floor wage", "code on wages", "न्यूनतम मज़दूरी", "किमान वेतन"),
}


def redact_sensitive_ids(text: str) -> str:
    """Mask Aadhaar numbers, long bank account numbers, IFSC codes, and OTPs."""
    out = _OTP_CONTEXT_RE.sub("[OTP_REDACTED]", text)
    out = _AADHAAR_RE.sub("[AADHAAR_REDACTED]", out)
    out = _BANK_ACCT_RE.sub("[ACCOUNT_REDACTED]", out)
    out = _IFSC_RE.sub("[IFSC_REDACTED]", out)
    return out


def contains_sensitive_financial_pii(text: str) -> bool:
    """Return True if text appears to contain an Aadhaar, bank account, IFSC, or OTP."""
    return bool(
        _AADHAAR_RE.search(text)
        or _BANK_ACCT_RE.search(text)
        or _IFSC_RE.search(text)
        or _OTP_CONTEXT_RE.search(text)
    )


def _tokenize(text: str) -> list[str]:
    toks = re.findall(r"[\w\u0900-\u097f]+", text.lower())
    return [t for t in toks if len(t) > 1 and t not in _STOPWORDS]


@lru_cache(maxsize=1)
def load_all_cards() -> list[dict]:
    cards_dir = resolve_kb_path("cards")
    cards: list[dict] = []
    for p in sorted(cards_dir.glob("*.json")):
        cards.extend(json.loads(p.read_text(encoding="utf-8")))
    return cards


def _card_search_blob(card: dict) -> str:
    qvars = []
    for lst in (card.get("question_variants") or {}).values():
        qvars.extend(lst)
    return " ".join(
        [
            card.get("scheme", ""),
            card.get("intent", ""),
            " ".join(qvars),
            card.get("spoken_en", ""),
            card.get("spoken_hi", ""),
            card.get("spoken_mr", ""),
            card.get("long_text_en", ""),
        ]
    )


def _spoken_field(lang: str) -> str:
    low = (lang or "en").lower()
    if low.startswith("mr"):
        return "spoken_mr"
    if low.startswith("hi"):
        return "spoken_hi"
    return "spoken_en"


@dataclass
class RetrievalHit:
    card: dict | None
    score: float
    refused: bool
    spoken_text: str
    citation: str
    source_url: str
    last_verified: str
    verified: bool
    used_tier2: bool = False


class _LazyEmbedder:
    """Lazy-loads local FastEmbed ONLY if EMBEDDING_BACKEND selects 'local' or 'local-e5'."""

    def __init__(self) -> None:
        self._emb: Any = None
        self._card_vecs: list[list[float]] | None = None
        self._loaded_backend: str | None = None

    def score_cards(self, query: str, cards: list[dict], backend: str) -> dict[str, float]:
        from fastembed import TextEmbedding

        if self._emb is None or self._loaded_backend != backend:
            if backend == "local-e5":
                from fastembed.common.model_description import ModelSource, PoolingType

                mid = "intfloat/multilingual-e5-small"
                known = {m["model"].lower() for m in TextEmbedding.list_supported_models()}
                if mid.lower() not in known:
                    TextEmbedding.add_custom_model(
                        model=mid,
                        pooling=PoolingType.MEAN,
                        normalization=True,
                        sources=ModelSource(hf=mid),
                        dim=384,
                        model_file="onnx/model.onnx",
                        description="Multilingual E5 Small ONNX",
                        license="MIT",
                    )
                self._emb = TextEmbedding(model_name=mid)
                pref_p, pref_q = "passage: ", "query: "
            else:
                self._emb = TextEmbedding(
                    model_name="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
                )
                pref_p, pref_q = "", ""
            self._card_vecs = [
                list(v) for v in self._emb.embed([pref_p + _card_search_blob(c) for c in cards])
            ]
            self._loaded_backend = backend
        else:
            pref_q = "query: " if backend == "local-e5" else ""

        qvec = list(next(self._emb.embed([pref_q + query])))
        qnorm = math.sqrt(sum(x * x for x in qvec)) or 1e-9
        scores: dict[str, float] = {}
        for c, vec in zip(cards, self._card_vecs or [], strict=False):
            vnorm = math.sqrt(sum(x * x for x in vec)) or 1e-9
            sim = sum(a * b for a, b in zip(qvec, vec, strict=False)) / (qnorm * vnorm)
            scores[c["id"]] = float(sim)
        return scores


_EMBEDDER = _LazyEmbedder()


def infer_scheme_route(scheme_hint: str | None, query: str) -> str | None:
    """Resolve explicit enum hint, or infer scheme strictly from explicit scheme keywords."""
    if scheme_hint and scheme_hint in VALID_SCHEMES and scheme_hint != "unknown":
        return scheme_hint
        # Wait: if explicit "unknown", still check if query explicitly names a known scheme
    low = query.lower()
    for scheme_id, kws in _SCHEME_KEYWORDS.items():
        if any(kw in low for kw in kws):
            return scheme_id
    if scheme_hint in VALID_SCHEMES and scheme_hint != "unknown":
        return scheme_hint
    return None


def _lexical_rank(query: str, pool: list[dict], all_cards: list[dict]) -> list[tuple[dict, float]]:
    q_toks = _tokenize(query)
    if not q_toks:
        return [(c, 0.0) for c in pool]

    # Compute corpus IDF over all KB cards so domain-specific terms rank high
    n_docs = max(1, len(all_cards))
    df: Counter[str] = Counter()
    doc_tokens: dict[str, set[str]] = {}
    for c in all_cards:
        toks = set(_tokenize(_card_search_blob(c)))
        doc_tokens[c["id"]] = toks
        for tok in toks:
            df[tok] += 1

    ranked: list[tuple[dict, float]] = []
    q_weights = {t: math.log((n_docs + 1) / (df.get(t, 0) + 1)) + 1.0 for t in q_toks}
    total_qw = sum(q_weights.values()) or 1.0

    for card in pool:
        ctoks = doc_tokens.get(card["id"], set())
        overlap_w = sum(w for t, w in q_weights.items() if t in ctoks)
        recall_score = overlap_w / total_qw
        # Boost direct hit inside question_variants
        qvars_txt = " ".join(
            v for lst in (card.get("question_variants") or {}).values() for v in lst
        )
        qv_toks = set(_tokenize(qvars_txt))
        qv_bonus = (
            0.25 * (sum(q_weights[t] for t in q_toks if t in qv_toks) / total_qw)
            if qv_toks
            else 0.0
        )
        ranked.append((card, min(1.0, recall_score + qv_bonus)))

    ranked.sort(key=lambda pr: pr[1], reverse=True)
    return ranked


def refusal_message(lang: str) -> str:
    low = (lang or "en").lower()
    if low.startswith("mr"):
        return (
            "माफ करा, माझ्या अधिकृत योजनेच्या माहितीत याचे पडताळलेले उत्तर नाही. "
            "कृपया eshram.gov.in किंवा टोल-फ्री नंबर 14434 वर तपासा."
        )
    if low.startswith("hi"):
        return (
            "माफ़ कीजिए, मेरे आधिकारिक योजना रिकॉर्ड में इसका सत्यापित उत्तर उपलब्ध नहीं है। "
            "कृपया eshram.gov.in या हेल्पलाइन 14434 पर जांचें।"
        )
    return (
        "I don't have a verified answer for that in my official scheme cards. "
        "Please check eshram.gov.in or call toll-free helpline 14434."
    )


def retrieve_scheme_card(
    query: str,
    *,
    scheme: str | None = None,
    lang: str = "hi",
    embedding_backend: str | None = None,
    enable_tier2: bool = False,
) -> RetrievalHit:
    """
    Scheme-routed hybrid lookup returning the top verified card or an explicit refusal.
    """
    all_cards = load_all_cards()
    backend = (embedding_backend or os.getenv("EMBEDDING_BACKEND") or "routed_lexical").lower()

    routed_scheme = infer_scheme_route(scheme, query)
    # Explicit refusal when model routed 'unknown' and no scheme keyword appeared
    if scheme == "unknown" and routed_scheme is None:
        return RetrievalHit(
            card=None,
            score=0.0,
            refused=True,
            spoken_text=refusal_message(lang),
            citation="Official Portal: eshram.gov.in | Helpline: 14434",
            source_url="https://eshram.gov.in/",
            last_verified="2026-11-29",
            verified=False,
        )

    pool = [c for c in all_cards if c["scheme"] == routed_scheme] if routed_scheme else all_cards
    lex_ranked = _lexical_rank(query, pool, all_cards)

    if backend in ("local", "local-e5"):
        dense_scores = _EMBEDDER.score_cards(query, all_cards, backend)
        blended = []
        for c, lscore in lex_ranked:
            dscore = dense_scores.get(c["id"], 0.0)
            blended.append((c, 0.55 * dscore + 0.45 * lscore, dscore))
        blended.sort(key=lambda t: t[1], reverse=True)
        top_card, top_score, top_dense = blended[0]
        passed = top_score >= MIN_DENSE_CONFIDENCE or lex_ranked[0][1] >= MIN_LEXICAL_CONFIDENCE
    else:
        top_card, top_score = lex_ranked[0]
        passed = top_score >= MIN_LEXICAL_CONFIDENCE

    if not passed:
        return RetrievalHit(
            card=None,
            score=round(float(top_score), 3),
            refused=True,
            spoken_text=refusal_message(lang),
            citation="Official Portal: eshram.gov.in | Helpline: 14434",
            source_url="https://eshram.gov.in/",
            last_verified="2026-11-29",
            verified=False,
        )

    field = _spoken_field(lang)
    spoken = top_card.get(field) or top_card.get("spoken_en", "")
    src = top_card["source_url"]
    lv = top_card["last_verified"]
    verified = bool(top_card.get("verified", False))

    if not verified:
        low = (lang or "en").lower()
        if low.startswith("mr"):
            spoken = f"ही माहिती अद्याप अधिकृत स्रोतावरून पडताळलेली नाही ({lv}). कृपया {src} पहा."
        elif low.startswith("hi"):
            spoken = f"यह जानकारी अभी आधिकारिक रूप से सत्यापित नहीं है ({lv})। कृपया {src} पर देखें।"
        else:
            spoken = f"This detail is unverified as of {lv}. Please confirm directly at {src}."

    return RetrievalHit(
        card=top_card,
        score=round(float(top_score), 3),
        refused=False,
        spoken_text=spoken,
        citation=f"{top_card['scheme']} (as of {lv}, source: {src})",
        source_url=src,
        last_verified=lv,
        verified=verified,
        used_tier2=bool(enable_tier2 and top_card is None),
    )


def rank_cards_topk(
    query: str,
    *,
    scheme: str | None = None,
    top_k: int = 3,
    embedding_backend: str = "routed_lexical",
) -> list[tuple[dict, float]]:
    """Return top-k candidate cards for evaluation scripts (Hit@1 / Hit@3)."""
    all_cards = load_all_cards()
    routed = infer_scheme_route(scheme, query)
    pool = [c for c in all_cards if c["scheme"] == routed] if routed else all_cards
    lex_ranked = _lexical_rank(query, pool, all_cards)
    if embedding_backend in ("local", "local-e5"):
        dense_scores = _EMBEDDER.score_cards(query, all_cards, embedding_backend)
        blended = [
            (c, 0.55 * dense_scores.get(c["id"], 0.0) + 0.45 * lscore) for c, lscore in lex_ranked
        ]
        blended.sort(key=lambda pr: pr[1], reverse=True)
        return blended[:top_k]
    return lex_ranked[:top_k]
