FROM python:3.11-slim AS builder

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY sre-agent-engine/requirements.txt ./requirements.txt
RUN python -m pip install --upgrade pip && \
    python -m pip install --target=/app/.deps -r requirements.txt

FROM python:3.11-slim AS runtime

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/app/.deps/bin:$PATH \
    PYTHONPATH=/app/.deps:$PYTHONPATH

RUN groupadd -r appuser && useradd -r -g appuser appuser

COPY --from=builder /app/.deps ./.deps
COPY sre-agent-engine/app ./app
COPY mcp/common ./mcp/common

USER appuser

EXPOSE 8003

HEALTHCHECK --interval=10s --timeout=5s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8003/healthz', timeout=3)" || exit 1

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8003"]
