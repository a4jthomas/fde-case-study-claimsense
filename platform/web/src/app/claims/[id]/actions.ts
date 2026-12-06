"use server";

import { redirect } from "next/navigation";
import { apiCall, getKey } from "@/lib/api";

const ALLOWED = new Set(["APPROVED", "DENIED", "REFERRED"]);

// Records a person's decision. Who decided is the API key's seat; the browser cannot choose it.
export async function decide(claimId: string, formData: FormData) {
  const key = getKey();
  if (!key) redirect("/login");
  const decision = String(formData.get("decision") ?? "");
  const note = String(formData.get("note") ?? "").trim();
  const here = `/claims/${encodeURIComponent(claimId)}`;
  if (!ALLOWED.has(decision)) redirect(`${here}?error=${encodeURIComponent("Choose a decision.")}`);
  const r = await apiCall<{ replayed: boolean }>("PUT", `/claims/${encodeURIComponent(claimId)}/decision`, key, { decision, ...(note ? { note } : {}) });
  if (!r.ok) redirect(`${here}?error=${encodeURIComponent(r.message || r.code)}`);
  redirect(`${here}?saved=1`);
}
