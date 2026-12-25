# Database Schema

Status: **approved design**. Tables and collections are built in the milestone shown. The empty PostgreSQL databases and all database users were created in M1, the `customers_db` collections in M2, the `inventory_db` tables in M3, the `orders_db` collection in M4, the `payments_db` tables in M5, the `integration_db` tables in M6, and `failed_messages` in M7.

## Conventions

- IDs are UUID strings, created by the service that owns the record.
- Times are UTC. PostgreSQL uses `timestamptz`; MongoDB uses dates.
- Money is an integer in the smallest currency unit, named `*_minor`.
- Records refer to other services by ID only. No foreign key crosses a database.
- PostgreSQL changes use Alembic migrations. MongoDB indexes are created at service startup.

| Database | Engine | Owner | Milestone |
|---|---|---|---|
| `customers_db` | MongoDB | Customer Service | M2 |
| `inventory_db` | PostgreSQL | Inventory Service | M3 |
| `orders_db` | MongoDB | Order Service | M4 |
| `payments_db` | PostgreSQL | Payment Service | M5 |
| `integration_db` | PostgreSQL | Integration Engine | M6 |

## customers_db (MongoDB)

### `customers`

```json
{
  "_id": "uuid",
  "email": "ada@example.com",
  "name": "Ada Example",
  "phone": "+10000000000",
  "address": { "line1": "", "line2": null, "city": "", "region": "", "postal_code": "", "country": "US" },
  "created_at": "date",
  "updated_at": "date"
}
```

Emails are stored in lower case. `phone` and `address` may be null, and so may `line2` and `region` inside an address. MongoDB keeps times to the millisecond. Indexes: unique `email`; `(created_at desc, _id)` for listing.

### `customer_orders`

A summary of each confirmed order, written by the Engine.

```json
{
  "_id": "uuid",
  "customer_id": "uuid",
  "order_id": "uuid",
  "total_minor": 499800,
  "currency": "INR",
  "confirmed_at": "date"
}
```

Index: unique `(customer_id, order_id)`.

Order count and total spent are calculated from this collection. Storing running totals instead would count an order twice if the sync were repeated.

## orders_db (MongoDB)

### `orders`

```json
{
  "_id": "uuid",
  "idempotency_key": "client value",
  "request_hash": "sha256",
  "customer": { "id": "uuid", "name": "Ada Example", "email": "ada@example.com" },
  "items": [
    { "sku": "KB-001", "name": "Keyboard", "quantity": 2, "unit_price_minor": 249900, "line_total_minor": 499800 }
  ],
  "total_minor": 499800,
  "currency": "INR",
  "payment_token": "tok_success",
  "status": "pending",
  "cancellation_reason": null,
  "status_history": [ { "status": "pending", "at": "date" } ],
  "correlation_id": "uuid",
  "outbox": [
    { "event_id": "uuid", "event_type": "order.created", "payload": {}, "published_at": null }
  ],
  "has_unpublished_events": true,
  "created_at": "date",
  "updated_at": "date"
}
```

Customer and product details are copied deliberately: an order must show what was true when it was placed.

Status changes:

```text
pending → paid → confirmed
pending → cancelled
paid    → cancelled
```

Indexes: unique `idempotency_key`; `(created_at desc, _id)`; `(customer.id, created_at desc, _id)`; `(status, created_at desc, _id)`; partial index on `created_at` where `has_unpublished_events` is `true`, which finds the oldest waiting events.

## inventory_db (PostgreSQL)

### `products`

| Column | Type | Rules |
|---|---|---|
| `sku` | varchar(64) | Primary key |
| `name` | varchar(200) | Required |
| `unit_price_minor` | bigint | `>= 0` |
| `currency` | char(3) | Required |
| `is_active` | boolean | Default `true` |
| `created_at`, `updated_at` | timestamptz | Required |

### `stock_levels`

| Column | Type | Rules |
|---|---|---|
| `sku` | varchar(64) | Primary key, references `products` |
| `on_hand` | integer | `>= 0` |
| `reorder_level` | integer | `>= 0`, default 0 |
| `updated_at` | timestamptz | Required |

### `stock_deductions`

One row per order, making deductions idempotent.

