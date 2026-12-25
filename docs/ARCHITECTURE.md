# SyncBridge Architecture

Status: **approved** (2026-12-18). The foundation (M1) and the Customer (M2), Inventory (M3), Order (M4) and Payment (M5) Services and the main flow of the Integration Engine (M6) are built; see [TASKS.md](../TASKS.md) for progress.

Related: [database](DATABASE_SCHEMA.md) · [API](API_DOCUMENTATION.md) · [decisions](DECISIONS.md) · [testing](TESTING_STRATEGY.md) · [roadmap](../ROADMAP.md)

## 1. Project overview

SyncBridge connects separate e-commerce systems that each own their data and share no database. When an order is placed, a central Integration Engine takes it through payment, stock and customer synchronization. It records every step and shows the result on a monitoring dashboard.

The main engineering problem is **keeping independent systems consistent when any of them can fail, respond late or send the same message twice**. Most of the design below addresses that.

**Goals**

- Process an order end to end across five independent backend services.
- Recover from failures without losing an order or repeating a charge or stock deduction.
- Let an operator see what happened to any order, and retry what failed.
- Run the whole system locally with one Docker Compose command.

**Non-goals**

- Real payments, or handling card data of any kind.
- A customer-facing storefront, shopping cart, shipping, tax or promotions.
- Multiple currencies, multiple warehouses or multiple tenants.
- Kubernetes, cloud deployment or high-availability clusters.

## 2. Functional requirements

| ID | Requirement | Milestone |
|---|---|---|
| FR-1 | Create, read, list and update customers | M2 |
| FR-2 | Manage products and stock, with a history of every stock movement | M3 |
| FR-3 | Deduct stock for an order: all items or none, and never below zero | M3 |
| FR-4 | Accept an order, validate its customer and products, and price it on the server | M4 |
| FR-5 | Store the order and reliably publish an `order.created` event | M4 |
| FR-6 | Simulate payments with predictable outcomes, and report results by signed webhook | M5 |
| FR-7 | Orchestrate payment, stock, order status and customer sync for each order | M6 |
| FR-8 | Record every integration step and attempt | M6 |
| FR-9 | Cancel the order if payment is declined; refund and cancel it if stock is insufficient | M7 |
| FR-10 | Retry temporary failures with increasing delays; set aside messages that keep failing | M7 |
| FR-11 | Recover orders whose payment webhook never arrived | M7 |
| FR-12 | Expose workflow, failure, metric and service health data to signed-in operators | M8 |
| FR-13 | Let an operator retry a failed message | M8 |
| FR-14 | Show all of this on a dashboard, with a form that places demo orders | M9 |

## 3. Non-functional requirements

Targets are for a developer laptop running Docker Compose. They are goals to measure in M10, not results.

| ID | Quality | Requirement |
|---|---|---|
| NFR-1 | Reliability | An accepted order is not lost if a service or RabbitMQ restarts |
| NFR-2 | Correctness | Duplicate requests, events and webhooks have no additional effect |
| NFR-3 | Performance | `POST /orders` p95 under 300 ms at 10 requests per second |
| NFR-4 | Timeliness | An order with immediate payment completes within 5 seconds |
| NFR-5 | Isolation | If Payment, Inventory or the Engine fails after an order is accepted, the order waits and resumes |
| NFR-6 | Observability | One correlation ID follows an order through all logs, events and records |
| NFR-7 | Security | See section 8 |
| NFR-8 | Testability | At least 80% line coverage per service, plus tests of each failure path |
| NFR-9 | Portability | Only Docker and a filled-in `.env` file are needed to run the system |

## 4. System architecture

