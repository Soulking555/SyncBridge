# Roadmap

Milestones are built in order, one at a time. Each ends with a report and needs the owner's approval before the next begins. Current status is in [TASKS.md](TASKS.md).

| # | Milestone | Result |
|---|---|---|
| M0 | Planning | Approved design |
| M1 | Foundation | Infrastructure runs locally; shared code and checks work |
| M2 | Customer Service | Customers can be managed |
| M3 | Inventory Service | Stock is tracked and deducted safely |
| M4 | Order Service | Orders are stored and events published reliably |
| M5 | Payment Service | Payments are simulated and reported by webhook |
| M6 | Integration Engine: main flow | A successful order completes end to end |
| M7 | Integration Engine: failure handling | Failed orders recover or are undone |
| M8 | Monitoring API | Operators can inspect and retry |
| M9 | Dashboard | Activity is visible in the browser |
| M10 | Hardening and release | Measured, documented and ready to show |

Services come before the Engine because it needs real systems to connect. Customer and Inventory come before Order because Order looks up data from both.

Every milestone from M2 to M8 also includes its unit and integration tests, a Dockerfile and Compose entry for any new service, additions to the Postman collection, and updated documentation.

## M0: Planning

Requirements, architecture, data and API design, and this roadmap.

**Done when:** the owner approves the design and answers the questions needed for M1.

## M1: Foundation

- Git repository, `.gitignore`, `.env.example`
- Python workspace with Ruff and Pytest
- Docker Compose with MongoDB, PostgreSQL, RabbitMQ and Redis, including health checks and per-service database users
- `syncbridge-common`: settings, JSON logging with correlation IDs, error format, API key check, health endpoints
- CI workflow for linting, tests, dependency audit and secret scan

No business service is built in this milestone.

**Done when:** one command starts all four infrastructure services and they report healthy; each database user can access only its own database; shared library tests and linting pass; a missing secret stops startup with a clear error.

## M2: Customer Service

- Customer create, read, list and update
- Order summary endpoints used later by the Engine

**Done when:** endpoints work in Postman; duplicate emails are rejected; repeating a sync changes nothing.

## M3: Inventory Service

- Products, stock adjustments and stock history
- Atomic, idempotent stock deduction
- First Alembic migrations

**Done when:** simultaneous orders cannot oversell; partial deductions never occur; stock always equals the sum of its movements.

## M4: Order Service

- Order creation with validation, server-side pricing and idempotency
- Order status rules
- Redis lookup cache
- Event envelope and relay to RabbitMQ

**Done when:** a repeated request creates one order; an order placed while RabbitMQ is down is published after it returns; ordering works without Redis.

## M5: Payment Service

- Simulated payments with test tokens, and refunds
- Signed webhooks with retries, tested against a stand-in receiver

**Done when:** each test token behaves as documented; webhooks are retried until accepted; refunds are idempotent.

## M6: Integration Engine, main flow

- Webhook receiver
- Worker that takes an order through payment, stock, confirmation and customer sync
- Workflow state and activity log
- Basic dead-letter queue, so no failed message is lost before M7

**Done when:** an order placed in Postman completes; sending every event twice has no extra effect; a worker restart mid-order does not lose it.

Until M7, declined or out-of-stock orders stop and are recorded, but are not cancelled or refunded.

## M7: Integration Engine, failure handling

- Cancellation and refund
- Delayed retries
- Failed message records
- Reconciliation of missing webhooks

**Done when:** every M7 scenario in the [testing strategy](docs/TESTING_STRATEGY.md) passes.

## M8: Monitoring API

- Operator sign-in
- Workflow, summary, failure and service health endpoints
- Retry of failed messages
- Demo order endpoint

**Done when:** all endpoints except sign-in reject requests without a session; a failed order can be repaired and completed through the API.

## M9: Dashboard

- Sign-in, overview, workflow list and detail, failed messages, service health, demo order form
- Loading, empty and error states; keyboard accessible

**Done when:** an order placed from the dashboard can be followed to completion, and a failed one retried, in the browser.

## M10: Hardening and release

- End-to-end test suite
- Performance measured against the targets
- Security review against the requirements
- Seed data, demo script, screenshots and final documentation

**Done when:** a fresh clone runs by following only the README; measured results are published, including any missed targets.

## M11: Notification Service

Added on the owner's request after M10. A prototype: emails go to a test inbox, never to real addresses.

- A Notification Service that emails the customer when an order is confirmed or cancelled, and says whether the payment was refunded
- The Engine asks for each email as the last step of an order, so retries, failed messages and operator retry work as for every other step
- One email per order and kind, however often it is asked for; retries while the mail server is down
- Mailpit, a test inbox in Docker, shows every email at <http://localhost:8025>
- A real email provider is a matter of settings (SMTP), not code

**Done when:** a confirmed and a cancelled order each produce one email in the test inbox, and an email is sent once the mail server is back.

## M12: Shipping Service (simulated)

Added on the owner's request after M11. A simulation in the style of the Payment Service: no courier is involved.

- A Shipping Service that creates one shipment per confirmed order, with a tracking number
- The parcel moves on a timer: packed, shipped, delivered (3, 5 and 10 seconds by default)
- `shipment.shipped` and `shipment.delivered` events go to the Engine through RabbitMQ, saved with each change so none is lost
- The Engine asks for an email at each of those events: "on its way" with the tracking number, and "delivered"
- The order page on the dashboard shows where the parcel is, behind the operator sign-in

**Done when:** an order placed on the dashboard is delivered, the customer gets the confirmed, shipped and delivered emails, and the dashboard shows the tracking number.

## Possible later work

Not planned: stock reservation, live updates, OpenTelemetry tracing, cloud deployment.
