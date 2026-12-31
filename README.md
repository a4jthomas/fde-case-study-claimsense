# ClaimSense: auto-claims triage engagement

[![CI](https://github.com/a4jthomas/fde-case-study-claimsense/actions/workflows/ci.yml/badge.svg)](https://github.com/a4jthomas/fde-case-study-claimsense/actions/workflows/ci.yml)

One codebase: a **claims data platform**, a **triage agent**, a **governed REST door** with per-adjuster access control, a **golden eval gate**, and the **engagement charter**. It uses the same layout as `fde-casestudy-bank`, applied to auto insurance claims instead of bank disputes.

```bash
make agent   # triage one claim offline and print the full trace + scorecard
make eval    # golden gate: 214 cases (20 real, generated boundary/evidence cases, 112 adversarial in seven labelled families, incl. poisoned documents, forced decisions and cross-record leakage)
make evaluate # narrative evaluator: scores the wording, with negative controls
make promptfoo # a second, independent grader of the wording, built on promptfoo (opt-in install)
make test    # all unit tests: 332 agent + 101 API
make rbac    # two adjusters, same request: one 200, one 403, with the audit log
make two-user # the same, recorded in full: both requests, both responses, the audit lines
```

Nothing above needs a database, an API key, an AWS account or the internet. Python 3.10+ and the standard library only.

**Client handover pack:** [docs/handover/](docs/handover/README.md) has the feature guide, the operations runbook, the dashboard guide, a correction-of-errors template, the known limits and open decisions, and an acceptance checklist.

**Step by step:** [README-RUN-AND-TEST.md](README-RUN-AND-TEST.md) starts from a laptop with nothing installed (tools, getting the code from GitHub), then gives one command that runs every test and launches the console (`powershell -ExecutionPolicy Bypass -File .\run-all.ps1`), followed by the manual steps, with Docker (`docker compose up --build`) or without.

**Host it on AWS with Amazon Bedrock:** [deploy/aws/README.md](deploy/aws/README.md) is a runbook for one small server (HTTPS front door, console, private API, Bedrock through an instance role, no stored AWS keys). It was deployed on 2026-12-27 with the offline brain and on 2026-12-29 with Amazon Nova Pro on Bedrock (each torn down), and a third deployment is **running now at https://54-210-33-139.nip.io** for the client to examine: Nova Pro is the agent's default brain on that server, all 20 claims are triaged, observability is running (reached only through a port forward) and sign-in keys are handed over separately ([evidence/19](evidence/19-aws-operational-check.txt)). It will be torn down later.

**Evaluators:** besides the golden gate (which checks decisions), two independent evaluators score the *wording* of every recommendation and model summary: one in Python (`make evaluate`) and a second built on promptfoo with its own JavaScript graders (`make promptfoo`). Each has rule checks, negative controls and an optional LLM judge; details in [docs/evaluator.md](docs/evaluator.md).

**MCP server:** the project's functions (list and read claims, triage, run the golden gate) are available to MCP clients such as Claude Code and Claude Desktop. Config: [.mcp.json](.mcp.json); tools and setup: [docs/mcp-server.md](docs/mcp-server.md).

**Observability:** the API serves Prometheus metrics (`GET /api/v1/metrics`, read-only `observer` key) and the agent audit log is exported too; a Grafana dashboard shows service health, proposed SLOs, access control, agent execution, safety signals, token use with an estimated model cost in dollars, and the quality gates, with alert rules. `make observe`. See [observability/README.md](observability/README.md).

**Audit log:** every agent operation (CLI and MCP) is recorded with who engaged, the triage result, the steps, the time and the token usage, in a tamper-evident file. See [docs/audit-log.md](docs/audit-log.md).

## The data

Three CSVs in [platform/db/seed/data/](platform/db/seed/data/) are the system inputs. They are used as given, not regenerated.

| File | Rows | What it is |
|---|---|---|
| `claimsense_claims.csv` | 20 | one auto claim per row: incident, damage, repair estimate, injuries, police report, adjuster, fraud score, status |
| `claimsense_policies.csv` | 15 | coverage, deductibles, policy period and status (3 are Liability Only, 1 is Expired) |
| `claimsense_documents.csv` | 74 | documents on file per claim, with OCR status |

See [docs/data-dictionary.md](docs/data-dictionary.md), including data-quality findings.

## What the agent does

For each claim: **input guardrail** (quarantine instruction-like free text) → **triage** (coverage category, total-loss test, fraud signals) → **evidence** (required documents vs what is on file) → **coverage** (is it covered, what would be owed) with an **output guardrail** (a payment statement must cite the policy coverage) → **human handoff** to one of five queues.

| Queue | When | Seed claims |
|---|---|---|
| `SIU_REVIEW` | fraud score >= 0.60 | 3 |
| `COVERAGE_REVIEW` | recommended denial: wrong coverage, expired or lapsed policy, VIN mismatch | 6 |
| `SENIOR_ADJUSTER` | injuries, total loss (estimate >= 75% of ACV) or estimate >= $20k | 3 |
| `ADJUSTER_REVIEW` | missing or unprocessed documents, elevated fraud score, estimate > $10k, data inconsistencies | 7 |
| `AUTO_APPROVE` | none of the above | 1 |

The agent only **recommends**. A denial, an SIU referral and any payment above the auto-approve limit are human decisions. Rules and thresholds: [docs/pipeline-and-rules.md](docs/pipeline-and-rules.md). Every threshold is an assumption to confirm with the client.

## The tree

```
platform/
  db/         the 3 seed CSVs · schema.sql · docker-compose + load.sh (optional Postgres)
  api/        claimsense_api: REST API, key auth, per-adjuster scope, audit log, one idempotent write (triage result)
  web/        Next.js adjuster console (platform/web): claims queue, claim detail, human decision. Calls the API; never touches data directly
agent/        claimsense_agent: pipeline, guardrails, brains (mock, Bedrock, OpenAI, LiteLLM), golden gate, narrative evaluator, audit log, MCP server, tests
observability/ Prometheus config and alert rules, Grafana dashboard (generated), one-time setup script (opt-in compose profile)
evals/        promptfoo/: the second evaluator, a promptfoo grader with its own JavaScript graders (opt-in install)
deploy/aws/   production compose file, HTTPS front door, IAM policies and the AWS runbook (deployed three times: offline brain, then Amazon Nova Pro on Bedrock with observability, each torn down; the third is running now)
labs/         rbac_demo.py (the two-adjuster 200/403 proof), two_user_access_test.py (the same, recorded in full)
claimsense-engagement/   the charter: DECISIONS.md, problem, success criteria, stakeholders, integrations
docs/         pipeline and rules · API reference · data dictionary
evidence/     real captured output of the runs above
```

## Make targets

| Target | What it does |
|---|---|
| `make list` | list the 20 claim ids |
| `make agent CLAIM=CLM-2024-1873` | triage one claim, full trace |
| `make tripwire` | show the output guardrail blocking an uncited payment statement |
| `make eval` / `make smoke` | golden gate / 20 real claims only |
| `make evaluate` | narrative evaluator: rule checks and negative controls on the wording (`JUDGE=litellm` adds an LLM judge) |
| `make promptfoo` | second evaluator on promptfoo, with its own JavaScript graders (first use installs about 650 MB; `JUDGE=1` grades a live model) |
| `make web-test` | 14 Playwright browser tests for the console, against a throwaway API |
| `make report-live` | the same report with the live Bedrock brain on A1 to A4; says INCONCLUSIVE if the model never answers |
| `make report` | measure success criteria A1 to A6 and print one table (see `agent/tools/report.py`) |
| `make test` | all unit tests |
| `make keys` | mint demo API keys (alice, bob, lead); shown once |
| `make api` | serve the REST API on :3200 |
| `make rbac` | the self-contained RBAC demo |
| `make db` | optional: Postgres in Docker, schema, CSV load |

`make` is optional. Without it, run the commands in the [Makefile](Makefile) directly, for example `cd agent && PYTHONPATH=src python -m claimsense_agent run --claim CLM-2024-1800 --mock`.

## CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push to `main` and every pull request, offline with the mock brain and no secrets:

- **Python 3.10 and 3.12:** agent and API unit tests, the golden gate (zero adversarial failures), the narrative evaluator (rule checks and negative controls) and `make report` (success criteria A1 to A6). A failing criterion fails the build.
- **Console:** typecheck, production build, and the 14 Playwright browser tests in Chromium.
- **Promptfoo grader:** installs promptfoo from its lockfile (Node 24), runs the JavaScript grader tests, then grades the 214 golden cases and 12 negative controls offline.

The live Bedrock check is deliberately not in CI (it needs AWS credentials and costs money): run `make brain-check` by hand. CI runs five jobs on every push to `main`, and the latest run (2026-12-29) passed all five.

The whole stack starts with one command: `docker compose up --build` (console on http://localhost:3100, API on http://localhost:3200/api/v1; demo API keys are printed in `docker compose logs api`). CI has an `images` job that needs all three test jobs, so a failing evaluation gate, evaluator, unit test or browser test stops it before anything is built for release. It builds the API and console images, starts the stack with `docker compose up`, smoke-tests it, and, only on a push to `main`, pushes the exact images it tested to `ghcr.io/<owner>/<repo>/api` and `/web`, tagged with the commit SHA and `latest`. Pull requests build and smoke-test the images without pushing.

## Honest status

- **Verified here:** the agent, the golden gate (214/214, 112 adversarial), the API, the RBAC boundary (the recorded two-user test), the audit log and the MCP server, via 342 agent tests (16 skipped without the OpenAI Agents SDK), 101 API tests, 14 browser tests and the captured runs in [evidence/](evidence/). One command runs them all: `run-all.ps1` ([README-RUN-AND-TEST.md](README-RUN-AND-TEST.md)).
- **Verified live with a real model:** the LiteLLM brain on `gpt-4o-mini` through a LiteLLM proxy (golden gate 32/32 and both evaluators passing on the earlier 32-case set; not rerun on the 175-case set; before a draft-prompt fix both evaluators failed it on 10 cases, and both records are in [evidence/](evidence/)). The OpenAI Agents SDK brain also passed the live gate. Live runs send claim text to the provider; the default is the offline mock brain.
- **Verified here (2026-12-20):** every `make` target, run with GNU Make 4.4.1 from Git Bash on Windows: `list`, `agent`, `tripwire`, `eval`, `smoke`, `evaluate`, `promptfoo`, `test`, `rbac`, `two-user`, `report`, `keys`, `api`, `web`, `web-test`, and the optional Postgres path (`db` loaded 15 policies, 20 claims and 74 documents; `db-down` removed it). `brain-check` has since passed live on Amazon Nova (below); `report-live` has not been rerun.
- **On Windows,** run `make` from Git Bash with `C:\ProgramData\chocolatey\bin` on the PATH (`choco install make`); the Makefile uses `/bin/bash`. A terminal opened before the install will not see it.
- **Verified live on Amazon Bedrock (2026-12-29):** the Bedrock brain (`--brain bedrock`, see [docs/pipeline-and-rules.md](docs/pipeline-and-rules.md)) on Amazon Nova Pro and Nova Lite in us-east-1: the golden gate passes 175 of 175 with 73 of 73 adversarial (the 175-case set of that date). On 2026-12-30: the full 214-case set passed live on Nova Pro with the model required (214/214, 112/112 adversarial, 427 model calls, none failed, [evidence/18](evidence/18-live-gate-nova-pro-214.txt)), and the wording evaluator passes on Nova Pro (it judged itself, which flatters the score). Both first failed at 171 of 175 because of a contradiction in the draft prompt, now fixed ([evidence/14-bedrock-nova-live.txt](evidence/14-bedrock-nova-live.txt)). Claude Haiku and Sonnet are restricted for the AWS account and Llama 3.3 70B is a legacy model, so they were not tested. The prompt change was not rechecked on OpenAI (spend limit) or through the LiteLLM proxy (not running). Nova's token prices are not in the cost table, so its calls show as unpriced.
- **Built and tested:** the Next.js adjuster console in `platform/web` (`make web`, see its README), with 14 Playwright browser tests against a real, throwaway API.
- **Running on AWS now (https://54-210-33-139.nip.io), after two earlier deployments that were torn down:** on 2026-12-27 with the offline brain, on 2026-12-29 with Amazon Nova Pro on Bedrock, and a third, left running for the client, launched 2026-12-30 evening US time with Nova Pro as the default brain ([evidence/19](evidence/19-aws-operational-check.txt)). It holds only the 20 synthetic claims, is billed hourly while it runs, and teardown is to be done later (clean-up section of [deploy/aws/README.md](deploy/aws/README.md)). The files in [deploy/aws/](deploy/aws/README.md) built and ran on a `t2.medium` in us-east-1 with a Let's Encrypt certificate. The second run called Bedrock from the server's own IAM role: the live gate passed 175 of 175, all 20 demo claims were triaged and the observability add-on (step 10, nothing public, reached through a Session Manager port forward) ran beside it ([evidence/16](evidence/16-aws-nova-deploy.txt)). Not yet tried on a server: a restore from backup and the code rollback.
- **Built, run and viewed:** the observability stack in [observability/](observability/README.md). Prometheus and Grafana were started with Docker, all scrape targets are up, all rules load, and the dashboard queries return data (except for events that have not happened, such as human decisions). The dashboards have been looked at in a browser, but no alert has fired. SLO targets are proposals. There is no alert delivery. Rollback means voiding a bad agent result through the API (no console button) or redeploying an earlier image.
- **Not built:** Slack integrations and notebooks.
- **The golden set is larger now but still self-labeled:** 214 cases. The 20 real and 12 original adversarial cases were labeled by hand; the other 182 are generated and labeled by an independent re-implementation of the written rules (`oracle()` in `agent/tools/golden_build.py`), not by running the pipeline. It proves the rules are applied as written, not that the rules are right. The charter's success criteria need real client-labeled cases before they mean anything.
