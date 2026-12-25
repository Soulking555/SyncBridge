# API Documentation

Status: **approved contract**, built so far: the common rules, the Customer, Inventory, Order and Payment Services, the payment webhook and the operator API. Once a service exists, its generated OpenAPI page (`/docs`) is the detailed reference, and this file must match it.

## Common rules

**Base URLs (local):** `http://localhost:<port>/api/v1`

| Service | Port |
|---|---|
| Order | 8001 |
| Customer | 8002 |
| Payment | 8003 |
| Inventory | 8004 |
| Integration Engine | 8005 |

**Headers**

| Header | Use |
|---|---|
| `X-API-Key` | Identifies the calling service or client |
| `X-Correlation-ID` | Optional UUID; generated if missing and always returned |
| `Idempotency-Key` | Required where marked; 1–100 characters |

**Money** is in Indian rupees, as whole paise: `249900` is ₹2,499.00.

**Callers:** `external-client` (Postman), `order-service`, `integration-engine`. Each has its own key.

**Lists** use `?limit=` (default 20, maximum 100) and `?cursor=`, and return:

```json
{ "items": [], "next_cursor": null }
```

**Errors** always have this form:

```json
{
  "error": {
    "code": "INSUFFICIENT_STOCK",
    "message": "One or more items are not available in the requested quantity.",
    "details": [{ "sku": "KB-001", "requested": 5, "available": 2 }],
    "correlation_id": "uuid"
  }
}
```

| Status | Meaning |
|---|---|
| 400 | Malformed request or missing required header |
| 401 | Missing or invalid credentials |
| 403 | Caller is not allowed to use this operation |
| 404 | Not found |
| 409 | Conflict with current state, or an idempotency key reused with different data |
| 422 | Validation failed |
| 429 | Too many requests |
| 503 | A required dependency is unavailable |

**Idempotency:** repeating a request with the same key and content returns the original result. Different content returns `409 IDEMPOTENCY_CONFLICT`.

**Health (no key, no `/api/v1` prefix):** `GET /health/live`, `GET /health/ready`.

## Customer Service

| Method | Path | Callers | Purpose |
|---|---|---|---|
| POST | `/customers` | external-client | Create; `409 EMAIL_EXISTS` |
| GET | `/customers` | external-client, integration-engine | List |
| GET | `/customers/{id}` | all | Read |
| PATCH | `/customers/{id}` | external-client | Update supplied fields |
| GET | `/customers/{id}/order-summary` | external-client, integration-engine | Order count, total spent, last order date |
| PUT | `/customers/{id}/orders/{order_id}` | integration-engine | Save an order summary (idempotent) |

```json
POST /customers
{
  "email": "ada@example.com",
  "name": "Ada Example",
  "phone": "+10000000000",
  "address": { "line1": "1 Example St", "city": "Springfield", "region": "IL", "postal_code": "62701", "country": "US" }
}
```

- `phone` and `address` are optional, as are `line2` and `region` inside an address. Countries are two capital letters.
- `PATCH` needs at least one field. A new `address` replaces the whole address. `null` clears `phone` or `address`.
- The list is newest first. An invalid cursor returns `422 INVALID_CURSOR`.
- An unknown customer returns `404 CUSTOMER_NOT_FOUND`.

```json
PUT /customers/{id}/orders/{order_id}
{ "total_minor": 499800, "currency": "INR", "confirmed_at": "2026-12-18T10:00:00Z" }
```

Repeating this returns the saved summary. Sending different content for the same order returns `409 IDEMPOTENCY_CONFLICT`.

```json
GET /customers/{id}/order-summary
{ "customer_id": "uuid", "order_count": 1, "total_spent_minor": 499800, "currency": "INR", "last_order_at": "2026-12-18T10:00:00Z" }
```

## Inventory Service

| Method | Path | Callers | Purpose |
|---|---|---|---|
| POST | `/products` | external-client | Create with initial stock; `409 SKU_EXISTS` |
| GET | `/products?skus=A,B` | all | List, or look up to 50 SKUs |
| GET | `/products/{sku}` | all | Read product and stock |
| PATCH | `/products/{sku}` | external-client | Change name, price, reorder level or active flag |
| POST | `/products/{sku}/stock-adjustments` | external-client | Add or remove stock; needs `Idempotency-Key` |
| GET | `/products/{sku}/stock-movements` | external-client | Stock history |
| POST | `/stock-deductions` | integration-engine | Deduct an order's items: all or none |
| GET | `/stock-deductions/{order_id}` | integration-engine | Read the saved result |

