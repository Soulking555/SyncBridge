# Tasks

**Current milestone:** M12, Shipping Service (simulated), added on owner request. Built and verified, not committed yet. M11 is also built and verified but not committed. M10 is committed and pushed (CI passed).
**Last updated:** 2026-12-23

| Status | Meaning |
|---|---|
| Pending | Not started |
| In progress | Being worked on now |
| Blocked | Cannot continue; the reason is stated |
| Completed | Verified, with evidence |

## M0: Planning

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M0-1 | Requirements and architecture | Completed | `docs/ARCHITECTURE.md` written |
| M0-2 | Database design | Completed | `docs/DATABASE_SCHEMA.md` written |
| M0-3 | API design | Completed | `docs/API_DOCUMENTATION.md` written |
| M0-4 | Decisions and testing strategy | Completed | `docs/DECISIONS.md`, `docs/TESTING_STRATEGY.md` written |
| M0-5 | Roadmap and project files | Completed | Root documents written |
| M0-6 | Owner approves the design | Completed | Approved 2026-12-18 |
| M0-7 | Owner decides project location (Q1) | Completed | Moved to `C:\dev\SyncBridge`; copies matched by hash |

## M1: Foundation

Plan: [docs/superpowers/plans/2026-12-18-m1-foundation.md](docs/superpowers/plans/2026-12-18-m1-foundation.md). Evidence is from 2026-12-18.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M1-1 | Git repository, `.gitignore`, `.env.example` | Completed | Repository created; `.env` confirmed ignored; first commit `084fc3e` |
| M1-2 | Python workspace, Ruff, Pytest | Completed | `uv sync --locked` and lint pass in a fresh clone |
| M1-3 | Compose file with four healthy infrastructure services | Completed | `docker compose up -d --wait`: all healthy; data kept after restart |
| M1-4 | Separate database users, with isolation verified | Completed | `pytest -m infrastructure`: 28 passed |
| M1-5 | Shared library: settings and secret validation | Completed | `pytest -m "not infrastructure"`: 31 passed, 96% coverage |
| M1-6 | Shared library: JSON logging and correlation IDs | Completed | Same run |
| M1-7 | Shared library: errors, API key check, health endpoints | Completed | Same run |
| M1-8 | CI workflow | Completed | Passed on GitHub for commit `084fc3e` (run 50361878921) |
| M1-9 | Setup commands in README and CLAUDE.md | Completed | Each documented command was run |

## M2: Customer Service

Evidence is from 2026-12-19. "Full run" is `uv run python -m pytest --cov`.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M2-1 | Create, read, list and update customers | Completed | Full run: 139 passed, 96% coverage |
| M2-2 | Duplicate emails rejected, regardless of case | Completed | Full run, including 8 simultaneous requests |
| M2-3 | Order summaries, with repeated syncs counted once | Completed | Full run, including 8 simultaneous syncs |
| M2-4 | Caller permissions and input checks | Completed | Full run |
| M2-5 | Dockerfile and Compose entry | Completed | `docker compose up -d --build --wait`: all five healthy; returns 503 while MongoDB is stopped, then recovers |
| M2-6 | Postman collection | Completed | Run with Newman: 9 requests, 14 checks, 0 failures |
| M2-7 | Tests proven to catch faults | Completed | With rules broken in a temporary copy, 7 tests failed |
| M2-8 | Simple project guide and updated documents | Completed | `docs/HOW_IT_WAS_BUILT.md` |

M2 passed on GitHub for commit `bae05e6` (run 50471905753).

## M3: Inventory Service

Evidence is from 2026-12-19. "Full run" is `uv run python -m pytest --cov`.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M3-1 | Switch amounts to Indian rupees | Completed | Full run: 243 passed, 96% coverage |
| M3-2 | Products: create, read, list, look up and update | Completed | Full run |
| M3-3 | Stock adjustments and history | Completed | Full run; after every test, stock equals the sum of its movements |
| M3-4 | Atomic, idempotent stock deduction | Completed | Full run, including 12 simultaneous orders for one last unit: exactly one succeeds |
| M3-5 | First Alembic migration | Completed | Full run: applied, reversed and reapplied; matches the code's tables |
| M3-6 | Dockerfile and Compose entry | Completed | All six containers healthy; returns 503 while PostgreSQL is stopped, then recovers; data kept after a restart |
| M3-7 | Postman requests | Completed | Run with Newman: 23 requests, 38 checks, 0 failures |
| M3-8 | Tests proven to catch faults | Completed | Five rules broken one at a time in a temporary copy; tests failed each time. The last-unit test was strengthened as a result |
| M3-9 | Guide and documents updated | Completed | `docs/HOW_IT_WAS_BUILT.md` and the files in `docs/` |

