import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router";
import { ApiError, api } from "../api";
import { useOperator } from "../auth";
import { ME } from "../queryClient";

function explain(error: Error): string {
  if (error instanceof ApiError && error.code === "INVALID_CREDENTIALS") {
    return "The username or password is wrong.";
  }
  if (error instanceof ApiError && error.code === "TOO_MANY_ATTEMPTS") {
    const minutes = Math.max(1, Math.ceil((error.retryAfter ?? 60) / 60));
    return `Too many failed sign-ins. Try again in ${minutes} minute${minutes === 1 ? "" : "s"}.`;
  }
  return error.message;
}

export function LoginPage() {
  const operator = useOperator();
  const client = useQueryClient();
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const signIn = useMutation({
    mutationFn: () => api.login(username, password),
    onSuccess: (signedIn) => {
      client.setQueryData(ME, signedIn);
      navigate(from, { replace: true });
    },
  });

  if (operator.data) return <Navigate to={from} replace />;

  function submit(event: FormEvent) {
    event.preventDefault();
    signIn.mutate();
  }

  return (
    <main id="main" className="login">
      <h1>Sign in</h1>
      <p className="muted">SyncBridge operator dashboard</p>
      <form onSubmit={submit}>
        <label htmlFor="username">Username</label>
        <input
          id="username"
          autoComplete="username"
          required
          value={username}
          onChange={(event) => setUsername(event.target.value)}
        />
        <label htmlFor="password">Password</label>
        <input
          id="password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        {signIn.error && (
          <p className="error-text" role="alert">
            {explain(signIn.error)}
          </p>
        )}
        <button type="submit" disabled={signIn.isPending}>
          Sign in
        </button>
      </form>
    </main>
  );
}
