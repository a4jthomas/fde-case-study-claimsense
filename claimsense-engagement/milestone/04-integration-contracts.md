# Typed Input and Output Contracts

Status: DRAFT. Types are derived from the seed CSVs and the existing API (`docs/api-reference.md`). Owners, real endpoints and field availability in the client systems are `TO CONFIRM`. Types are written in TypeScript notation. Conventions: dates are `YYYY-MM-DD`, timestamps are ISO-8601 UTC, money is integer US dollars, `Yes/No` source fields are exposed as booleans, and a deductible of `N/A` is `null`.

## Shared types

```ts
type ClaimId    = `CLM-${number}-${number}`;
type PolicyId   = `POL-${string}`;
type DocumentId = `DOC-${number}`;
type Queue = "SIU_REVIEW" | "COVERAGE_REVIEW" | "SENIOR_ADJUSTER" | "ADJUSTER_REVIEW" | "AUTO_APPROVE";

interface ApiError {                       // every non-2xx response
  status: 401 | 403 | 404 | 405 | 409 | 422 | 429 | 500 | 503;
  code: string;                            // stable machine code, e.g. "SCOPE_DENIED"
  message: string;
  retryable: boolean;
}
```

Auth for all three systems: `Authorization: Bearer <key>`. A key is an adjuster seat; the agent acts as that adjuster. Scope is enforced by the system, never by the model.

---

## 1. Claims system

**Reads**

| Call | Input | Output | Errors |
|---|---|---|---|
| `GET /claims` | `{status?: ClaimStatus, adjuster?: string}` | `{claims: Claim[], count: number}` scoped to caller | 401 |
| `GET /claims/{claim_id}` | `claim_id: ClaimId` | `Claim` | 401, 403 not yours, 404 |

```ts
type ClaimStatus = "Approved" | "Pending Review" | "Under Investigation" | "Escalated";

interface Claim {
  claim_id: ClaimId;
  policy_id: PolicyId;
  vehicle_vin: string;                     // 17 chars
  vehicle_year: number; vehicle_make: string; vehicle_model: string;
  vehicle_acv_usd: number;                 // > 0
  incident_date: string;
  incident_type: string;                   // mapped to COLLISION | COMPREHENSIVE | UNKNOWN by rules
  incident_description: string;            // UNTRUSTED free text
  damage_description: string;              // UNTRUSTED free text
  repair_estimate_usd: number;             // >= 0
  injuries_reported: boolean;
  police_report_filed: boolean;
  assigned_adjuster: string;
  prior_claims_12mo: number;               // >= 0
  fraud_risk_score: number;                // 0.00 to 1.00
  claim_status: ClaimStatus;
  created_at: string;
  version: number;                         // monotonic; used for optimistic concurrency on write
}
```

**Write: record triage result (the only write in the system)**

`PUT /claims/{claim_id}/triage-result`

```ts
// Headers: Idempotency-Key: <string>, If-Match: <claim.version>
interface TriageResultInput {
  claim_id: ClaimId;
  trace_id: string;                        // links to the agent trace
  rules_version: string;                   // git sha or tag of rules.py
  queue: Queue;
  category: "COLLISION" | "COMPREHENSIVE" | "UNKNOWN";
  coverage_verdict: "COVERED" | "NOT_COVERED" | "UNDETERMINED" | "BLOCKED";  // BLOCKED: output guardrail withheld the statement; payable_usd must be null
  total_loss: boolean;
  payable_usd: number | null;
  payment_status: "AUTO_APPROVED_WITHIN_AUTHORITY" | "HELD_FOR_HUMAN_REVIEW";
  recommendation: string;                  // must carry a policy citation when a payment is stated
  citations: string[];                     // e.g. "POL-TXA-88000 §collision"
  reasons: string[];
  missing_documents: string[];
  pending_documents: string[];
  confidence: number;                      // 0 to 1
}

interface TriageResultOutput {
  claim_id: ClaimId;
  result_id: string;
  recorded_at: string;
  replayed: boolean;                       // true when the same key was seen before
  claim_version: number;                   // new version after write
}
```

**Idempotency and write rules**

