"""Structured JSON logging middleware."""

from __future__ import annotations

import json
import logging
import re
import time

logger = logging.getLogger("hisaab.access")

# PII patterns to redact from logs
_PII_PATTERNS = [
    (re.compile(r'"supabase_jwt"\s*:\s*"[^"]{20,}"'), '"supabase_jwt":"[REDACTED]"'),
    (re.compile(r'Bearer\s+[A-Za-z0-9._\-]{20,}'), 'Bearer [REDACTED]'),
    (re.compile(r'"phone"\s*:\s*"[^"]+"'), '"phone":"[REDACTED]"'),
]


def redact_pii(text: str) -> str:
    for pattern, replacement in _PII_PATTERNS:
        text = pattern.sub(replacement, text)
    return text
