import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { WORKFLOW_STATUSES, api } from "../api";
import { QueryState } from "../components/QueryState";
import { formatDuration, statusLabel } from "../format";

const PERIODS = [
  { value: "1h", label: "Last hour" },
  { value: "24h", label: "Last 24 hours" },
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
];

function Card({ label, value, to }: { label: string; value: string | number; to?: string }) {
  return (
    <div className="card">
      <span className="label">{label}</span>
      <strong>{to ? <Link to={to}>{value}</Link> : value}</strong>
    </div>
  );
}

export function OverviewPage() {
  const [window, setWindow] = useState("24h");
  const summary = useQuery({
    queryKey: ["summary", window],
    queryFn: () => api.summary(window),
    refetchInterval: 5000,
  });
  return (
    <>
      <div className="heading-row">
        <h1>Overview</h1>
        <label className="inline">
          Period
          <select value={window} onChange={(event) => setWindow(event.target.value)}>
            {PERIODS.map((period) => (
              <option key={period.value} value={period.value}>
                {period.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <QueryState query={summary}>
        {(data) => (
          <>
            <section className="cards" aria-label="Orders in this period">
              <Card label="Orders" value={data.total} />
              <Card
                label="Success rate"
                value={data.success_rate === null ? "–" : `${Math.round(data.success_rate * 100)}%`}
              />
              <Card label="Average time to complete" value={formatDuration(data.average_duration_ms)} />
            </section>
            <section className="cards" aria-label="Needs attention">
              <Card
                label="Open failed messages"
                value={data.open_failed_messages}
                to="/failed-messages"
              />
              <Card
                label="Needs manual review"
                value={data.needs_manual_review}
                to="/workflows?status=failed"
              />
            </section>
            <h2>By status</h2>
            <section className="cards small" aria-label="Orders by status">
              {WORKFLOW_STATUSES.map((status) => (
                <Card
                  key={status}
                  label={statusLabel(status)}
                  value={data.by_status[status] ?? 0}
                  to={`/workflows?status=${status}`}
                />
              ))}
            </section>
          </>
        )}
      </QueryState>
    </>
  );
}
