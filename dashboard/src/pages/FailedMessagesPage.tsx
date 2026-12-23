import { useInfiniteQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api";
import { FailedMessageTable } from "../components/FailedMessageTable";
import { QueryState } from "../components/QueryState";

export function FailedMessagesPage() {
  const [status, setStatus] = useState("open");
  const messages = useInfiniteQuery({
    queryKey: ["failed-messages", status],
    queryFn: ({ pageParam }) => api.failedMessages({ status, cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    refetchInterval: 5000,
  });
  return (
    <>
      <h1>Failed messages</h1>
      <p className="muted">
        Messages the Engine gave up on. Fix the cause, then retry: the message goes back to its
        queue and its order carries on.
      </p>
      <label className="inline">
        Show
        <select value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="open">Open</option>
          <option value="retried">Retried</option>
          <option value="">All</option>
        </select>
      </label>
      <QueryState
        query={messages}
        isEmpty={(data) => data.pages[0].items.length === 0}
        empty="No failed messages."
      >
        {(data) => (
          <>
            <FailedMessageTable
              caption="Failed messages, newest first"
              messages={data.pages.flatMap((page) => page.items)}
            />
            {messages.hasNextPage && (
              <button
                type="button"
                onClick={() => messages.fetchNextPage()}
                disabled={messages.isFetchingNextPage}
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
