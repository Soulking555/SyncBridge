# Technical Decisions

Each entry records what was chosen, why, and what it costs. Statuses: **Proposed** (awaiting approval), **Accepted**, **Superseded**. Accepted entries are not rewritten; a new entry replaces them.

ADR-001 to ADR-013 were **Accepted** on 2026-12-18. Later entries state their own status.

## Questions from planning

Q1 was answered on 2026-12-18: the project moved to `C:\dev\SyncBridge`. On 2026-12-19 the owner chose Indian rupees for Q4 and started M3 with payment first (Q2). Q3 was approved with the recommended option and built in M5.

| # | Question | Recommended | Alternative | Needed by |
|---|---|---|---|---|
| Q1 | Where should the project live? It was inside OneDrive, which would sync `.git`, `.venv` and `node_modules` and can lock files during installs and commits | Move to a folder outside OneDrive, such as `C:\dev\SyncBridge`, and back up through GitHub | Stay, and accept possible sync problems | M1 |
| Q2 | Take payment before or after securing stock? | Payment first, as in the brief. Simpler, but a customer can be charged and then refunded | Reserve stock, pay, then commit or release. Closer to real shops, but adds reservations and expiry | M3 |
| Q3 | Where do payment and integration records live? The brief assigns databases only to customers, orders and inventory | PostgreSQL, in their own databases (ADR-004) | MongoDB | M5 |
| Q4 | Which currency should prices use? **Answer: INR** (ADR-016) | USD | Any other single currency | M3 |

## ADR-001: Independent services in one repository

**Decision:** five FastAPI services with separate databases, in a single Git repository.

**Why:** the project is about integrating independent systems, so they must actually be independent. One repository keeps setup, review and cross-service changes simple.

**Rejected:** a modular monolith is simpler and is often the better choice for a small product, but it would leave nothing to integrate. Separate repositories add overhead with no benefit for one developer.

**Cost:** more containers, more configuration, and failures between services that must be handled.

## ADR-002: Orchestration by a central engine

**Decision:** the Integration Engine directs each workflow step. Services do not react to each other's events.

**Why:** the brief calls for a central engine. One place holds the state of every order, which makes monitoring, retries and compensation straightforward.

**Rejected:** choreography, where services respond to each other's events. It has looser coupling, but no component knows the overall state of an order.

**Cost:** the Engine knows every service's API, and orders wait while it is down. Durable queues mean they resume afterwards.

## ADR-003: Store outgoing order events inside the order document

**Decision:** Order Service saves the order and its unpublished event in one MongoDB document. A background relay publishes the event and marks it as sent.

**Why:** saving an order and then publishing can fail between the two, leaving an order nobody processes. MongoDB writes to a single document are atomic, so both are saved or neither is. This is the *transactional outbox* pattern.

**Rejected:** a separate outbox collection, which needs multi-document transactions and therefore a MongoDB replica set.

**Cost:** an event can be published twice, so consumers must be idempotent.

## ADR-004: PostgreSQL for payments and integration records

**Decision:** Payment Service and the Engine use PostgreSQL, in databases separate from inventory.

**Why:** both depend on unique constraints, conditional updates and relational queries. PostgreSQL is already in the stack.

**Cost:** extends the brief. See Q3.

## ADR-005: At-least-once delivery with idempotent operations

**Decision:** accept duplicate messages, and make repeated operations harmless through durable unique keys.

| Operation | Key |
|---|---|
| Create order | Client's `Idempotency-Key` |
| Create payment | Order ID |
| Refund | Payment ID |
| Deduct stock | Order ID |
| Receive webhook | Event ID |
| Sync customer | Customer ID + order ID |

**Why:** exactly-once delivery between independent systems is not practical. These keys are stored in the databases, not in Redis, because losing them could repeat a charge.

## ADR-006: Payment results arrive by webhook

**Decision:** creating a payment returns `202 pending`. The result arrives later as a signed webhook. A reconciliation job checks for payments whose webhook never arrived.

**Why:** this is how real gateways behave, and webhooks are a required integration style. Any webhook can be lost, so relying on them alone would leave orders stuck.

**Cost:** more states and timing cases to test.

## ADR-007: Delayed retries with RabbitMQ queues