```json
POST /stock-deductions
{ "order_id": "uuid", "items": [{ "sku": "KB-001", "quantity": 2 }] }
```

`200` with status `applied`, or `409 INSUFFICIENT_STOCK` listing each short item. The order ID is the idempotency key, and both results are permanent for that order. An unknown SKU counts as having no stock. A product marked inactive can still be deducted, because its order was already accepted.

```json
POST /products
{ "sku": "KB-001", "name": "Keyboard", "unit_price_minor": 249900, "initial_stock": 10, "reorder_level": 3 }
```

- SKUs use capital letters, digits, `.`, `_` and `-`, up to 64 characters. The service sets the currency.
- A lookup with `?skus=` leaves out SKUs that do not exist. An invalid list returns `422 INVALID_SKUS`.
- Products are listed by SKU, and movements newest first.

```json
POST /products/{sku}/stock-adjustments
{ "quantity_delta": 5, "reason": "restock" }
```

- `reason` is `restock` (adds only) or `correction` (adds or removes).
- Returns the stock movement with `201`, also when repeated. A key belongs to one product.
- Errors: `404 PRODUCT_NOT_FOUND`, `409 INSUFFICIENT_STOCK`, `409 STOCK_LIMIT_EXCEEDED` (above 1,000,000,000).

## Order Service

| Method | Path | Callers | Purpose |
|---|---|---|---|
| POST | `/orders` | external-client, integration-engine | Place an order; needs `Idempotency-Key` |
| GET | `/orders` | external-client, integration-engine | List; filter by `status`, `customer_id` |
| GET | `/orders/{id}` | external-client, integration-engine | Read |
| PATCH | `/orders/{id}/status` | integration-engine | Change status |

```json
POST /orders
{
  "customer_id": "uuid",
  "items": [{ "sku": "KB-001", "quantity": 2 }],
  "payment_token": "tok_success"
}
```

```json
201 Created
{
  "id": "uuid",
  "status": "pending",
  "customer": { "id": "uuid", "name": "Ada Example", "email": "ada@example.com" },
  "items": [{ "sku": "KB-001", "name": "Keyboard", "quantity": 2, "unit_price_minor": 249900, "line_total_minor": 499800 }],
  "total_minor": 499800,
  "currency": "INR",
  "cancellation_reason": null,
  "created_at": "2026-12-18T10:00:00Z",
  "updated_at": "2026-12-18T10:00:00Z"
}
```

- 1–50 items, each SKU once, quantity 1–1000. The total must be greater than zero.
- The client never sends prices. A request containing one is refused with `422`.
- `payment_token` is `tok_` followed by lower-case letters or `_`, so a card number is never accepted. It is not returned.
- Repeating a request with the same key returns the same order with `201`. Different content returns `409 IDEMPOTENCY_CONFLICT`.
- `201` means the order was *accepted*, not that it was paid.
- Errors: `422 CUSTOMER_NOT_FOUND`, `422 PRODUCT_UNAVAILABLE` (lists the SKUs), `422 INVALID_ORDER_TOTAL`, `503 DEPENDENCY_UNAVAILABLE`.
- Orders are listed newest first.
- Stock is not checked here; that happens during processing.

```json
PATCH /orders/{id}/status
{ "status": "cancelled", "reason": "payment_declined" }
```

`reason` is a short code such as `payment_declined`, required for `cancelled` and refused otherwise. Setting the current status again succeeds without a change. An invalid change returns `409 INVALID_STATUS_TRANSITION`.

## Payment Service (simulated)

| Method | Path | Callers | Purpose |
|---|---|---|---|
| POST | `/payments` | integration-engine | Start a payment; returns `202 pending` |
| GET | `/payments/{id}` | integration-engine | Read |
| GET | `/payments?order_id=` | integration-engine | Find by order (reconciliation) |
| POST | `/payments/{id}/refund` | integration-engine | Refund in full (idempotent) |

```json
POST /payments
{ "order_id": "uuid", "amount_minor": 499800, "currency": "INR", "payment_token": "tok_success" }
```

```json
202 Accepted
{
  "id": "uuid",
  "order_id": "uuid",
  "amount_minor": 499800,
  "currency": "INR",
  "status": "pending",
  "failure_code": null,
  "created_at": "2026-12-18T10:00:00Z",
  "updated_at": "2026-12-18T10:00:00Z",
  "refunded_at": null
}
```