M3 passed on GitHub for commit `547afff` (run 50495363552).

## M4: Order Service

Evidence is from 2026-12-19. "Full run" is `uv run python -m pytest --cov`.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M4-1 | Place orders: validated, priced by the server, once per key | Completed | Full run: 317 passed, 96% coverage; 8 simultaneous requests create one order |
| M4-2 | Read, list and filter orders; status rules | Completed | Full run |
| M4-3 | Redis lookup cache | Completed | Full run; ordering works with Redis unreachable |
| M4-4 | Event envelope and relay to RabbitMQ | Completed | Full run; orders placed while RabbitMQ and Redis were stopped were all published afterwards |
| M4-5 | Dockerfile and Compose entry | Completed | All seven containers healthy; returns 503 while MongoDB is stopped, then recovers |
| M4-6 | Postman requests | Completed | Run with Newman: 33 requests, 58 checks, 0 failures |
| M4-7 | Tests proven to catch faults | Completed | Six rules broken one at a time in a temporary copy; tests failed each time |
| M4-8 | Fix a rare MongoDB first-start failure | Completed | Seen once in a full run and once in 98 starts under load. The real server now has its own port; full run passed. The load test was not repeated to the end, at the owner's request |
| M4-9 | Guide and documents updated | Completed | `docs/HOW_IT_WAS_BUILT.md` and the files in `docs/` |

M4 passed on GitHub for commit `8a161d7` (run 50500084496).

## M5: Payment Service

Evidence is from 2026-12-19. "Full run" is `uv run python -m pytest --cov`.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M5-1 | Simulated payments with test tokens, one per order | Completed | Full run: 374 passed, 96% coverage; every token behaves as documented |
| M5-2 | Refunds, once per payment | Completed | Full run, including 5 simultaneous refunds |
| M5-3 | Webhook signing and checking | Completed | Full run: wrong secret, changed body and old time are rejected |
| M5-4 | Webhook delivery with retries | Completed | Full run, against a stand-in receiver that refuses, hangs and then accepts |
| M5-5 | Shared PostgreSQL code; Inventory Service moved onto it | Completed | Full run: the Inventory tests still pass |
| M5-6 | Dockerfile and Compose entry | Completed | All eight containers healthy; returns 503 while PostgreSQL is stopped, then recovers and resumes webhooks |
| M5-7 | Postman requests | Completed | Run with Newman: 45 requests, 82 checks, 0 failures |
| M5-8 | Tests proven to catch faults | Completed | Three rules broken one at a time in a temporary copy; tests failed each time |
| M5-9 | Guide and documents updated | Completed | `docs/HOW_IT_WAS_BUILT.md` and the files in `docs/` |

## M6: Integration Engine, main flow

Evidence is from 2026-12-22. "Full run" is `uv run python -m pytest --cov`: 426 passed, 95% coverage. "Real services" means `tests/integration`, where nothing is a stand-in.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M6-1 | Workflow tables and first migration | Completed | Full run: applied, reversed and reapplied; matches the code's tables |
| M6-2 | Webhook receiver | Completed | Full run: missing, wrong, changed and old signatures are refused; a repeated webhook is stored once |
| M6-3 | Worker: payment, stock, confirmation, customer sync | Completed | Real services: order confirmed, stock and customer totals correct; 50 orders at once all complete |
| M6-4 | Every event twice has no extra effect | Completed | Real services: one payment, one deduction, one summary |
| M6-5 | A worker restart does not lose an order | Completed | Real services, with the worker killed; also stopped during each of the five calls |
| M6-6 | Dead-letter queue and activity log | Completed | Full run. Whether a message is tried again or set aside: 7 more fast tests, added after the full run |
| M6-7 | Recovery after a RabbitMQ restart | Completed | The real-services test failed first and found a fault in the sender; fixed, and passed since |
| M6-8 | Docker Compose entries | Completed | All ten containers healthy; the worker stops cleanly in 2 seconds |
| M6-9 | Postman requests | Completed | Run with Newman: 56 requests, 93 checks, 0 failures |
| M6-10 | Guide and documents updated | Completed | `docs/HOW_IT_WAS_BUILT.md` and the files in `docs/` |

Rules were not broken on purpose this time, as they were in M2 to M5.

