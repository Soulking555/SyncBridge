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
- 2026-12-19: M3 Inventory Service:
  - Products, stock adjustments and stock history.
  - Stock deduction for an order: all items or none, once per order, and never below zero.
  - First database migrations, Dockerfile and Compose entry, Postman requests, and tests against a real PostgreSQL.
  - Shared paging cursors in `syncbridge-common`.
- 2026-12-19: M4 Order Service:
  - Place, read and list orders, priced by the server, and change their status by fixed rules.
  - One order per `Idempotency-Key`, even for simultaneous requests.
  - `order.created` events saved with the order and published to RabbitMQ, also after an outage.
  - Customer and product lookups cached in Redis for 60 seconds; ordering works without it.
  - Shared event envelope in `syncbridge-common`, Dockerfile and Compose entry, and Postman requests.
- 2026-12-19: M5 Payment Service:
  - Simulated payments decided by test tokens, one per order, and refunds in full. No real money or card fields.
  - Results sent as signed webhooks, retried up to four times, and resumed after a restart.
  - Webhook signing and checking in `syncbridge-common`.
  - Dockerfile and Compose entry, Postman requests, and a new `WEBHOOK_SECRET` setting.

### Changed

- 2026-12-18: Project moved out of OneDrive to `C:\dev\SyncBridge`.
- 2026-12-18: Python 3.14 instead of 3.12, and HTTPX2 instead of HTTPX (ADR-014).
- 2026-12-19: PostgreSQL uses port 5433 instead of 5432 on the host, to avoid a local installation.
- 2026-12-19: Amounts are in Indian rupees instead of US dollars (ADR-016). Order summaries in other currencies are rejected.
- 2026-12-19: The Inventory Service's PostgreSQL connection and migration code moved to `syncbridge-common`, for other services to use.

### Fixed

- 2026-12-19: MongoDB could occasionally fail its very first start, because its temporary setup server still held the port. The real server now uses port 27018 inside its container too.
