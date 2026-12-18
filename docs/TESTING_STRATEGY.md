# Testing Strategy

Status: **approved**. M1 tests exist; each later milestone adds its own.

## Approach

Write the test first, see it fail, then write the code. Most risk here lies **between** systems, so integration and failure tests matter as much as unit tests.

| Level | Covers | Uses | Runs |
|---|---|---|---|
| Unit | Business rules: pricing, status changes, signatures, retry choices | Pytest; no network or database | Every change |
| Service integration | One service with its real database and broker; other services faked | Pytest, HTTPX, Docker Compose | Every change |
| Cross-service integration | Real services working together | Pytest, full Compose stack | From M6, each milestone and in CI |
| Dashboard | Components, loading, empty and error states | Vitest, React Testing Library | From M9 |
| End to end | Order placed through to result displayed | Full stack, browser check | M9 and M10 |
| Manual API | Exploration and demonstration | Postman collection | Each milestone |

## Principles

- **Use real databases and RabbitMQ in integration tests.** Atomic updates, unique constraints and redelivery are what need proving, and mocks would hide mistakes.
- **Keep test infrastructure separate** from development data: its own Compose project, ports, passwords and volumes, removed after each run.
- **Wait for conditions, not fixed times.** Poll with a deadline instead of using `sleep`.
- **Make delays configurable** so retry tests take milliseconds.
- **Keep tests independent.** Each creates its own data and runs in any order.

## Scenarios that must pass

| Area | Scenario | Milestone |
|---|---|---|
| Customers | Duplicate email rejected, regardless of letter case | M2 |
| Customers | Same order synced twice counts once | M2 |
| Inventory | Many simultaneous orders for the last unit: exactly one succeeds | M3 |
| Inventory | One item short: no item is deducted | M3 |
| Inventory | Repeated deduction changes stock once | M3 |
| Inventory | Rejected deduction stays rejected after restocking | M3 |
| Orders | Repeated request creates one order | M4 |
| Orders | Client-supplied price is rejected | M4 |
| Orders | RabbitMQ down: order accepted, event published on recovery | M4 |
| Orders | Redis down: ordering still works | M4 |
| Payments | Each test token behaves as documented | M5 |
| Webhooks | Wrong signature, changed body or old timestamp rejected | M5 (signing), M6 (endpoint) |
| Webhooks | Receiver down: delivery retried until accepted | M5 |
| Engine | Successful order completes with correct stock and customer summary | M6 |
| Engine | Every event delivered twice: one payment and one deduction | M6 |
| Engine | Payment result arrives before `awaiting_payment` is recorded | M6 |
| Engine | Worker stopped mid-workflow: resumes after restart | M6 |
| Engine | Payment declined: order cancelled, stock unchanged | M7 |
| Engine | Insufficient stock: one refund, order cancelled | M7 |
| Engine | Temporary failure: retried and completed | M7 |
| Engine | Permanent failure: recorded and workflow `failed` | M7 |
| Engine | Missing webhook: resolved by reconciliation | M7 |
| Operator API | No session: rejected. Retry works once | M8 |
| Security | Wrong caller key on a sensitive operation returns 403 | Each service |
| Security | Logs contain no personal data or secrets | M10 |

## Coverage

At least 80% line coverage per Python service. Coverage shows what was never run, not whether the behaviour is right, so it does not replace the scenarios above.

## Continuous integration

GitHub Actions runs on each push: lint and format check, unit tests, integration tests, dependency audit and secret scan. Dashboard checks are added in M9. The workflow is `.github/workflows/ci.yml`. It needs a GitHub repository; until there is one, the same commands run locally.

## Definition of verified

A task can be marked completed only when:

1. Its automated tests pass, along with the whole existing suite.
2. Linting passes.
3. The behaviour was observed in the running system, where it has any.
4. The command and result are recorded in `TASKS.md`.

A skipped or failing test means the task is not complete.
