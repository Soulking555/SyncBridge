import { Link } from "react-router";
import type { FailedMessage } from "../api";
import { formatTime } from "../format";
import { RetryButton } from "./RetryButton";
import { StatusBadge } from "./StatusBadge";

export function FailedMessageTable({
  messages,
  caption,
  showOrder = true,
}: {
  messages: FailedMessage[];
  caption: string;
  showOrder?: boolean;
}) {
  return (
    <table>
      <caption className="visually-hidden">{caption}</caption>
      <thead>
        <tr>
          <th scope="col">Failed</th>
          <th scope="col">Event</th>
          {showOrder && <th scope="col">Order</th>}
          <th scope="col">Error</th>
          <th scope="col">Attempts</th>
          <th scope="col">Status</th>
          <th scope="col">Action</th>
        </tr>
      </thead>
      <tbody>
        {messages.map((message) => (
          <tr key={message.id}>
            <td>{formatTime(message.failed_at)}</td>
            <td>{message.event_type ?? "Unreadable"}</td>
            {showOrder && (
              <td>
                {message.workflow_id ? (
                  <Link to={`/workflows/${message.workflow_id}`} className="mono">
                    {message.order_id}
                  </Link>
                ) : (
                  <span className="mono">{message.order_id ?? "–"}</span>
                )}
              </td>
            )}
            <td>{message.error}</td>
            <td>{message.attempts}</td>
            <td>
              <StatusBadge status={message.status} />
              {message.retried_by && (
                <span className="muted"> by {message.retried_by}</span>
              )}
            </td>
            <td>
              <RetryButton message={message} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
