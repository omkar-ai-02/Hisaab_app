# ════════════════════════════════════════════════════════════════════════════
# Hisaab API — Dockerfile (multi-stage)
# ════════════════════════════════════════════════════════════════════════════

# ── Stage 1: builder ─────────────────────────────────────────────────────────
FROM python:3.13-slim AS builder

WORKDIR /build

# System deps for fpdf2 / uharfbuzz / psycopg2
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libpq-dev libffi-dev curl \
    && rm -rf /var/lib/apt/lists/*

COPY services/api/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ── Stage 2: runtime ─────────────────────────────────────────────────────────
FROM python:3.13-slim AS runtime

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 curl \
    && rm -rf /var/lib/apt/lists/*

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy application code
COPY services/api/app ./app
COPY packages/shared ./packages/shared
COPY services/agent/agent/rag ./packages/shared/rag
COPY fonts ./fonts
COPY kb ./kb

# Non-root user for security
RUN useradd -m -u 1001 hisaab && chown -R hisaab /app
USER hisaab

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD curl -f http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
