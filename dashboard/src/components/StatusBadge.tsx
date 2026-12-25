import { statusLabel } from "../format";

const TONES: Record<string, string> = {
  completed: "good",
  succeeded: "good",
  up: "good",
  retried: "good",
  delivered: "good",
  failed: "bad",
  down: "bad",
  open: "bad",
  cancelled: "neutral",
  skipped: "neutral",
};

export function StatusBadge({ status }: { status: string }) {
  return <span className={`badge ${TONES[status] ?? "busy"}`}>{statusLabel(status)}</span>;
}
