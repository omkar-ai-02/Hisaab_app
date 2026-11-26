"""Rate limiting middleware using slowapi with per-user keying and localized error codes."""

from __future__ import annotations

import hashlib

import jwt
from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address


def user_or_ip_key(request: Request) -> str:
    """
    Bucket rate limits per authenticated user when a Bearer JWT is supplied,
    falling back to client IP when unauthenticated or malformed.
    Never logs or returns raw tokens.
    """
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        token = auth.removeprefix("Bearer ").strip()
        if token:
            try:
                payload = jwt.decode(token, options={"verify_signature": False})
                sub = payload.get("sub")
                if sub:
                    return f"user:{sub}"
            except Exception:
                pass
            digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
            return f"tok:{digest}"
    return f"ip:{get_remote_address(request)}"


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Return a structured error_code='RATE_LIMITED' JSON response."""
    return JSONResponse(
        status_code=429,
        content={
            "detail": "Too many token requests. Please wait a moment and try again.",
            "error_code": "RATE_LIMITED",
        },
    )


limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])
