import Link from "next/link";
import { notFound } from "next/navigation";
import { apiCall, requireSession, type Claim, type Decision, type Doc, type Policy, type TriageResult } from "@/lib/api";
import { pct, usd, when } from "@/lib/format";
import { Card, DecisionBadge, Field, Pill, QueueBadge, Shell } from "@/components/ui";
import { decide } from "./actions";

export default async function ClaimPage({ params, searchParams }: { params: { id: string }; searchParams: { error?: string; saved?: string } }) {
  const { key, me } = await requireSession();
  const id = params.id;
  const c = await apiCall<Claim>("GET", `/claims/${encodeURIComponent(id)}`, key);
  if (!c.ok) {
    if (c.status === 404) notFound();
    return (
      <Shell me={me}>
        <Card>
          <p className="text-sm text-rose-700">{c.status === 403 ? "This claim is not assigned to you." : c.message}</p>
          <Link href="/" className="mt-3 inline-block text-sm text-cs-deep hover:underline">
            ← Back to queue
          </Link>
        </Card>
      </Shell>
    );
  }
  const claim = c.data;
  const [pol, docs, res, dec] = await Promise.all([
    apiCall<Policy>("GET", `/policies/${encodeURIComponent(claim.policy_id)}`, key),
    apiCall<{ documents: Doc[] }>("GET", `/claims/${encodeURIComponent(id)}/documents`, key),
    apiCall<TriageResult>("GET", `/claims/${encodeURIComponent(id)}/triage-result`, key),
    apiCall<Decision>("GET", `/claims/${encodeURIComponent(id)}/decision`, key),
  ]);
  const result = res.ok ? res.data : undefined;
  const decision = dec.ok ? dec.data : undefined;
  const policy = pol.ok ? pol.data : undefined;
  const decideHere = decide.bind(null, id);

  return (
    <Shell me={me}>
      <Link href="/" className="text-sm text-cs-deep hover:underline">
        ← Claims queue
      </Link>
      <div className="mb-5 mt-2 flex flex-wrap items-center gap-3">
        <h1 className="font-mono text-xl font-semibold">{claim.claim_id}</h1>
        <QueueBadge queue={result?.queue} />
        <DecisionBadge decision={decision?.decision} />
        <span className="text-xs text-cs-muted">claim version {claim.version}</span>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card title="Agent recommendation">
            {result ? (
              <div className="space-y-3">
                <p className="text-sm leading-relaxed">{result.recommendation}</p>
                <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                  <Field label="Coverage">{result.coverage_verdict.replace("_", " ").toLowerCase()}</Field>
                  <Field label="Category">{result.category.toLowerCase()}</Field>
                  <Field label="Payment">
                    {result.payment_status === "AUTO_APPROVED_WITHIN_AUTHORITY" ? `${usd(result.payable_usd)} within authority` : "held for a person"}
                  </Field>
                  <Field label="Confidence">{pct(result.confidence)}</Field>
                </dl>
                {result.reasons.length > 0 && (
                  <div>
                    <div className="text-xs uppercase tracking-wide text-cs-muted">Why it was routed here</div>
                    <ul className="mt-1 list-disc pl-5 text-sm">
                      {result.reasons.map((r) => (
                        <li key={r}>{r}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {(result.missing_documents.length > 0 || result.pending_documents.length > 0) && (
                  <div className="flex flex-wrap gap-2 text-xs">
                    {result.missing_documents.map((d) => (
                      <Pill key={d} tone="bg-rose-50 text-rose-700 ring-rose-200">
                        missing: {d}
                      </Pill>
                    ))}
                    {result.pending_documents.map((d) => (
                      <Pill key={d} tone="bg-amber-50 text-amber-700 ring-amber-200">
                        OCR pending: {d}
                      </Pill>
                    ))}
                  </div>
                )}
                <div>
                  <div className="text-xs uppercase tracking-wide text-cs-muted">Policy citations</div>
                  {result.citations.length ? (
                    <ul className="mt-1 flex flex-wrap gap-2">
                      {result.citations.map((c) => (
                        <li key={c} className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs">
                          {c}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-sm text-cs-muted">None. No payment is recommended without one.</p>
                  )}
                </div>
                <p className="text-xs text-cs-muted">
                  Recorded {when(result.recorded_at)} · {result.result_id} · {result.rules_version}
                </p>
              </div>
            ) : (
              <div className="text-sm text-cs-muted">
                <p>The agent has not recorded a result for this claim.</p>
                <p className="mt-2">
                  Run <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs">claimsense-agent run --claim {claim.claim_id} --api --write</code>
                </p>
              </div>
            )}
          </Card>

          <Card title="Claim">
            <p className="mb-3 text-sm">{claim.incident_description}</p>
            <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Field label="Incident">
                {claim.incident_type} · {claim.incident_date}
              </Field>
              <Field label="Vehicle">
                {claim.vehicle_year} {claim.vehicle_make} {claim.vehicle_model}
              </Field>
              <Field label="Repair estimate">{usd(claim.repair_estimate_usd)}</Field>
              <Field label="Vehicle value">{usd(claim.vehicle_acv_usd)}</Field>
              <Field label="Damage">{claim.damage_description}</Field>
              <Field label="Injuries">{claim.injuries_reported ? "Yes" : "No"}</Field>
              <Field label="Police report">{claim.police_report_filed ? "Yes" : "No"}</Field>
              <Field label="Fraud score">{claim.fraud_risk_score.toFixed(2)}</Field>
            </dl>
          </Card>

          <Card title="Documents">
            {docs.ok && docs.data.documents.length ? (
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase tracking-wide text-cs-muted">
                  <tr>
                    <th className="py-1.5">Type</th>
                    <th>Description</th>
                    <th>Uploaded</th>
                    <th>OCR</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-cs-line">
                  {docs.data.documents.map((d) => (
                    <tr key={d.document_id}>
                      <td className="py-1.5 font-mono text-xs">{d.document_type}</td>
                      <td>{d.description}</td>
                      <td className="text-cs-muted">{d.upload_date}</td>
                      <td>{d.ocr_status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="text-sm text-cs-muted">No documents on file.</p>
            )}
          </Card>
        </div>

        <div className="space-y-4">
          <Card title="Your decision">
            {searchParams.saved && <p className="mb-3 rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-700 ring-1 ring-emerald-200">Decision recorded.</p>}
            {searchParams.error && <p className="mb-3 rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-rose-200">{searchParams.error}</p>}
            {decision ? (
              <div className="space-y-1 text-sm">
                <DecisionBadge decision={decision.decision} />
                <p>
                  by <b>{decision.decided_by}</b> · {when(decision.at)}
                </p>
                {decision.note && <p className="text-cs-muted">“{decision.note}”</p>}
                <p className="pt-2 text-xs text-cs-muted">The decision is final here. The agent can no longer write to this claim.</p>
              </div>
            ) : me.role === "agent" ? (
              <p className="text-sm text-cs-muted">This is an agent key. An agent can recommend but cannot record a decision; sign in with an adjuster key to decide.</p>
            ) : (
              <form action={decideHere} className="space-y-3">
                <p className="text-xs text-cs-muted">The agent only recommends. Recording a decision stops the agent from writing to this claim.</p>
                <textarea name="note" rows={3} maxLength={2000} placeholder="Note (optional)" className="w-full rounded-md border border-cs-line px-3 py-2 text-sm outline-none focus:border-cs focus:ring-2 focus:ring-cs/20" />
                <div className="grid grid-cols-3 gap-2">
                  <button name="decision" value="APPROVED" className="rounded-md bg-emerald-600 px-2 py-2 text-sm font-semibold text-white hover:bg-emerald-700">
                    Approve
                  </button>
                  <button name="decision" value="DENIED" className="rounded-md bg-rose-600 px-2 py-2 text-sm font-semibold text-white hover:bg-rose-700">
                    Deny
                  </button>
                  <button name="decision" value="REFERRED" className="rounded-md bg-slate-600 px-2 py-2 text-sm font-semibold text-white hover:bg-slate-700">
                    Refer
                  </button>
                </div>
              </form>
            )}
          </Card>

          <Card title="Policy">
            {policy ? (
              <dl className="space-y-3">
                <Field label="Policy">
                  <span className="font-mono">{String(policy.policy_id)}</span> · {String(policy.policy_status)}
                </Field>
                <Field label="Holder">
                  {String(policy.holder_first)} {String(policy.holder_last)}
                </Field>
                <Field label="Term">
                  {String(policy.policy_start)} to {String(policy.policy_end)}
                </Field>
                <Field label="Collision">{policy.collision_coverage ? `Yes, ${usd(Number(policy.collision_deductible_usd))} deductible` : "No"}</Field>
                <Field label="Comprehensive">{policy.comprehensive_coverage ? `Yes, ${usd(Number(policy.comprehensive_deductible_usd))} deductible` : "No"}</Field>
              </dl>
            ) : (
              <p className="text-sm text-rose-700">No policy found for {claim.policy_id}.</p>
            )}
          </Card>
        </div>
      </div>
    </Shell>
  );
}