| Column | Type | Rules |
|---|---|---|
| `order_id` | uuid | Primary key |
| `items` | jsonb | SKU to quantity. Also detects reuse of an order ID with different items |
| `status` | varchar(16) | `applied` or `rejected` |
| `rejection_details` | jsonb | SKUs that were short; null when applied |
| `created_at` | timestamptz | Required |

Rejections are saved too, so a repeated request gets the same answer even if stock has since arrived. Otherwise a duplicate message could deduct stock for an order that is being refunded.

### `stock_movements`

Append-only history. The sum of `quantity_delta` for a SKU always equals its `on_hand`.

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | Primary key |
| `sku` | varchar(64) | References `products` |
| `quantity_delta` | integer | Not 0 |
| `reason` | varchar(32) | `initial`, `restock`, `correction`, `order` |
| `reference` | varchar(100) | Order ID or adjustment idempotency key |
| `created_at` | timestamptz | Required |

Constraint: unique `(sku, reason, reference)`. Index: `(sku, created_at desc)`.

**Deduction, in one transaction:**

1. Insert the `stock_deductions` row. If the order ID exists, return its saved result.
2. Lock the stock rows of every item, in SKU order (`SELECT ... FOR UPDATE`).
3. If every item has enough stock, deduct it, add the movements and commit as `applied`.
4. Otherwise commit as `rejected`, with each shortage.

The locks make competing orders take turns, which prevents overselling. A fixed SKU order prevents deadlocks. `CHECK (on_hand >= 0)` is a second barrier.

## payments_db (PostgreSQL)

### `payments`

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | Primary key |
| `order_id` | uuid | Unique: one payment per order. A repeated request is compared with the saved values |
| `amount_minor` | bigint | `> 0` |
| `currency` | char(3) | Required |
| `payment_token` | varchar(32) | Simulated token |
| `status` | varchar(16) | `pending`, `succeeded`, `failed`, `refunded` |
| `failure_code` | varchar(64) | For example `card_declined` |
| `settle_after` | timestamptz | When the simulator decides the result |
| `correlation_id` | uuid | Required |
| `created_at`, `updated_at`, `refunded_at` | timestamptz | `refunded_at` may be null |

Index: partial on `settle_after` where `status = 'pending'`.

### `webhook_deliveries`

| Column | Type | Rules |
|---|---|---|
| `event_id` | uuid | Primary key; unchanged when resent |
| `payment_id` | uuid | References `payments` |
| `event_type` | varchar(32) | `payment.succeeded` or `payment.failed` |
| `payload` | jsonb | Required |
| `status` | varchar(16) | `pending`, `delivered`, `exhausted`, `suppressed` |
| `attempts` | integer | Default 0 |
| `next_attempt_at` | timestamptz | Null when finished. Moved ahead while sending, so that no other copy of the service sends the same webhook |
| `last_response_code` | integer | May be null |
| `created_at`, `delivered_at` | timestamptz | `delivered_at` may be null |

Index: partial on `next_attempt_at` where `status = 'pending'`.

The payment result and its webhook row are saved in one transaction.

## integration_db (PostgreSQL)

### `workflows`

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | Primary key |
| `order_id` | uuid | Unique: one workflow per order |
| `customer_id` | uuid | Required |
| `payment_id` | uuid | Null until payment is requested |
| `correlation_id` | uuid | Indexed |
| `status` | varchar(20) | `in_progress`, `awaiting_payment`, `compensating`, `completed`, `cancelled`, `failed` |
| `failed_from` | varchar(20) | State to return to on operator retry |
| `outcome_reason` | varchar(64) | For example `insufficient_stock` |
| `awaiting_since` | timestamptz | Used by reconciliation |
| `started_at`, `updated_at`, `finished_at` | timestamptz | `finished_at` may be null |

Indexes: `(status, updated_at)`; `(started_at desc, id)`.

### `workflow_steps`

Current state of each step.

| Column | Type | Rules |
|---|---|---|
| `workflow_id` | uuid | References `workflows` |
| `step` | varchar(32) | See below |
| `status` | varchar(16) | `pending`, `succeeded`, `failed` |
| `attempts` | integer | Default 0 |
| `last_error` | varchar(500) | Sanitized |
| `started_at`, `finished_at` | timestamptz | May be null |

Primary key: `(workflow_id, step)`.

Steps: `payment_requested`, `payment_settled`, `order_marked_paid`, `stock_deducted`, `order_confirmed`, `customer_synced`, `shipment_requested`, `customer_notified`; later, as the parcel moves, `shipment_shipped` and `shipment_delivered`. Compensation: `payment_refunded`, `order_cancelled`, then `customer_notified`.

