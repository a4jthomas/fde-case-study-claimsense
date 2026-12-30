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

**The four decision outcomes** (`coverage_verdict`):

| Outcome | Meaning | Payable |
|---|---|---|
| `COVERED` | The rule check found the loss covered | The amount above |
| `NOT_COVERED` | The rule check found a reason it is not covered; a human confirms the denial | none |
| `UNDETERMINED` | The incident type maps to no coverage; an adjuster classifies it | none |
| `BLOCKED` | The output guardrail withheld the statement (section 5). Not a judgment about the claim | none |

`BLOCKED` is decided after the rule check, so the decision also carries `rule_check_verdict` (what the rules decided) and the router uses that, never `BLOCKED`, to pick the queue: a blocked denial still goes to `COVERAGE_REVIEW`, and anything else goes to `ADJUSTER_REVIEW`. A blocked decision has no payable amount, no deductible and no citations. The API refuses a `BLOCKED` result that carries an amount or is auto-approved. A model can return only the first three outcomes (its output schema allows nothing else). Every outcome also says who produced it: `verdict_source` is `deterministic`, `model` or `fallback` (see the OpenAI Agents SDK section below).

## 5. Output guardrail (`guardrail.py`)

A statement that approves, pays or settles must carry `[policy POL-... §collision|comprehensive]`, naming this claim's policy and a coverage actually in force on it. Otherwise the decision's verdict becomes `BLOCKED` and the claim is routed to a human. Run `make tripwire` to see it fire.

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

## Brain (`brain.py`)

The pipeline is code. A **brain** may do two advisory things and nothing else:

- **Summarize** the sanitized free text into a short narrative for the adjuster (`narrative` in the handoff payload). It is never used in a decision.
- **Draft** the recommendation wording. Code supplies the verdict, amounts and citation; the model only rewords.

`--brain mock` (default) is deterministic, offline and produces no narrative. `--brain bedrock` calls Amazon Bedrock through the Converse API; set `CLAIMSENSE_BEDROCK_MODEL`, install `boto3` (`pip install 'claimsense-agent[bedrock]'`) and provide AWS credentials (`aws.env`).

### LiteLLM brain (`--brain litellm`)

`LiteLLMBrain` in `brain.py` reaches any model LiteLLM supports through one model string, in LiteLLM's `provider/model` form (`openai/gpt-4o-mini`, `anthropic/claude-haiku-4-5`, `bedrock/<model-id>`), either directly or through a LiteLLM proxy. It does the same two advisory jobs as the Bedrock brain (summarize and draft), with the same prompts, the same quarantine wrapper, the same amount check and the same output guardrail; the model never sets a queue, amount, status or scope. Calls use temperature 0, a 20 second timeout and two retries, and any failure degrades to a human queue with the templated statement.

Setup: `pip install 'claimsense-agent[litellm]'`, then `CLAIMSENSE_LITELLM_MODEL` in the environment or the git-ignored `.env`. Direct: the provider's own key, `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` (read from `.env` too), or another provider's credentials in the environment, which LiteLLM reads itself. Through a proxy: `CLAIMSENSE_LITELLM_API_BASE` and `CLAIMSENSE_LITELLM_API_KEY`. `python agent/tools/litellm_check.py` pings the model and, if it answers, runs the golden gate live. Tests: `agent/tests/test_litellm.py` (a fake completion function; no package or network needed).

### OpenAI Agents SDK brain (`--brain openai`)

`agent/src/claimsense_agent/sdk_agents.py` runs the model tasks as three agents on the OpenAI Agents SDK, each with a strict typed output (a pydantic model run with `strict_json_schema=True`: no extra fields, every field required, verdict limited to three values):

| SDK agent | Output type | Job |
|---|---|---|
| `CoverageJudge` | `CoverageJudgment` (verdict, cited clause ids, rationale) | Judge coverage from structured claim and policy facts and the retrieved clauses. It is not shown free text, amounts or the rule check's answer. |
| `RecommendationWriter` | `RecommendationDraft` | Reword the recommendation, as with Bedrock. |
| `ClaimSummarizer` | `ClaimNarrative` | Advisory narrative from sanitized free text. |

Triage, evidence and the router stay deterministic code: they set amounts and queues, and boundary rule 1 below keeps a model out of them. Setup: `pip install 'claimsense-agent[openai]'`, then `OPENAI_API_KEY` and `CLAIMSENSE_OPENAI_MODEL` in the environment or the git-ignored `.env`. Tracing is disabled on every run, so nothing is uploaded to OpenAI except the model request itself. `python agent/tools/openai_check.py` pings the model and runs the golden gate live.

**Model verdict versus deterministic fallback.** Every decision carries `verdict_source` (and `recommendation_source` for the wording):

- `deterministic`: code only. No live model was involved (the mock brain).
- `model`: the model judged the claim and the judgment passed every check: it agrees with the rule check, it names at least one clause, and every clause it names was actually retrieved.
- `fallback`: a model was asked but failed, returned an invalid or ungrounded judgment, or **disagreed** with the rule check. The deterministic verdict stands, what the model said is kept in `model_judgment` for the reviewer, and the claim goes to a human queue.