M5 and M6 passed on GitHub for commit `a96f166` (run 50874563264).

## M7: Integration Engine, failure handling

Evidence is from 2026-12-22. "Full run" is `uv run python -m pytest --cov`: 484 passed, 96% coverage. "Real services" means `tests/integration`, where nothing is a stand-in.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M7-1 | Declined payment: order cancelled, stock unchanged | Completed | Real services; also with every result sent twice |
| M7-2 | Insufficient stock: one refund, order cancelled | Completed | Real services; also with the worker stopped during the refund and the cancellation |
| M7-3 | Temporary failure: retried and completed | Completed | Real services, with the Inventory Service stopped during an order; full run for each of six calls |
| M7-4 | Permanent failure: recorded and workflow `failed` | Completed | Full run: refused calls, exhausted retries, unreadable messages and unexpected errors |
| M7-5 | Missing webhook: resolved by reconciliation | Completed | Real services with `tok_no_webhook`; full run also covers undecided, refunded and unknown payments |
| M7-6 | `failed_messages` table and second migration | Completed | Full run: applied, reversed and reapplied; matches the code's tables. Applied to the development database |
| M7-7 | Postman requests for orders that fail | Completed | Run with Newman: 71 requests, 104 checks, 0 failures |
| M7-8 | Guide and documents updated | Completed | `docs/HOW_IT_WAS_BUILT.md` and the files in `docs/` |

An earlier full run also passed all 484 tests but ended with a cleanup error, because the computer slept for 48 minutes during it. The run above is a complete repeat. Rules were not broken on purpose, as in M6.

## M8: Monitoring API

Evidence is from 2026-12-23. "Full run" is `uv run python -m pytest --cov`: 549 passed, 96% coverage. "Engine tests" are `services/integration-engine/tests`, with real PostgreSQL, RabbitMQ and Redis and stand-ins for the four services.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M8-1 | Operator sign-in, sign-out and session cookie | Completed | Fast tests: every endpoint refuses no cookie, a wrong, expired or unsigned one, and an API key. Cookie is `HttpOnly`, `SameSite=Strict`, `Secure` by default |
| M8-2 | Failed sign-ins limited | Completed | Engine tests: the sixth try is refused with `429` even with the right password. Fast tests: sign-in still works without Redis |
| M8-3 | Workflow list and detail, summary, service health | Completed | Engine tests: pages, filters, counts, success rate, a stopped service and a stopped worker shown as down |
| M8-4 | Retry of failed messages | Completed | Engine tests: a failed order repaired and completed through the API; a second retry refused with `409`; an order being undone is undone after retry; RabbitMQ outage leaves the message open |
| M8-5 | Orders that need a person | Completed | Engine tests: a payment that cannot be found is `needs_manual_review`, with nothing to retry (ADR-022) |
| M8-6 | Demo order endpoints | Completed | Engine tests: names only, active products, `Idempotency-Key` passed on, refusals passed back, extra fields refused |
| M8-7 | Postman requests for operators | Completed | Run with Newman: 88 requests, 131 checks, 0 failures |
| M8-8 | Guide and documents updated | Completed | `docs/HOW_IT_WAS_BUILT.md`, `docs/API_DOCUMENTATION.md`, ADR-022, README, CHANGELOG |

## M9: Dashboard

Evidence is from 2026-12-23. "Dashboard tests" are `npm test` in `dashboard/`: 27 passed. "Browser" means the dashboard container at <http://localhost:5173>, against the running services.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M9-1 | Project, container and CI job | Completed | `npm run build` and `npm audit` pass; the container is healthy; full run (`uv run python -m pytest --cov`): 550 passed, 96% coverage, including the dashboard in the test stack |
| M9-2 | Sign-in, sign-out, expired session | Completed | Dashboard tests; browser |
| M9-3 | Overview and service health | Completed | Dashboard tests, including loading and error states; browser shows all seven parts up |
| M9-4 | Orders list and detail | Completed | Dashboard tests: empty list, filters, pages, manual review; browser |
| M9-5 | Failed messages and retry | Completed | Browser: Inventory stopped just after an order, which failed after its retries; started again, Retry pressed, order completed |
| M9-6 | Demo order form | Completed | Dashboard tests: the key stays the same when sent again. Browser: an order placed and followed to completion |
| M9-7 | Keyboard use | Completed | Browser: skip link, visible focus, every control reachable with Tab; every field has a label |
| M9-8 | Guide and documents updated | Completed | `docs/HOW_IT_WAS_BUILT.md`, ADR-023, README, CHANGELOG |

