# SyncBridge

**Intelligent E-Commerce System Integration Platform**

SyncBridge connects independent order, customer, payment and inventory systems. When an order is placed, a central Integration Engine takes it through payment, stock and customer synchronization, recovers from failures, and shows each step on a monitoring dashboard.

> **Status: all 10 planned milestones built, plus M11 (Notification Service) and M12 (simulated Shipping Service).** All five services work together: an order placed in Postman is paid, taken from stock, confirmed and added to the customer's totals. A declined or out-of-stock order is refunded and cancelled, temporary failures are retried, and lost payment results are recovered. A signed-in operator can follow every order, retry what failed and place demo orders on the dashboard at <http://localhost:5173>. See [TASKS.md](TASKS.md).

![The dashboard after an order was placed](docs/images/demo-order.jpg)

**Measured:** placing an order answers in 14 ms for 95% of requests at 10 per second (target 300 ms), and an order completes in 2.1 s (target 5 s). See [performance results](docs/PERFORMANCE.md).

## What it is designed to demonstrate

- Coordinating one business process across services that share no database
- Reliable events, even when the message broker is down
- Safe handling of duplicate requests, messages and webhooks
- Refunds and cancellations when a later step fails
- Retries, dead-letter handling and operator recovery
- Signed webhooks, with reconciliation when one goes missing

## Architecture

```mermaid
flowchart LR
    C[Client] --> O[Order Service]
    O -->|event| Q{{RabbitMQ}}
    Q --> E[Integration Engine]
    E --> P[Payment Service]
    P -->|webhook| E
    E --> I[Inventory Service]
    E --> U[Customer Service]
    E --> O
    D[Dashboard] --> E
```

| Component | Technology |
|---|---|
| Order and Customer Services | FastAPI, MongoDB |
| Inventory and Payment Services | FastAPI, PostgreSQL |
| Integration Engine | FastAPI, RabbitMQ worker, PostgreSQL |
| Dashboard | React, Vite, TypeScript |
| Cache | Redis |
| Local environment | Docker Compose |

Payments are simulated. The system never handles real money or card data. Prices are in Indian rupees, stored as whole paise.

## Getting started

You need Docker, [uv](https://docs.astral.sh/uv/) and Python 3.14. Node.js 24 is needed only to work on the dashboard outside Docker.

```powershell
uv sync
uv run python scripts/create_env.py
docker compose up -d --build --wait
```

The second command creates `.env` with random passwords. Running it again after an update adds only the new settings. The third starts the databases, RabbitMQ, Redis and the services built so far. Their API pages are at <http://localhost:8001/docs> (orders), <http://localhost:8003/docs> (payments), <http://localhost:8002/docs> (customers), <http://localhost:8004/docs> (inventory), <http://localhost:8005/docs> (Integration Engine), <http://localhost:8006/docs> (notifications) and <http://localhost:8007/docs> (shipping).

The dashboard is at <http://localhost:5173>. Sign in as `operator` with `OPERATOR_PASSWORD` from `.env`. To add demo customers and products, run:

```powershell
uv run python scripts/seed_demo.py
```

Then follow the [demo script](docs/DEMO.md).

Customers are emailed when their order is confirmed or cancelled, and when the simulated parcel is shipped and delivered. The emails go to a test inbox, Mailpit, at <http://localhost:8025>; nothing is sent to real addresses.

PostgreSQL uses port 5433 and MongoDB 27018, so that they do not clash with local installations. If another port is in use, change it in `.env`.

| Command | Purpose |
|---|---|
| `docker compose ps` | Show status |
| `docker compose stop` | Stop, keeping data |
| `uv run python -m pytest -m "not infrastructure"` | Fast tests |
| `uv run python -m pytest --cov` | All tests with coverage; containers run in a separate temporary stack |
| `uv run ruff check .` | Lint |
| `uv run ruff format .` | Format |
| `npm ci`, then `npm test` in `dashboard/` | Dashboard tests |
| `uv run python scripts/measure_performance.py` | Measure the speed targets on the running stack |
| `npm run dev` in `dashboard/` | Dashboard with live reload at <http://localhost:5173>, using the Engine on port 8005. Stop the `dashboard` container first, which uses the same port |

To try the API in Postman, import `postman/syncbridge.postman_collection.json` and copy the two API keys and the operator password it names from `.env`.

Passwords are applied when a database is first created. Changing one in `.env` later does not change it in an existing database.

## Documentation

| Document | Contents |
|---|---|
| [How it was built](docs/HOW_IT_WAS_BUILT.md) | Every step so far, in simple terms |
| [Architecture](docs/ARCHITECTURE.md) | Requirements, components, workflow, failure handling, security |
| [Decisions](docs/DECISIONS.md) | Technical choices and open questions |
| [Database schema](docs/DATABASE_SCHEMA.md) | Collections, tables and constraints |
| [API](docs/API_DOCUMENTATION.md) | Endpoints, errors and webhook format |
| [Testing strategy](docs/TESTING_STRATEGY.md) | Test levels and required scenarios |
| [Demo script](docs/DEMO.md) | A 5-minute walk through the dashboard |
| [Performance](docs/PERFORMANCE.md) | Measured speed against the targets |
| [Security review](docs/SECURITY_REVIEW.md) | Each security rule and its evidence |
| [Roadmap](ROADMAP.md) | Milestones |
| [Tasks](TASKS.md) | Current progress |
| [Changelog](CHANGELOG.md) | Implementation history |
