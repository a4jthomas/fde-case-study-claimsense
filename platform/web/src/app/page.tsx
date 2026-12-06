import Link from "next/link";
import { apiCall, requireSession, type Claim, type Decision, type TriageResult } from "@/lib/api";
import { QUEUE_LABEL, QUEUE_ORDER, cn, pct, usd } from "@/lib/format";
import { Card, DecisionBadge, Kpi, QueueBadge, Shell } from "@/components/ui";

type Row = { claim: Claim; result?: TriageResult; decision?: Decision };

export default async function Dashboard() {
  const { key, me } = await requireSession();
  const list = await apiCall<{ claims: Claim[] }>("GET", "/claims", key);
  if (!list.ok) {
    return (
      <Shell me={me}>
        <Card>
          <p className="text-sm text-rose-700">Could not load claims: {list.message}</p>
        </Card>
      </Shell>
    );
  }

  // One request pair per claim (20 in the demo data). A 404 just means "none yet".
  const rows: Row[] = await Promise.all(
    list.data.claims.map(async (claim) => {
      const [r, d] = await Promise.all([
        apiCall<TriageResult>("GET", `/claims/${claim.claim_id}/triage-result`, key),
        apiCall<Decision & { claim_id: string }>("GET", `/claims/${claim.claim_id}/decision`, key),
      ]);
      return { claim, result: r.ok ? r.data : undefined, decision: d.ok ? d.data : undefined };
    })
  );

  const rank = (r: Row) => (r.result ? QUEUE_ORDER.indexOf(r.result.queue as (typeof QUEUE_ORDER)[number]) : 99);
  rows.sort((a, b) => Number(!!a.decision) - Number(!!b.decision) || rank(a) - rank(b) || a.claim.claim_id.localeCompare(b.claim.claim_id));

  const triaged = rows.filter((r) => r.result).length;
  const decided = rows.filter((r) => r.decision).length;
  const waiting = rows.filter((r) => r.result && !r.decision).length;
  const byQueue = (q: string) => rows.filter((r) => r.result?.queue === q).length;

  return (
    <Shell me={me}>
      <div className="mb-5">
        <h1 className="text-xl font-semibold tracking-tight">Claims queue</h1>
        <p className="text-sm text-cs-muted">
          {me.role === "lead" ? "All claims." : `Claims assigned to ${me.adjuster}.`} The agent only recommends; a person decides.
        </p>
      </div>

      <div className="mb-6 grid grid-cols-2 gap-4 md:grid-cols-4">
        <Kpi label="Claims" value={rows.length} />
        <Kpi label="Triaged by agent" value={triaged} hint={`${rows.length - triaged} not yet triaged`} />
        <Kpi label="Waiting for a person" value={waiting} />
        <Kpi label="Decided" value={decided} />
      </div>

      <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-5">
        {QUEUE_ORDER.map((q) => (
          <Card key={q} className="!p-4">
            <div className="text-xs uppercase tracking-wide text-cs-muted">{QUEUE_LABEL[q]}</div>
            <div className="tnum mt-1 text-2xl font-semibold">{byQueue(q)}</div>
          </Card>
        ))}
      </div>

      <Card className="!p-0 overflow-hidden">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 text-xs uppercase tracking-wide text-cs-muted">
            <tr>
              <th className="px-4 py-2.5">Claim</th>
              <th className="px-4 py-2.5">Incident</th>
              <th className="px-4 py-2.5">Agent queue</th>
              <th className="px-4 py-2.5 text-right">Payable</th>
              <th className="px-4 py-2.5 text-right">Confidence</th>
              <th className="px-4 py-2.5">Decision</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-cs-line">
            {rows.map(({ claim, result, decision }) => (
              <tr key={claim.claim_id} className={cn("hover:bg-slate-50", decision && "text-cs-muted")}>
                <td className="px-4 py-2.5">
                  <Link href={`/claims/${claim.claim_id}`} className="font-mono font-medium text-cs-deep hover:underline">
                    {claim.claim_id}
                  </Link>
                  <div className="text-xs text-cs-muted">{claim.assigned_adjuster}</div>
                </td>
                <td className="px-4 py-2.5">
                  {claim.incident_type}
                  <div className="text-xs text-cs-muted">
                    {claim.vehicle_year} {claim.vehicle_make} {claim.vehicle_model}
                  </div>
                </td>
                <td className="px-4 py-2.5">
                  <QueueBadge queue={result?.queue} />
                </td>
                <td className="tnum px-4 py-2.5 text-right">{result?.payment_status === "AUTO_APPROVED_WITHIN_AUTHORITY" ? usd(result.payable_usd) : <span className="text-cs-muted">held</span>}</td>
                <td className="tnum px-4 py-2.5 text-right">{result ? pct(result.confidence) : "—"}</td>
                <td className="px-4 py-2.5">
                  <DecisionBadge decision={decision?.decision} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <p className="p-6 text-sm text-cs-muted">No claims are assigned to this key.</p>}
      </Card>
    </Shell>
  );
}
