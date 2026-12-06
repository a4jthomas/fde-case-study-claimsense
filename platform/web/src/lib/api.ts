// Server-side client for the ClaimSense REST API. The API key lives in an httpOnly cookie and is
// only ever used here, on the server. The browser never sees it. All access control (scope,
// audit, idempotency) is the API's job; the console adds none of its own.
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

export const API_URL = (process.env.CLAIMSENSE_API_URL ?? "http://localhost:3200/api/v1").replace(/\/$/, "");
export const COOKIE = "cs_key";

export type Claim = {
  claim_id: string;
  policy_id: string;
  vehicle_vin: string;
  vehicle_year: number;
  vehicle_make: string;
  vehicle_model: string;
  vehicle_acv_usd: number;
  incident_date: string;
  incident_type: string;
  incident_description: string;
  damage_description: string;
  repair_estimate_usd: number;
  injuries_reported: boolean;
  police_report_filed: boolean;
  assigned_adjuster: string;
  prior_claims_12mo: number;
  fraud_risk_score: number;
  claim_status: string;
  created_at: string;
  version: number;
};

export type Policy = Record<string, string | number | boolean | null> & { policy_id: string };
export type Doc = {
  document_id: string;
  document_type: string;
  description: string;
  upload_date: string;
  page_count: number;
  ocr_status: string;
  uploaded_by: string;
};
export type TriageResult = {
  result_id: string;
  recorded_at: string;
  queue: string;
  category: string;
  coverage_verdict: string;
  total_loss: boolean;
  payable_usd: number | null;
  payment_status: string;
  recommendation: string;
  citations: string[];
  reasons: string[];
  missing_documents: string[];
  pending_documents: string[];
  confidence: number;
  rules_version: string;
  trace_id: string;
};
export type Decision = { decided_by: string; decision: string; note: string; at: string };
export type Me = { adjuster: string; role: string };

export type ApiResult<T> = { ok: true; status: number; data: T } | { ok: false; status: number; code: string; message: string };

export function getKey(): string | undefined {
  return cookies().get(COOKIE)?.value;
}

export async function apiCall<T>(method: string, path: string, key: string, body?: unknown, headers: Record<string, string> = {}): Promise<ApiResult<T>> {
  try {
    const res = await fetch(API_URL + path, {
      method,
      cache: "no-store",
      headers: { Authorization: `Bearer ${key}`, ...(body ? { "Content-Type": "application/json" } : {}), ...headers },
      body: body ? JSON.stringify(body) : undefined,
    });
    const json = await res.json().catch(() => ({}));
    if (res.ok) return { ok: true, status: res.status, data: json as T };
    return { ok: false, status: res.status, code: json.code ?? json.error ?? "ERROR", message: json.message ?? json.detail ?? json.hint ?? res.statusText };
  } catch {
    return { ok: false, status: 0, code: "API_UNREACHABLE", message: `Cannot reach the ClaimSense API at ${API_URL}. Is it running (make api)?` };
  }
}

/** Signed-in key and identity, or a redirect to /login. A rejected key clears nothing here; login does. */
export async function requireSession(): Promise<{ key: string; me: Me }> {
  const key = getKey();
  if (!key) redirect("/login");
  const r = await apiCall<Me>("GET", "/me", key);
  if (!r.ok) redirect(r.status === 401 ? "/login?error=expired" : `/login?error=${r.code}`);
  return { key, me: r.data };
}
