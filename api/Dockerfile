# API image. Build context = repo root:  docker build -f api/Dockerfile .
# Ships `pipeline/` too because the API imports pipeline.db.models.
# TODO: multi-stage build + distroless runtime once the dependency set settles.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.7.11 /uv /bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

COPY api/pyproject.toml api/uv.lock api/.python-version api/
RUN uv sync --project api --locked --no-dev

COPY pipeline/ pipeline/
COPY api/ api/

RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
