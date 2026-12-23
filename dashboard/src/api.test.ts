import { ApiError, api } from "./api";
import { apiError, json, mockApi } from "./test/helpers";

test("an error answer becomes an ApiError with its code", async () => {
  mockApi({ "POST /api/v1/auth/login": apiError(401, "INVALID_CREDENTIALS", "Wrong.") }, false);
  const error = await api.login("operator", "x").catch((e: unknown) => e);
  expect(error).toBeInstanceOf(ApiError);
  expect(error).toMatchObject({ status: 401, code: "INVALID_CREDENTIALS", message: "Wrong." });
});

test("a refused sign-in says how long to wait", async () => {
  mockApi(
    {
      "POST /api/v1/auth/login": new Response(
        JSON.stringify({ error: { code: "TOO_MANY_ATTEMPTS", message: "Later." } }),
        { status: 429, headers: { "Retry-After": "120" } },
      ),
    },
    false,
  );
  await expect(api.login("operator", "x")).rejects.toMatchObject({ retryAfter: 120 });
});

test("an answer that is not JSON still gives a clear error", async () => {
  mockApi({ "GET /api/v1/monitoring/services": new Response("Bad gateway", { status: 502 }) });
  await expect(api.services()).rejects.toMatchObject({ status: 502, code: "HTTP_ERROR" });
});

test("no network gives a clear error", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
  await expect(api.services()).rejects.toMatchObject({ status: 0, code: "NETWORK_ERROR" });
});

test("sign-out has no body to read", async () => {
  mockApi({ "POST /api/v1/auth/logout": new Response(null, { status: 204 }) });
  await expect(api.logout()).resolves.toBeUndefined();
});

test("list filters are sent as query parameters", async () => {
  const calls = mockApi({ "GET /api/v1/workflows": json(200, { items: [], next_cursor: null }) });
  await api.workflows({ status: "failed", order_id: "", cursor: "abc" });
  expect(calls[0].url.searchParams.get("status")).toBe("failed");
  expect(calls[0].url.searchParams.has("order_id")).toBe(false);
  expect(calls[0].url.searchParams.get("cursor")).toBe("abc");
});
