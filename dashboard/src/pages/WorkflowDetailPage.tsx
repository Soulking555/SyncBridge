import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";
import { api } from "../api";
import { FailedMessageTable } from "../components/FailedMessageTable";
import { QueryState } from "../components/QueryState";
import { StatusBadge } from "../components/StatusBadge";
import { formatDuration, formatTime, statusLabel } from "../format";

const SETTLED = ["completed", "cancelled"];

/** The simulated parcel. It moves after the order is completed, so it is followed separately. */
function ShipmentSection({ workflowId }: { workflowId: string }) {
  const shipment = useQuery({
    queryKey: ["shipment", workflowId],
    queryFn: () => api.shipment(workflowId),
    refetchInterval: (query) =>
      query.state.data?.shipment?.status === "delivered" ? false : 3000,
  });
  return (
    <section aria-labelledby="shipment-heading">
      <h2 id="shipment-heading">Shipment</h2>
      <QueryState
        query={shipment}
        isEmpty={(data) => data.shipment === null}
        empty="Nothing has been shipped for this order."
      >
        {({ shipment }) =>
          shipment && (
            <dl className="facts">
              <dt>Status</dt>
              <dd>
                <StatusBadge status={shipment.status} />
              </dd>
              <dt>Tracking number</dt>
              <dd className="mono">{shipment.tracking_number}</dd>
              <dt>Packed</dt>
              <dd>{formatTime(shipment.packed_at)}</dd>
              <dt>Shipped</dt>
              <dd>{formatTime(shipment.shipped_at)}</dd>
              <dt>Delivered</dt>
              <dd>{formatTime(shipment.delivered_at)}</dd>
            </dl>
          )
        }
      </QueryState>
    </section>
  );
}

export function WorkflowDetailPage() {
  const { id = "" } = useParams();
  const workflow = useQuery({
    queryKey: ["workflow", id],
    queryFn: () => api.workflow(id),
    // Follows an order until it settles.
    refetchInterval: (query) =>
      query.state.data && SETTLED.includes(query.state.data.status) ? false : 2000,
  });
  return (
    <>
      <p>
        <Link to="/workflows">← All orders</Link>
      </p>
      <QueryState query={workflow}>
        {(data) => (
          <>
            <h1>
              Order <span className="mono">{data.order_id}</span>
            </h1>
            <dl className="facts">
              <dt>Status</dt>
              <dd>
                <StatusBadge status={data.status} />
                {data.needs_manual_review && (
                  <span className="badge warn">Needs manual review</span>
                )}
              </dd>
              <dt>Reason</dt>
              <dd>{data.outcome_reason ? statusLabel(data.outcome_reason) : "–"}</dd>
              <dt>Started</dt>
              <dd>{formatTime(data.started_at)}</dd>
              <dt>Finished</dt>
              <dd>{formatTime(data.finished_at)}</dd>
              <dt>Correlation ID</dt>
              <dd className="mono">{data.correlation_id}</dd>
            </dl>
            {data.needs_manual_review && (
              <p className="notice warn">
                This order failed in a way a retry cannot fix, for example a payment that cannot
                be found. Check the payment in the Payment Service before deciding what to do.
              </p>
            )}

            <ShipmentSection workflowId={data.id} />

            <h2>Steps</h2>
            <table>
              <caption className="visually-hidden">Steps</caption>
              <thead>
                <tr>
                  <th scope="col">Step</th>
                  <th scope="col">Status</th>
                  <th scope="col">Attempts</th>
                  <th scope="col">Last error</th>
                </tr>
              </thead>
              <tbody>
                {data.steps.map((step) => (
                  <tr key={step.step}>
                    <td>{statusLabel(step.step)}</td>
                    <td>
                      <StatusBadge status={step.status} />
                    </td>
                    <td>{step.attempts}</td>
                    <td>{step.last_error ?? "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            {data.failed_messages.length > 0 && (
              <>
                <h2>Failed messages</h2>
                <FailedMessageTable
                  caption="Failed messages of this order"
                  messages={data.failed_messages}
                  showOrder={false}
                />
              </>
            )}

            <h2>Activity</h2>
            <table>
              <caption className="visually-hidden">Activity</caption>
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">Step</th>
                  <th scope="col">Service</th>
                  <th scope="col">Outcome</th>
                  <th scope="col">Attempt</th>
                  <th scope="col">Took</th>
                  <th scope="col">Message</th>
                </tr>
              </thead>
              <tbody>
                {data.activity.map((entry, index) => (
                  <tr key={index}>
                    <td>{formatTime(entry.created_at)}</td>
                    <td>{entry.step ? statusLabel(entry.step) : "–"}</td>
                    <td>{entry.target_service ?? "–"}</td>
                    <td>
                      <StatusBadge status={entry.outcome} />
                    </td>
                    <td>{entry.attempt}</td>
                    <td>{formatDuration(entry.duration_ms)}</td>
                    <td>{entry.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </QueryState>
    </>
  );
}
