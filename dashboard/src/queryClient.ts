import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";
import { ApiError } from "./api";

export const ME = ["me"] as const;

/** A 401 from any call means the session has ended, so the operator is shown as signed out
 * and the sign-in page appears. */
export function createQueryClient(options: { retry?: boolean | number } = {}): QueryClient {
  const signOutOn401 = (error: unknown) => {
    if (error instanceof ApiError && error.status === 401) client.setQueryData(ME, null);
  };
  const client: QueryClient = new QueryClient({
    queryCache: new QueryCache({ onError: signOutOn401 }),
    mutationCache: new MutationCache({ onError: signOutOn401 }),
    defaultOptions: {
      queries: {
        retry: (count, error) =>
          !(error instanceof ApiError && error.status < 500 && error.status > 0) &&
          count < Number(options.retry ?? 2),
        refetchOnWindowFocus: true,
      },
    },
  });
  return client;
}
