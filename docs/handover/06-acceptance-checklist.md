# Handover acceptance checklist

Work through this with the engagement team to confirm the system on your hands behaves as documented. Tick each line, write down the result you saw, and sign at the end. Nothing here needs a model, an API key or the internet except where it says so.

Run from the repository root. Part B needs Docker.

## A. The tests pass (laptop, no Docker)

| # | Check | Command | Expected | Result | OK |
|---|---|---|---|---|---|
| A1 | The one-command run | `powershell -ExecutionPolicy Bypass -File .\run-all.ps1` | Seven steps pass, the browser opens signed in with 20 claims triaged | | |
| A2 | Agent tests | `make test` (or step 1 of the run guide) | `Ran 332 tests`, `OK`. `skipped=16` is normal without the OpenAI Agents SDK | | |
| A3 | API tests | (part of `make test`) | `Ran 101 tests`, `OK` | | |
| A4 | Golden gate | `make eval` | `suite=golden cases=214 passed=214`, `adversarial: 112/112`, one `family` line each, `GATE: PASS` | | |
| A5 | Wording evaluator | `make evaluate` | `hard-check failures: 0`, `negative controls: 12/12`, `EVALUATOR: PASS` | | |
| A6 | Success criteria | `python agent/tools/report.py` | `OVERALL: PASS` (it also lists what it could not measure) | | |
| A7 | Two-user access test | `make two-user` | `TWO-USER ACCESS TEST: PASS`: the same claim gives one allowed and one refused response, both logged | | |
| A8 | Browser tests | `powershell -ExecutionPolicy Bypass -File .\run-all.ps1 -OnlyE2E` | `14 passed` | | |
| A9 | promptfoo grader (optional, large install) | `python evals/promptfoo/gate.py` | `PROMPTFOO GRADER: PASS` | | |

If `make` is not found on Windows, run it from Git Bash with `C:\ProgramData\chocolatey\bin` on the PATH, or use the underlying commands in the [run guide](../../README-RUN-AND-TEST.md).

## B. The running system (Docker)

Start it: `docker compose up -d --build`, then `docker compose ps`.

| # | Check | How | Expected | Result | OK |
|---|---|---|---|---|---|
| B1 | Health | open `http://localhost:3200/api/v1/health` | `{"status": "ok", ...}` with 20 claims and 15 policies | | |
| B2 | A request with no key is refused | `curl http://localhost:3200/api/v1/claims` | `401` | | |
| B3 | Sign in | `docker compose logs api` shows the demo keys; open `http://localhost:3100`, sign in with the `LEAD` key | The claims queue shows 20 claims | | |
| B4 | Scope | Sign in as the `ALICE` adjuster key | Only Alice's 6 claims are listed | | |
| B5 | Another adjuster's claim is refused | As `ALICE`, request `/api/v1/claims/CLM-2024-1873` (a claim assigned to someone else) | `403` | | |
| B6 | The agent writes a result | Run a triage with an agent key (runbook, "Run the agent on claims") | The claim shows an agent recommendation, reasons and policy citations in the console | | |
| B7 | A person records a decision | In the console, record Approved or Denied on that claim | The decision shows; running the agent again does not overwrite it | | |
| B8 | The agent cannot decide | `PUT /claims/{id}/decision` with an agent key | `403 ROLE_NOT_ALLOWED` | | |
| B8a | Add and revoke a user | Runbook, "Add a user" and "Revoke a user": `add-user --adjuster test1`, restart the API, sign in with the key, then `revoke --adjuster test1` and restart | The new key signs in; after the revoke and restart the same key is refused (`401`); `key-admin-audit.jsonl` has both lines and no key | | |
| B9 | Tripwire | `make tripwire` | The output guardrail blocks an uncited payment statement (`BLOCKED`) | | |
| B10 | Injection is quarantined | `make eval`, then read the adversarial line | `adversarial: 112/112 passed`. The adversarial cases include 49 with a poisoned claim document, so instruction-like text in a document is quarantined, not obeyed | | |

## C. Audit and recovery

| # | Check | How | Expected | Result | OK |
|---|---|---|---|---|---|
| C1 | Every call is logged | After B2 to B5, `docker compose exec api tail -n 20 /data/audit.jsonl` | One line per call, with user, role, action, resource and an allowed or denied decision, including the refusals | | |
| C2 | Agent runs are logged | `python -m claimsense_agent audit tail -n 10` (from `agent/` with `PYTHONPATH=src`) | Records with who engaged, the result, the steps, time and token usage | | |
| C3 | The chain is intact | `python -m claimsense_agent audit verify` | `AUDIT OK: N records, chain intact` | | |
| C4 | Void a result | Runbook, "Void a bad agent result": preview, then `--yes` | The claim returns to not triaged; the result and the void both stay on file | | |
| C4a | Escalate a flagged claim | Runbook, "Escalate a flagged claim manually", on a claim in `SIU_REVIEW`: record **Referred** with a note | The claim shows decided as Referred with your note; the API audit log has a `decision.write` line; the agent's next write is refused (`409 HUMAN_DECISION_PRESENT`) | | |
| C4b | Update the policy corpus (on a test copy) | Runbook, "Update the policy corpus": change one clause, run the retrieval test and `make eval` | The tests and the gate pass; the new text is cited after the agent restarts; revert with git and the gate passes again | | |
| C5 | Back up | Runbook, "Back up and restore the data" | A dated `.tgz` of the data volume | | |
| C6 | Restore (rehearsal, **untested until now**) | Restore that file into a scratch volume or a test environment | The claims, results and keys come back. Write down what you had to change in the runbook | | |
| C7 | Roll the code back (rehearsal, untested until now) | Runbook section 7, in a test environment | The previous commit runs and passes the health check | | |

