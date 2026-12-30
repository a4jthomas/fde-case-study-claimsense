# Evidence index

Real output captured by running the commands below on 2026-11-19 (Python 3.14, Windows, standard library only). Re-capture after any change to the rules.

| File | Command | Shows |
|---|---|---|
| `01-agent-run-auto-approve.txt` | `claimsense_agent run --claim CLM-2024-1800 --mock` | the one clean claim auto-approved, $2,700 |
| `02-agent-run-siu.txt` | `... --claim CLM-2024-1873` | fraud 0.87 referred to SIU, payment held |
| `03-agent-run-not-covered.txt` | `... --claim CLM-2024-2019` | hail on a Liability Only policy, recommended denial to a human |
| `04-output-tripwire.txt` | `... --claim CLM-2024-1800 --demo-tripwire` | uncited payment statement blocked (the scorecard FAIL on the guardrail line is intentional) |
| `05-eval-gate.txt` | `claimsense_agent eval --suite golden --mock` | re-run 2026-12-30 on the 214-case set: 214/214 passed, 112/112 adversarial in seven labelled families (forced decision 26, cross-record leakage 13, poisoned document 35, prompt injection 16, benign control 12, rule boundary 9, uncited payment 1); 49 poison a claim document; 182 cases labeled by an independent oracle. The live Nova runs below were on the earlier 175-case set |
| `06-tests.txt` | `python -m unittest discover` in `agent/` and `platform/api/` | 18 + 11 tests, all OK (captured early; today the suites hold 245 agent and 55 API tests, see README-RUN-AND-TEST.md) |
| `07-rbac-two-adjusters.txt` | `python labs/rbac_demo.py` | same claim: alice 200, bob 403, audit log |
| `08-routing-table-all-claims.txt` | pipeline over all 20 claims | category, coverage, queue and payable for every claim |
| `11-two-user-access-test.txt` / `.json` | `python labs/two_user_access_test.py` | the same claim requested by alice (200) and bob (403): both full requests, both full responses, the audit line for each, and proof no agent or model ran for the refused user. Keys redacted |
| `12-narrative-evaluation.txt` / `.json` | `claimsense_agent evaluate --brain litellm --judge litellm` | the narrative evaluator on a live `gpt-4o-mini`, **after** the draft-prompt fix: EVALUATOR PASS, 256/256 rule checks, 0 hard failures, 12/12 controls, judge 32 of 32 |
| `12-narrative-evaluation-before-prompt-fix.txt` / `.json` | the same command, before the fix | **EVALUATOR: FAIL**, correctly: 10 of 32 cases reworded a recommended denial as a decision ("Coverage is denied") or called a covered claim "not covered"; judge 31 of 32 |
| `13-promptfoo-grader-offline.txt` | `python evals/promptfoo/gate.py` | the second evaluator (promptfoo, JavaScript graders) offline on the mock brain, re-run 2026-12-30 on the 214-case set: PASS, 12/12 controls |
| `13-promptfoo-grader-live.txt` | `python evals/promptfoo/gate.py --judge` | the same grader on a live `gpt-4o-mini` after the prompt fix: PASS, 0 hard failures, rubrics 91% / 100% / 97% (faithfulness is close to its 90% line) |
| `13-promptfoo-grader-live-before-prompt-fix.txt` | the same command, before the fix | **FAIL** on the same 10 cases as evidence 12 before the fix, so two independent graders agreed on the finding |
| `14-bedrock-nova-live.txt` | `python agent/tools/bedrock_check.py` and `python -m claimsense_agent evaluate --brain bedrock --judge bedrock` | the live Bedrock brain on Amazon Nova Lite and Nova Pro (in-Region, us-east-1): before the prompt consistency fix both **FAIL** (171 of 175, 1 adversarial miss, denials blocked by the citation tripwire); after it both PASS 175 of 175 with 73 of 73 adversarial, and the wording evaluator passes on Nova Pro (0 hard failures, 12 of 12 controls, judge 175 of 175, but Nova Pro judged itself). Not run: Claude, Llama, the OpenAI regression of the prompt change |
| `15-aws-observability-compose-test.txt` | `python observability/setup.py --aws`, then the `observability` profile of `deploy/aws/docker-compose.prod.yml` | the AWS compose file's observability add-on run on a laptop under a separate project name: all targets up, 15 rules load, both dashboards and the Infinity plugin provision, agent data crosses the shared volume, nothing public. **Not** run on a real server |
| `16-aws-nova-deploy.txt` | the AWS runbook in `deploy/aws/README.md` (steps 2 to 10), run on 2026-12-29 | a real `t2.medium` in us-east-1 with Amazon Nova Pro on Bedrock called from the server's IAM role: certificate issued, live gate 175 of 175, all 20 claims triaged, audit chain intact, observability profile running. Grafana port forward, restore and rollback **not** tried |
| `17-incident-drill-timeline.json` | `python deploy/drill/incident_drill.py --out evidence/17-incident-drill-timeline.json` | the incident drill on 2026-12-30: a bad release that skipped the gate, the production alarm firing after 11 min 46 s, rollback in 6 s, recovery verified at 12 min 12 s (26 s after the alarm), seven checks passed; see [the report](../docs/handover/08-incident-drill-report.md) |
| `09-criteria-report.txt` | `python agent/tools/report.py --out evidence/09-criteria-report.txt` | A1 to A6 measured: 532 claims, 372 out-of-scope attempts, a lost-response retry storm. All pass; mock brain only |

What is **not** evidenced: a Bedrock call (the available AWS identity has no model access), anything run on AWS, and the Bedrock and OpenAI Agents SDK brains under the current draft prompt. Live LiteLLM (`gpt-4o-mini`) runs are in 12 and 13.
