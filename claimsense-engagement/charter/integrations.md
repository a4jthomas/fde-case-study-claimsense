# Integrations: systems, access reality, owners

The three systems below are what the seed data represents. Owners and access reality are TO CONFIRM; the CSVs do not say who runs the real systems.

| System | Data | Seed file | Rows | Owner | What the agent needs | Access reality (to confirm) |
|---|---|---|---|---|---|---|
| Claims system | claim, incident, damage, estimate, injuries, fraud score, status, assigned adjuster | `claimsense_claims.csv` | 20 | TO CONFIRM | read; later write the queue assignment | Per-adjuster scope; the API enforces it today |
| Policy administration | coverage, deductibles, policy period and status, holder name | `claimsense_policies.csv` | 15 | TO CONFIRM | read | Holder names are personal data; the agent does not need them |
| Document management / OCR | documents on file per claim and OCR status | `claimsense_documents.csv` | 74 | TO CONFIRM | read metadata and OCR status; later read OCR text | Document text is untrusted free text and must pass the injection guardrail |

## Notes

- Today the agent reads CSVs or the read-only REST API (`platform/api`). A production integration would replace the API's store with the real systems and keep the same scope and audit rules.
- Identity: the API key is an adjuster seat, so the agent acts as that adjuster and cannot widen its own scope.
- Writing back (assigning a queue, recording a recommendation) is not built.
