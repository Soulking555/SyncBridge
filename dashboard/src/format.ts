const rupees = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });

/** Amounts are stored as whole paise. */
export function formatMoney(paise: number): string {
  return rupees.format(paise / 100);
}

export function formatDuration(milliseconds: number | null): string {
  if (milliseconds === null) return "–";
  if (milliseconds < 1000) return `${milliseconds} ms`;
  return `${(milliseconds / 1000).toFixed(1)} s`;
}

export function formatTime(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-IN") : "–";
}

/** "awaiting_payment" becomes "Awaiting payment". */
export function statusLabel(value: string): string {
  const words = value.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
