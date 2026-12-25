# Demo script

About 5 minutes. It shows an order going through every service, then a failure being fixed by an operator.

## Before

```powershell
docker compose up -d --build --wait
```

```powershell
uv run python scripts/seed_demo.py
```

The second command adds three customers and five products, each with 100 in stock. Running it again changes nothing.

Open <http://localhost:5173> and sign in as `operator` with `OPERATOR_PASSWORD` from `.env`.

## 1. An order that succeeds

1. Open **Demo order**. Choose Asha Rao, the mechanical keyboard and "The payment succeeds". Press **Place order**.
2. Within about two seconds the order shows **Completed**.

![Demo order completed](images/demo-order.jpg)

3. Press **Follow this order**. Each step is listed: payment requested, payment settled, order marked paid, stock deducted, order confirmed, customer synced, shipment requested, customer notified.
4. Watch the **Shipment** section: within about 20 seconds the parcel is packed, shipped and delivered, and two more steps appear.
5. Open the test inbox at <http://localhost:8025>. Asha has three emails: confirmed, on its way (with the tracking number) and delivered. A declined or cancelled order sends an email too.

![The order page with its shipment](images/order-shipment.jpg)

![Emails in the test inbox](images/test-inbox.jpg)

## 2. An order that fails, then is fixed

1. Place another order, this time choosing "The payment succeeds after a delay" (it settles after about 15 seconds).
2. While it waits, stop the Inventory Service:

   ```powershell
   docker compose stop inventory-service
   ```

3. **Services** shows inventory-service as Down. On the order's page, the stock step is retried, then fails. It takes about three minutes with the standard retry times.
4. Start the service again:

   ```powershell
   docker compose up -d --wait inventory-service
   ```

5. Open **Failed messages** and press **Retry**. The order carries on and completes.

![Order completed after a retry](images/order-retried.jpg)

## 3. The overview

**Overview** shows how many orders finished, the success rate, the average time, and anything waiting for a person.

![Overview](images/overview.jpg)

## Other things to show

- "The payment is declined, so the order is cancelled": nothing is taken from stock.
- A quantity larger than the stock: the payment is refunded and the order cancelled.
- `uv run python scripts/measure_performance.py` measures the two speed targets ([results](PERFORMANCE.md)).