- `status` is `pending`, `succeeded`, `failed` or `refunded`.
- The order ID is the idempotency key. Repeating a request returns the payment as it is now; different values return `409 IDEMPOTENCY_CONFLICT`.
- Finding by order returns `{ "items": [...] }` with one payment or none.
- Refunding a payment that has not succeeded returns `409 PAYMENT_NOT_REFUNDABLE`. Repeating a refund returns the first one. A refund sends no webhook.
- Unknown fields, such as a card number, are refused with `422`.

**Test tokens**

| Token | Behaviour |
|---|---|
| `tok_success` | Succeeds after about 1 second |
| `tok_declined` | Declined after about 1 second, with `card_declined` |
| `tok_delayed` | Succeeds after 15 seconds |
| `tok_duplicate_webhook` | Succeeds and sends the webhook twice |
| `tok_no_webhook` | Succeeds but sends no webhook, to demonstrate reconciliation |
| Any other `tok_` value | Declined, with `invalid_token` |

## Notification Service

Added in M11. Port 8006.

| Method | Path | Callers | Purpose |
|---|---|---|---|
| POST | `/notifications` | integration-engine | Ask for an email to the customer; returns `202 pending` |
| GET | `/notifications?order_id=` | integration-engine | The notifications of an order |

```json
POST /notifications
{
  "order_id": "uuid",
  "customer_id": "uuid",
  "kind": "order_cancelled",
  "total_minor": 499800,
  "currency": "INR",
  "reason": "insufficient_stock",
  "refunded": true
}
```

```json
202 Accepted
{
  "id": "uuid",
  "order_id": "uuid",
  "customer_id": "uuid",
  "kind": "order_cancelled",
  "status": "pending",
  "attempts": 0,
  "last_error": null,
  "created_at": "2026-12-23T10:00:00Z",
  "sent_at": null
}
```

- `kind` is `order_confirmed`, `order_cancelled`, `order_shipped` or `order_delivered`. `reason` and `refunded` are only used for a cancellation, `tracking_number` only for `order_shipped`.
- Order and kind together are the idempotency key. Asking again returns `200` with the first notification, and sends nothing more.
- The email is sent in the background, within about a second. If the mail server or the Customer Service does not answer, it is tried again after 5 s, 30 s, 2 min and 10 min, then given up (`exhausted`). An unknown customer is given up at once.
- `status` is `pending`, `sent` or `exhausted`.
- Unknown fields, such as an email address, are refused with `422`.

## Shipping Service (simulated)

Added in M12. Port 8007.

| Method | Path | Callers | Purpose |
|---|---|---|---|
| POST | `/shipments` | integration-engine | Create the order's shipment; returns `202` |
| GET | `/shipments?order_id=` | integration-engine | The order's shipment, if any |
| GET | `/shipments/{id}` | integration-engine | One shipment; `404 SHIPMENT_NOT_FOUND` if unknown |

```json
POST /shipments
{ "order_id": "uuid", "customer_id": "uuid" }
```

```json
202 Accepted
{
  "id": "uuid",
  "order_id": "uuid",
  "customer_id": "uuid",
  "tracking_number": "SB0123456789IN",
  "status": "preparing",
  "created_at": "2026-12-23T10:00:00Z",
  "packed_at": null,
  "shipped_at": null,
  "delivered_at": null
}
```

- The order is the idempotency key. Asking again returns `200` with the same shipment.
- The parcel then moves on its own: packed after `PACK_AFTER_SECONDS` (3), shipped after `SHIP_AFTER_SECONDS` (5) more, delivered after `DELIVER_AFTER_SECONDS` (10) more.
- When it is shipped and when it is delivered, the service publishes `shipment.shipped` or `shipment.delivered`, with `shipment_id`, `order_id` and `tracking_number`. While RabbitMQ is down, events wait in the database.
- No address is taken. Unknown fields are refused with `422`.

## Payment webhook

`POST /api/v1/webhooks/payments` on the Engine. Authenticated by signature, not API key.

```text
X-SyncBridge-Signature: t=1797588000,v1=<hex HMAC-SHA256 of "{t}.{raw body}">
```

```json
{
  "event_id": "uuid",
  "event_type": "payment.succeeded",
  "occurred_at": "2026-12-18T10:00:01Z",
  "correlation_id": "uuid",
  "data": { "payment_id": "uuid", "order_id": "uuid", "amount_minor": 499800, "currency": "INR", "failure_code": null }
}
```

| Response | Meaning |
|---|---|
| 202 | Stored and published, or already processed |
| 401 | `INVALID_SIGNATURE`: missing, wrong or expired |
| 413 | `PAYLOAD_TOO_LARGE`: over 64 KB |
| 422 | Invalid content |
| 503 | Could not store or publish; send again |

