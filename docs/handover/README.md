# ClaimSense: client handover pack

Handover of the ClaimSense auto-claims triage pilot, as of 2026-12-30. Start here.

**In one sentence:** an agent reads each auto claim, checks it against the policy and the documents, and recommends a queue for a person. It never decides a denial, a referral or a large payment. Every step is recorded, and two dashboards show what it did.

**What this is, and is not.** It is a working, tested pilot on synthetic data. It is **not** a production system: it has not run on your infrastructure, with your data or against your policies. Read [05-known-limits-and-open-items.md](05-known-limits-and-open-items.md) before relying on it.

## Start here, by role

| You are | Read first | Then |
|---|---|---|
| Claims leadership, SIU, compliance | [01-feature-guide.md](01-feature-guide.md) | [05-known-limits-and-open-items.md](05-known-limits-and-open-items.md): decisions D1 to D9 are yours |
| Adjuster | [01-feature-guide.md](01-feature-guide.md), "The adjuster console" | the claim drill-down in [03-observability-guide.md](03-observability-guide.md) |
| IT operations | [02-runbook.md](02-runbook.md) | [03-observability-guide.md](03-observability-guide.md), [04-correction-of-errors.md](04-correction-of-errors.md) |
| IT security | [02-runbook.md](02-runbook.md), section 8 | [05-known-limits-and-open-items.md](05-known-limits-and-open-items.md), sections 3 and 4 |
| Taking over the code | [../../README.md](../../README.md), [../../README-RUN-AND-TEST.md](../../README-RUN-AND-TEST.md) | [../pipeline-and-rules.md](../pipeline-and-rules.md), [../api-reference.md](../api-reference.md) |
| Signing off the handover | [06-acceptance-checklist.md](06-acceptance-checklist.md) | |

## The documents

| # | Document | What it holds |
|---|---|---|
| 1 | [Feature guide](01-feature-guide.md) | What the system does, step by step, the five queues, who can do what, the console, what is recorded, and how quality is checked |
| 2 | [Operations runbook](02-runbook.md) | What runs where, start and stop, routine checks, every alert and its first action, keys, voiding a result, backup and restore, switching the model, changing a threshold, updating and rolling back, troubleshooting |
| 3 | [Dashboard guide](03-observability-guide.md) | How to open and read both Grafana dashboards, what each row and outcome means, how cost is worked out, and where to find the answer to common questions |
| 4 | [Correction of errors](04-correction-of-errors.md) | What counts as an error, severity levels, the first response, where the evidence is, how to find the cause, a blank template and a worked example |
| 5 | [Known limits and open items](05-known-limits-and-open-items.md) | The decisions the client must make, what is not proven, what is not built, and behaviours to know about |
| 6 | [Acceptance checklist](06-acceptance-checklist.md) | A checklist of commands with expected results, rehearsals still to do, and a sign-off table |
| 7 | [Demonstration run sheet](07-demo-run-sheet.md) | A 15-minute client demonstration: what to run, from where, what you should see, and what to do if it fails |
| 8 | [Incident drill report](08-incident-drill-report.md) | The one-page report of the bad-release drill: timeline, time to detect and to verified recovery, what was found |
| 9 | [Engagement artefacts and acceptance traceability](09-engagement-artefacts.md) | The charter, statement of work, architecture, risks and decisions, and each acceptance criterion tied to its evidence |

## What was verified, and how

| Item | State | Evidence |
|---|---|---|
| 332 agent tests and 101 API tests | pass | `make test`, and CI on every push to `main` |
| Golden gate | 214 of 214, adversarial 112 of 112 in labelled families (offline rule-based brain) | `make eval`, [evidence/](../../evidence/EVIDENCE_INDEX.md) |
| Wording evaluators (two, independent) | pass offline; both found the same wording problems on a live model, which a prompt change fixed | `make evaluate`, `make promptfoo` |
| Success-criteria report | `OVERALL: PASS` | `python agent/tools/report.py` |
| Access control | the same claim returns 200 to one user and 403 to another, both audited | `make two-user`, [evidence/](../../evidence/EVIDENCE_INDEX.md) |
| Browser tests | 14 pass | `run-all.ps1 -OnlyE2E` |
| Live model | `gpt-4o-mini` through a LiteLLM proxy and the OpenAI Agents SDK: gate and evaluators pass (before the 2026-12-29 prompt fix; not re-run since). **Amazon Nova Pro and Nova Lite on Bedrock: live gate 175 of 175, adversarial 73 of 73, on the 175-case set of that date; and 214 of 214, adversarial 112 of 112 with the model required on 2026-12-30**, from a laptop and from the AWS server's IAM role | [evidence/](../../evidence/EVIDENCE_INDEX.md) |
| AWS deployment | **running now at https://54-210-33-139.nip.io** for the client to examine (third deployment, Amazon Nova Pro on Bedrock from the server's IAM role, observability on, teardown later); two earlier deployments were torn down; Grafana reached through a Session Manager port forward; not yet tried on a server: restore and rollback | [deploy/aws/README.md](../../deploy/aws/README.md) |
| Dashboards | every query returns data on a throwaway Grafana; **not seen in your Grafana** | [03-observability-guide.md](03-observability-guide.md) |

## Word copies

[word/](word/) has each document above as a Word file (`00-Handover-Index.docx` to `09-Engagement-Artefacts.docx`), for people who work in Word. Keep the files in one folder so the links between them work. The markdown is the source: after editing it, rebuild the Word files with `make handover-docx` (or `cd docs/handover/tools && npm ci && node md_to_docx.js`). Needs Node.js 18 or later.

## Where everything else is

| Topic | Where |
|---|---|
| Run and test it from a laptop with nothing installed | [../../README-RUN-AND-TEST.md](../../README-RUN-AND-TEST.md) |
| Host it on AWS with Bedrock | [../../deploy/aws/README.md](../../deploy/aws/README.md) |
| The rules and thresholds | [../pipeline-and-rules.md](../pipeline-and-rules.md) |
| The REST API | [../api-reference.md](../api-reference.md) |
| The audit log | [../audit-log.md](../audit-log.md) |
| The evaluators | [../evaluator.md](../evaluator.md) |
| The MCP server | [../mcp-server.md](../mcp-server.md) |
| The data | [../data-dictionary.md](../data-dictionary.md) |
| Metrics, alerts and dashboards (technical) | [../../observability/README.md](../../observability/README.md) |
| The charter: problem, stakeholders, success criteria, risks, decisions | [../../claimsense-engagement/](../../claimsense-engagement/) |

## Contacts

Fill in before sign-off. The full owners table is at the end of the [runbook](02-runbook.md#9-who-to-call).

| Role | Name | Contact |
|---|---|---|
| Client owner | | |
| Client IT / operations | | |
| Engagement team lead | | |
