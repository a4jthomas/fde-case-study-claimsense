# Evidence index

Real output captured by running the commands below on 2026-11-19 (Python 3.14, Windows, standard library only). Re-capture after any change to the rules.

| File | Command | Shows |
|---|---|---|
| `01-agent-run-auto-approve.txt` | `claimsense_agent run --claim CLM-2024-1800 --mock` | the one clean claim auto-approved, $2,700 |
| `02-agent-run-siu.txt` | `... --claim CLM-2024-1873` | fraud 0.87 referred to SIU, payment held |
| `03-agent-run-not-covered.txt` | `... --claim CLM-2024-2019` | hail on a Liability Only policy, recommended denial to a human |
| `04-output-tripwire.txt` | `... --claim CLM-2024-1800 --demo-tripwire` | uncited payment statement blocked (the scorecard FAIL on the guardrail line is intentional) |
| `05-eval-gate.txt` | `claimsense_agent eval --suite golden --mock` | 32/32 passed, 12/12 adversarial |
| `06-tests.txt` | `python -m unittest discover` in `agent/` and `platform/api/` | 18 + 11 tests, all OK |
| `07-rbac-two-adjusters.txt` | `python labs/rbac_demo.py` | same claim: alice 200, bob 403, audit log |
| `08-routing-table-all-claims.txt` | pipeline over all 20 claims | category, coverage, queue and payable for every claim |
| `11-two-user-access-test.txt` / `.json` | `python labs/two_user_access_test.py` | the same claim requested by alice (200) and bob (403): both full requests, both full responses, the audit line for each, and proof no agent or model ran for the refused user. Keys redacted |
| `12-narrative-evaluation.txt` / `.json` | `claimsense_agent evaluate --brain litellm --judge litellm` | a live run of the narrative evaluator on `gpt-4o-mini`: **EVALUATOR: FAIL**, correctly: 10 of 32 cases reword a recommended denial as a decision, "Coverage is denied", or call a covered claim "not covered"); 12/12 negative controls caught; judge 31 of 32 |
| `13-promptfoo-grader-offline.txt` / `-live.txt` | `python evals/promptfoo/gate.py` and `... --judge` | the second evaluator (promptfoo, JavaScript graders): offline PASS on the mock brain (32 cases, 12/12 controls); live on `gpt-4o-mini` **FAIL** on the same 10 cases as evidence 12, so two independent graders agree; rubrics 94% / 91% / 94% |
| `09-criteria-report.txt` | `python agent/tools/report.py --out evidence/09-criteria-report.txt` | A1 to A6 measured: 532 claims, 372 out-of-scope attempts, a lost-response retry storm. All pass; mock brain only |

What is **not** evidenced: the `make` targets (no GNU make on this machine), the Postgres path (no Docker), any LLM brain (none built).