Any answer other than `2xx`, or none within 5 seconds, is a failed delivery. It is retried after 5 s, 30 s, 2 min and 10 min, then given up. Each attempt is signed with a new timestamp but keeps the same `event_id`.

## Integration Engine: operator API

Every path starts with `/api/v1`. Every endpoint except sign-in needs the session cookie, and answers `401 UNAUTHENTICATED` without a valid one. An API key does not replace it. Sign in with the username `operator` and `OPERATOR_PASSWORD` from `.env`.

The cookie `syncbridge_session` lasts 60 minutes. It is `HttpOnly` and `SameSite=Strict`, and `Secure` unless `SECURE_COOKIES=false`, which Compose sets for local development over HTTP. After 5 failed sign-ins from one address, sign-in answers `429 TOO_MANY_ATTEMPTS` with `Retry-After` for 15 minutes.

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/login` | Sign in and set the cookie; `429` after repeated failures |
| POST | `/auth/logout` | Clear the cookie |
| GET | `/auth/me` | Current operator |
| GET | `/monitoring/summary?window=24h` | Counts by status, success rate, average duration, open failures |
| GET | `/monitoring/services` | Health of every service and RabbitMQ |
| GET | `/workflows` | List; filter by `status`, `order_id` |
| GET | `/workflows/{id}` | Workflow, steps and activity log |
| GET | `/workflows/{id}/shipment` | Where the order's parcel is, from the Shipping Service: `{"shipment": null}` before it is shipped; `503` if that service does not answer |
| GET | `/failed-messages` | List; filter by `status` |
| POST | `/failed-messages/{id}/retry` | Return the message to its queue; `409` if already retried |
| GET | `/demo/options` | Customers, products and test tokens for the demo form |
| POST | `/demo/orders` | Forward an order to Order Service; needs `Idempotency-Key` |

```json
GET /workflows/{id}
{
  "id": "uuid",
  "order_id": "uuid",
  "status": "completed",
  "outcome_reason": null,
  "correlation_id": "uuid",
  "started_at": "2026-12-18T10:00:00Z",
  "finished_at": "2026-12-18T10:00:03Z",
  "steps": [{ "step": "payment_requested", "status": "succeeded", "attempts": 1, "last_error": null }],
  "activity": [{ "step": "payment_requested", "target_service": "payment-service", "outcome": "succeeded", "attempt": 1, "duration_ms": 42, "message": "Payment accepted", "created_at": "2026-12-18T10:00:00Z" }],
  "failed_messages": []
}
```

Workflows also carry `needs_manual_review`: `true` when the order failed and has no open failed message to retry, such as a payment that could not be found (ADR-022). Lists are newest first, with `limit` (1 to 100, default 20) and `next_cursor`.

```json
GET /failed-messages?status=open
{
  "items": [{
    "id": "uuid", "event_id": "uuid", "workflow_id": "uuid", "order_id": "uuid",
    "event_type": "order.created", "source_queue": "integration.order-created",
    "error": "Answered 503", "attempts": 4, "status": "open",
    "failed_at": "2026-12-18T10:02:40Z", "retried_at": null, "retried_by": null, "can_retry": true
  }],
  "next_cursor": null
}
```

The message body is never returned, because it can hold a payment token. A retry sends the message back to its queue as a new first attempt, and returns its order to the state it failed from. It answers `409 ALREADY_RETRIED` the second time, `409 CANNOT_RETRY` for a message that cannot be read, and `503 QUEUE_UNAVAILABLE` if RabbitMQ does not take it; the message then stays open.

```json
GET /monitoring/summary?window=24h
{
  "window": "24h", "total": 12,
  "by_status": { "in_progress": 0, "awaiting_payment": 1, "compensating": 0, "completed": 9, "cancelled": 1, "failed": 1 },
  "success_rate": 0.82, "average_duration_ms": 1840,
  "open_failed_messages": 1, "needs_manual_review": 0
}
```

`window` is hours or days, up to `30d`. Counts cover workflows started in the window; the last two cover all time. `success_rate` is completed out of finished orders.

`GET /monitoring/services` answers `{"services": [{"name": "order-service", "status": "up"}, ...]}` for the four services, `engine-worker` (up while it receives from its queue), `postgresql` and `rabbitmq`. Each check waits at most 2 seconds.

`GET /demo/options` lists customers by ID and name only, active products, and the test payment tokens. `POST /demo/orders` takes the Order Service's body (`customer_id`, `items`, `payment_token`, nothing else) and passes it on with its `Idempotency-Key`. A refusal is passed back as it came; no answer is `503 SERVICE_UNAVAILABLE`.
