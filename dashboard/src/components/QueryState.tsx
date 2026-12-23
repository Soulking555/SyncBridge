import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

/** Loading, error and empty states, the same on every page. */
export function QueryState<T>({
  query,
  isEmpty,
  empty,
  children,
}: {
  query: Pick<UseQueryResult<T>, "data" | "error" | "isPending" | "refetch" | "isFetching">;
  isEmpty?: (data: T) => boolean;
  empty?: ReactNode;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) {
    return (
      <p className="muted" aria-live="polite">
        Loading…
      </p>
    );
  }
  if (query.error) {
    return (
      <div className="notice error" role="alert">
        <p>{query.error.message}</p>
        <button type="button" onClick={() => query.refetch()} disabled={query.isFetching}>
          Try again
        </button>
      </div>
    );
  }
  const data = query.data as T;
  if (isEmpty?.(data)) return <p className="muted">{empty}</p>;
  return <>{children(data)}</>;
}
