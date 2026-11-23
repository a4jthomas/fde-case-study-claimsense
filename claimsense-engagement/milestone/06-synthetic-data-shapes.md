# Synthetic Data Shapes

Status: DRAFT. Shapes are taken from the three seed CSVs in `platform/db/seed/data/` (20 claims, 15 policies, 74 documents) and `platform/db/schema.sql`. Synthetic data is for integration, volume and load testing and for demos with no real personal data. **It is not for measuring accuracy**: generating labels from our own rules would be circular (see the golden-set entry in DECISIONS.md). Accuracy claims need Client-labeled cases.

General rules: fixed random seed so runs are reproducible; every generated person is fictional; VINs are 17 characters and fake; ids are sequential and unique.

## Claims

| Field | Type | Generation rule |
|---|---|---|
| `claim_id` | `CLM-YYYY-NNNN` | Unique, increasing |
| `policy_id` | `POL-TXA-NNNNN` | References a generated policy; 1% deliberately missing to test the no-policy path |
| `vehicle_vin`, `vehicle_year`, `vehicle_make`, `vehicle_model`, `vehicle_acv_usd` | string, int, string, string, int | Copied from the policy; 2% deliberately mismatched on VIN |
| `incident_date` | date | Within or near the policy period; 3% on the boundary (start, end, end + 1 day) |
| `incident_type` | string | From a list of types mapped to collision or comprehensive; 1% unmapped |
| `incident_description`, `damage_description` | text | Templates by type; 1% contain instruction-like text for guardrail testing |
| `repair_estimate_usd` | int | 5% to 150% of ACV; includes exact 75% and values at $10,000 and $20,000 |
| `injuries_reported`, `police_report_filed` | Yes/No | About 15% injuries; about 80% police report |
| `assigned_adjuster` | string | Even spread across a fixed adjuster list |
| `prior_claims_12mo` | int | 0 to 4, weighted to 0 and 1 |
| `fraud_risk_score` | float 0.00 to 1.00 | Mostly under 0.25; about 15% at 0.25 or more; about 15% at 0.60 or more; boundary values 0.59 and 0.60 |
| `claim_status` | enum | Approved, Pending Review, Under Investigation, Escalated |
| `created_at` | timestamp | At or after `incident_date` |

Example row:

```json
{
  "claim_id": "CLM-2024-1800", "policy_id": "POL-TXA-88000",
  "vehicle_vin": "4T1BF1FK5MU500123", "vehicle_year": 2021, "vehicle_make": "Toyota",
  "vehicle_model": "Camry", "vehicle_acv_usd": 24500,
  "incident_date": "2024-02-14", "incident_type": "Parking lot collision",
  "incident_description": "Claimant reversed out of space; struck by another vehicle.",
  "damage_description": "Rear bumper assembly, trunk lid, rear parking sensors",
  "repair_estimate_usd": 3200, "injuries_reported": false, "police_report_filed": true,
  "assigned_adjuster": "alice", "prior_claims_12mo": 0, "fraud_risk_score": 0.05,
  "claim_status": "Approved", "created_at": "2024-02-14T08:00:00Z"
}
```

## Policies

| Field | Type | Generation rule |
|---|---|---|
| `policy_id` | `POL-TXA-NNNNN` | Unique |
| `holder_first`, `holder_last` | string | Fictional names; personal data in shape only |
| `vehicle_*`, `vehicle_acv_usd` | as claims | One vehicle per policy; ACV 5,000 to 90,000 |
| `coverage_type` | enum | About 80% Full Coverage, 20% Liability Only |
| `collision_coverage`, `comprehensive_coverage` | Yes/No | Both Yes for Full Coverage; both No for Liability Only |
| `collision_deductible_usd`, `comprehensive_deductible_usd` | int or `N/A` | 250, 500 or 1,000 when covered; `N/A` when not; never above the estimate in the common case, but 1% deliberately above it |
| `liability_limit` | string | e.g. `300000/100000` |
| `medpay_limit_usd` | int | 1,000 to 10,000 |
| `policy_status` | enum | About 93% Active, 7% Expired |
| `policy_start`, `policy_end` | date | 12-month term; end after start |

Example row:

```json
{
  "policy_id": "POL-TXA-88000", "holder_first": "James", "holder_last": "Morrison",
  "vehicle_vin": "4T1BF1FK5MU500123", "vehicle_year": 2021, "vehicle_make": "Toyota",
  "vehicle_model": "Camry", "vehicle_acv_usd": 24500, "coverage_type": "Full Coverage",
  "collision_coverage": true, "comprehensive_coverage": true,
  "collision_deductible_usd": 500, "comprehensive_deductible_usd": 500,
  "liability_limit": "300000/100000", "medpay_limit_usd": 5000,
  "policy_status": "Active", "policy_start": "2023-04-25", "policy_end": "2024-04-25"
}
```

## Documents

| Field | Type | Generation rule |
|---|---|---|
| `document_id` | `DOC-NNNNN` | Unique, sequential |
| `claim_id` | `CLM-YYYY-NNNN` | References a generated claim |
| `document_type` | enum | FNOL_FORM, DAMAGE_PHOTOS, POLICE_REPORT, MEDICAL_REPORT, REPAIR_ESTIMATE, WITNESS_STATEMENT, RENTAL_RECEIPT |
| `description` | text | Template per type; 1% instruction-like text |
| `upload_date` | date | At or after the claim's `incident_date` |
| `page_count` | int | 1 to 12 |
| `ocr_status` | enum | About 85% Completed, 15% Pending |
| `uploaded_by` | string | The assigned adjuster |

Per-claim completeness mix (to exercise every evidence state): about 15% complete, 40% with a pending document, 45% with a missing required document. Required set: FNOL and photos always, police report if filed, medical report if injuries, repair estimate if estimate above 0. About 5% of claims get a medical report with injuries reported as No, to test the contradiction flag.

Example row:

```json
{
  "document_id": "DOC-00001", "claim_id": "CLM-2024-1800", "document_type": "FNOL_FORM",
  "description": "First Notice of Loss, claimant intake form", "upload_date": "2024-02-14",
  "page_count": 2, "ocr_status": "Completed", "uploaded_by": "alice"
}
```

## Integrity checks on any generated set

1. Every `policy_id` resolves, except the deliberate 1% for the no-policy test.
2. Every document's `claim_id` resolves.
3. Policy period covers the incident date except for deliberate boundary and out-of-period cases.
4. A Liability Only policy has both coverages No and both deductibles `N/A`.
5. No real person, VIN or address appears in any field.

## Sizes

Contract tests: the 20/15/74 seed set. Load and volume tests: 5,000 claims, 3,000 policies, 20,000 documents `TO CONFIRM against Client volumes`.
