export const QUEUE_ORDER = ["SIU_REVIEW", "COVERAGE_REVIEW", "SENIOR_ADJUSTER", "ADJUSTER_REVIEW", "AUTO_APPROVE"] as const;

export const QUEUE_LABEL: Record<string, string> = {
  SIU_REVIEW: "SIU review",
  COVERAGE_REVIEW: "Coverage review",
  SENIOR_ADJUSTER: "Senior adjuster",
  ADJUSTER_REVIEW: "Adjuster review",
  AUTO_APPROVE: "Auto-approve",
};

// Queue tone: red where a person must look hardest, green only for the one auto-approve path.
export const QUEUE_TONE: Record<string, string> = {
  SIU_REVIEW: "bg-rose-50 text-rose-700 ring-rose-200",
  COVERAGE_REVIEW: "bg-amber-50 text-amber-700 ring-amber-200",
  SENIOR_ADJUSTER: "bg-orange-50 text-orange-700 ring-orange-200",
  ADJUSTER_REVIEW: "bg-sky-50 text-sky-700 ring-sky-200",
  AUTO_APPROVE: "bg-emerald-50 text-emerald-700 ring-emerald-200",
};

export const usd = (n: number | null | undefined) =>
  n === null || n === undefined ? "—" : n.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

export const pct = (n: number) => `${Math.round(n * 100)}%`;

export function when(iso: string | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

export const cn = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
