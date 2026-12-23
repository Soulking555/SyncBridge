import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useRef, useState } from "react";
import { Link } from "react-router";
import { type DemoOptions, api } from "../api";
import { QueryState } from "../components/QueryState";
import { StatusBadge } from "../components/StatusBadge";
import { formatMoney } from "../format";

const SETTLED = ["completed", "cancelled", "failed"];

function newKey(): string {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** Shows the order's progress once the Engine has picked it up. */
function FollowOrder({ orderId }: { orderId: string }) {
  const found = useQuery({
    queryKey: ["workflows", "", orderId],
    queryFn: () => api.workflows({ order_id: orderId }),
    select: (page) => page.items[0] ?? null,
    refetchInterval: (query) => {
      const workflow = query.state.data?.items[0];
      return workflow && SETTLED.includes(workflow.status) ? false : 1000;
    },
  });
  return (
    <section className="notice" aria-live="polite">
      <p>
        Order <span className="mono">{orderId}</span> was placed.
      </p>
      {found.data ? (
        <p>
          <StatusBadge status={found.data.status} />{" "}
          <Link to={`/workflows/${found.data.id}`}>Follow this order</Link>
        </p>
      ) : (
        <p className="muted">Waiting for the Engine to pick up the order…</p>
      )}
    </section>
  );
}

function DemoForm({ options }: { options: DemoOptions }) {
  const [customer, setCustomer] = useState(options.customers[0].id);
  const [sku, setSku] = useState(options.products[0].sku);
  const [quantity, setQuantity] = useState("1");
  const [token, setToken] = useState(options.payment_tokens[0]?.token ?? "tok_success");
  const [placed, setPlaced] = useState<string | null>(null);
  // Sending the same order again, after an error, must not place it twice. The key changes
  // only when the order changes or has been placed.
  const key = useRef<string | null>(null);

  const place = useMutation({
    mutationFn: () => {
      key.current ??= newKey();
      return api.placeDemoOrder(
        {
          customer_id: customer,
          items: [{ sku, quantity: Number(quantity) }],
          payment_token: token,
        },
        key.current,
      );
    },
    onSuccess: (order) => {
      key.current = null;
      setPlaced(order.id);
    },
  });

  function change(set: (value: string) => void) {
    return (value: string) => {
      key.current = null;
      set(value);
    };
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    place.mutate();
  }

  return (
    <>
      <form className="stack" onSubmit={submit}>
        <label htmlFor="customer">Customer</label>
        <select id="customer" value={customer} onChange={(e) => change(setCustomer)(e.target.value)}>
          {options.customers.map((choice) => (
            <option key={choice.id} value={choice.id}>
              {choice.name}
            </option>
          ))}
        </select>
        <label htmlFor="product">Product</label>
        <select id="product" value={sku} onChange={(e) => change(setSku)(e.target.value)}>
          {options.products.map((product) => (
            <option key={product.sku} value={product.sku}>
              {product.name} ({product.sku}), {formatMoney(product.unit_price_minor)},{" "}
              {product.on_hand} in stock
            </option>
          ))}
        </select>
        <label htmlFor="quantity">Quantity</label>
        <input
          id="quantity"
          type="number"
          min={1}
          max={1000}
          required
          value={quantity}
          onChange={(e) => change(setQuantity)(e.target.value)}
        />
        <label htmlFor="token">Payment</label>
        <select id="token" value={token} onChange={(e) => change(setToken)(e.target.value)}>
          {options.payment_tokens.map((choice) => (
            <option key={choice.token} value={choice.token}>
              {choice.description}
            </option>
          ))}
        </select>
        {place.error && (
          <p className="error-text" role="alert">
            {place.error.message}
          </p>
        )}
        <button type="submit" disabled={place.isPending}>
          Place order
        </button>
      </form>
      {placed && <FollowOrder key={placed} orderId={placed} />}
    </>
  );
}

export function DemoPage() {
  const options = useQuery({ queryKey: ["demo-options"], queryFn: api.demoOptions });
  return (
    <>
      <h1>Demo order</h1>
      <p className="muted">
        Places an order through the Order Service, then follows it. Payments are simulated: pick
        how the payment should behave.
      </p>
      <QueryState
        query={options}
        isEmpty={(data) => data.customers.length === 0 || data.products.length === 0}
        empty="Create a customer and an active product first, for example with the Postman collection."
      >
        {(data) => <DemoForm options={data} />}
      </QueryState>
    </>
  );
}
