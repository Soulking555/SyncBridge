import { useQuery } from "@tanstack/react-query";
import { Navigate, Outlet, useLocation } from "react-router";
import { ApiError, api } from "./api";
import { QueryState } from "./components/QueryState";
import { ME } from "./queryClient";

export function useOperator() {
  return useQuery({
    queryKey: ME,
    queryFn: async () => {
      try {
        return await api.me();
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null;
        throw error;
      }
    },
    staleTime: Infinity,
  });
}

/** Shows its pages only to a signed-in operator. */
export function RequireAuth() {
  const operator = useOperator();
  const location = useLocation();
  return (
    <QueryState query={operator}>
      {(data) =>
        data ? <Outlet /> : <Navigate to="/login" replace state={{ from: location.pathname }} />
      }
    </QueryState>
  );
}