```mermaid
flowchart LR
    client[Postman / API client]
    ui[Monitoring Dashboard<br/>React + TypeScript]

    subgraph services[Independent systems]
        order[Order Service]
        customer[Customer Service]
        inventory[Inventory Service]
        payment[Payment Service<br/>simulated]
        notification[Notification Service]
        shipping[Shipping Service<br/>simulated]
    end

    subgraph engine[Integration Engine]
        api[Engine API]
        worker[Engine Worker]
    end

    mq{{RabbitMQ}}
    redis[(Redis)]
    mongo1[(MongoDB<br/>orders_db)]
    mongo2[(MongoDB<br/>customers_db)]
    pg1[(PostgreSQL<br/>inventory_db)]
    pg2[(PostgreSQL<br/>payments_db)]
    pg3[(PostgreSQL<br/>integration_db)]
    pg4[(PostgreSQL<br/>notifications_db)]
    pg5[(PostgreSQL<br/>shipping_db)]

    client -->|REST| order
    ui -->|REST, session cookie| api
    api -->|demo orders| order
    order -->|validate customer| customer
    order -->|look up prices| inventory
    order -->|order.created| mq
    mq --> worker
    worker -->|REST| payment
    worker -->|REST| inventory
    worker -->|REST| order
    worker -->|REST| customer
    worker -->|REST| notification
    worker -->|REST| shipping
    shipping -->|shipment.*| mq
    notification -->|look up name and email| customer
    notification -->|SMTP| mail[Mailpit<br/>test inbox]
    payment -->|signed webhook| api
    api -->|payment.*| mq
    worker -->|order.confirmed| mq

    order --- mongo1
    customer --- mongo2
    inventory --- pg1
    payment --- pg2
    api --- pg3
    worker --- pg3
    notification --- pg4
    shipping --- pg5
    order -.cache.- redis
    api -.cache.- redis
```

**Style:** small services in one repository, coordinated by an orchestrated saga. A *saga* is a sequence of local transactions in separate systems where a later failure is handled by undoing earlier steps, because no single transaction can span them all.

**Communication rules**

| Use | For |
|---|---|
| REST | Reads, and commands that need an immediate answer |
| RabbitMQ events | Work that must survive a restart or an unavailable service |
| Webhook | Payment results, as real payment gateways deliver them |

No service ever reads another service's database.

### Planned repository layout

Directories are created in the milestone that needs them.

```text
SyncBridge/
├── services/
│   ├── customer-service/      M2
│   ├── inventory-service/     M3
│   ├── order-service/         M4
│   ├── payment-service/       M5
│   └── integration-engine/    M6  (one codebase; API and worker processes)
├── libs/syncbridge-common/    M1  (technical code only, no business models)
├── dashboard/                 M9
├── tests/                     cross-service integration and end-to-end tests
├── postman/                   collection, extended with each service
├── infra/                     database users and setup
├── scripts/                   developer tools
├── docs/
├── compose.yaml
└── .env.example
```

Inside each service: `api` (routes, with `schemas`) → `service` (business rules, with `models`) → `repository` (data access). Each is one module until it grows enough to need a folder. Business rules do not import FastAPI or a database driver.

## 5. Component responsibilities

| Component | Port | Owns | Does | Does not |
|---|---|---|---|---|
| Order Service | 8001 | Orders | Validates, prices and stores orders; publishes `order.created`; enforces order status rules | Call Payment or change stock |
| Customer Service | 8002 | Customer profiles, per-customer order summaries | Manages customers; receives order summaries | Read orders itself |
| Payment Service | 8003 | Simulated payments, webhook deliveries | Settles payments; sends and retries webhooks; refunds | Know about stock or customers |
| Inventory Service | 8004 | Products, prices, stock, stock history | Deducts stock atomically | Know about payments |
| Notification Service | 8006 | Notifications to send, and whether they were sent | Emails the customer when an order is confirmed or cancelled; retries while the mail server is down (ADR-024) | Store names or email addresses; decide when to send |
| Shipping Service | 8007 | Simulated shipments and their events | Creates one shipment per order; moves it to packed, shipped and delivered on a timer; publishes `shipment.shipped` and `shipment.delivered` (ADR-025) | Know addresses or customers' details; send emails |
| Engine API | 8005 | Webhook inbox, operator sessions | Receives webhooks; serves the dashboard | Run workflow steps |
| Engine Worker | none | Workflow state, activity log, failed messages | Runs steps, retries, compensation and reconciliation | Accept HTTP traffic |
| Dashboard | 5173 | Nothing | Displays Engine data; places demo orders. Its web server passes `/api` on to the Engine (ADR-023) | Call any service except the Engine |

**Infrastructure**

| Component | Role |
|---|---|
| RabbitMQ | Durable event delivery, delayed retries, dead-letter queue |
| Redis | Customer and product lookup cache in Order Service (60 s), dashboard summary cache (5 s), sign-in attempt counters. Losing Redis loses no business data |
| MongoDB | One server with separate databases and users for orders and customers |
| PostgreSQL | One server with separate databases and users for inventory, payments, integration, notifications and shipping |
| Mailpit | Test inbox: receives every email by SMTP and shows it at port 8025. Delivers nothing to real addresses |