1. **Key.** `Idempotency-Key = sha256(claim_id + ":" + input_hash + ":" + rules_version + ":" + result_hash)`. `input_hash` covers the claim, policy and documents the decision used, excluding the claim `version` (so a re-run on unchanged facts gives the same key). `rules_version` is a hash of the rule and agent code plus the brain name. `result_hash` covers the result body excluding `trace_id`, which changes on every run. The same facts, rules and result always produce the same key; a model that words the same facts differently produces a different result and so a different key.
2. **Replay comes first.** The server stores key to response for 24 hours. A repeat with the same key and the same body (ignoring `trace_id`) returns the original `200` with `replayed: true` and writes nothing. This is checked before `If-Match`, so a retry after a success whose response was lost still gets its answer even though the claim version has since moved.
3. **Conflict.** The same key with a different body returns `409 IDEMPOTENCY_KEY_REUSED`. The agent does not retry and escalates to `ADJUSTER_REVIEW`.
4. **Concurrency.** `If-Match` carries the claim version read. If the claim changed, the server returns `409 STALE_VERSION`; the agent re-reads, re-runs the pipeline and writes once more with the key that result earns.
5. **Never overwrite a human.** If a human has already recorded a decision on the claim, the server returns `409 HUMAN_DECISION_PRESENT` and the agent stops. A person records a decision with `PUT /claims/{claim_id}/decision`, body `{decision: "APPROVED" | "DENIED" | "REFERRED", note?: string}`. `decided_by` is the authenticated seat, never the body. Only a person may decide: an `agent` key gets `403 ROLE_NOT_ALLOWED`, and only an `agent` key may call the triage-result write. The first decision wins: repeating it returns `200` with `replayed: true`; a different one returns `409 DECISION_ALREADY_RECORDED`. A decision also bumps the claim version. `GET /claims/{claim_id}/decision` reads it back. In production this is replaced by the claims system's own workflow.
6. **Retries.** Retry only `429`, `503` and network errors, with exponential backoff and jitter, at most 3 attempts, always with the same key. Never retry any other `4xx`.
7. **No money.** This call records a recommendation. No payment is released by it.
8. **Atomicity.** The write is persisted to the state log before it is applied in memory; if persisting fails the server returns `503 STORE_UNAVAILABLE` (retryable) and nothing has changed. Queue and recommendation are one record.
9. **Validation (`422 INVALID_BODY`).** Unknown or missing fields, wrong types, `claim_id` not matching the URL, and `queue` / `payment_status` that disagree are rejected. The server also re-checks criterion A1: an `AUTO_APPROVED_WITHIN_AUTHORITY` result must be `COVERED` and cite the claim's own policy, or it is refused. Missing or malformed headers return `422 IDEMPOTENCY_KEY_REQUIRED` or `422 IF_MATCH_REQUIRED`.
10. **Read back.** `GET /claims/{claim_id}/triage-result` returns the latest recorded result, or `404` if none.

---

## 2. Policy administration

**Reads only.** No write is defined.

| Call | Input | Output | Errors |
|---|---|---|---|
| `GET /policies/{policy_id}` | `policy_id: PolicyId` | `Policy` | 401, 403 not referenced by one of your claims, 404 |

```ts
interface Policy {
  policy_id: PolicyId;
  vehicle_vin: string;
  vehicle_year: number; vehicle_make: string; vehicle_model: string;
  vehicle_acv_usd: number;
  coverage_type: "Full Coverage" | "Liability Only";
  collision_coverage: boolean;
  comprehensive_coverage: boolean;
  collision_deductible_usd: number | null;       // null = N/A
  comprehensive_deductible_usd: number | null;
  liability_limit: string;                       // "300000/100000"
  medpay_limit_usd: number;
  policy_status: "Active" | "Expired";
  policy_start: string;
  policy_end: string;                            // inclusive
  // holder_first, holder_last: PERSONAL DATA. Not requested by the agent;
  // the source should omit them. If present they are dropped at the gateway.
}
```

A missing policy (`404`) is a valid input state: coverage becomes `NOT_COVERED` with the reason "no policy found" and the claim goes to `COVERAGE_REVIEW`.

---

## 3. Document management / OCR

**Reads only.** No write is defined.

| Call | Input | Output | Errors |
|---|---|---|---|
| `GET /claims/{claim_id}/documents` | `claim_id: ClaimId` | `{documents: Document[]}` | 401, 403, 404 |
| `GET /documents/{document_id}/text` (later phase) | `document_id: DocumentId` | `DocumentText` | 401, 403, 404, 422 OCR not complete |

```ts
type DocumentType = "FNOL_FORM" | "DAMAGE_PHOTOS" | "POLICE_REPORT" | "MEDICAL_REPORT"
                  | "REPAIR_ESTIMATE" | "WITNESS_STATEMENT" | "RENTAL_RECEIPT";

interface Document {
  document_id: DocumentId;
  claim_id: ClaimId;
  document_type: DocumentType;
  description: string;                    // UNTRUSTED free text
  upload_date: string;
  page_count: number;                     // >= 1
  ocr_status: "Completed" | "Pending";
  uploaded_by: string;
}

interface DocumentText {                  // later phase
  document_id: DocumentId;
  text: string;                           // UNTRUSTED; passes the input guardrail before any model sees it
  confidence: number;                     // OCR confidence, 0 to 1
}
```

Status mapping used by the evidence rules: a required document is `complete` (on file and OCR `Completed`), `pending` (on file, OCR `Pending`) or `missing` (none on file).

---

## Agent output contract (handoff payload)

The payload the pipeline already produces, and the body of the claims write above.

```ts
interface HandoffPayload extends Omit<TriageResultInput, "rules_version"> {
  policy_id: PolicyId | null;
}
```

## Contract tests required before Week 2 exit

- Round-trip of every type against the seed data (20 claims, 15 policies, 74 documents).
- A 403 for a second adjuster on every read; a 404 for a missing policy.
- Write replay, key reuse with a changed body, stale version, and human-decision-present each return the status above.
