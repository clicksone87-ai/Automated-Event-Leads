# Pipeline image. Build context = repo root:  docker build -f pipeline/Dockerfile .
# Default command runs migrations + a mock run; override CMD for real collectors.
# TODO: add a `browser` stage with `playwright install --with-deps chromium` for the fallback.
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

# Dependencies first for layer caching.
COPY pipeline/pyproject.toml pipeline/uv.lock pipeline/.python-version pipeline/
RUN uv sync --project pipeline --locked --no-dev

COPY pipeline/ pipeline/

RUN useradd --create-home --uid 10001 app
USER app

CMD ["sh", "-c", "alembic -c pipeline/alembic.ini upgrade head && python -m pipeline.run --mock"]
