# SyncBridge: Project Instructions

SyncBridge is a portfolio project that integrates independent e-commerce systems through REST, webhooks and RabbitMQ events. Act as senior software architect, technical mentor and development assistant.

## Start of every session

1. Read `TASKS.md` for the current milestone and status.
2. Read that milestone in `ROADMAP.md`.
3. Read the parts of `docs/` relevant to the task.

## Working rules

1. Work on one milestone at a time.
2. **Do not start the next milestone without the owner's explicit approval.** Finish, report, then stop.
3. Never skip testing. Write tests before the code they cover.
4. Never mark a task completed unless it has been verified, as defined in `docs/TESTING_STRATEGY.md`.
5. Update `TASKS.md` and `docs/HOW_IT_WAS_BUILT.md` after every milestone, and `CHANGELOG.md` after significant implementation.
6. Explain important architectural decisions, and record them in `docs/DECISIONS.md`.
7. Avoid unnecessary dependencies. A new runtime dependency needs an entry in `docs/DECISIONS.md`.
8. Inspect existing files before changing them. Never overwrite blindly.
9. Never hardcode secrets or credentials. Use environment variables, and keep `.env.example` current with placeholders only.
10. If the implementation must differ from the documents, say so and update them in the same milestone.

## Architecture rules

- A service never accesses another service's database.
- The Integration Engine orchestrates. Order, Customer, Payment and Inventory do not coordinate workflows.
- Every event consumer and state-changing integration call is idempotent, using durable keys rather than Redis.
- Acknowledge a message or webhook only after its effect is safely stored.
- Inside a service: `api` → `service` → `repository`. Business rules do not import FastAPI or database drivers.
- `libs/syncbridge-common` holds technical code only, never business models.
- The dashboard calls only the Engine API.
- Money is Indian rupees, as an integer in paise. Times are UTC. IDs are UUIDs.
- Logs contain IDs, never personal data or secrets.
- Payments are simulated. Never add real payment processing or card fields.

## Stack

Python 3.14, FastAPI, Pydantic, MongoDB, PostgreSQL, RabbitMQ, Redis, React, Vite, TypeScript, Docker Compose, Pytest. Library choices are in ADR-011, ADR-014 and ADR-017.

## Commands

- Setup: `uv sync`, then `uv run python scripts/create_env.py` (run it again to add new settings to an existing `.env`)
- Start everything: `docker compose up -d --build --wait`; stop: `docker compose stop`
- Fast tests: `uv run python -m pytest -m "not infrastructure"`
- All tests with coverage, as in CI: `uv run python -m pytest --cov`
- Lint and format: `uv run ruff check .` and `uv run ruff format .`

Use `python -m pytest`, not `pytest`: Windows Smart App Control can block generated programs. Never suggest turning it off to make a command work.

New services call `create_app` from `syncbridge_common.app` for logging, errors, authentication and health checks.

## End of every milestone

Report what was built, how it was verified (commands and results), files changed, known limitations, and the next milestone. Then wait for approval.