**Decision:** use time-limited queues for retry delays and a dead-letter queue for exhausted messages.

**Why:** delays survive restarts and need no extra software.

**Rejected:** sleeping in the worker blocks other messages. The RabbitMQ delayed-message plugin needs a custom image. Celery is a task queue rather than an event integration layer, and would hide the mechanics this project is meant to demonstrate.

## ADR-008: The dashboard talks only to the Engine

**Decision:** the browser calls one API. The Engine forwards demo orders to Order Service.

**Why:** service keys stay out of the browser, and only one service needs operator sign-in.

**Cost:** the Engine has a small demo endpoint outside its core purpose.

## ADR-009: The dashboard polls for updates

**Decision:** refresh every few seconds.

**Why:** simple and robust, and fast enough for monitoring.

**Rejected for now:** WebSockets and server-sent events, which add connection handling without a clear need.

## ADR-010: Redis holds no critical data

**Decision:** use Redis for short-lived caches and sign-in attempt counters only.

**Why:** the system stays correct if Redis is empty or unavailable.

**Cost:** a price may be up to 60 seconds old when an order is placed. The price used is stored on the order.

## ADR-011: Libraries

| Need | Choice | Reason |
|---|---|---|
| Python version | 3.12 (changed by ADR-014) | Broad library support; already installed |
| Package management | uv workspace | One lockfile for all services |
| MongoDB | PyMongo async API | Official driver; Motor is deprecated in its favour |
| PostgreSQL | SQLAlchemy 2 (async), asyncpg, Alembic | Standard, with versioned migrations |
| RabbitMQ | aio-pika | Async, with publisher confirms |
| HTTP client | HTTPX (changed by ADR-014) | Async; its mock transport also covers tests |
| Configuration | pydantic-settings | Validates configuration at startup |
| JWT | PyJWT | Small and focused |
| Password hashing | Python's `hashlib.scrypt` | No dependency |
| Linting and formatting | Ruff | One tool for both |
| Dashboard | React, Vite, TypeScript, React Router, TanStack Query | TanStack Query handles polling, caching and error states |
| Dashboard tests | Vitest, React Testing Library | Integrates with Vite |

Exact versions are chosen and locked in the milestone that first needs each library. Any other runtime dependency needs its own entry here.

## ADR-012: Small shared library

**Decision:** `syncbridge-common` contains only technical code: settings, logging, error format, API key checks, the event envelope and webhook signing.

**Why:** these must behave identically everywhere. Business models are excluded, because sharing them would tie the services together.

## ADR-013: Money as integers

**Decision:** store amounts as integers in the smallest currency unit (for example, cents), next to a currency code.

**Why:** floating-point numbers cannot represent most decimal amounts exactly.

## ADR-014: Python 3.14 and HTTPX2

**Status:** Accepted, 2026-12-18. Changes two rows of ADR-011. Reported to the owner at the end of M1.

**Decision:** use Python 3.14 from python.org, and HTTPX2 in place of HTTPX.

**Why:** Windows Smart App Control on the development computer blocks the installed Python 3.12, which is unsigned. The installed Python 3.14 is signed by the Python Software Foundation, so it runs without weakening that protection. HTTPX2 is the maintained successor to HTTPX, and FastAPI's test client now asks for it.

**Cost:** programs generated inside `.venv` may be blocked as well, so commands use `python -m pytest` rather than `pytest`.

## ADR-015: Customer Service details

**Status:** Accepted, 2026-12-19. Reported to the owner at the end of M2.

| Decision | Why |
|---|---|
| Uvicorn runs the services (new dependency) | FastAPI needs a server, and Uvicorn is its standard choice |
| Emails are checked by shape only, without the `email-validator` package | Only sending an email proves that an address works, so a stricter check adds a dependency for little gain |
| Saving an order again with different content returns `409`, rather than replacing it | A confirmed order should not change, so a difference means something is wrong and should be noticed |
| Only `USD` is accepted in order summaries | Totals in mixed currencies would be meaningless. It follows Q4, and is set in `models.py` and `schemas.py` if the answer changes |
| PostgreSQL uses port 5433 on the host | A local PostgreSQL installation already uses 5432 |

## ADR-016: Indian rupees

**Status:** Accepted, 2026-12-19, chosen by the owner. Replaces the USD row of ADR-015.

