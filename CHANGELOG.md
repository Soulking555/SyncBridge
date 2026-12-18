# Changelog

Notable changes to SyncBridge. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- 2026-12-18: Planning documents covering requirements, architecture, database and API design, decisions, testing strategy, roadmap and task tracking. No application code.
- 2026-12-18: M1 foundation:
  - Docker Compose with PostgreSQL, MongoDB, RabbitMQ and Redis, and a separate database user for each service.
  - `syncbridge-common`: checked settings, JSON logs, correlation IDs, standard errors, API key checks and health endpoints.
  - `.env` generator, lint, tests and a CI workflow (not yet run on GitHub).

### Changed

- 2026-12-18: Project moved out of OneDrive to `C:\dev\SyncBridge`.
- 2026-12-18: Python 3.14 instead of 3.12, and HTTPX2 instead of HTTPX (ADR-014).
