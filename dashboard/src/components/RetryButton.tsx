import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FailedMessage, api } from "../api";

/** Sends a failed message back to its queue. The Engine allows it once. */
export function RetryButton({ message }: { message: FailedMessage }) {
  const client = useQueryClient();
  const retry = useMutation({
    mutationFn: () => api.retry(message.id),
    onSuccess: () => {
      for (const key of ["failed-messages", "workflow", "workflows", "summary"]) {
        client.invalidateQueries({ queryKey: [key] });
      }
    },
  });
  const reason = message.can_retry
    ? undefined
    : message.status === "retried"
      ? "Already retried"
      : "This message cannot be read, so it has nowhere to go back to";
  return (
    <span className="retry">
      <button
        type="button"
        onClick={() => retry.mutate()}
        disabled={!message.can_retry || retry.isPending || retry.isSuccess}
        title={reason}
      >
        {retry.isPending ? "Retrying…" : "Retry"}
      </button>
      {retry.isSuccess && (
        <span role="status" className="ok">
          Message sent back to its queue.
        </span>
      )}
      {retry.error && (
        <span role="alert" className="error-text">
          {retry.error.message}
        </span>
      )}
    </span>
  );
}
