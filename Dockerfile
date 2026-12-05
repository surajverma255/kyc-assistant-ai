# Small, reproducible image. Built by the host (Render) from the repo, so nothing is needed locally.
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1

# OpenCV (used by the OCR engine) needs these two system libraries.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY data ./data
RUN uv sync --frozen --no-dev

# The demo keeps its databases in /tmp: they reset on every restart, which is what we want for
# a public demo (no visitor data is ever kept). Secrets come from the host's environment.
ENV PATH="/app/.venv/bin:$PATH" \
    APP_DB_PATH=/tmp/kyc_app.db \
    CHECKPOINT_DB_PATH=/tmp/checkpoints.db \
    DEMO_MODE=true \
    MALLOC_ARENA_MAX=2 \
    OCR_ISOLATE=1

RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app

EXPOSE 10000
CMD ["sh", "-c", "uvicorn kyc_agent.api.main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1"]
