FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_FROZEN=1 \
    UV_NO_SYNC=1 \
    # numba writes its compiled-function cache next to the code otherwise, and
    # the runtime user can't write to /app.
    NUMBA_CACHE_DIR=/tmp/numba-cache

RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 opencg

COPY --from=ghcr.io/astral-sh/uv:0.5.10 /uv /usr/local/bin/uv

WORKDIR /app
# Workspace files; the other services' pyproject files complete the locked workspace.
COPY pyproject.toml uv.lock ./
COPY packages/shared-py /app/packages/shared-py
COPY services/projector /app/services/projector
COPY services/pipeline/pyproject.toml /app/services/pipeline/pyproject.toml
COPY services/ingestion/pyproject.toml /app/services/ingestion/pyproject.toml

RUN uv sync --frozen --no-dev --package opencg-projector

USER opencg
EXPOSE 8000
# Warm-up (numba compile) can take a while: a generous start period.
HEALTHCHECK --interval=10s --timeout=5s --retries=12 --start-period=60s \
  CMD curl -fsS http://127.0.0.1:8000/healthz || exit 1
CMD ["uv", "run", "--package", "opencg-projector", "uvicorn", \
     "opencg_projector.app:app", "--host", "0.0.0.0", "--port", "8000"]
