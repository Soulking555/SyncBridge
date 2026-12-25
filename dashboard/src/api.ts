/** Calls to the Engine's operator API. The dashboard calls nothing else (ADR-008). */

export type WorkflowStatus =
  | "in_progress"
  | "awaiting_payment"
  | "compensating"
  | "completed"
  | "cancelled"
  | "failed";

export const WORKFLOW_STATUSES: WorkflowStatus[] = [
  "in_progress",
  "awaiting_payment",
  "compensating",
  "completed",
  "cancelled",
  "failed",
];

export interface Operator {
  username: string;
}

export interface Workflow {
  id: string;
  order_id: string;
  status: WorkflowStatus;
  outcome_reason: string | null;
  needs_manual_review: boolean;
  correlation_id: string;
  started_at: string;
  updated_at: string;
  finished_at: string | null;
}

export interface Step {
  step: string;
  status: string;
  attempts: number;
  last_error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface Activity {
  step: string | null;
  target_service: string | null;
  outcome: string;
  attempt: number;
  duration_ms: number | null;
  message: string;
  created_at: string;
}

export interface FailedMessage {
  id: string;
  event_id: string | null;
  workflow_id: string | null;
  order_id: string | null;
  event_type: string | null;
  source_queue: string;
  error: string;
  attempts: number;
  status: "open" | "retried";
  failed_at: string;
  retried_at: string | null;
  retried_by: string | null;
  can_retry: boolean;
}

export interface WorkflowDetail extends Workflow {
  steps: Step[];
  activity: Activity[];
  failed_messages: FailedMessage[];
}

export interface Shipment {
  tracking_number: string;
  status: "preparing" | "packed" | "shipped" | "delivered";
  created_at: string;
  packed_at: string | null;
  shipped_at: string | null;
  delivered_at: string | null;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface Summary {
  window: string;
  total: number;
  by_status: Record<WorkflowStatus, number>;
  success_rate: number | null;
  average_duration_ms: number | null;
  open_failed_messages: number;
  needs_manual_review: number;
}

export interface ServiceHealth {
  name: string;
  status: "up" | "down";
}

export interface DemoOptions {
  customers: { id: string; name: string }[];
  products: {
    sku: string;
    name: string;
    unit_price_minor: number;
    currency: string;
    on_hand: number;
  }[];
  payment_tokens: { token: string; description: string }[];
}

export interface DemoOrder {
  customer_id: string;
  items: { sku: string; quantity: number }[];
  payment_token: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  /** Seconds to wait, when the Engine says so. */
  readonly retryAfter: number | null;

  constructor(status: number, code: string, message: string, retryAfter: number | null = null) {
    super(message);
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

type Params = Record<string, string | number | null | undefined>;

function query(params: Params): string {
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(name, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; headers?: Record<string, string> } = {},
): Promise<T> {
  const headers: Record<string, string> = { ...options.headers };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method: options.method ?? "GET",
      credentials: "same-origin",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "The Engine could not be reached. Is it running?");
  }
  if (response.status === 204) return undefined as T;
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    const error = (data as { error?: { code?: unknown; message?: unknown } } | null)?.error;
    const wait = response.headers.get("Retry-After");
    throw new ApiError(
      response.status,
      typeof error?.code === "string" ? error.code : "HTTP_ERROR",
      typeof error?.message === "string"
        ? error.message
        : `The Engine answered ${response.status}.`,
      wait ? Number(wait) : null,
    );
  }
  return data as T;
}

export const api = {
  login: (username: string, password: string) =>
    request<Operator>("/auth/login", { method: "POST", body: { username, password } }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  me: () => request<Operator>("/auth/me"),
  summary: (window: string) => request<Summary>(`/monitoring/summary${query({ window })}`),
  services: () => request<{ services: ServiceHealth[] }>("/monitoring/services"),
  workflows: (params: { status?: string; order_id?: string; cursor?: string | null }) =>
    request<Page<Workflow>>(`/workflows${query(params)}`),
  workflow: (id: string) => request<WorkflowDetail>(`/workflows/${encodeURIComponent(id)}`),
  shipment: (id: string) =>
    request<{ shipment: Shipment | null }>(`/workflows/${encodeURIComponent(id)}/shipment`),
  failedMessages: (params: { status?: string; cursor?: string | null }) =>
    request<Page<FailedMessage>>(`/failed-messages${query(params)}`),
  retry: (id: string) =>
    request<FailedMessage>(`/failed-messages/${encodeURIComponent(id)}/retry`, { method: "POST" }),
  demoOptions: () => request<DemoOptions>("/demo/options"),
  placeDemoOrder: (order: DemoOrder, key: string) =>
    request<{ id: string; status: string }>("/demo/orders", {
      method: "POST",
      body: order,
      headers: { "Idempotency-Key": key },
    }),
};
