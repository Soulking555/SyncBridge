import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { apiError, mockApi, renderAt } from "../test/helpers";

const SUMMARY = {
  window: "24h", total: 12, success_rate: 0.8181, average_duration_ms: 1840,
  open_failed_messages: 2, needs_manual_review: 1,
  by_status: { in_progress: 0, awaiting_payment: 1, compensating: 0, completed: 9, cancelled: 1, failed: 1 },
};

test("the overview shows the summary", async () => {
  mockApi({ "GET /api/v1/monitoring/summary": SUMMARY });
  renderAt("/");
  expect(await screen.findByText("82%")).toBeInTheDocument();
  expect(screen.getByText("1.8 s")).toBeInTheDocument();
  const failures = screen.getByText("Open failed messages").closest("div")!;
  expect(within(failures).getByText("2")).toBeInTheDocument();
});

test("the overview's period can be changed", async () => {
  const calls = mockApi({ "GET /api/v1/monitoring/summary": SUMMARY });
  const user = userEvent.setup();
  renderAt("/");
  await screen.findByText("82%");
  await user.selectOptions(screen.getByLabelText("Period"), "7d");
  await vi.waitFor(() =>
    expect(calls.some((call) => call.url.searchParams.get("window") === "7d")).toBe(true),
  );
});

test("the overview shows a loading state, then an error that can be retried", async () => {
  let fail = true;
  mockApi({
    "GET /api/v1/monitoring/summary": () =>
      fail ? apiError(503, "SERVICE_UNAVAILABLE", "Down.") : SUMMARY,
  });
  const user = userEvent.setup();
  renderAt("/");
  expect(screen.getByText(/loading/i)).toBeInTheDocument();
  expect(await screen.findByRole("alert")).toHaveTextContent("Down.");
  fail = false;
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("82%")).toBeInTheDocument();
});

test("service health shows which parts are down", async () => {
  mockApi({
    "GET /api/v1/monitoring/services": {
      services: [
        { name: "order-service", status: "up" },
        { name: "inventory-service", status: "down" },
      ],
    },
  });
  renderAt("/services");
  const row = (await screen.findByText("inventory-service")).closest("tr")!;
  expect(within(row).getByText("Down")).toBeInTheDocument();
});

test("unknown pages say so", async () => {
  mockApi({});
  renderAt("/nowhere");
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
});
