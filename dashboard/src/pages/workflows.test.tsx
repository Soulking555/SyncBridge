import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FAILURE, WORKFLOW, apiError, json, mockApi, renderAt } from "../test/helpers";

test("an empty list says so", async () => {
  mockApi({ "GET /api/v1/workflows": { items: [], next_cursor: null } });
  renderAt("/workflows");
  expect(await screen.findByText("No orders match.")).toBeInTheDocument();
});

test("workflows are listed, and those needing a person are marked", async () => {
  const review = { ...WORKFLOW, id: "a", order_id: "b", status: "failed", needs_manual_review: true };
  mockApi({ "GET /api/v1/workflows": { items: [WORKFLOW, review], next_cursor: null } });
  renderAt("/workflows");
  expect(await screen.findByText("Needs manual review")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: WORKFLOW.order_id })).toHaveAttribute(
    "href",
    `/workflows/${WORKFLOW.id}`,
  );
});

test("the list can be filtered and loads more pages", async () => {
  const calls = mockApi({
    "GET /api/v1/workflows": (_: RequestInit, url: URL) =>
      url.searchParams.get("cursor")
        ? { items: [{ ...WORKFLOW, id: "b", order_id: "second-page" }], next_cursor: null }
        : { items: [WORKFLOW], next_cursor: "next" },
  });
  const user = userEvent.setup();
  renderAt("/workflows");
  await user.click(await screen.findByRole("button", { name: "Load more" }));
  expect(await screen.findByText("second-page")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("Status"), "failed");
  await vi.waitFor(() =>
    expect(calls.some((call) => call.url.searchParams.get("status") === "failed")).toBe(true),
  );
});

test("a workflow shows its steps, activity and failed messages, which can be retried", async () => {
  const calls = mockApi({
    [`GET /api/v1/workflows/${WORKFLOW.id}`]: {
      ...WORKFLOW,
      status: "failed",
      outcome_reason: "step_failed",
      steps: [
        { step: "payment_requested", status: "failed", attempts: 4, last_error: "Answered 503",
          started_at: WORKFLOW.started_at, finished_at: null },
      ],
      activity: [
        { step: "payment_requested", target_service: "payment-service", outcome: "retrying",
          attempt: 1, duration_ms: 12, message: "Answered 503", created_at: WORKFLOW.started_at },
      ],
      failed_messages: [FAILURE],
    },
    [`POST /api/v1/failed-messages/${FAILURE.id}/retry`]: {
      ...FAILURE, status: "retried", retried_by: "operator", can_retry: false,
    },
  });
  const user = userEvent.setup();
  renderAt(`/workflows/${WORKFLOW.id}`);
  const steps = await screen.findByRole("table", { name: "Steps" });
  expect(within(steps).getByText("Payment requested")).toBeInTheDocument();
  expect(within(screen.getByRole("table", { name: "Activity" })).getByText("Retrying"))
    .toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByRole("status")).toHaveTextContent("sent back");
  expect(calls.some((call) => call.method === "POST")).toBe(true);
});

test("a workflow that does not exist says so", async () => {
  mockApi({ [`GET /api/v1/workflows/${WORKFLOW.id}`]: apiError(404, "NOT_FOUND", "No such workflow.") });
  renderAt(`/workflows/${WORKFLOW.id}`);
  expect(await screen.findByRole("alert")).toHaveTextContent("No such workflow.");
});

test("failed messages can be retried once; others cannot", async () => {
  const unreadable = { ...FAILURE, id: "x", event_type: null, can_retry: false };
  mockApi({
    "GET /api/v1/failed-messages": { items: [FAILURE, unreadable], next_cursor: null },
    [`POST /api/v1/failed-messages/${FAILURE.id}/retry`]: json(
      409,
      { error: { code: "ALREADY_RETRIED", message: "This message was already retried." } },
    ),
  });
  const user = userEvent.setup();
  renderAt("/failed-messages");
  const buttons = await screen.findAllByRole("button", { name: "Retry" });
  expect(buttons[1]).toBeDisabled();
  await user.click(buttons[0]);
  expect(await screen.findByRole("alert")).toHaveTextContent("already retried");
});

test("a workflow shows where its parcel is", async () => {
  mockApi({
    [`GET /api/v1/workflows/${WORKFLOW.id}`]: {
      ...WORKFLOW, status: "completed", steps: [], activity: [], failed_messages: [],
    },
    [`GET /api/v1/workflows/${WORKFLOW.id}/shipment`]: {
      shipment: {
        tracking_number: "SB0123456789IN", status: "shipped", created_at: WORKFLOW.started_at,
        packed_at: WORKFLOW.started_at, shipped_at: WORKFLOW.started_at, delivered_at: null,
      },
    },
  });
  renderAt(`/workflows/${WORKFLOW.id}`);
  const shipment = await screen.findByRole("region", { name: "Shipment" });
  expect(await within(shipment).findByText("SB0123456789IN")).toBeInTheDocument();
  expect(within(shipment).getByText("Shipped", { selector: ".badge" })).toBeInTheDocument();
});

test("an order without a parcel says so", async () => {
  mockApi({
    [`GET /api/v1/workflows/${WORKFLOW.id}`]: { ...WORKFLOW, steps: [], activity: [], failed_messages: [] },
    [`GET /api/v1/workflows/${WORKFLOW.id}/shipment`]: { shipment: null },
  });
  renderAt(`/workflows/${WORKFLOW.id}`);
  expect(await screen.findByText("Nothing has been shipped for this order.")).toBeInTheDocument();
});