## M10: Hardening and release

Evidence is from 2026-12-23.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M10-1 | End-to-end tests through the dashboard | Completed | `tests/integration/test_operator_flow.py`: 5 passed. Order completes within 5 s; failed order retried; all 7 programs non-root; errors show no internals; seed data created once |
| M10-2 | Performance measured against the targets | Completed | `scripts/measure_performance.py`, two runs: NFR-3 p95 14 and 15 ms (target 300 ms), NFR-4 p95 2.09 and 2.08 s (target 5 s). `docs/PERFORMANCE.md` |
| M10-3 | Security review against SEC-1 to SEC-15 | Completed | All met; evidence per rule in `docs/SECURITY_REVIEW.md` |
| M10-4 | Seed data, demo script, screenshots | Completed | `scripts/seed_demo.py` (run twice: 8 added, then 0); `docs/DEMO.md` with 3 screenshots |
| M10-5 | Fresh clone runs from the README | Completed | Cloned from GitHub into an empty folder (with these M10 changes added); `uv sync`, `create_env.py`, `docker compose up -d --build --wait`: all 11 containers healthy; seed added 8; signed in on the dashboard and an order completed in 1.9 s. Run under its own Compose project name so it could not touch the development data |
| M10-6 | Final documentation | Completed | README, guide step 11, CHANGELOG, TESTING_STRATEGY |

## M11: Notification Service

Evidence is from 2026-12-23. Full run: `uv run python -m pytest --cov`, 587 passed, 94% coverage.

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M11-1 | Design and ADR | Completed | ADR-024; ROADMAP, ARCHITECTURE, API and schema docs |
| M11-2 | Notification Service: store, send in the background, retry, give up | Completed | `services/notification-service/tests`: 13 rules tests and 9 tests against PostgreSQL, a stand-in mail server and Customer Service |
| M11-3 | One email per order and kind | Completed | `test_repeated_request_sends_one_email`, `test_each_kind_is_sent_once_per_order` |
| M11-4 | No personal data stored or logged | Completed | `test_no_personal_data_is_stored`; container test checks the logs |
| M11-5 | Engine step `customer_notified` on both paths | Completed | Engine tests: success, declined, insufficient stock (refunded), worker stopped during the step, temporary and permanent failure |
| M11-6 | Mailpit test inbox and database setup for existing installations | Completed | Development stack: all 13 containers healthy; `notifications_db` created on the existing volume |
| M11-7 | Works on the real system | Completed | Browser: a confirmed and a declined order each produced one email in Mailpit. Mailpit stopped, order placed: order completed at once, email waited, then sent once on attempt 3. End-to-end test `test_customer_is_emailed_when_the_order_is_confirmed_or_cancelled` |
| M11-8 | Dashboard reaches a rebuilt Engine | Completed | nginx looks the Engine up again; Engine recreated, dashboard answered at once |

## M12: Shipping Service (simulated)

Evidence is from 2026-12-23. Full run: `uv run python -m pytest --cov`, 622 passed, 94% coverage (one shipping log test was fixed and rerun with the system tests: 71 passed).

| ID | Task | Status | Evidence or reason |
|---|---|---|---|
| M12-1 | Design and ADR | Completed | ADR-025; ROADMAP, ARCHITECTURE, API and schema docs |
| M12-2 | Shipping Service: one shipment per order, packed, shipped, delivered on a timer | Completed | `services/shipping-service/tests`: 9 rules tests and 6 tests against PostgreSQL and RabbitMQ |
| M12-3 | Events saved with each change and published to RabbitMQ; wait while it is down | Completed | `test_shipment_is_packed_shipped_and_delivered_with_an_event_for_each`, `test_events_wait_while_rabbitmq_is_unreachable` |
| M12-4 | Engine requests the shipment and emails on shipped and delivered | Completed | Engine tests: main path, repeated events, unknown order set aside, step stopped, temporary and permanent failures |
| M12-5 | Shipped and delivered emails | Completed | Notification tests: tracking number in the email, one email per kind |
| M12-6 | Dashboard shows the shipment, behind sign-in | Completed | 2 dashboard tests; Engine test `test_operator_sees_where_the_parcel_is`; the endpoint answers 401 without sign-in |
| M12-7 | Works on the real system | Completed | Browser: order placed on the dashboard, delivered about 20 s later, tracking number shown; Mailpit had the confirmed, on its way and delivered emails. System test `test_parcel_is_delivered_and_the_customer_told_at_each_stage` |