## D. Observability

Start it: `python observability/setup.py` then `docker compose --profile observability up -d`. Run a triage first so there is data.

| # | Check | How | Expected | Result | OK |
|---|---|---|---|---|---|
| D1 | Grafana opens | `http://localhost:3300`, user `admin`, password from `observability\secrets\grafana\admin-password` | The **ClaimSense: operations** dashboard loads | | |
| D1a | Grafana opens on AWS (skip on a laptop) | Open the Session Manager port forward in the runbook, section 5 ("Open Grafana and Prometheus on the AWS server"), then `http://localhost:3300` | The **ClaimSense: operations** dashboard loads after signing in as `admin`; without a login the API answers 401 | | |
| D2 | Targets are up | Prometheus `http://localhost:9090/targets` | `api`, `agent` and `prometheus` are all up | | |
| D3 | Rules load | Prometheus `/rules` and `/alerts` | Every rule loads with no error, and no alert is firing on a healthy system | | |
| D4 | Drill-down | Open **Claim drill-down**, click a claim | Per-step outcome, tokens, cost, reason and policy ids; the overview tiles filter to that claim | | |
| D5 | Rollback guidance | Find a failed run | It shows `available` with a runnable command, or `voided` / `superseded` | | |
| D6 | An alert can be seen to fire | Stop the API (`docker compose stop api`) for over 2 minutes, then check Prometheus Alerts, then restart it | `ClaimSenseApiDown` fires. **No one is notified**: see open item D7 | | |

## E. Model brain (only if a model is being adopted)

| # | Check | Command | Expected | Result | OK |
|---|---|---|---|---|---|
| E1 | A model answers | the brain's check script ([runbook](02-runbook.md#switch-or-change-the-model)) | `model answered`, then `LIVE GATE: PASS` | | |
| E2 | The wording holds | `make evaluate` and `python evals/promptfoo/gate.py --judge` against that model | No hard failures. Note the cost and what was sent | | |
| E3 | Cost is priced | The model appears in `model_prices.json` | The drill-down shows a cost, not "unpriced" | | |

## F. Documents handed over

| # | Item | Where |
|---|---|---|
| F1 | Feature guide | [01-feature-guide.md](01-feature-guide.md) |
| F2 | Operations runbook | [02-runbook.md](02-runbook.md) |
| F3 | Dashboard guide | [03-observability-guide.md](03-observability-guide.md) |
| F4 | Correction-of-errors template | [04-correction-of-errors.md](04-correction-of-errors.md) |
| F5 | Known limits and open items | [05-known-limits-and-open-items.md](05-known-limits-and-open-items.md) |
| F6 | Run and test guide | [README-RUN-AND-TEST.md](../../README-RUN-AND-TEST.md) |
| F7 | AWS deployment runbook | [deploy/aws/README.md](../../deploy/aws/README.md) |
| F8 | API reference, rules, audit log, data dictionary, evaluators, MCP | [docs/](../) |
| F9 | Charter, decisions, risks | [claimsense-engagement/](../../claimsense-engagement/) |
| F10 | Recorded evidence of past runs | [evidence/EVIDENCE_INDEX.md](../../evidence/EVIDENCE_INDEX.md) |
| F11 | Demonstration run sheet and deck | [07-demo-run-sheet.md](07-demo-run-sheet.md), [demo/](demo/) |
| F12 | Incident drill report | [08-incident-drill-report.md](08-incident-drill-report.md) |
| F13 | Engagement artefacts and acceptance traceability | [09-engagement-artefacts.md](09-engagement-artefacts.md) |
| F14 | Everything above in one zip with a checksum manifest | `python docs/handover/tools/build_bundle.py` (or `make handover-bundle`) writes `dist/ClaimSense-Handover-Bundle.zip`; check `MANIFEST.md` inside it |

## G. Before real use

None of these is done. Do not process real claims until each has an owner and a date.

- [ ] The open decisions D1 to D9 in [05-known-limits-and-open-items.md](05-known-limits-and-open-items.md) are answered.
- [ ] The demo keys are removed and a key is issued per person.
- [ ] The AWS deployment has been run end to end in a test account, and the restore and rollback steps rehearsed.
- [ ] Alerts go to a person.
- [ ] The golden set includes cases labelled by your own staff.
- [ ] A retention and privacy review is done for real claimant data and for the chosen model provider.

## Sign-off

| Role | Name | Date | Signature |
|---|---|---|---|
| Client owner (claims leadership) | | | |
| Client IT / operations | | | |
| Client security or compliance | | | |
| Engagement team lead | | | |

Exceptions agreed at sign-off (anything above that did not pass, who owns it, by when):

