import { useInfiniteQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { WORKFLOW_STATUSES, api } from "../api";
import { QueryState } from "../components/QueryState";
import { StatusBadge } from "../components/StatusBadge";
import { formatTime, statusLabel } from "../format";

export function WorkflowsPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const orderId = params.get("order_id") ?? "";
  const [orderInput, setOrderInput] = useState(orderId);
  const workflows = useInfiniteQuery({
    queryKey: ["workflows", status, orderId],
    queryFn: ({ pageParam }) => api.workflows({ status, order_id: orderId, cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    refetchInterval: 5000,
  });

  function filter(name: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    setParams(next);
  }

  function search(event: FormEvent) {
    event.preventDefault();
    filter("order_id", orderInput.trim());
  }

  return (
    <>
      <h1>Orders</h1>
      <form className="filters" onSubmit={search}>
        <label className="inline">
          Status
          <select value={status} onChange={(event) => filter("status", event.target.value)}>
            <option value="">All</option>
            {WORKFLOW_STATUSES.map((value) => (
              <option key={value} value={value}>
                {statusLabel(value)}
              </option>
            ))}
          </select>
        </label>
        <label className="inline">
          Order ID
          <input value={orderInput} onChange={(event) => setOrderInput(event.target.value)} />
        </label>
        <button type="submit">Search</button>
      </form>
      <QueryState
        query={workflows}
        isEmpty={(data) => data.pages[0].items.length === 0}
        empty="No orders match."
      >
        {(data) => (
          <>
            <table>
              <caption className="visually-hidden">Orders, newest first</caption>
              <thead>
                <tr>
                  <th scope="col">Order</th>
                  <th scope="col">Status</th>
                  <th scope="col">Reason</th>
                  <th scope="col">Started</th>
                  <th scope="col">Finished</th>
                </tr>
              </thead>
              <tbody>
                {data.pages.flatMap((page) =>
                  page.items.map((workflow) => (
                    <tr key={workflow.id}>
                      <td>
                        <Link to={`/workflows/${workflow.id}`} className="mono">
                          {workflow.order_id}
                        </Link>
                      </td>
                      <td>
                        <StatusBadge status={workflow.status} />
                        {workflow.needs_manual_review && (
                          <span className="badge warn">Needs manual review</span>
                        )}
                      </td>
                      <td>{workflow.outcome_reason ? statusLabel(workflow.outcome_reason) : "–"}</td>
                      <td>{formatTime(workflow.started_at)}</td>
                      <td>{formatTime(workflow.finished_at)}</td>
                    </tr>
                  )),
                )}
              </tbody>
            </table>
            {workflows.hasNextPage && (
              <button
                type="button"
                onClick={() => workflows.fetchNextPage()}
                disabled={workflows.isFetchingNextPage}
              >
                Load more
              </button>
            )}
          </>
        )}
      </QueryState>
    </>
  );
}
