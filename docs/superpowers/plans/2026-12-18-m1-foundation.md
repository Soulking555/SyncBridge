# M1 Foundation Implementation Plan

> **For agentic workers:** use superpowers:executing-plans to implement this plan task by task.

**Goal:** Local infrastructure, a tested shared library and automated checks, with no business service.

**Architecture:** A uv workspace holds the shared library. Docker Compose runs MongoDB, PostgreSQL, RabbitMQ and Redis. Services added later call `create_app` to get logging, errors, authentication and health checks.

**Tech stack:** Python 3.14, uv, FastAPI, pydantic-settings, Pytest, Ruff, Docker Compose, GitHub Actions.

**Spec:** [ROADMAP.md](../../../ROADMAP.md) (M1), [ARCHITECTURE.md](../../ARCHITECTURE.md) sections 7 and 8, [API_DOCUMENTATION.md](../../API_DOCUMENTATION.md) common rules.

## Global constraints

- No business service or business model.
- No secret in any tracked file. Placeholders start with `change-me` and are rejected at startup.
- Host ports bind to `127.0.0.1` and are configurable. MongoDB defaults to 27018.
- Logs never include exception messages or request bodies, which can carry personal data.

## Review focus

1. An incoming correlation ID that is not a UUID is replaced, not logged.
2. An unexpected exception returns the standard error with its correlation ID and no internal detail.
3. A non-ASCII API key returns 401 rather than crashing.
4. A dependency that hangs makes readiness fail within the timeout.
5. Running the `.env` generator twice does not overwrite existing secrets.

## Task 1: Workspace and infrastructure

**Files:** `pyproject.toml`, `.python-version`, `.gitignore`, `.gitattributes`, `.env.example`, `scripts/create_env.py`, `compose.yaml`, `infra/postgres/init.sh`, `infra/mongo/init.js`, `tests/test_create_env.py`, `tests/infrastructure/test_infrastructure.py`

**Produces:** `create_env(example: Path, target: Path) -> None`, raising `FileExistsError` if the target exists.

- [x] Write tests: generated file has no placeholder; secrets differ; existing file is preserved
- [x] Write infrastructure tests, using a separate Compose project: all four healthy; each user reads its own database and is refused every other; a missing secret stops Compose and is named
- [x] Run them and see them fail, implement, and run again

## Task 2: Shared library

**Files:** `libs/syncbridge-common/src/syncbridge_common/` with `settings.py`, `context.py`, `middleware.py`, `logging.py`, `errors.py`, `auth.py`, `health.py`, `app.py`; tests in `libs/syncbridge-common/tests/`

**Produces:**

- `ServiceSettings(service_name: str, log_level: str = "INFO", api_keys: dict[str, SecretStr])`
- `load_settings(cls: type[T]) -> T`, raising `ConfigurationError` that names variables but never values
- `get_correlation_id() -> str | None`, `RequestContextMiddleware`
- `configure_logging(service_name: str, level: str) -> None`
- `AppError(status_code: int, code: str, message: str, details: list[dict] | None = None)`
- `require_caller(*allowed: str)`, a FastAPI dependency returning the caller name; no arguments means any known caller
- `create_app(settings: ServiceSettings, *, readiness_checks: Mapping[str, Callable[[], Awaitable[None]]] | None = None, readiness_timeout: float = 2.0) -> FastAPI`

- [x] Write tests for the behaviour above and each Review Focus line
- [x] Run them and see them fail, implement, and run again

## Task 3: CI and documentation

**Files:** `.github/workflows/ci.yml`, plus `README.md`, `CLAUDE.md`, `TASKS.md`, `CHANGELOG.md`, `docs/`

- [x] CI: lint, format check, tests with 80% coverage, infrastructure tests, dependency audit, secret scan
- [x] Run each CI command locally
- [x] Document only commands that were run successfully
