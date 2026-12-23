import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { apiError, mockApi, renderAt } from "../test/helpers";

const SUMMARY = {
  window: "24h", total: 0, success_rate: null, average_duration_ms: null,
  open_failed_messages: 0, needs_manual_review: 0,
  by_status: { in_progress: 0, awaiting_payment: 0, compensating: 0, completed: 0, cancelled: 0, failed: 0 },
};

test("a visitor who is not signed in is sent to sign in", async () => {
  mockApi({}, false);
  renderAt("/workflows");
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
});

test("a wrong password is reported, and the right one opens the overview", async () => {
  let signedIn = false;
  mockApi(
    {
      "GET /api/v1/auth/me": () =>
        signedIn ? { username: "operator" } : apiError(401, "UNAUTHENTICATED"),
      "POST /api/v1/auth/login": (init: RequestInit) => {
        const { password } = JSON.parse(String(init.body));
        if (password !== "right") return apiError(401, "INVALID_CREDENTIALS");
        signedIn = true;
        return { username: "operator" };
      },
      "GET /api/v1/monitoring/summary": SUMMARY,
    },
    false,
  );
  const user = userEvent.setup();
  renderAt("/login");
  await user.type(await screen.findByLabelText("Username"), "operator");
  await user.type(screen.getByLabelText("Password"), "wrong");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("username or password is wrong");

  await user.clear(screen.getByLabelText("Password"));
  await user.type(screen.getByLabelText("Password"), "right{Enter}");
  expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
});

test("too many failed sign-ins say when to try again", async () => {
  mockApi(
    {
      "POST /api/v1/auth/login": new Response(
        JSON.stringify({ error: { code: "TOO_MANY_ATTEMPTS", message: "Later." } }),
        { status: 429, headers: { "Retry-After": "600" } },
      ),
    },
    false,
  );
  const user = userEvent.setup();
  renderAt("/login");
  await user.type(await screen.findByLabelText("Username"), "operator");
  await user.type(screen.getByLabelText("Password"), "x{Enter}");
  expect(await screen.findByRole("alert")).toHaveTextContent("10 minutes");
});

test("signing out returns to the sign-in page", async () => {
  let signedIn = true;
  mockApi({
    "GET /api/v1/auth/me": () =>
      signedIn ? { username: "operator" } : apiError(401, "UNAUTHENTICATED"),
    "POST /api/v1/auth/logout": () => {
      signedIn = false;
      return new Response(null, { status: 204 });
    },
    "GET /api/v1/monitoring/summary": SUMMARY,
  });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Sign out" }));
  await waitFor(() => expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument());
});

test("an expired session anywhere returns to the sign-in page", async () => {
  mockApi({ "GET /api/v1/monitoring/summary": apiError(401, "UNAUTHENTICATED") });
  renderAt("/");
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
});