**Decision:** every amount is in Indian rupees (`INR`), stored as whole paise. ₹499.00 is `49900`.

**Why:** one currency keeps totals meaningful, and ADR-013 already stores money as integers in the smallest unit.

**Cost:** each service states the currency itself, because business rules do not belong in the shared library (ADR-012). Changing it later means changing each service and converting saved amounts.

## ADR-017: Inventory Service details

**Status:** Accepted, 2026-12-19. Reported to the owner at the end of M3.

| Decision | Why |
|---|---|
| Lock an order's stock rows, check them, then deduct. The design used conditional updates and a savepoint | Equally safe, with less to undo, and the reported shortages are exactly what was checked |
| Compare the saved items when an order ID is reused, instead of a hash | The items are stored anyway, so a hash adds nothing |
| Stock adjustments use the same lock | Two simultaneous requests with one key then take turns, and the second returns the first's result |
| Migrations run when the service starts | One command still starts everything. With several copies of the service, they would need to run once, separately |
| On Windows, SQLAlchemy's official package without compiled files | Smart App Control blocks the compiled ones. Docker and CI use the usual, faster package. The address in `pyproject.toml` names a version, so update it together with the lock file |

## ADR-018: Order Service details

**Status:** Accepted, 2026-12-19. Reported to the owner at the end of M4.

| Decision | Why |
|---|---|
| New dependency: `redis`, the official Python client | The design already used Redis (ADR-010), but ADR-011 did not name a client |
| An event is marked as sent only after RabbitMQ confirms that a queue has stored it | RabbitMQ otherwise drops a message that no queue wants. Events therefore wait in the order until the Engine's queue exists (M6, now built) |
| The relay runs inside the Order Service: at once after an order, then every 5 seconds | No extra program to run. Several copies of the service could send an event twice, which consumers must already tolerate (ADR-005) |
| A saved order is returned before the customer and products are checked | Repeating a request still works if a product was withdrawn, or another service is down |
| Unknown customers and products are not cached | A new one can be ordered at once |
| Readiness checks only MongoDB | Orders are still accepted without RabbitMQ and Redis |
| The event includes the payment token | It is a simulated token, and the Engine needs it to request payment. It is never logged or returned |

## ADR-019: Payment Service details

**Status:** Accepted, 2026-12-19. Reported to the owner at the end of M5.

| Decision | Why |
|---|---|
| Results and webhooks are handled by two background tasks inside the service, which check the database twice a second | Work survives a restart because it is in the database, and no extra program is needed |
| Several copies of the service can run. Each skips rows that another has taken | Standard PostgreSQL row locks (`SKIP LOCKED`), so nothing is sent twice by accident |
| No database transaction is open while a webhook is sent | A slow receiver would otherwise hold locks and connections |
| A crash while sending can deliver a webhook twice | The alternative is losing it. Receivers recognise the repeated `event_id` (ADR-005) |
| An unknown token is declined rather than refused | The order is then cancelled normally, instead of its workflow failing |
| No `request_hash` column; the saved values are compared | They are stored anyway, as in ADR-017 |
| PostgreSQL connection and migration code moved to `syncbridge-common`, as the optional extra `postgres` | Inventory, Payment and the Engine all need it. It is technical code (ADR-012), and services without PostgreSQL do not install it |

## ADR-020: Integration Engine, main flow

**Status:** Accepted, 2026-12-22. Reported to the owner at the end of M6.

| Decision | Why |
|---|---|
| The API and the worker are two programs from one package and one image | They share the tables, and each can restart without the other |
| Each step is recorded before and after its call. Finished steps are skipped, and an interrupted one is repeated | The worker can stop at any moment. Repeating is safe, because every call has a durable key (ADR-005) |
| No database transaction is open during a call to another service | A slow service would otherwise hold locks and connections |
| The payment result may arrive before the payment request has returned | The workflow row is locked for each change, and the request then no longer sets `awaiting_payment` |
| Until M7, orders that cannot complete become `failed`, and continue from `compensating` | They are recorded with their reason, and later milestones can still undo them |
| A failed call is not retried until M7; its message goes to the dead-letter queue | Delayed retries are M7 work. Nothing is lost before then |
| If the Engine's own database or RabbitMQ is down, the message returns to its queue instead | The message is not at fault, and an outage would otherwise empty every queue into the dead-letter queue |
| A payment result for an unknown order goes to the dead-letter queue | It should not happen, so it is kept and not ignored. Payments started by hand in Postman cause it |
| The worker reports its health by touching a file | It accepts no web requests, and Docker can check the age of a file |
| The RabbitMQ sender moved from the Order Service to `syncbridge-common`, as the optional extra `rabbitmq` | The Engine needs the same one. It is technical code (ADR-012) |

