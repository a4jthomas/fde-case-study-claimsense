# Data dictionary and data-quality findings

Source: the three CSVs in `platform/db/seed/data/`. Used as given.

## `claimsense_claims.csv` (20 rows)

| Column | Notes |
|---|---|
| `claim_id` | `CLM-2024-NNNN` |
| `policy_id` | joins to policies; all 20 resolve |
| `vehicle_vin`, `vehicle_year/make/model`, `vehicle_acv_usd` | repeated from the policy; VIN matches the policy on all 20 |
| `incident_date`, `incident_type` | 20 distinct types, each mapped to a coverage in `rules.py` |
| `incident_description`, `damage_description` | free text, treated as untrusted |
| `repair_estimate_usd` | drives total-loss, payable and queue |
| `injuries_reported`, `police_report_filed` | Yes/No, drive required documents |
| `assigned_adjuster` | alice 6, bob 3, carol 3, david 6, eve 2; drives API scope |
| `prior_claims_12mo`, `fraud_risk_score` | 0 to 1 score; 3 claims are at or above 0.60 |
| `claim_status` | Approved, Pending Review, Under Investigation, Escalated |
| `created_at` | ISO timestamp |

## `claimsense_policies.csv` (15 rows)

Coverage flags (`collision_coverage`, `comprehensive_coverage`), deductibles (`N/A` when the coverage is absent), `policy_status`, `policy_start`, `policy_end`. Three policies are Liability Only (88339, 88678, 89356) and one is Expired (89130). Holder names are present, so treat this table as personal data.

## `claimsense_documents.csv` (74 rows)

`document_type` (FNOL_FORM, DAMAGE_PHOTOS, POLICE_REPORT, MEDICAL_REPORT, REPAIR_ESTIMATE, WITNESS_STATEMENT, RENTAL_RECEIPT), `ocr_status` (Completed or Pending). Documents DOC-00072 to DOC-00074 belong to CLM-2024-1800 and were added after the rest, which gives that claim a complete file (police report, repair estimate and photos).

## Findings worth taking to the client

These come from running the agent over the data, not from reading it.

1. **Recorded status vs agent.** Six claims are recorded `Approved`. The agent would auto-approve only one (CLM-2024-1800).
   - CLM-2024-2530 is approved on policy 89130, which **expired 2023-01-31**; the incident is 2024-03-01.
   - CLM-2024-2822 is approved for an incident on 2024-01-31, **three days after** policy 89582 ended (2024-01-28).
   - CLM-2024-2092, 2749 and 3041 are approved with required documents missing or still awaiting OCR.
   These are candidates for a payment review. They may have explanations the data does not show.
2. **Injury flag contradicts documents.** Four claims report no injuries but have a medical report on file: CLM-2024-1873, 2092, 2238, 2311.
3. **Police report flagged but not on file.** 16 claims say a police report was filed. Only 4 have a completed one on file (1800, 1946, 2019, 2092), 2 have one still awaiting OCR (2676, 2895), and the other 10 have none.
4. **Liability Only policies with first-party claims.** Four claims are on Liability Only policies, so the vehicle damage is not covered: hail (2019) and animal strike (2238) are `Pending Review`, the multi-vehicle pileup (2676) is `Pending Review`, and the garage fire (3114) is `Under Investigation`.
5. **Required-document gaps are common.** Only 2 of 20 claims have every required document completed (1800 and 2603). 2603 is still referred to SIU on its 0.78 fraud score.
