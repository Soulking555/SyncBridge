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
- 2026-12-22: M6 Integration Engine, main flow:
  - An order now goes through payment, stock, confirmation and customer sync without help.
  - Webhook receiver on port 8005: checks the signature, stores each payment result once and passes it on.
  - Worker that records every step and attempt, and continues after a restart or a RabbitMQ outage.
  - Dead-letter queue that keeps every message that could not be processed.
  - Tests that run every real service together, two containers in Compose, and Postman requests for a whole order.
- 2026-12-22: M7 Integration Engine, failure handling:
  - A declined order is cancelled. An order without enough stock is refunded once and cancelled.
  - Calls that fail for a while are tried again after 5 seconds, 30 seconds and 2 minutes.
  - Messages that keep failing are recorded in the new `failed_messages` table, and their order is marked `failed`.
  - Payment results whose webhook never arrived are found by asking the Payment Service.
  - Optional settings for these delays, and Postman requests for orders that fail.
- 2026-12-23: M8 Monitoring API, in the Integration Engine:
  - Operator sign-in with a 60-minute cookie, and a limit on failed attempts.
  - Lists of workflows and failed messages, each workflow's steps and activity, a summary, and the health of every part.
  - Retry of a failed message, which resumes its order. Orders that need a person are marked `needs_manual_review`.
  - Demo endpoints that list choices and place an order through the Order Service.
  - New settings `OPERATOR_PASSWORD` and `SESSION_SECRET`; run `uv run python scripts/create_env.py` to add them to `.env`.
- 2026-12-23: M12 Shipping Service (simulated):
  - A confirmed order gets a shipment with a tracking number. The parcel is packed, shipped and delivered on a timer (3, 5 and 10 seconds by default).
  - `shipment.shipped` and `shipment.delivered` events go to the Engine through RabbitMQ; the customer is emailed at each one.
  - The order page on the dashboard shows the shipment, behind the operator sign-in.
  - New settings `SHIPPING_DB_PASSWORD` and `SHIPPING_SERVICE_HOST_PORT`; run `uv run python scripts/create_env.py` to add them to `.env` (ADR-025).
- 2026-12-23: M11 Notification Service:
  - Customers are emailed when an order is confirmed or cancelled, and told if the payment was refunded. One email per order and kind; retried while the mail server is down.
  - The Engine asks for the email as the last step of each order (`customer_notified`).
  - Mailpit test inbox at <http://localhost:8025>. A real provider is a matter of `SMTP_*` settings (ADR-024).
  - New settings `NOTIFICATIONS_DB_PASSWORD` and `NOTIFICATION_SERVICE_API_KEY`; run `uv run python scripts/create_env.py` to add them to `.env`.
  - Fixed: the dashboard answered 502 after the Engine container was rebuilt, until the dashboard was restarted.
- 2026-12-23: M10 Hardening and release:
  - End-to-end tests through the dashboard's address: an order completes within 5 seconds, a failed one is retried, and every program runs without administrator rights.
  - `scripts/seed_demo.py` adds demo customers and products; `scripts/measure_performance.py` measures the speed targets.
  - Results in `docs/PERFORMANCE.md` (both targets met), `docs/SECURITY_REVIEW.md` (all 15 rules met) and a demo script with screenshots in `docs/DEMO.md`.
- 2026-12-23: M9 Dashboard at <http://localhost:5173>:
  - Sign-in, overview, orders with their steps and activity, failed messages with retry, service health and a demo order form.
  - Loading, empty and error states on every page; usable with the keyboard.
  - A new `dashboard` container, its tests in CI, and the optional setting `DASHBOARD_HOST_PORT`.

### Changed

- 2026-12-18: Project moved out of OneDrive to `C:\dev\SyncBridge`.
- 2026-12-18: Python 3.14 instead of 3.12, and HTTPX2 instead of HTTPX (ADR-014).
- 2026-12-19: PostgreSQL uses port 5433 instead of 5432 on the host, to avoid a local installation.
- 2026-12-19: Amounts are in Indian rupees instead of US dollars (ADR-016). Order summaries in other currencies are rejected.
- 2026-12-19: The Inventory Service's PostgreSQL connection and migration code moved to `syncbridge-common`, for other services to use.
- 2026-12-22: The Order Service's RabbitMQ sender moved to `syncbridge-common`, because the Engine needs it too.
- 2026-12-22: The Postman order that is cancelled by hand uses `tok_declined`, because the Engine now completes a paid one within seconds.

### Fixed

- 2026-12-19: MongoDB could occasionally fail its very first start, because its temporary setup server still held the port. The real server now uses port 27018 inside its container too.
- 2026-12-22: After RabbitMQ restarted, the first event sent on an old connection failed. The sender now notices that the connection no longer works and opens a new one.
