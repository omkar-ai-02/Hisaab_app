"""
Hisaab FastAPI — Application Entry Point
"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.config import get_settings
from app.middleware.rate_limit import limiter, rate_limit_exceeded_handler
from app.routers import auth, documents, employers, ledger, reminders, schemes
from app.services.token_service import VoiceSessionGuardError

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":%(message)s}',
)
logger = logging.getLogger("hisaab.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        '"Hisaab API starting up (supabase=%s, docs=%s, database_url_set=%s)"',
        settings.supabase_url,
        settings.enable_docs,
        bool(settings.database_url),
    )
    yield
    logger.info('"Hisaab API shutting down"')


app = FastAPI(
    title="Hisaab API",
    description="Voice-first wage ledger API for India's informal workers",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.enable_docs else None,
    redoc_url=None,
)

# ── Rate limiting ────────────────────────────────────────────────────────────
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)


@app.exception_handler(VoiceSessionGuardError)
async def voice_session_guard_handler(request: Request, exc: VoiceSessionGuardError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "error_code": exc.error_code},
    )


# ── CORS ─────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    allow_headers=["*"],
)


# ── Request timing middleware ────────────────────────────────────────────────
@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    duration_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Process-Time-Ms"] = f"{duration_ms:.1f}"
    return response


# ── Routers ──────────────────────────────────────────────────────────────────
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(ledger.router, prefix="/api/ledger", tags=["ledger"])
app.include_router(employers.router, prefix="/api/employers", tags=["employers"])
app.include_router(reminders.router, prefix="/api/reminders", tags=["reminders"])
app.include_router(documents.router, prefix="/api/documents", tags=["documents"])
app.include_router(schemes.router, prefix="/api/schemes", tags=["schemes"])


# ── Health check ─────────────────────────────────────────────────────────────
@app.get("/health", tags=["meta"])
async def health():
    return {"status": "ok", "service": "hisaab-api"}


# ── Wake endpoint (pre-warms Render free dyno from frontend on app load) ─────
@app.get("/api/wake", tags=["meta"])
async def wake():
    """Lightweight endpoint called by the frontend on app load to warm the dyno."""
    return {"status": "ok"}


# ── Global error handler ─────────────────────────────────────────────────────
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error('"unhandled_error: %s"', str(exc)[:200])
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})