## ADR-021: Integration Engine, failure handling

**Status:** Accepted, 2026-12-22. Reported to the owner at the end of M7. Replaces the two "until M7" rows of ADR-020.

| Decision | Why |
|---|---|
| No answer, 429 and 5xx are temporary; any other refusal is final | Repeating a request that was refused gives the same answer |
| The worker sends a copy of a failed message to its next queue, and only then acknowledges the original | A restart in between can duplicate the message, but not lose it. Duplicates are harmless (ADR-005) |
| An order becomes `failed` together with the record of its message, in one transaction | Otherwise a restart in between would leave a failed order that nobody can retry |
| A message's attempts are counted for the message, not for each step | One counter in a header is enough. An order that needs several steps can use up its attempts sooner |
| The Engine's own outages do not count as attempts | They say nothing about the message (ADR-020) |
| Reconciliation sends the result as a normal event instead of acting on it | The result then has the same retries and duplicate checks as one from a webhook |
| A payment result also completes the payment request step | It proves that the request arrived, even if its answer was lost |
| Stock is never put back when an order is undone | It is only undone if stock was refused, or before stock was asked for |
| A payment that does not exist, or was already refunded, makes the workflow `failed` without a failed message | No message caused it. ADR-022 shows it as needing manual review |

## ADR-022: Monitoring API

**Status:** Accepted, 2026-12-23. Reported to the owner at the end of M8.

| Decision | Why |
|---|---|
| New dependency: PyJWT, as ADR-011 planned. The Engine API also uses the `redis` client, already chosen in ADR-018 | Session tokens and the sign-in limit |
| One operator, whose password is read from `OPERATOR_PASSWORD` in `.env` and kept in memory only as a salted scrypt hash. No table of users | Only one person operates the system. `.env` already holds every other secret, and a table would need a way to create users |
| Sessions are signed tokens that are not stored. Signing out removes the cookie | Nothing to clean up. A stolen cookie still works until it expires, which is why it lasts only 60 minutes |
| `Secure` cookies are on by default and switched off in Compose with `SECURE_COOKIES=false` | Local development uses plain HTTP, where a browser would not send a `Secure` cookie back |
| Failed sign-ins are counted for each address in Redis: 5 within 15 minutes block that address for the rest of the 15 minutes | If Redis is unavailable, nothing is counted and sign-in still works (ADR-010) |
| A retry resumes the order and marks the message `retried` before sending the message, all in one transaction | The order stays locked until the transaction ends, so the worker cannot read it while it still shows `failed`. If sending fails, nothing changes |
| A retried message starts again from its first attempt | The operator retries because the cause was fixed |
| A message recorded before M7, with no queue, goes back to the queue that receives its event type. An unreadable message cannot be retried | Its queue is then known from its content, or not at all |
| A failed order with no open failed message is shown as `needs_manual_review`, with no retry. This covers a payment that does not exist or was already refunded (ADR-021) | Repeating would give the same result. A person must look at the payment first. Chosen as the default in the owner's project brief |
| The message body is never returned | It can hold a payment token |
| The worker counts as up while RabbitMQ shows it receiving from `integration.order-created` | The worker answers no requests, and the API runs in another container from its health file |
| Demo options list customers by ID and name only | The form needs nothing more, so no contact details leave the Customer Service |

## ADR-023: Dashboard

**Status:** Accepted, 2026-12-23. Reported to the owner at the end of M9.

