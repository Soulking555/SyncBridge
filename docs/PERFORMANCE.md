# Performance results

Measured on 2026-12-23 with `uv run python scripts/measure_performance.py`, against the full Docker stack running locally.

**Computer:** Intel Core Ultra 7 255H, 15 GB memory, Windows 11; Docker had 16 CPUs and 8 GB. All 11 containers, the measuring script and a browser ran on the same machine.

## Results

| Target | Requirement | Measured (two runs) | Met |
|---|---|---|---|
| NFR-3 | `POST /orders` p95 under 300 ms at 10 requests per second | p95 **14 ms** and **15 ms**; p50 12 ms; slowest 19 ms; 0 of 300 failed in each run | Yes |
| NFR-4 | An order with immediate payment completes within 5 seconds | p95 **2.09 s** and **2.08 s**; p50 1.6 s; slowest 2.15 s (20 orders each run) | Yes |

## How it was measured

- **NFR-3:** 300 orders, sent at a steady 10 per second for 30 seconds, each timed from sending to the answer. One order was placed first and not counted, so that start-up costs are not measured.
- **NFR-4:** 20 orders placed one at a time, each timed from sending until the Engine API reported it `completed`, checked every 50 ms. The payment simulator settles `tok_success` about one second after the request, which is most of the time.
- p95 is the nearest-rank 95th percentile: 95% of requests took this long or less.

The end-to-end test `test_order_placed_from_the_dashboard_completes_within_5_seconds` checks NFR-4 again on every full test run.

## Limits

- One computer, not a production network. Calls between containers do not cross a real network.
- The databases were small, a few thousand rows.
- The script adds a customer, a product and about 320 orders each run. They are named "Measurement".
