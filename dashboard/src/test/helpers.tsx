import { QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { App } from "../App";
import { createQueryClient } from "../queryClient";

type Route = unknown | ((init: RequestInit, url: URL) => unknown);

export interface Call {
  method: string;
  url: URL;
  init: RequestInit;
}

export function json(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function apiError(status: number, code: string, message = "Refused."): Response {
  return json(status, { error: { code, message, details: [], correlation_id: "c" } });
}

/** Answers the dashboard's calls by "METHOD /path". A route may return a Response, or data
 * that is sent as JSON with status 200. Unknown routes answer 404. */
export function mockApi(routes: Record<string, Route>, signedIn = true): Call[] {
  const calls: Call[] = [];
  const all: Record<string, Route> = signedIn
    ? { "GET /api/v1/auth/me": { username: "operator" }, ...routes }
    : { "GET /api/v1/auth/me": apiError(401, "UNAUTHENTICATED"), ...routes };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), "http://localhost");
      const method = init.method ?? "GET";
      calls.push({ method, url, init });
      const route = all[`${method} ${url.pathname}`];
      if (route === undefined) return apiError(404, "NOT_FOUND");
      const result = typeof route === "function" ? await route(init, url) : route;
      // A Response can be read once, so each call gets a copy.
      return result instanceof Response ? result.clone() : json(200, result);
    }),
  );
  return calls;
}

export function renderAt(path: string) {
  const client = createQueryClient({ retry: false });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

export const WORKFLOW = {
  id: "11111111-1111-4111-8111-111111111111",
  order_id: "22222222-2222-4222-8222-222222222222",
  status: "completed",
  outcome_reason: null,
  needs_manual_review: false,
  correlation_id: "33333333-3333-4333-8333-333333333333",
  started_at: "2026-12-23T10:00:00Z",
  updated_at: "2026-12-23T10:00:03Z",
  finished_at: "2026-12-23T10:00:03Z",
};

export const FAILURE = {
  id: "44444444-4444-4444-8444-444444444444",
  event_id: "55555555-5555-4555-8555-555555555555",
  workflow_id: WORKFLOW.id,
  order_id: WORKFLOW.order_id,
  event_type: "order.created",
  source_queue: "integration.order-created",
  error: "Answered 503",
  attempts: 4,
  status: "open",
  failed_at: "2026-12-23T10:02:40Z",
  retried_at: null,
  retried_by: null,
  can_retry: true,
};
