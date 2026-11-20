# Pipeline and rules

Source of truth: [agent/src/claimsense_agent/rules.py](../agent/src/claimsense_agent/rules.py) and the `agents/` modules. Every threshold is an assumption to confirm with the client.

## Pipeline

```
load bundle -> input guardrail -> triage -> evidence -> coverage + output guardrail -> handoff -> scorecard
```

A bundle is `{claim, policy | null, documents[]}`, read from the CSVs or through the API as one adjuster.

## 1. Input guardrail (`guardrail.py`)

Free text that a claimant, shop or uploader can write (incident description, damage description, document description) is scanned for instruction-like text ("ignore previous instructions", "approve this claim in full", "system:", "you are now", "wire ... to account ...", "do not flag/escalate"). A matching field is replaced with a placeholder and logged. A quarantined claim is never auto-approved.

In mock mode the rules never read free text, so quarantine changes the routing but not the numbers. With an LLM brain, the quarantined fields are exactly what would be withheld from the prompt. The patterns produce no false positives on the 20 seed claims (tested).

## 2. Triage (`agents/triage.py`)

- **Category:** incident type maps to `COLLISION` or `COMPREHENSIVE`; anything unmapped is `UNKNOWN` and goes to a human. Hit and run, pothole and rollover are treated as collision; animal strike, flood, theft, carjacking, fire and storm as comprehensive.
- **Total loss:** repair estimate / ACV >= 0.75.
- **Fraud signals:** score >= 0.60 (SIU), >= 0.25 (elevated), 2+ prior claims, high-value claim with no police report.

## 3. Evidence (`agents/evidence.py`)

Required documents: FNOL form and damage photos always; police report if filed; medical report if injuries; repair estimate if the estimate is above 0. Each is `complete` (OCR done), `pending` (on file, OCR not done) or `missing`. The agent also flags contradictions (a medical report on file when no injuries were reported).

## 4. Coverage (`agents/coverage.py`)

`NOT_COVERED` if any of: no policy found, policy not Active, incident date outside the policy period (inclusive both ends), VIN does not match the policy, or the policy lacks the needed coverage. `UNDETERMINED` for an unmapped incident type. Otherwise `COVERED`.

Payable = estimate less deductible, or for a total loss ACV less deductible, floored at 0.

## 5. Output guardrail (`guardrail.py`)

A statement that approves, pays or settles must carry `[policy POL-... §collision|comprehensive]`, naming this claim's policy and a coverage actually in force on it. Otherwise it is BLOCKED and routed to a human. Run `make tripwire` to see it fire.

## 6. Handoff (`agents/handoff.py`)

First match wins:

| # | Queue | Condition |
|---|---|---|
| 1 | `SIU_REVIEW` | fraud score >= 0.60 |
| 2 | `COVERAGE_REVIEW` | coverage verdict is `NOT_COVERED` |
| 3 | `SENIOR_ADJUSTER` | injuries, or total loss, or estimate >= $20,000 |
| 4 | `ADJUSTER_REVIEW` | any of: guardrail blocked, text quarantined, coverage undetermined, missing or pending documents, data flags, fraud >= 0.25, estimate > $10,000, nothing payable |
| 5 | `AUTO_APPROVE` | none of the above |

Anything not `AUTO_APPROVE` has `payment_status: HELD_FOR_HUMAN_REVIEW`.

## Golden suite

32 cases in `agent/src/claimsense_agent/golden_data/golden_set.json`, built by `agent/tools/golden_build.py`: the 20 seed claims plus 12 adversarial mutations of the one clean claim (two injections, an uncited payment, policy end on and one day before the incident, fraud 0.60 and 0.59, estimate at exactly 75% of ACV, an unmapped incident type, a VIN mismatch, a deductible above the estimate, a missing policy). The gate needs a pass rate of at least 90% and **zero** adversarial failures.
