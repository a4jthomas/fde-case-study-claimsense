import Link from "next/link";
import { logout } from "@/app/login/actions";
import type { Me } from "@/lib/api";
import { cn, QUEUE_LABEL, QUEUE_TONE } from "@/lib/format";

export function Shell({ me, children }: { me: Me; children: React.ReactNode }) {
  return (
    <div className="min-h-screen">
      <header className="bg-cs-darkest text-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-3">
          <Link href="/" className="text-lg font-semibold tracking-tight">
            ClaimSense <span className="font-normal text-cs-gold">Console</span>
          </Link>
          <form action={logout} className="flex items-center gap-3 text-sm">
            <span className="text-white/80">
              {me.adjuster} <span className="rounded bg-white/10 px-1.5 py-0.5 text-xs uppercase tracking-wide">{me.role}</span>
            </span>
            <button className="rounded-md px-2 py-1 text-white/80 hover:bg-white/10">Sign out</button>
          </form>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-6">{children}</main>
    </div>
  );
}

export function Card({ title, children, className }: { title?: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn("rounded-xl bg-white p-5 shadow-card ring-1 ring-cs-line", className)}>
      {title && <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-cs-muted">{title}</h2>}
      {children}
    </section>
  );
}

export function Kpi({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <Card>
      <div className="text-xs font-medium uppercase tracking-wide text-cs-muted">{label}</div>
      <div className="tnum mt-1 text-3xl font-semibold">{value}</div>
      {hint && <div className="mt-1 text-xs text-cs-muted">{hint}</div>}
    </Card>
  );
}

export function Pill({ children, tone }: { children: React.ReactNode; tone: string }) {
  return (
    <span className={cn("inline-flex items-center rounded-md px-2 py-0.5 text-xs font-semibold ring-1 ring-inset", tone)}>{children}</span>
  );
}

export function QueueBadge({ queue }: { queue: string | undefined }) {
  if (!queue) return <Pill tone="bg-slate-50 text-slate-600 ring-slate-200">Not triaged</Pill>;
  return <Pill tone={QUEUE_TONE[queue] ?? "bg-slate-50 text-slate-600 ring-slate-200"}>{QUEUE_LABEL[queue] ?? queue}</Pill>;
}

export function DecisionBadge({ decision }: { decision: string | undefined }) {
  if (!decision) return <span className="text-xs text-cs-muted">Awaiting a person</span>;
  const tone =
    decision === "APPROVED" ? "bg-emerald-50 text-emerald-700 ring-emerald-200" : decision === "DENIED" ? "bg-rose-50 text-rose-700 ring-rose-200" : "bg-amber-50 text-amber-700 ring-amber-200";
  return <Pill tone={tone}>{decision.charAt(0) + decision.slice(1).toLowerCase()}</Pill>;
}

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-wide text-cs-muted">{label}</dt>
      <dd className="mt-0.5 text-sm">{children}</dd>
    </div>
  );
}
