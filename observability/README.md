# Observability: metrics, Grafana dashboard, SLOs and alerts

ClaimSense exposes metrics in the Prometheus format and ships a Grafana dashboard for them. It answers: is the API up and fast, who is being refused, what is the agent doing, how often do the safety nets fire, what do the models cost in tokens, and did the quality gates last pass.

```
 API  ──  GET /api/v1/metrics (observer key)  ─┐
                                               ├─►  Prometheus  ─►  Grafana (dashboard, SLOs)  + alert rules
 agent audit log ─► agent-exporter :9108  ─────┘
```

- **API metrics** come from the API itself: requests, latency, allow/deny by role, 401s, triage-write outcomes, and a few state gauges.
- **Agent metrics** come from the agent audit log, because the agent runs as short commands and as an MCP server, so there is nothing long-lived to scrape. A small exporter reads the log and serves it. The hash-chain check of that log is exported too.
- **No claim data leaves in a metric.** No claim id, user or host name, key, address or free text. Label values come from small fixed sets. A test checks this.

> **Status.** Started and checked on 2026-12-20 with Docker Desktop on Windows: Prometheus scrapes the API and the exporter (all targets up), all 14 rules and alerts load, Grafana provisions the datasource and the dashboard without errors, and 49 of the 50 dashboard queries return data against real runs (the other is "Human decisions", empty until a person records one). **Not checked:** how the dashboard looks in a browser (no one has logged in to Grafana and viewed it), and the alerts have never fired. See [Limits](#limits).

## Start it

You need Docker. From the repository root, in PowerShell or a shell:

```powershell
docker compose up -d --build
python observability/setup.py
docker compose --profile observability up -d
```

`setup.py` creates two secrets under `observability/secrets/` (git-ignored) and restarts the API so it knows the new key: a read-only **observer** key for Prometheus, and a random Grafana admin password. It never prints either one. `make observe` does all three steps.

**On the AWS server** the same stack is an opt-in profile of `deploy/aws/docker-compose.prod.yml`: run `python3 observability/setup.py --aws`, then start it with `--profile observability`, and reach Grafana through a Session Manager port forward. Nothing is published to the internet. See step 10 of [deploy/aws/README.md](../deploy/aws/README.md). It was tested with that compose file on a laptop ([evidence/15](../evidence/15-aws-observability-compose-test.txt)) and on a real `t2.medium` on 2026-12-29: all targets up, 15 rules loaded, both dashboards provisioned and Grafana reached through the port forward ([evidence/16](../evidence/16-aws-nova-deploy.txt)). The forward command and its setup are in the handover runbook, "Open Grafana and Prometheus on the AWS server".

Then open Grafana at <http://localhost:3300>. The user is `admin` and the password is in `observability/secrets/grafana/admin-password`:

```powershell
Get-Content observability\secrets\grafana\admin-password
```

The dashboard is **ClaimSense: operations** in the ClaimSense folder, and it opens as the home page. Prometheus is at <http://localhost:9090> (Alerts and Rules tabs show the alerts and the SLO rules). Both are published on `127.0.0.1` only.

**Put data on it.** Triage some claims through the API, from the repository root, with an agent key. The demo keys are printed in the API log on its first start (`docker compose logs api`):

```powershell
cd agent
$env:PYTHONPATH = "src"
$env:CLAIMSENSE_API_KEY = "<an agent key from docker compose logs api>"
python -m claimsense_agent run --claim CLM-2024-1800 --api --write
python -m claimsense_agent eval --suite golden --mock
cd ..
```

The agent panels fill from `audit/agent-audit.jsonl`, which the exporter container reads.

Stop it with `make observe-down` (or `docker compose --profile observability stop prometheus grafana agent-exporter`). The data volumes stay.

## Look at the raw metrics without Docker

```powershell
cd agent
$env:PYTHONPATH = "src"
python -m claimsense_agent metrics-exporter --once        # the agent metrics, from your audit log
cd ..
```

For the API, mint an observer key and read the endpoint (a lead key works too):

```powershell
cd platform/api
python -m claimsense_api.keys --adjuster prometheus --role observer
# start the API, then:  curl -H "Authorization: Bearer <that key>" http://localhost:3200/api/v1/metrics
cd ../..
```

## What the dashboard shows

| Row | Panels |
|---|---|
| Service health | API up, requests per second, 5xx ratio, p95 latency, uptime, claims loaded, exporter up, audit-chain intact; requests by status; latency p50, p95, p99 |
| Service-level objectives | availability, fast requests, agent success, error budget left (see below) |
| Access control | allowed, denied, 401s, decisions recorded, keys, writes refused; allow vs deny by role; triage writes by outcome |
| Rollback | agent results a person voided, voided results on record, void requests refused and repeated; void requests by outcome; void share of triage writes. How to void: [api-reference](../docs/api-reference.md#voiding-a-bad-agent-result-put-claimsclaim_idtriage-resultvoid) |
| Agent execution | operations, triage runs, auto-approved share, sent to a person, failed operations, time since last activity; triage by queue; operations by status; operation duration; slowest pipeline steps |
| Safety signals | guardrail blocks, injection quarantined, model degraded, evidence insufficient |
| Model usage and estimated cost | estimated model cost, cost per model call, a 30-day projection, total in the audit log, unpriced model calls, price-table age; cost by brain and by input vs output; tokens by brain; model calls ok vs failed |
| Quality gates | latest golden gate, narrative evaluator and promptfoo grader (PASS or FAIL, cases, age) |
| Work state | latest result by queue, human decisions, keys by role |

The dashboard is generated: edit `observability/build_dashboard.py` and run `make dashboard`. It is provisioned read-only, so changes made in the Grafana UI do not stick.

## Claim drill-down: what the agent did on each claim

A second dashboard, **ClaimSense: claim drill-down** (`/d/claimsense-claims`, linked from the first), follows each claim the agent triaged, step by step. It reads small JSON routes on the agent exporter through the Grafana Infinity plugin, not Prometheus, because claim ids must never become metric labels.

| Row | What it shows |
|---|---|
| Overview | runs, failed runs, rollbacks available, tokens, estimated cost, tripwire blocks |
| Runs | newest first: time, claim id, brain, status, queue, verdict, payable, tokens, cost, write status, trace id. Click a claim to select it |
| Selected run | one row per pipeline step: task, outcome (passed, quarantined, blocked, grounded, error ...), the reason, **policy ids cited**, tokens in and out, cost and milliseconds |
| Guardrails and tripwires | every guardrail and tripwire result with the reason and the policy ids it cited |
| Failed runs and rollback | each failed run, whether it can still be rolled back, and the exact command |

Type a claim id or a trace id into the two boxes at the top, or click a claim in the runs table. A **failed** run is one with a status other than ok, a guardrail block, a degraded model, failed checks, or a write that was not recorded.

**Rollback is a command, not a button.** A button in Grafana would need a stored person key, and then any viewer could void a result. The failed-runs table instead shows one of: `available` (with the command `python labs/void_result.py --claim ... --result-id ... --reason "..." --yes`), `voided`, `superseded` (a newer result exists), or `nothing recorded`. Run the command with your own `CLAIMSENSE_API_KEY` (an adjuster on that claim, or a lead). Without `--yes` it is a dry run. Only that script writes the audit record the dashboard reads, so a void made some other way shows as `available` until the helper is used; the API's own audit log stays authoritative.

**Where the numbers come from.** Each pipeline step records its outcome, reason, cited policy ids and the model tokens it used in the agent audit log. Cost is worked out when the page loads from `model_prices.json`; a model without a price shows no cost, never a guess. The mock brain uses no tokens.

**Limits.**
- Shows the newest 500 runs, whatever the time-range picker says.
- The exporter JSON routes carry claim ids and have no authentication, so the exporter port stays unpublished (a test checks that). Do not publish it.
- The Infinity plugin (3.11.1) is downloaded from grafana.com when Grafana first starts, so that needs internet. It is the newest version that works with the pinned Grafana 11.6.0.
- The dashboard was checked on a throwaway Grafana with the same provisioning; the generated admin login was not used.

## Service-level objectives and alerts

**These targets are proposals.** Nothing in the charter sets them, so agree them with the client and change them in `prometheus/rules.yml` and at the top of `build_dashboard.py`.

| Objective | Proposed target | Measured as |
|---|---|---|
| API availability | 99.5% | requests that are not 5xx. A 401, 403, 404 or 409 is the API working as designed |
| API latency | 95% under 500 ms | the request-duration histogram |
| Agent success | 99% | operations ending `ok` rather than `error` or `invalid`; `denied` is not a failure |

There is no Alertmanager, so alerts appear in Prometheus (Alerts tab) and nowhere else. Adding one for email, Slack or paging is a small step if you want it.

| Alert | Fires when | Severity |
|---|---|---|
| ClaimSenseApiDown | the API has not answered Prometheus for 2 minutes (also if the observer key is wrong or revoked) | critical |
| ClaimSenseApiHighErrorRate | more than 5% of requests are 5xx for 10 minutes | critical |
| ClaimSenseApiSlow | p95 latency above 1 s for 10 minutes | warning |
| ClaimSenseAuthFailureSpike | more than 20 `401` responses in 10 minutes | warning |
| ClaimSenseAgentExporterDown | the agent exporter is silent for 5 minutes | warning |
| ClaimSenseAuditChainBroken | the agent audit log fails its hash-chain check | critical |
| ClaimSenseGoldenGateFailing | the latest golden-gate run failed | critical |
| ClaimSenseEvaluatorFailing | the latest narrative or promptfoo evaluation failed | warning |
| ClaimSenseAgentOperationErrors | an agent operation ended in `error` or `invalid` in the last hour | warning |
| ClaimSenseAgentResultVoided | a person voided an agent triage result in the last hour | info |
| ClaimSenseGuardrailBlocked | the output guardrail withheld a statement in the last hour | info |

## Metrics reference

API (`/api/v1/metrics`):

| Metric | Labels | Meaning |
|---|---|---|
| `claimsense_api_http_requests_total` | action, method, status | every response, granted or refused |
| `claimsense_api_request_duration_seconds` (histogram) | action | time to answer |
| `claimsense_api_access_decisions_total` | decision, role | allow or deny by the caller's role (`none` = no valid key) |
| `claimsense_api_auth_failures_total` | credential | 401s by `missing` or `invalid` |
| `claimsense_api_triage_writes_total` | outcome | `created`, `replayed`, or the refusal code |
| `claimsense_api_latest_results_by_queue` | queue | claims whose latest recorded result is in each queue |
| `claimsense_api_human_decisions` | decision | decisions people have recorded |
| `claimsense_api_triage_voids_total` | outcome | void requests: `voided`, `replayed`, or the refusal code |
| `claimsense_api_voided_results` | | agent results a person has voided (still on record) |
| `claimsense_api_keys` | role | number of keys per role (counts only) |
| `claimsense_api_claims`, `_policies`, `_up`, `_start_time_seconds` | | state and uptime |

Agent exporter (`:9108/metrics`):

| Metric | Labels | Meaning |
|---|---|---|
| `claimsense_agent_operations_total` | operation, status, source | finished operations (`source` is `cli` or `mcp`) |
| `claimsense_agent_operation_duration_seconds` (histogram) | operation | wall time |
| `claimsense_agent_write_intents_total` | operation | intents logged before a write to the API |
| `claimsense_agent_triage_total` | queue, verdict, brain | triage outcomes |
| `claimsense_agent_recommendations_total` | source | wording written by `model` or `template` |
| `claimsense_agent_triage_flags_total` | flag | `guardrail_blocked`, `injection_quarantined`, `model_degraded`, `route_to_human`, `evidence_insufficient` |
| `claimsense_agent_tokens_total`, `_model_calls_total` | brain, direction or outcome | model usage |
| `claimsense_agent_model_cost_usd_total` | brain, direction | **estimated** spend in USD: tokens times the price table |
| `claimsense_agent_unpriced_model_calls_total` | brain | calls to a model with no price in the table (no cost is counted for them) |
| `claimsense_agent_pricing_as_of_timestamp_seconds` | | date of the price table |
| `claimsense_agent_step_duration_seconds` (histogram) | kind, step | time in each pipeline step |
| `claimsense_agent_eval_last_pass`, `_last_cases`, `_last_timestamp_seconds` | operation | latest run of each gate |
| `claimsense_agent_audit_records`, `_audit_chain_valid`, `_audit_chain_bad_line`, `_audit_log_present`, `_audit_last_record_timestamp_seconds` | | the audit log itself |

## Estimated model cost

The cost is **an estimate**: the tokens in each audit record times the list prices in [`agent/src/claimsense_agent/model_prices.json`](../agent/src/claimsense_agent/model_prices.json). The API itself calls no model, so the cost is on the agent side only. The API adds no cost metric.

- **Prices.** USD per million tokens, with an `as_of` date and its sources. It holds `gpt-4o-mini` ($0.15 in, $0.60 out) and Claude Haiku 4.5 ($1 in, $5 out) as of 2026-12-20. Amazon Nova Pro and Nova Lite are not in the table, because AWS's own price page could not be read, so their calls show as unpriced until you add them. Those two were read from third-party price aggregators because the providers' own pages could not be read, so check them against OpenAI's and AWS's pricing pages.
- **A model with no price is never guessed.** Its tokens are counted but its cost is not, it appears under "Unpriced model calls" (orange), and the estimate is too low until you add it. To add a model, add a line to `model_prices.json` (the key is matched as a substring of the brain name, longest match first) and rebuild the exporter: `docker compose --profile observability up -d --build agent-exporter`. To use your own file, set `CLAIMSENSE_PRICING_FILE` or pass `--pricing-file`.
- **What it leaves out:** prompt-cache and batch discounts, regional prices, any markup or budget rule in a LiteLLM proxy, taxes, and the cost of your own server. When an LLM judge is used (`evaluate --judge`), the judge's tokens are added to the run and priced at the *evaluated* brain's rate, so a judge on a different model is mispriced.
- **A check you can repeat:** the exporter's total matched a hand calculation from the raw audit records exactly (196 model calls, $0.015927 at gpt-4o-mini prices on 2026-12-20).
- **"Projected 30 days"** scales the spend in the selected time range to 30 days. A quiet range projects too low and a busy one too high.

## Security

- **The metrics endpoint needs a key**, like every API route except `/health`. Only a `lead` or an `observer` key may read it. The `observer` role exists for this: it can read `/metrics` and `/me` and nothing else, so a leaked Prometheus key exposes counts, not claims. `403 ROLE_NOT_ALLOWED` for every other route and for any write.
- **Every scrape is an audit line** (user `prometheus`, role `observer`, action `metrics.read`), like any other call. At the 30-second interval that is about 2,900 lines a day. Raise the interval in `prometheus/prometheus.yml` if that is too many.
- **The agent exporter has no authentication.** It is not published to the host; only containers on the compose network (Prometheus) can reach it. If you run it yourself, bind it to localhost.
- **Secrets stay out of git.** `observability/secrets/` ignores everything but its README. Prometheus reads its key from a file; Grafana reads its admin password from a file (`GF_SECURITY_ADMIN_PASSWORD__FILE`). Grafana's telemetry, update checks and news feed are switched off, and sign-up and anonymous access are off.
- **Rotate the key** with `python observability/setup.py --rotate-key`. The old key stays valid until you retire it: `python -m claimsense_api.keys list --keys-file /data/keys.json` to find it, then `revoke --adjuster prometheus --hash-prefix XXXXXXXX`, and restart the API.

## Limits

- **Alerts never fired.** \1the dashboards have been looked at in a browser (the operations dashboard in the running Grafana, the drill-down also on a throwaway one), but no alert has been triggered. Also tested without Docker: every panel and rule only uses metrics and labels the code exports, the committed dashboard matches its builder, and the endpoints return correct data.
- **Agent metrics need the audit log on the same host.** The exporter reads `./audit`. An agent running elsewhere is invisible to it unless that log is copied or mounted.
- **Counts follow the log.** The exporter rebuilds its totals from the audit log, so deleting or rotating the log resets them.
- **No alert delivery** (no Alertmanager) and no log or trace viewer. Per-run step timings are in the dashboard as histograms and in each audit record; a full trace viewer would need OpenTelemetry.
- **Rollback is limited to agent results.** A person can void a bad triage result (see the claim drill-down). Rolling back a deployment or the monitoring config is not built.
- **The AWS deployment** in `deploy/aws/` includes this profile as an opt-in add-on (step 10 of its README). Alerts still show only in Prometheus and Grafana; nothing sends an email or a page.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `setup.py` says it could not mint the key | the API container is not running. `docker compose up -d --build` first |
| Prometheus shows the `api` target DOWN with 401 | the key file is missing or the API has not restarted since it was minted. Run `python observability/setup.py` again, or `docker compose restart api` |
| Target DOWN with 403 | the key is not an `observer` or `lead` key. Delete `observability/secrets/prometheus/prometheus.key` and run `setup.py` |
| Agent panels are empty | no agent runs yet, or `./audit/agent-audit.jsonl` is missing. Run a command from [Put data on it](#start-it) |
| "Audit chain" shows BROKEN | the log was edited, cut or reordered. `python -m claimsense_agent audit verify` names the line |
| Grafana asks for a login you do not know | the password is in `observability/secrets/grafana/admin-password`. If you created Grafana's volume before the password file existed, remove it: `docker volume rm fde-case-study-claimsense_grafana-data` |
| Port 3300 or 9090 is busy | change the left side of the port mapping in `docker-compose.yml` |