## 6. Integration workflow

### 6.1 Successful order

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant O as Order Service
    participant Q as RabbitMQ
    participant W as Engine Worker
    participant P as Payment Service
    participant A as Engine API
    participant I as Inventory Service
    participant U as Customer Service

    C->>O: POST /orders
    O->>U: Validate customer (cached)
    O->>I: Look up products and prices (cached)
    O->>O: Save order + pending event (one atomic write)
    O-->>C: 201, status pending
    O->>Q: order.created
    Q->>W: order.created
    W->>W: Create workflow
    W->>P: POST /payments
    P-->>W: 202 pending
    P->>A: Webhook: payment.succeeded (signed)
    A->>A: Verify and store
    A->>Q: payment.succeeded
    A-->>P: 202
    Q->>W: payment.succeeded
    W->>O: Status: paid
    W->>I: POST /stock-deductions
    I-->>W: Applied
    W->>O: Status: confirmed
    W->>Q: order.confirmed
    Q->>W: order.confirmed
    W->>U: Save order summary
    W->>W: Workflow completed
```

How this maps to the brief:

| Brief | Implementation |
|---|---|
| Store the order | Order Service, before responding |
| Trigger payment simulation | Engine, on `order.created` |
| Publish an order event | `order.created` starts the workflow; `order.confirmed` starts customer sync |
| Update inventory | Engine, after payment succeeds |
| Synchronize customer information | Engine, after the order is confirmed |
| Record the integration activity | Engine, at every step |
| Display the result | Dashboard, by polling the Engine |

`order.created` is published **before** payment, although the brief lists payment first. The event is what triggers payment, so a payment outage cannot block or lose an order.

### 6.2 Events

Exchange: `syncbridge.events` (topic, durable).

| Event | Published by | Queue | Effect |
|---|---|---|---|
| `order.created` | Order Service | `integration.order-created` | Start workflow, request payment |
| `payment.succeeded` | Engine API | `integration.payment-events` | Deduct stock, confirm order |
| `payment.failed` | Engine API | `integration.payment-events` | Cancel order |
| `order.confirmed` | Engine Worker | `integration.customer-sync` | Sync customer, request shipment, email the customer |
| `shipment.shipped` | Shipping Service | `integration.shipping-events` | Email the customer that the order is on its way |
| `shipment.delivered` | Shipping Service | `integration.shipping-events` | Email the customer that it was delivered |

Each queue sends a message that cannot be processed to `integration.dead-letter`.

`order.confirmed` is published as part of the step that confirms the order, so that a restart in between sends it again.

Every event uses the same envelope:

```json
{
  "event_id": "uuid",
  "event_type": "order.created",
  "version": 1,
  "occurred_at": "2026-12-18T10:00:00Z",
  "source": "order-service",
  "correlation_id": "uuid",
  "data": { "order_id": "uuid" }
}
```

### 6.3 Workflow states

```mermaid
stateDiagram-v2
    [*] --> in_progress: order.created
    in_progress --> awaiting_payment: payment requested
    awaiting_payment --> in_progress: payment succeeded
    in_progress --> completed: customer synced
    awaiting_payment --> compensating: payment declined
    in_progress --> compensating: insufficient stock
    compensating --> cancelled: refunded if needed, order cancelled
    in_progress --> failed: retries exhausted
    awaiting_payment --> failed: payment cannot be resolved
    compensating --> failed: retries exhausted
    failed --> in_progress: operator retry
    failed --> compensating: operator retry
    completed --> [*]
    cancelled --> [*]