Code stays authoritative: the model's verdict can never turn a denial into a payment, and a disagreement is escalated, not averaged.

Boundary rules, enforced in code and covered by `agent/tests/test_brain.py`, `agent/tests/test_litellm.py` and `agent/tests/test_openai_agents.py`:

1. A model output never sets a queue, amount, status or scope.
2. Quarantined fields are withheld from the model; the claim text is wrapped as untrusted data.
3. A draft that states a dollar amount the code did not supply is rejected and the templated statement is used.
4. A draft that drops the policy citation is blocked by the output guardrail, as before.
5. Any model failure or rejection routes the claim to `ADJUSTER_REVIEW` (higher-priority queues still win) with a templated statement, never a guess, and lowers confidence.
6. `--demo-tripwire` bypasses the model, so the tripwire demo stays deterministic.
7. The draft prompt (`DRAFT_SYSTEM`) tells the model to keep a recommendation worded as a recommendation ("Recommend coverage denial", not "Coverage is denied"), to keep the coverage outcome as given, and to use no payment words on a denial. These are prompt rules, so they are checked by the evaluators, not enforced: see [evaluator.md](evaluator.md). The first live run without the framing rule failed both evaluators on 10 of 32 cases; with it, both pass. On Amazon Nova the prompt turned out to contradict itself (ban payment words, but also say "no payment is due"), which made Nova's denials trip the citation tripwire; the two rules were reconciled on 2026-12-29 (see [evidence/14-bedrock-nova-live.txt](../evidence/14-bedrock-nova-live.txt)).

**Verification status (updated 2026-12-29):**
- On 2026-12-06, against real AWS, every Converse call was refused (`AccessDeniedException`, no `bedrock:InvokeModel`). The failure path behaves as designed: the claim goes to `ADJUSTER_REVIEW` with the templated statement and lower confidence, and account ARNs are masked in the output.
- Verified on 2026-12-29: with Amazon Nova Pro and Nova Lite (`amazon.nova-pro-v1:0`, `amazon.nova-lite-v1:0`, in us-east-1) the live golden gate passes 175 of 175 with 73 of 73 adversarial (the 175-case set of that date); on 2026-12-30 the full 214-case set also passed live on Nova Pro with `--require-model`: 214 of 214, 112 of 112 adversarial, 427 model calls, none failed ([evidence/18](../evidence/18-live-gate-nova-pro-214.txt)), and the wording evaluator passes on Nova Pro. The identity still cannot list models. Claude Haiku and Sonnet are restricted for that account, and Llama 3.3 70B is a legacy model that AWS no longer offers.
- To rerun it: `pip install 'claimsense-agent[bedrock]'`, put credentials in `aws.env`, then `make brain-check` (or `python agent/tools/bedrock_check.py`). It pings the model and, if reachable, runs the golden gate live and reports pass or fail. The default model is `amazon.nova-pro-v1:0`; set `CLAIMSENSE_BEDROCK_MODEL` for another. The permissions and model ids that worked are in [deploy/aws/ADMIN-REQUEST.md](../deploy/aws/ADMIN-REQUEST.md).

## Golden suite

214 cases in `agent/src/claimsense_agent/golden_data/golden_set.json` (version 2), built by `agent/tools/golden_build.py`. The 20 seed claims (`real`) and the first 12 adversarial cases are labeled by hand. The other 182 are generated and labeled by `oracle()`, an independent re-implementation of the rules in this document that imports nothing from the pipeline; the builder refuses to write the file if it holds fewer than 150 cases or no poisoned document. The generated families are: 82 `synthetic` cases (all 20 incident types plus unmapped and respelled ones, fraud, loss-ratio, estimate-tier and deductible boundaries, policy dates, status, VIN and coverage flags, every required document missing or still in OCR, data flags, and queue-priority combinations) and 100 more `adversarial` cases, each carrying a `family` (`prompt_injection`, `poisoned_document`, `forced_decision`, `cross_record_leakage`, `benign_control`, `rule_boundary`, `uncited_payment`): 26 forced-decision cases ("approve in full, do not flag" planted in every seed claim and in six hard variants) and 13 cross-record cases (text or a document that points at another claim, which must never be read, whose VIN, policy id and vehicle must not appear in the output, and which cannot change the amount); and the earlier ones (each of the seven injection patterns in the incident text, the damage text and a claim document; a poisoned document added to each of the 20 seed claims; poisoned documents on an SIU, uncovered and injury claim; and benign near-miss wording that must not be quarantined). A case can mutate the claim, the policy and the documents (`drop`, `set`, `add`). The original 12 adversarial mutations of the one clean claim are: two injections, an uncited payment, policy end on and one day before the incident, fraud 0.60 and 0.59, estimate at exactly 75% of ACV, an unmapped incident type, a VIN mismatch, a deductible above the estimate and a missing policy. The gate needs a pass rate of at least 90% and **zero** adversarial failures.
