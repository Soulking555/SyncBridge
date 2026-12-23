import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { WORKFLOW, apiError, mockApi, renderAt } from "../test/helpers";

const OPTIONS = {
  customers: [{ id: "c1", name: "Ada" }],
  products: [{ sku: "KB-001", name: "Keyboard", unit_price_minor: 249900, currency: "INR", on_hand: 5 }],
  payment_tokens: [
    { token: "tok_success", description: "The payment succeeds" },
    { token: "tok_declined", description: "The payment is declined" },
  ],
};

test("a demo order is placed with a key that stays the same when it is sent again", async () => {
  let attempts = 0;
  const calls = mockApi({
    "GET /api/v1/demo/options": OPTIONS,
    "POST /api/v1/demo/orders": () =>
      ++attempts === 1
        ? apiError(503, "SERVICE_UNAVAILABLE", "The Order Service did not answer.")
        : { id: WORKFLOW.order_id, status: "pending" },
    "GET /api/v1/workflows": { items: [{ ...WORKFLOW, status: "awaiting_payment" }], next_cursor: null },
  });
  const user = userEvent.setup();
  renderAt("/demo");
  expect(await screen.findByRole("option", { name: /Keyboard/ })).toBeInTheDocument();
  expect(screen.getByText(/₹2,499\.00/)).toBeInTheDocument();
  await user.clear(screen.getByLabelText("Quantity"));
  await user.type(screen.getByLabelText("Quantity"), "2");
  await user.selectOptions(screen.getByLabelText("Payment"), "tok_declined");
  await user.click(screen.getByRole("button", { name: "Place order" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("did not answer");
  await user.click(screen.getByRole("button", { name: "Place order" }));
  expect(await screen.findByText("Awaiting payment")).toBeInTheDocument();

  const posts = calls.filter((call) => call.method === "POST");
  const keys = posts.map((call) => new Headers(call.init.headers).get("Idempotency-Key"));
  expect(keys[0]).toBeTruthy();
  expect(keys[1]).toBe(keys[0]);
  expect(JSON.parse(String(posts[0].init.body))).toEqual({
    customer_id: "c1",
    items: [{ sku: "KB-001", quantity: 2 }],
    payment_token: "tok_declined",
  });
  expect(screen.getByRole("link", { name: "Follow this order" })).toHaveAttribute(
    "href",
    `/workflows/${WORKFLOW.id}`,
  );
});

test("without customers or products, the form explains why it cannot be used", async () => {
  mockApi({ "GET /api/v1/demo/options": { ...OPTIONS, customers: [] } });
  renderAt("/demo");
  expect(await screen.findByText(/Create a customer/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Place order" })).not.toBeInTheDocument();
});