```

- `cancelled` is a **business** outcome that was handled correctly. No action is needed.
- `failed` is a **technical** outcome that needs an operator.
- State changes are conditional updates (`WHERE status = <expected>`), so a late or duplicate message cannot move a workflow backwards. A payment result may arrive before the worker has recorded `awaiting_payment`; the handler accepts it from `in_progress` too.
- A workflow becomes `failed` in the same transaction that stores its message in `failed_messages`, so it always has a message to retry. The one exception is `payment_unresolved`, below.
- A workflow that fails while it is being undone keeps its first reason, such as `insufficient_stock`.
- An operator retry returns the workflow to the state it failed from: `compensating` if a refund or cancellation had begun, otherwise `in_progress`.

### 6.4 Failure handling

| Failure | Response |
|---|---|
| Order saved but RabbitMQ is down | The pending event stays in the order document; a relay publishes it later |
| Same order submitted twice | `Idempotency-Key` returns the original order |
| Event delivered twice | Completed steps are skipped; downstream calls are idempotent |
| Webhook delivered twice | Unique event ID: acknowledged, with no second effect |
| Webhook stored but not published | The Engine returns an error, so Payment sends it again; unpublished events are then published |
| Webhook never arrives | Every 30 seconds, a job asks Payment about orders that have waited for 2 minutes, and sends the result on as an event. An undecided payment is asked about again |
| Payment does not exist, or was already refunded, and no webhook arrives | Workflow `failed`: `payment_unresolved` |
| Payment declined | Order cancelled: `payment_declined` |
| Insufficient stock after payment | Payment refunded, order cancelled: `insufficient_stock` |
| Timeout, connection error, 429 or 5xx | Retried after 5 s, 30 s and 2 min |
| Any other unexpected 4xx, or an unreadable message | Not retried; goes directly to the dead-letter queue |
| Unexpected error inside the Engine | Not retried; dead-letter queue, and workflow `failed`: `engine_error` |
| The Engine's own database or RabbitMQ is down | The message returns to its queue and does not use up an attempt |
| Retries exhausted | Dead-letter queue → `failed_messages` → workflow `failed` → operator retry |
| Customer sync fails permanently | Workflow `failed`, but the order stays `confirmed` |
| Redis is down | Lookups go directly to the source service; sign-in continues without rate limiting, and a warning is logged |
| Customer or Inventory is down when ordering | Cached data is used if present, otherwise `503` and nothing is stored |

**Delivery guarantee:** messages arrive *at least once*. Combined with idempotent operations, each business effect happens once. SyncBridge does not claim exactly-once delivery.

**Delayed retries in RabbitMQ:** each delay has a fanout exchange and a queue with a message time limit. Expired messages go through the default exchange back to the queue they came from, so a retry reaches only the consumer that failed. Attempt count is carried in a message header. A message has four attempts in total, shared by the steps it causes. The delays are settings (`RETRY_DELAYS_SECONDS`), and each is part of its queue's name, because RabbitMQ cannot change the time limit of an existing queue.

## 7. Observability

- Structured JSON logs with service name, level and correlation ID.
- `X-Correlation-ID` is accepted or generated at the first service and passed through all calls and events.
- `GET /health/live` reports that the process is running; `GET /health/ready` reports that its required dependencies are reachable.
- The Engine's activity log records each attempt: step, outcome, duration and a sanitized error.

## 8. Security requirements

| ID | Requirement |
|---|---|
| SEC-1 | Secrets come only from environment variables. `.env` is ignored by Git; `.env.example` holds placeholders. Services refuse to start if a secret is missing |
| SEC-2 | Every service call requires an API key, except health checks, signed webhooks and operator sessions. Each caller has its own key, compared in constant time |
| SEC-3 | Sensitive operations (payment, refund, stock deduction, order status) accept only the Engine's key |
| SEC-4 | Webhooks are signed with HMAC-SHA256 over timestamp and raw body. Signatures older than 5 minutes are rejected |
| SEC-5 | Operators sign in for a short-lived JWT in an `HttpOnly`, `SameSite=Strict` cookie (`Secure` outside local development). The password is kept only as a salted scrypt hash (ADR-022) |
| SEC-6 | Service API keys never reach the browser |
| SEC-7 | All input is validated by Pydantic; unknown fields are rejected and sizes are limited |
| SEC-8 | Prices and totals are calculated on the server, never accepted from the client |
| SEC-9 | Database queries are parameterized. Each service has its own database user with access only to its own database |
| SEC-10 | Logs, events and the activity log contain IDs, not names, email addresses, credentials or keys |
| SEC-11 | Errors never expose stack traces or connection details |
| SEC-12 | Payment uses fake test tokens. The API has no field for card numbers |
| SEC-13 | Containers run as non-root users. Local ports bind to `127.0.0.1` |
| SEC-14 | CI checks dependencies for known vulnerabilities and the repository for committed secrets |
| SEC-15 | Repeated failed sign-ins are rate limited |

**Known limits:** API keys are simpler but weaker than mutual TLS or OAuth client credentials. Traffic is unencrypted inside the local Docker network. Both are acceptable for a local portfolio system, but not for production.
