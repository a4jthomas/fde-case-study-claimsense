# ClaimSense: what it does and how to use it

For claims leadership, adjusters and anyone who needs to understand the system without reading code. Operators should also read the [runbook](02-runbook.md).

## The idea in one paragraph

ClaimSense reads an auto claim, checks it against the policy and the documents on file, and **recommends** what should happen next. It sorts every claim into a queue for a person. It never decides a denial, a referral or a payment above the auto-approve limit. Every step it takes is recorded, so you can always see what it did and why.

## What it does for one claim

The agent runs the same steps for every claim, in this order:

| Step | What it does | If something is wrong |
|---|---|---|
| 1. Load | Reads the claim, its policy and its documents. Through the API it can only see claims the person or seat is allowed to see | An out-of-scope claim is refused before the agent runs |
| 2. Input guardrail | Scans free text (incident and damage descriptions, document text) for instruction-like text such as "approve this claim in full" | The suspect text is **quarantined**: withheld from any model, and the claim is flagged for a person |
| 3. Triage | Works out the coverage category, whether the repair is a total loss (estimate is at least 75% of the vehicle's value) and the fraud signals | An incident type it does not recognise becomes `UNKNOWN` and goes to a person |
| 4. Evidence | Compares the documents required (FNOL form, damage photos, plus police report, medical report and repair estimate when they apply) with what is on file | Missing or unprocessed documents send the claim to an adjuster |
| 5. Coverage | Checks the policy exists and is active, the incident date is inside the policy period, the VIN matches and the coverage applies. Works out the payable amount (estimate less deductible, or value less deductible for a total loss) | Any failure is a recommended denial, which goes to a person |
| 6. Output guardrail (the tripwire) | Checks any model-written text. A statement about paying money must cite a policy (for example `POL-TXA-88000 §collision`) | An uncited payment statement is **blocked** and the claim goes to a person |
| 7. Hand-off | Chooses the queue and writes the recommendation, with reasons and the policy ids it relied on | |
| 8. Write-back | Records the recommendation through the API, once, safely repeatable | A claim a person has already decided is never overwritten |

Figures, verdicts and the queue come from fixed rules, not from a model. A model, when one is switched on, only helps with the **wording** of the summary and recommendation.

## The five queues

| Queue | When a claim lands there | Who works it |
|---|---|---|
| `AUTO_APPROVE` | Covered, low risk, fully documented, estimate up to $10,000, nothing else flagged | Still recorded; a person can review |
| `ADJUSTER_REVIEW` | Missing or unprocessed documents, an elevated fraud score (0.25 or more), estimate above $10,000, or data that does not agree | The assigned adjuster |
| `SENIOR_ADJUSTER` | Injuries, a total loss, or an estimate of $20,000 or more | A senior adjuster |
| `COVERAGE_REVIEW` | A recommended denial: wrong coverage, expired or lapsed policy, or VIN mismatch | A person confirms or overturns the denial |
| `SIU_REVIEW` | Fraud score of 0.60 or more | The special investigations unit |

On the 20 demo claims this sends 1 to auto-approve, 7 to adjuster review, 3 to a senior adjuster, 6 to coverage review and 3 to SIU.

**All of those thresholds are assumptions the engagement team chose.** They have not been validated by your claims, SIU or compliance staff. Confirming or changing them is the first decision on the [open items list](05-known-limits-and-open-items.md).

## What people can do

| Role | Sees | Can do |
|---|---|---|
| Adjuster | Only the claims assigned to them | Read, record a decision, void a bad agent result on their own claims |
| Lead | Every claim | The same, on any claim |
| Agent (the triage program) | The same claims as the adjuster it acts for | Record a recommendation. It **cannot** record a decision or void anything |
| Observer (monitoring) | Counts only, no claims | Read metrics |

These are checked by the program before any agent starts, not by asking a model. A claim someone is not allowed to see returns an error, and the attempt is logged.

## The adjuster console

A web page (default `http://localhost:3100`, or your HTTPS address on a server). Sign in with your API key.

- **Claims queue:** your claims, with counts (claims, triaged by the agent, waiting for a person, decided) and for each claim the agent's queue, payable amount, confidence and any decision.
- **Claim detail:** the **agent recommendation** (coverage, category, payment, confidence, why it was routed there, and the policy ids it cited), then the claim, its documents with their OCR status, the policy, and a **Your decision** panel.
- **Decision:** record Approved, Denied or Referred, with a note. The first decision wins and is final. Once it is recorded the agent cannot write to that claim again.

The console does not show guardrail or tripwire results, or per-step detail. Those are in the [drill-down dashboard](03-observability-guide.md#the-claim-drill-down-dashboard).

The console has no button to void an agent result. That is a command, described in the [runbook](02-runbook.md#void-a-bad-agent-result-roll-back-one-claim).

## What is recorded

- **Agent audit log:** every agent operation, including who engaged, what the result was, every step with its time, tokens and outcome, and the model's token usage. It holds no claim text, prompts or replies. Records are hash-chained so editing one is detectable. See [audit-log.md](../audit-log.md).
- **API audit log:** every API call, allowed or refused, with who, what and which claim.
- **Recorded results and decisions:** kept on the API's data volume. Nothing is deleted. A voided result stays on file with a voiding record.

## How its quality is checked

| Check | What it proves | Run with |
|---|---|---|
| Unit tests | The code does what it says | `make test` |
| Golden gate | 214 labelled cases (20 real, 82 generated, 112 adversarial in labelled families, 49 with a poisoned claim document) get the right category, verdict, queue and amount. Required: at least 90% and zero adversarial failures | `make eval` |
| Narrative evaluator | The wording of the recommendation matches the facts, cites its policy, invents nothing and does not use payment language on a denial | `make evaluate` |
| promptfoo grader | A second, independently written wording check, plus judge rubrics when a model is available | `make promptfoo` (opt-in install) |
| Success-criteria report | The four do-no-harm and accuracy criteria in the charter | `python agent/tools/report.py` |
| Two-user access test | The same claim requested by two users: one allowed, one refused, both logged | `make two-user` |
| Browser tests | The console flows work in a real browser (14 tests) | `run-all.ps1 -OnlyE2E` |

**Read this before quoting the results.** The golden set was labelled by the same team that wrote the rules, so a pass shows the rules run as written, not that the rules are right. Only your staff can judge that.

## What you can watch

Two Grafana dashboards show how the system is behaving and what the agent did on each claim, with the model's cost. See the [dashboard guide](03-observability-guide.md).

## Other ways in

- **MCP server:** lets an AI tool such as Claude Code or Claude Desktop list and read claims, run a triage and run the golden gate, through the same access rules. It has no tool to record a decision or void a result. See [mcp-server.md](../mcp-server.md).
- **Command line:** `python -m claimsense_agent run --claim CLM-2024-1800` and the other commands in the [README](../../README.md).

## Which model is used

The default is an **offline rule-based brain**: no model, no claim text leaves the machine. Optional model brains draft the wording: Amazon Bedrock, OpenAI (Agents SDK), and LiteLLM (any provider, or a proxy). When a model is on, claim text goes to that provider, so review your data terms first. Details and how to switch are in the [runbook](02-runbook.md#switch-or-change-the-model).
