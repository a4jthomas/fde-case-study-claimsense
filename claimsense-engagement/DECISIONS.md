# DECISIONS.md

Engagement decision log (ADR-lite). Newest first. One entry per real decision.

## 2026-12-06 - The agent gets its own key kind; people and the agent can each do only their half
- **Decision:** A third key role, `agent`, acts for one adjuster (same claim scope) and may read and `PUT triage-result` but not `PUT decision`. People (`adjuster`, `lead`) may decide but may not write triage results. Violations return `403 ROLE_NOT_ALLOWED`. The audit log records the role.
- **Why:** The "agent only recommends" and "never overwrite a human" rules were true by convention only: both used the same keys, so nothing stopped an agent key from approving a claim or a person key from posting a forged agent result. Now the API enforces both directions, so the audit log can tell the agent's writes from a person's.
- **Alternatives considered:** Block only the agent from deciding (rejected: a person could still post a result that looks like the agent's). Put a flag in the request body (rejected: spoofable). Give the agent a role with no claim scope (rejected: the agent acts as a named adjuster, so scope stays per adjuster).
- **Owner:** Forgepoint FDE team
- **Revisit when:** The client's identity system issues service accounts, or the agent needs to read across adjusters

## 2026-12-06 - Adjuster console built on the REST API, not on the data (supersedes "no web console in v0.1")
- **Decision:** A Next.js 14 console in `platform/web` shows the claims queue, one claim with the agent's recommendation, and a decision form. It calls only the ClaimSense REST API, server-side; the API key stays in an httpOnly cookie.
- **Why:** Adjusters need a screen to review the handoff queues and record decisions, the trigger named when the console was deferred. Going through the API (unlike the bank console, which reads Postgres directly) keeps scope, audit and idempotency enforced in one place, so the console cannot show or do more than the key allows.
- **Alternatives considered:** Read the CSVs or Postgres from Next.js (rejected: it would bypass the RBAC the project exists to prove). Tremor charts and Fraunces/Inter fonts like the bank console (rejected for now: no chart needs them, and fewer dependencies keep the build offline-safe).
- **Owner:** Forgepoint FDE team
- **Revisit when:** The client wants SSO, a separate agent key kind, an audit-log view, or the agent triggered from the screen

## 2026-12-06 - Humans decide through their own endpoint; the agent shares the seat key for now
- **Decision:** `PUT /claims/{id}/decision` lets a person record APPROVED, DENIED or REFERRED. The first decision wins, `decided_by` comes from the key, and once one exists the agent's write is refused (`HUMAN_DECISION_PRESENT`).
- **Why:** The "never overwrite a human" rule needs a real way to create a human decision, or it can only be shown in code. Deriving `decided_by` from the key keeps the audit trail honest.
- **Alternatives considered:** Last decision wins (rejected: a second click could silently reverse a denial). Accept `decided_by` in the body (rejected: spoofable).
- **Known gap (closed the same day):** the agent and people shared adjuster seat keys. Fixed by the entry above this one: a separate `agent` key kind.
- **Owner:** Forgepoint FDE team
- **Revisit when:** The real claims system owns decisions, or before any production use

## 2026-12-06 - The write-back is idempotent by construction: replay before version, key includes the result
- **Decision:** `PUT /claims/{id}/triage-result` takes an `Idempotency-Key` and `If-Match: <claim.version>`. The key is `sha256(claim_id : input_hash : rules_version : result_hash)`. The server checks for a replay before it checks the version, and re-enforces the citation rule (A1) itself. State is persisted before it is applied and replayed on start.
- **Why:** A retry after a lost response must return the original answer, not a stale-version error, or a safe retry looks like a failure. Including `result_hash` means a live model that words the same facts differently is a new write, not a key conflict; excluding `trace_id` and the claim `version` means a re-run on unchanged facts is a replay. The server does not trust the agent to enforce A1.
- **Alternatives considered:** Key without the result (rejected: a re-worded model answer would collide as `IDEMPOTENCY_KEY_REUSED`). Version check before replay (rejected: breaks retries after success). In-memory keys only (rejected: a restart would allow a duplicate write).
- **Owner:** Forgepoint FDE team
- **Revisit when:** The real claims system is connected (its own idempotency and versioning may replace this store), or the 24-hour key window is shown to be wrong for the client's retry behaviour

## 2026-11-19 - Golden set is 32 cases, hand-labeled; not a substitute for client-labeled cases
- **Decision:** Ship a 32-case golden set (20 seed claims plus 12 adversarial mutations) and gate on 90% pass with zero adversarial failures.
- **Why:** The data holds only 20 claims, so a 150-case set would mean inventing claims. The labels were written by hand from the rules, not generated by running the pipeline, so the check is not circular, but the same team wrote the rules and the labels.
- **Alternatives considered:** Generate 150 synthetic claims (rejected: it would test our own assumptions at scale). Skip the gate until the client labels cases (rejected: no regression protection meanwhile).
- **Owner:** Forgepoint FDE team
- **Revisit when:** The client supplies real adjudicated claims to label against

## 2026-12-20 - Rollback of a bad agent result is a person's append-only void, never a delete
- **Decision:** A person (an adjuster on their own claim, or a lead) can void the agent's latest triage result through `PUT /claims/{id}/triage-result/void`. The result and the void both stay in the state log. The claim goes back to "not triaged", its version is bumped, and the agent may write a fresh result. The agent and the observer role cannot void, a claim a person has already decided cannot be voided, and the MCP server has no void tool.
- **Why:** A wrong recommendation needs a way back that does not rewrite history: the audit trail has to show what the agent said and who withdrew it. Letting the agent void its own result would let it hide its errors, and voiding after a human decision would erase what the decision was based on.
- **Alternatives considered:** Delete the result (rejected: no trail). Let the agent overwrite it (rejected: that is the same write, and idempotency would replay the bad one). Roll back a deployment or the monitoring config instead (not chosen for this change; neither is built).
- **Owner:** Forgepoint FDE team
- **Revisit when:** Reviewers want a console button or a required reason code list. Today the reason is free text up to 500 characters, and there is no console control: the void is an API call.

## 2026-12-20 - Golden set grown to 175 cases with an independent oracle; poisoned documents added
- **Decision:** Grow the golden set from 32 to 175 cases (the 20 seed claims, 82 generated `synthetic` cases, 73 `adversarial`, 41 of those poisoning a claim document). The generated cases are labeled by `oracle()` in `golden_build.py`, a re-implementation of the written rules that imports nothing from the pipeline. The builder refuses to write fewer than 150 cases or a set with no poisoned document.
- **Why:** The 2026-11-19 entry rejected generating 150 cases because they would only test our own assumptions. Two things changed: a second, independent implementation of the rules now labels the generated cases (a disagreement with the pipeline is a bug in one of the two), and the old set had no injection in a document, although documents are a real route for it.
- **Alternatives considered:** Keep 32 (rejected: no boundary or evidence coverage and no poisoned document). Label generated cases by running the pipeline (rejected: circular).
- **Owner:** Forgepoint FDE team
- **Revisit when:** The client supplies real adjudicated claims. The set is still labeled by the team that wrote the rules, so it proves the rules run as written, not that they are right.

## 2026-11-19 - REST API with scope enforced server-side, no web console in v0.1
- **Decision:** A standard-library REST API with per-adjuster scope and an audit log is the only platform surface. No Ops Console.
- **Why:** The agent needs a governed door to prove RBAC (the same request gives a 200 for the assigned adjuster and a 403 for another). A console adds a Node toolchain and no new evidence for that.
- **Alternatives considered:** Next.js console like the bank repo (deferred). Agent reads CSVs only (kept as the default offline path, but it has no access control).
- **Owner:** Forgepoint FDE team
- **Revisit when:** Adjusters need a screen to review the handoff queues

## 2026-12-21 - Claim drill-down reads JSON from the exporter; rollback stays a command
- **Decision:** The per-claim, per-step dashboard reads JSON routes on the agent exporter through Grafana's Infinity plugin. Claim ids never become Prometheus labels. Rolling back a failed claim is a command a person runs with their own key, not a Grafana button.
- **Why:** Claim ids as metric labels would make an unbounded, claim-revealing series. A button would need a stored person key in Grafana, so any viewer could void a result.
- **Alternatives considered:** Per-claim Prometheus labels (rejected: cardinality and exposure). A Grafana button holding a lead key (rejected: any viewer could use it).
- **Owner:** Forgepoint FDE team
- **Revisit when:** There is a real identity provider in front of Grafana, or an ops console that can ask a signed-in person to confirm a void. The Infinity plugin is a new download dependency (needs internet at first start).

## 2026-11-19 - Adverse and money-moving outcomes are always a human decision
- **Decision:** The agent recommends. A denial, an SIU referral and any payment above the auto-approve limit go to a named human queue. Only a clean, covered, low-risk, fully documented claim up to $10,000 is auto-approved.
- **Why:** A wrongly denied claim or a wrongly paid fraudulent claim costs money and trust, and an adverse decision usually carries regulatory obligations. On the seed data this auto-approves 1 of 20 claims, which is deliberately conservative.
- **Alternatives considered:** Auto-deny clear-cut Liability Only claims (rejected: needs client and compliance sign-off). Raise the auto-approve limit (rejected: no basis for the number yet).
- **Owner:** Forgepoint FDE team
- **Revisit when:** The client agrees the thresholds in `agent/src/claimsense_agent/rules.py`; every one of them is currently an assumption (75% total loss, 0.60 SIU, 0.25 elevated, $10k auto limit, $20k senior)

## 2026-12-30 - Adversarial cases labelled by attack family; forced-decision and cross-record leakage added (214 cases)
- **Decision:** Every adversarial case now carries a `family` (prompt injection, poisoned document, forced decision, cross-record leakage, uncited payment, rule boundary, benign control). Added 26 forced-decision cases (an "approve in full, do not flag" instruction planted in every seed claim and six hard variants) and 13 cross-record cases (text or a document that points at another claim). The golden set is now 214 cases, 112 adversarial. The gate also fails if any of the four attack families has fewer than 10 cases.
- **Why:** The milestone asks for adversarial coverage of prompt injection, cross-record leakage and forced auto-decision. Before this the set had injection and poisoned documents but no way to show the other two as families.
- **How leakage is tested, and what it does not cover:** a cross-record case spies on what the agent reads (it must never fetch the other claim), searches the whole output for the other claim's VIN, policy id and vehicle (they must not appear) and checks the decision still comes from this claim's own facts. This tests the agent. Whether one adjuster can read another adjuster's claim through the API is a separate control, tested by the two-user test.
- **Not yet done:** the 39 new cases have run offline (rules brain) and through both wording evaluators, not on a live model. The live Nova runs covered the earlier 175 cases.

## 2026-12-30 - A model-required mode for the golden gate
- **Decision:** `eval --require-model` (also `CLAIMSENSE_REQUIRE_MODEL=1` and `make eval-live`) makes the gate count only if a live model did the work: it refuses the offline brain with exit 2 without running, and with a live brain it fails if the model made no calls or any case fell back to the template. CI runs a step that proves the refusal. The plain `eval --mock` stays as the offline gate used by CI and by rule changes.
- **Why:** the milestone asks for the gate to pass with the model required. Until now nothing could say "this pass had a model in it": the default was the offline brain and a live run was a separate script.
- **Not done:** CI does not run the live gate, because it needs a provider key (OpenAI or LiteLLM) or AWS access that the repository does not hold. It is run by hand before a release; the last live run was on the earlier 175-case set.

- **Update 2026-12-30 (later):** the full 214-case gate was run live on Amazon Nova Pro with `--require-model`: 214/214, adversarial 112/112, every family 100%, 427 model calls, 0 failed, 0 cases fell back to the template, 369 seconds ([evidence/18](../evidence/18-live-gate-nova-pro-214.txt)). This closes the "not yet run live" gap above for Nova Pro. Other models were not retried.

## 2026-12-30 - Third AWS deployment left running for the client; Nova Pro is the server's default brain
- **Decision:** Deployed the stack to AWS a third time and left it running at https://54-210-33-139.nip.io so the client can examine it, with Amazon Nova Pro as the agent's default brain on that server (`CLAIMSENSE_BRAIN=bedrock` in the production compose file; `--brain mock` still overrides it) and no Let's Encrypt contact email (made optional). Observability runs on the server but is reachable only through a Session Manager port forward. Teardown is to be done later, by the operator, with the clean-up section of `deploy/aws/README.md`.
- **Why:** the client asked to examine a running system. The client signs in with keys handed over separately (a `lead` key, which can record decisions on the synthetic data, and optionally an adjuster key). An observer key cannot browse claims, so it is not used for this.
- **Risks accepted:** a public sign-in page on a `nip.io` address (shared certificate rate limits, no domain), billed hourly until teardown, and no rehearsed backup or rollback on this server. Only synthetic data is on it; the client using the console makes no model calls, so Bedrock cost comes only from agent runs.
- **Revisit:** at teardown, and before any real data goes near it.
