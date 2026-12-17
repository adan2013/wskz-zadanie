FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base
WORKDIR /router
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/router/.venv/bin:$PATH"

FROM base AS dependencies
RUN pip install --no-cache-dir uv==0.6.13
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

FROM dependencies AS test
RUN uv sync --frozen
COPY app app
COPY tests tests
COPY docs docs
CMD ["sh", "-c", "ruff check app tests && ruff format --check app tests && python -m pytest -q"]

FROM base AS runtime
COPY --from=dependencies /router/.venv .venv
COPY app app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
