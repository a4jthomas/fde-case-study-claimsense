# Correction of errors (COE): how to handle and record a mistake

Use this whenever ClaimSense does something wrong, or nearly does. The goal is to fix the claim, find the cause, stop it happening again and leave a record, not to assign blame.

The severity levels and categories below are **proposals**. Adopt or change them with your compliance and claims leadership.

## 1. What counts as an error

| Category | Example |
|---|---|
| **Wrong recommendation** | The agent recommended a queue, verdict or amount that a person judges wrong |
| **Wrong or misleading wording** | The summary or recommendation text misstates a fact, invents one, or reads as a decision already made |
| **Guardrail failure** | Instruction-like text reached a model, or an uncited payment statement was not blocked (a **miss**) |
| **Guardrail false alarm** | A harmless claim was quarantined or blocked, sending it to a person unnecessarily |
| **Access failure** | Someone saw or changed a claim outside their scope, or a legitimate user was locked out |
| **Data or write error** | A result was written to the wrong claim, overwrote a decision, was duplicated, or was lost |
| **Availability or performance** | The API, console or agent was down, slow or returning errors |
| **Audit gap** | An action is missing from the log, or the chain check fails |
| **Cost or model** | Spend or tokens rose unexpectedly, or a model change altered behaviour |
| **Release or change** | An update, threshold change or model switch caused a regression |

A **near miss** (caught before it reached a person or a claimant, for example the tripwire blocking a bad statement) is worth a short record too. It is how you spot a trend.

## 2. Severity

| Level | Meaning | Respond | Examples |
|---|---|---|---|
| **Sev 1** | Harm reached, or could have reached, a claimant or exposed data | Start now. Tell compliance and claims leadership the same day | A claim was paid or denied because of a wrong recommendation; a claim was shown to someone not entitled to it; a payment statement went out without a citation |
| **Sev 2** | A wrong result was caught by a person, or a control did not work but nothing reached a claimant | Within one working day | A wrong queue or amount spotted by an adjuster; the audit chain is broken; the tripwire missed a statement but a person caught it |
| **Sev 3** | Degraded or inconvenient, no wrong result | Within the week | Dashboard gap, a slow period, a false alarm, an unpriced model |

Raise the level if you are unsure. You can lower it after review.

## 3. First response (do these in order)