| Decision | Why |
|---|---|
| The page and the Engine API share one address: in Docker an nginx container serves the built page and passes `/api` on to the Engine; in development Vite does the same | The session cookie stays on one origin, so no CORS settings are needed and `SameSite=Strict` holds |
| New container image: `nginxinc/nginx-unprivileged`, which runs without root | Serves static files and passes requests on; no application code |
| Libraries as ADR-011 chose, at their current versions: React 19, React Router 8, TanStack Query 5, Vite 8, TypeScript 7, Vitest 5 and React Testing Library. No other runtime library | The page needs nothing more. Styles are plain CSS |
| Every list polls every 5 seconds, an order's page every 2 seconds until it settles | ADR-009. Polling stops when the browser tab is hidden |
| A 401 from any call shows the sign-in page | The session lasts an hour, and may end while a page is open |
| The demo form keeps its `Idempotency-Key` until the order is placed or changed | Pressing the button again after an error cannot place the order twice |
| Strict Content Security Policy: the page may load only its own files | A script injected into the page could not load or send anything elsewhere |
| nginx looks up the Engine's address again every 10 seconds (`resolver` with the address in a variable). Added in M11 | Otherwise a rebuilt Engine container gets a new address and the dashboard answers 502 until it is restarted |
| Behind the dashboard, failed sign-ins all count for one address, the web server's | Acceptable with one operator. Passing on the browser's address would need the Engine to trust a header |

## ADR-025: Shipping Service (simulated)

**Status:** Accepted, 2026-12-23. Added on the owner's request after M11, as a prototype.

| Decision | Why |
|---|---|
| The Engine requests the shipment by REST, as a step after the customer sync and before the confirmation email | The Engine orchestrates (ADR-002), and the step gets its retries, failed messages and dashboard view |
| The parcel moves on a timer inside the Shipping Service, which reports each move by event (`shipment.shipped`, `shipment.delivered`) | Like a real courier, shipping happens after the order is finished and in its own time. Events let the Engine react without polling |
| Each change and its event are saved in one transaction, then published (an outbox), as in the Order Service | An event is never lost or sent for a change that did not happen. A crash after publishing sends it again; the Engine ignores repeats |
| The Engine turns each event into a step (`shipment_shipped`, `shipment_delivered`) that asks for an email | The same retry and operator view as every other step. A failure after the order is completed records a failed message but does not change the order's status |
| The order is the durable key: one shipment per order | A repeated request creates nothing new |
| No address, name or courier. The tracking number is made up in the style of a postal one | The owner asked for a simulation; the service needs no personal data |
| The dashboard asks the Engine, which asks the Shipping Service (`GET /workflows/{id}/shipment`) | The dashboard calls only the Engine, and only after sign-in. The customer's ID is not passed on |

## ADR-024: Notification Service

**Status:** Accepted, 2026-12-23. Added on the owner's request after M10, as a prototype.

| Decision | Why |
|---|---|
| The Engine asks for each email by REST, as the last step of an order: after the customer sync, or after cancelling | The Engine orchestrates (ADR-002). As a step, an email gets the Engine's retries, failed messages, operator retry and dashboard view without new code. The step is still started by the RabbitMQ events `order.confirmed` and `payment.*` |
| The service stores the request, answers `202`, and sends in the background with its own retries (5 s, 30 s, 2 min, 10 min) | The same pattern as the Payment Service's webhooks. A mail server outage does not hold up or fail orders; emails wait in the database |
| Order and kind are the durable key; the notification ID is the email's `Message-ID` | A repeated request sends nothing more. If the service stops after sending but before recording it, the email is sent again with the same `Message-ID`, which mail programs recognise. Delivery is at least once, as elsewhere |
| The customer's name and email address are read from the Customer Service when the email is written, never stored, logged or sent in events | SEC-10. The service gets its own API key, `NOTIFICATION_SERVICE_API_KEY` |
| Plain SMTP with Python's standard library; no new dependency | Every email provider accepts SMTP |
| Mailpit (`axllent/mailpit`) as the test inbox, running as a normal user | Shows every email in the browser and delivers nothing to real addresses. Emails are kept in memory |
| A real provider is set in `.env` with `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS` and `MAIL_FROM`. None is chosen | The owner asked for a simulation. A real provider also needs a verified sender domain |
| A one-time `postgres-setup` container creates `notifications_db` if it is missing, at every start | `init.sh` runs only on an empty data volume, so existing installations would never get the new database |
| A cancellation email is sent after the order is cancelled; it says whether the payment was refunded | The customer is told only what has already happened |
