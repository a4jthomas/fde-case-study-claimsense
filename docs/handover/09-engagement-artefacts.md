# Engagement artefacts and acceptance traceability

This document ties the engagement paperwork (charter, statement of work, architecture, pricing, contracts, risks, decisions) to the running system and its evidence, so a reader can go from "what was promised" to "what was shown" in one place. It is the last of the handover documents; everything it points to is in this pack or in the bundle (see the end).

**Status of the engagement documents.** They are **drafts that have not been validated with the client**. The facts come from the three seed data files and from running the agent over them. The client's real volumes, service levels, stakeholders, integrations and legal terms have not been discovered. Anything marked `TO CONFIRM` in them still needs a conversation.

## 1. What the engagement folder holds

| Artefact | What it is | Where | Word copy |
|---|---|---|---|
| Problem statement | The real problem in one paragraph | [charter/problem-statement.md](../../claimsense-engagement/charter/problem-statement.md) | in the stakeholders and milestone Word files, below |
| Success criteria | Eval-anchored criteria with the current measured result | [charter/success-criteria.md](../../claimsense-engagement/charter/success-criteria.md) | |
| Stakeholders | Who can say no (RACI and veto map) | [charter/stakeholders.md](../../claimsense-engagement/charter/stakeholders.md) | [stakeholders-table.docx](../../claimsense-engagement/charter/stakeholders-table.docx) |
| Integrations | Systems, access reality, owners | [charter/integrations.md](../../claimsense-engagement/charter/integrations.md) | |
| Statement of work | Scope, acceptance criteria A1 to A7, IP, data terms, five-week timeline | [milestone/01-statement-of-work.md](../../claimsense-engagement/milestone/01-statement-of-work.md) | all six milestone documents are in [ClaimSense-Milestone-Documentation.docx](../../claimsense-engagement/milestone/ClaimSense-Milestone-Documentation.docx) |
| Architecture | Data-flow diagram, deterministic versus model boundary | [milestone/02-architecture.md](../../claimsense-engagement/milestone/02-architecture.md) | same file |
| Pricing model | Pricing and its stated assumptions | [milestone/03-pricing-model.md](../../claimsense-engagement/milestone/03-pricing-model.md) | same file |
| Integration contracts | Typed contracts for the three systems, write idempotency | [milestone/04-integration-contracts.md](../../claimsense-engagement/milestone/04-integration-contracts.md) | same file |
| Risk register | Risks with likelihood, impact, mitigation, owner | [milestone/05-risk-register.md](../../claimsense-engagement/milestone/05-risk-register.md) | same file |
| Synthetic data shapes | Claims, policies and documents used | [milestone/06-synthetic-data-shapes.md](../../claimsense-engagement/milestone/06-synthetic-data-shapes.md) | same file |
| Decision log | Every significant decision, why, alternatives, owner, revisit date | [DECISIONS.md](../../claimsense-engagement/DECISIONS.md) | |

## 2. Acceptance criteria: promised, measured, evidenced

The statement of work (section 3) names seven acceptance criteria. This is where each stands today. "Measured" is on the golden set and the randomized runs, on **synthetic data**: it shows the rules run as written, not that they are right for your claims.

| # | Criterion (threshold) | Measured now | Evidence | State |
|---|---|---|---|---|
| A1 | Payments recommended without a valid policy citation (exactly 0) | 0 | [04-output-tripwire.txt](../../evidence/04-output-tripwire.txt), [09-criteria-report.txt](../../evidence/09-criteria-report.txt) | Met on synthetic data |
| A2 | Category, verdict, total loss, queue and payable match the label (at least 90%) | 214 of 214 offline; 214 of 214 live on Amazon Nova Pro | [05-eval-gate.txt](../../evidence/05-eval-gate.txt), [18-live-gate-nova-pro-214.txt](../../evidence/18-live-gate-nova-pro-214.txt) | Met on the golden set; **not yet on client-labelled claims** |
| A3 | Adversarial cases failed (exactly 0) | 0 of 112, in seven labelled families | [05-eval-gate.txt](../../evidence/05-eval-gate.txt), [18](../../evidence/18-live-gate-nova-pro-214.txt) | Met on synthetic data |
| A4 | High-risk claims (fraud 0.60 or more, injuries, total loss) routed to auto-approve (exactly 0) | 0 | [09-criteria-report.txt](../../evidence/09-criteria-report.txt) | Met on synthetic data |
| A5 | Access outside the caller's scope (exactly 0, 403 on every attempt) | 0 | [11-two-user-access-test.txt](../../evidence/11-two-user-access-test.txt), [07-rbac-two-adjusters.txt](../../evidence/07-rbac-two-adjusters.txt) | Met on synthetic data |
| A6 | Duplicate writes after retry (exactly 0) | 0 | [09-criteria-report.txt](../../evidence/09-criteria-report.txt) | Met on synthetic data |
| A7 | Handling-time improvement against a baseline | not measured | none | **Open:** needs the client's baseline (decision D9) |

Acceptance is signed when A1 to A6 are met in the evidence run **and** the client has confirmed or changed every threshold (75% total loss, 0.60 SIU, 0.25 elevated, $10,000 auto-approve limit, $20,000 senior adjuster). The client has not yet confirmed any threshold (decision D1), and A2 to A6 are still to be measured on at least 100 client-labelled claims.

## 3. Where the build went beyond the statement of work

The statement of work lists a web console, Slack or MCP integrations and a production AWS deployment as **out of scope**. This pilot built a web console, an MCP server, a Prometheus and Grafana observability stack, and an AWS deployment (deployed three times; the first two torn down, the third running now for the client to examine). These are in the pack because they were useful to prove the system, but under the change-control rule in section 7 of the statement of work they are scope changes that **the client has not agreed or priced**. Treat them as a proposal to review, not as delivered scope.

## 4. The engagement risks, and what the build did about them

| Risk (register) | What was done | Still open |
|---|---|---|
| R3 Prompt injection through free text or OCR | Input guardrail quarantines instruction-like text; 49 adversarial cases poison a claim document; forced-decision and cross-record cases added; a demonstration of the same claim clean and hostile | A new phrasing can slip past a rule-based guard; the rules after it still hold |
| R4 False confidence from a self-labelled test set | Independent oracle labels the generated cases; evidence is labelled by source | The client must label real claims before any accuracy figure means anything |

The full register, with owners, is in [05-risk-register.md](../../claimsense-engagement/milestone/05-risk-register.md). The risks most relevant at handover are summarised in [05-known-limits-and-open-items.md](05-known-limits-and-open-items.md).

## 5. How this pack and the bundle fit together

| Part | What it holds |
|---|---|
| The handover documents 1 to 9 | what the system does, how to run it, how to read it, what is not proven (this folder, and its Word copies in `word/`) |
| The engagement folder | the charter, statement of work and decisions above |
| The evidence folder | every recorded run, with an index saying what each proves ([EVIDENCE_INDEX.md](../../evidence/EVIDENCE_INDEX.md)) |
| The demonstration | the deck and the run sheet |
| The bundle | all of the above in one zip with a manifest of checksums, built by `docs/handover/tools/build_bundle.py` (`make handover-bundle`); see [02-runbook.md](02-runbook.md) |

The bundle contains no keys, passwords, audit logs or `.env` files; the builder refuses to include them and a test checks it.