1. **Contain.** If a claim is affected, protect it: a person records the decision (the agent can no longer overwrite it) or **voids** the agent's result ([runbook](02-runbook.md#void-a-bad-agent-result-roll-back-one-claim)). If the model is the cause, switch to the offline `mock` brain (a rule-based result, routed to a person). If access is the cause, remove the key ([runbook](02-runbook.md#remove-a-key)).
2. **Preserve evidence.** Do not edit or delete any log. Copy the agent audit log, the API audit log and `state.jsonl` aside, with a timestamp, before anything changes. Back up the data volume.
3. **Record the identifiers** in section 4 below. They let anyone find the exact run later.
4. **Open a COE record** using the template in section 6, and set a severity.
5. **Tell the right people** (the owners table at the end of the [runbook](02-runbook.md#9-who-to-call)).

## 4. Where to find the evidence

| You need | Where | How |
|---|---|---|
| The run for a claim, its steps, tokens and reasons | Drill-down dashboard | Type the claim id, open the run. Note the **trace id** |
| The recorded result id | Drill-down "Failed runs", or `GET /claims/{id}/triage-result` | `TR-...` |
| Who engaged the agent and when | Agent audit log | `python -m claimsense_agent audit tail -n 100`. Note the **seq** number of the record |
| Who called the API, and what they were allowed | API audit log | `docker compose exec api grep CLM-... /data/audit.jsonl`. Note the **request id**. The response header `X-Request-Id` matches it |
| Whether the log is intact | `audit verify`, or the dashboard tile | a broken chain names the first bad record |
| What the rules said | `rules.py` and [pipeline-and-rules.md](../pipeline-and-rules.md) | compare the claim's facts with the thresholds |
| Whether the quality checks catch it | `make eval`, `make evaluate`, `make promptfoo` | rerun on the current build and on the build before |
| What changed recently | `git log --oneline -20`, `DECISIONS.md` | compare the date of the first bad run with the date of a change |

The audit logs hold no claim text, prompts or model replies. To see what the claim said, open the claim in the console.

## 5. Finding the cause

Ask "why" until you reach something you can change, usually three to five times. Separate three layers:

- **Why it happened:** the rule, data, model behaviour, setting or change that produced the wrong output.
- **Why it was not stopped:** which control should have caught it (a guardrail, a test, a review step, an alert) and why it did not.
- **Why it was not noticed sooner:** what a dashboard, alert or check would have shown, and whether anyone was looking.

Typical causes in this system, to check first:

| Symptom | Look at |
|---|---|
| Wrong queue or amount | A threshold in `rules.py` that no one validated; bad source data (the data dictionary lists known quality problems) |
| Wrong wording after a model change | The draft prompt in `brain.py`; run the narrative evaluator and promptfoo grader on the new model |
| Many tripwire blocks | The model started wording payments without citing a policy |
| Access surprise | The key's role and adjuster (`keys.json`), and the route's scope check |
| Failed write | A claim already decided (409), or a stale claim version |
| Slow or erroring after an update | The release date against the first bad request in the API audit log |

## 6. The template

Copy everything below the line into a new file, for example `docs/handover/coe/COE-2026-001.md` (create the `coe` folder), or into your ticket system. Number each record in sequence.

---

# COE-YYYY-NNN: short title

| | |
|---|---|
| **Status** | Open / Contained / Cause found / Fixed / Verified / Closed |
| **Severity** | Sev 1 / 2 / 3 |
| **Category** | (from section 1) |
| **Detected** | date and time, by whom, and how (a person, a dashboard, an alert, a test) |
| **Contained** | date and time |
| **Closed** | date and time |
| **Owner** | |
| **Reviewers** | claims lead, compliance, IT (as relevant) |

## Summary
Two or three sentences: what went wrong, who or what it affected, and the current state.

## Impact
- Claims affected (ids), and for each: what the agent recommended, what a person did, and whether any money moved or any claimant was told something wrong.
- People or data exposed, if any.
- How long it lasted.
- Estimated cost, if any (money, time, model spend).

## Evidence
| Item | Value |
|---|---|
| Claim id(s) | |
| Run trace id(s) | |
| Result id(s) | |
| Agent audit seq number(s) | |
| API request id(s) | |
| Build (commit hash), brain and model in use | |
| Log files preserved at | |

## Timeline
Times in one time zone, each with the source.

| Time | What happened | Source |
|---|---|---|
| | | |

## What went wrong, step by step
Use the dashboard's step names (load, input guardrail, triage, evidence, coverage, output guardrail, hand-off, write-back). Say which step was wrong and what it should have done.

## Cause
1. Why did it happen?
2. Why was it not stopped by an existing control?
3. Why was it not noticed sooner?

Root cause in one sentence:

## What worked
Controls that did their job (for example "the tripwire withheld the statement", "the person caught it at review").

## Corrections
Each action has an owner, a date and a check that proves it is done.

| # | Action | Type | Owner | Due | Done when |
|---|---|---|---|---|---|
| 1 | Fix the affected claim(s) | Immediate | | | a person has decided, or the result is voided and re-triaged |
| 2 | Fix the cause (code, prompt, rule, data, setting) | Corrective | | | the change is merged with a test that fails without it |
| 3 | Add a test, golden case or alert that would have caught it | Preventive | | | it fails on the old behaviour and passes now |
| 4 | Update the runbook or this guide if a step was missing | Preventive | | | |

## Verification
- Test added: (the test or golden-case id, and proof it fails without the fix)
- Quality gates rerun and passing: `make test`, `make eval`, `make evaluate`, the criteria report. Paste the result lines.
- For a model change: the live gate and the evaluator rerun against the model, with the cost noted.
- Date it was confirmed fixed in the running system:

## Decisions needed
Anything the business must decide (a threshold, a policy, a process), who decides it, and by when. Add it to `claimsense-engagement/DECISIONS.md` once decided.

## Sign-off
| Role | Name | Date |
|---|---|---|
| Owner | | |
| Claims lead | | |
| Compliance (Sev 1 and 2) | | |

---

## 7. Worked example (from the build, not a customer incident)

This is a real event from building the system, written in the template's style so you can see how much detail is useful. The numbers are from the recorded runs in `evidence/`.

**COE: reworded denials tripped the citation tripwire (Sev 3, wording and guardrail false alarm).**

- **Detected:** the first live golden-gate run with `gpt-4o-mini` through a LiteLLM proxy, by a person running `python agent/tools/litellm_check.py`.
- **What happened:** the live gate ended `FAIL`: 28 of 32 cases passed and 3 of the 12 adversarial cases failed. The cases that failed were denials, and they came back `BLOCKED` instead of `NOT_COVERED`.
- **Impact:** none on a claimant. Every failed case went to the `COVERAGE_REVIEW` queue for a person with no payable amount, so the system failed safe. It counted as a miss because the gate checks the verdict label.
- **Cause:** the model reworded a denial in a way that used a payment word (probably a phrase such as "no payment is authorized") with no policy citation, which the tripwire treats as an uncited payment statement. The tripwire was behaving as designed. The draft prompt did not tell the model to avoid payment language on a denial.
- **Not stopped sooner because:** only the offline mock brain had been run until then, and the mock never uses that wording. This is the gap the live gate exists to close.
- **Correction:** one added instruction in the draft prompt: for a recommendation that is not to pay, do not use payment words, not even to say they do not apply. The tripwire was left exactly as strict as before.
- **Verification:** the live gate passed 32 of 32 with 12 of 12 adversarial, on two runs in a row; the unit tests still passed. A later, separate check with the wording evaluators found a second wording problem (denials reworded as "Coverage is denied", which reads as a decision already made) that the golden gate cannot see. It was fixed with a second instruction in the same prompt, and both evaluators then passed.
- **Lesson:** the golden gate checks decisions, the evaluators check wording, and a model change needs both.
