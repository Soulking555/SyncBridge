# Build from the repository root, because the service uses the shared library.
FROM python:3.14-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.10.7 /uv /bin/
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY libs libs
COPY services services
RUN uv sync --locked --no-dev --no-editable --package notification-service

FROM python:3.14-slim
RUN useradd --system --no-create-home app
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER app
CMD ["python", "-m", "notification_service"]
