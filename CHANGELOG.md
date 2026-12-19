# Changelog

Notable changes to SyncBridge. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- 2026-12-18: Planning documents covering requirements, architecture, database and API design, decisions, testing strategy, roadmap and task tracking. No application code.
- 2026-12-18: M1 foundation:
  - Docker Compose with PostgreSQL, MongoDB, RabbitMQ and Redis, and a separate database user for each service.
  - `syncbridge-common`: checked settings, JSON logs, correlation IDs, standard errors, API key checks and health endpoints.
  - `.env` generator, lint, tests and a CI workflow.
- 2026-12-19: M2 Customer Service:
  - Create, read, list and update customers; save order summaries and total them.
  - Dockerfile and Compose entry, Postman collection, and tests against a real MongoDB.
  - `create_env.py` adds new settings to an existing `.env` without changing the rest.
  - `docs/HOW_IT_WAS_BUILT.md`, a guide to the project in simple terms.

### Changed

- 2026-12-18: Project moved out of OneDrive to `C:\dev\SyncBridge`.
- 2026-12-18: Python 3.14 instead of 3.12, and HTTPX2 instead of HTTPX (ADR-014).
- 2026-12-19: PostgreSQL uses port 5433 instead of 5432 on the host, to avoid a local installation.