### `activity_log`

Append-only record of each attempt.

| Column | Type | Rules |
|---|---|---|
| `id` | bigint identity | Primary key |
| `workflow_id` | uuid | References `workflows` |
| `step` | varchar(32) | May be null for workflow-level entries |
| `target_service` | varchar(32) | May be null |
| `outcome` | varchar(16) | `succeeded`, `retrying`, `failed`, `skipped` |
| `attempt` | integer | Required |
| `duration_ms` | integer | May be null |
| `message` | varchar(500) | Sanitized |
| `created_at` | timestamptz | Required |

Indexes: `(workflow_id, id)`; `(created_at desc)`.

### `webhook_events`

| Column | Type | Rules |
|---|---|---|
| `event_id` | uuid | Primary key: rejects duplicates |
| `event_type` | varchar(32) | Required |
| `payload` | jsonb | Required |
| `received_at` | timestamptz | Required |
| `published_at` | timestamptz | Null until RabbitMQ confirms |

### `failed_messages`

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | Primary key |
| `event_id` | uuid | Null if unreadable |
| `workflow_id` | uuid | Null if not identifiable |
| `source_queue` | varchar(100) | Required; `unknown` if the Engine did not put the message in the dead-letter queue |
| `body` | text | Original message |
| `error` | varchar(500) | Sanitized |
| `attempts` | integer | Required |
| `status` | varchar(16) | `open` or `retried` |
| `failed_at`, `retried_at` | timestamptz | `retried_at` may be null |
| `retried_by` | varchar(100) | Operator name |

Index: `(status, failed_at desc)`.

Data retention is out of scope; old records are not deleted automatically.

## notifications_db (PostgreSQL)

Added in M11. Created by `infra/postgres/add-databases.sh`, which runs at every start, so that an existing data volume gets it too.

### `notifications`

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | Primary key; also the email's `Message-ID` |
| `order_id`, `customer_id` | uuid | Required. Unique together with `kind`: one email per order and kind |
| `kind` | varchar(32) | `order_confirmed`, `order_cancelled`, `order_shipped` or `order_delivered` |
| `total_minor` | bigint | Paise |
| `currency` | char(3) | Required |
| `reason` | varchar(64) | Why an order was cancelled, such as `payment_declined` |
| `refunded` | boolean | Whether the payment was given back |
| `tracking_number` | varchar(32) | For `order_shipped`. Added in M12 |
| `status` | varchar(16) | `pending`, `sent`, `exhausted` |
| `attempts` | integer | Default 0 |
| `next_attempt_at` | timestamptz | Null when finished. Moved ahead while sending, so no other copy sends it |
| `last_error` | varchar(200) | Such as `Mail server answered 451` |
| `correlation_id` | uuid | Required |
| `created_at`, `sent_at` | timestamptz | `sent_at` may be null |

Index: partial on `next_attempt_at` where `status = 'pending'`. No name or email address is stored: they are read from the Customer Service when the email is written.

## shipping_db (PostgreSQL)

Added in M12. Created by `infra/postgres/add-databases.sh`, like `notifications_db`.

### `shipments`

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | Primary key |
| `order_id` | uuid | Unique: one shipment per order |
| `customer_id` | uuid | Required |
| `tracking_number` | varchar(16) | Unique, such as `SB0123456789IN` |
| `status` | varchar(16) | `preparing`, `packed`, `shipped`, `delivered` |
| `next_change_at` | timestamptz | When the simulation moves it on; null once delivered |
| `correlation_id` | uuid | Required |
| `created_at`, `updated_at` | timestamptz | Required |
| `packed_at`, `shipped_at`, `delivered_at` | timestamptz | Set as the parcel moves |

Index: partial on `next_change_at` where `status != 'delivered'`. No address or name is stored.

### `shipment_events`

The outbox: each event is saved in the same transaction as the change it reports, and published afterwards.

| Column | Type | Rules |
|---|---|---|
| `event_id` | uuid | Primary key |
| `shipment_id` | uuid | References `shipments` |
| `payload` | jsonb | The whole event |
| `created_at` | timestamptz | Required |
| `published_at` | timestamptz | Null until RabbitMQ has stored it |

Index: partial on `created_at` where `published_at is null`.
