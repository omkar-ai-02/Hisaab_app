# ════════════════════════════════════════════════════════════════════════════
# Hisaab Agent — Dockerfile (multi-stage, context: services/agent)
# Compatible with `lk agent create`, `lk agent deploy`, and `docker compose`.
# ════════════════════════════════════════════════════════════════════════════

FROM python:3.13-slim AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ── Runtime ──────────────────────────────────────────────────────────────────
FROM python:3.13-slim AS runtime

WORKDIR /app

# libgomp needed by ONNX runtime (Silero VAD, fastembed)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /install /usr/local
COPY agent ./agent

RUN useradd -m -u 1001 hisaab && chown -R hisaab /app
USER hisaab

# fastembed cache volume mount point
RUN mkdir -p /home/hisaab/.cache/fastembed

ENV PYTHONUNBUFFERED=1

# Production worker entrypoint for LiveKit Cloud (`lk agent create` / `deploy`)
CMD ["python", "-m", "agent.worker", "start"]
