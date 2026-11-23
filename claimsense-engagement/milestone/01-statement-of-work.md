# Statement of Work: ClaimSense Auto-Claims Triage Pilot

**Status:** DRAFT; sections 4 and 5 need review by both parties' counsel. `TO CONFIRM` marks unvalidated assumptions. **Parties:** Forgepoint FDE team ("Provider") and the Client claims organization ("Client").

## 1. Purpose

Of 20 sampled auto claims, only 1 arrives with a file an adjuster could approve without further work. The Provider will build and prove a triage agent that gathers evidence from the claims, policy and document systems, recommends a coverage outcome, and routes each claim to a human queue. **The agent recommends. It never denies a claim, refers to SIU, or pays above the auto-approve limit on its own.**

## 2. Scope

**In scope**
- Read-only integration with three Client systems: claims, policy administration, document management/OCR (see `04-integration-contracts.md`).
- A triage pipeline with input and output guardrails, routing to five queues: `SIU_REVIEW`, `COVERAGE_REVIEW`, `SENIOR_ADJUSTER`, `ADJUSTER_REVIEW`, `AUTO_APPROVE`.
- One idempotent write (queue assignment and recommendation), per-adjuster scope enforced server-side, and an audit log.
- A golden evaluation suite, extended with Client-labeled cases, used as a release gate.
- Shadow-mode operation beside adjusters; no decision depends on the agent until acceptance.

**Out of scope:** releasing payments, denials or SIU referrals without a human; a web console, Slack/MCP integrations and production AWS deployment; changes to Client source systems beyond the one write; regulatory or legal determinations, which the Client's compliance team owns.

## 3. Acceptance criteria

Measured on the golden set plus at least 100 Client-labeled adjudicated claims `TO CONFIRM`. Thresholds are proposed, not agreed.

| # | Criterion | Threshold |
|---|---|---|
| A1 | Payments recommended or auto-approved without a valid policy coverage citation | exactly 0 |
| A2 | Cases where category, coverage verdict, total-loss flag, queue and payable match the label | >= 90% |
| A3 | Adversarial cases failed (injection, expired policy, boundary values) | exactly 0 |
| A4 | Claims with fraud >= 0.60, injuries or total loss routed to `AUTO_APPROVE` | exactly 0 |
| A5 | Agent access outside the calling adjuster's scope | exactly 0 (403 on every attempt) |
| A6 | Duplicate writes after retry | exactly 0 |
| A7 | Handling-time improvement vs. baseline | set after the Client supplies a baseline `TO CONFIRM` |

Acceptance is signed when A1 to A6 are met in the Week 5 evidence run and the Client has confirmed or changed every threshold in `rules.py` (75% total loss, 0.60 SIU, 0.25 elevated, $10k auto-approve limit, $20k senior).

## 4. Intellectual property

- **Client data and outputs.** The Client owns all Client data and every triage result produced from it.
- **Deliverables.** On final payment the Client receives a perpetual, non-exclusive license to use, modify and run the delivered code, rules, prompts and evaluation sets inside its organization.
- **Provider background IP.** Pre-existing tools, libraries and methods stay with the Provider and are listed in the handover note.
- **Feedback and labels.** Client-labeled cases remain Client property and are not used to train or evaluate anything for other clients.

## 5. Data handling

- **No production data before sign-off.** Work starts on seed or synthetic data. Production access requires written approval from the Client's IT/security owner `TO CONFIRM`.
- **Least privilege.** Read-only credentials, scoped per adjuster seat; the agent cannot widen its own scope.
- **Minimization.** Policy holder names are not requested. Free text is untrusted and quarantined if it contains instruction-like text.
- **Model providers.** No Client data goes to a third-party model without the Client's written approval of the provider and its retention terms.
- **Audit.** Every request is logged (time, identity, path, status, allow/deny) and available to the Client.
- **Retention.** Provider copies of Client data are deleted within 30 days of acceptance or termination, confirmed in writing `TO CONFIRM`.

## 6. Five-week timeline

| Week | Focus | Exit gate |
|---|---|---|
| 1 | Discovery, veto confirmation, access requests, baseline metrics | Charter signed; owners named; thresholds reviewed |
| 2 | Read-path integration on non-production data; contracts frozen | Contract tests pass for all three systems |
| 3 | Pipeline on Client data; model-assisted narrative behind guardrails; idempotent write | A1, A3, A4 hold on the golden set |
| 4 | Client labels cases; shadow mode; threshold tuning | A2 measured on Client-labeled cases |
| 5 | Evidence run, handover, training, acceptance review | A1 to A6 evidenced and signed |

## 7. Client responsibilities and change control

The Client provides named system owners, test credentials, 100 adjudicated claims for labeling, and adjuster time for shadow review. Access delays move the timeline day for day. Scope changes are written, priced and agreed first.
