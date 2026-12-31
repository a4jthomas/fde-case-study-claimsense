# ClaimSense operations runbook

For the IT and operations team who run the system. It covers the demo stack on a laptop or server (`docker-compose.yml`) and the single-server AWS deployment (`deploy/aws/`). Build steps for AWS are in [deploy/aws/README.md](../../deploy/aws/README.md); this runbook is for running it afterwards.

**Status you need to know first.** An AWS server is **running now** at https://54-210-33-139.nip.io (the third deployment, launched 2026-12-30 evening US time, Amazon Nova Pro as the default brain, synthetic data only; sign-in keys are handed over separately and it will be torn down later, see the clean-up section of [deploy/aws/README.md](../../deploy/aws/README.md)). The first two deployments were torn down: on 2026-12-27 with the offline brain, and on 2026-12-29 with Amazon Nova Pro on Bedrock, called from the server's own IAM role (live golden gate 175 of 175, all 20 claims triaged, observability running, and Grafana reached through a Session Manager port forward). Everything marked "untested" below was written from the code and has not been rehearsed. Rehearse it before you rely on it. See [known limits](05-known-limits-and-open-items.md).

Commands below assume PowerShell or a shell in the repository root. On a server, `dc` means `docker compose -f deploy/aws/docker-compose.prod.yml --env-file deploy/aws/.env`.

## 1. What runs where

| Part | What it is | Where its state lives |
|---|---|---|
| **api** (port 3200, private on a server) | Python REST API. Enforces who may see what, records results and decisions | `/data` in its container, on a Docker volume: `keys.json` (hashed keys), `audit.jsonl` (every API call), `state.jsonl` (results, decisions, voids) |
| **web** (port 3100) | The adjuster console (Next.js). Calls the API, never the data | none |
| **caddy** (AWS only, ports 80 and 443) | HTTPS front door and certificates | `caddy-data` volume |
| **agent** | The triage program. It runs as a command, not a service. `agent` profile on AWS | its audit log: `./audit/agent-audit.jsonl` locally, `/data/agent-audit.jsonl` on the `agent-data` volume on AWS |
| **agent-exporter** (port 9108, never published) | Turns the agent audit log into metrics and the drill-down JSON | none, it rebuilds from the log |
| **prometheus** (9090), **grafana** (3300) | Metrics and dashboards (opt-in `observability` profile) | Docker volumes |

The seed data is three CSV files in `platform/db/seed/data/` that the API loads at start. There is no separate database in the default setup. A Postgres loader exists (`make db`) but the API does not use it.

## 2. Start, stop, status

```powershell
docker compose up -d --build            # api + web (demo stack)
python observability/setup.py           # first time only: observer key + Grafana password
docker compose --profile observability up -d
docker compose ps
docker compose down                     # stops everything, keeps the data volumes
```

On AWS: `dc up -d --build`, `dc ps`, `dc down` (step 7 of the AWS guide). The first build takes several minutes.

**Healthy means:** `ps` shows `api` as healthy, the console loads and signs in, and `GET /api/v1/health` answers `{"status": "ok", ...}` with 20 claims and 15 policies loaded.

## 3. Routine checks

| When | Check | How | Normal |
|---|---|---|---|
| Daily | Is it up and healthy | Operations dashboard, top row | API up, 5xx ratio near 0, audit chain intact |
| Daily | Did anything fail overnight | Operations dashboard "Failed operations"; drill-down "Failed runs" | 0, or each one explained |
| Daily | Alerts | Prometheus `http://localhost:9090/alerts` (on AWS, through a port forward: see "Open Grafana and Prometheus on the AWS server" in section 5) | None firing |
| Weekly | Agent audit chain | `python -m claimsense_agent audit verify` (from `agent/` with `PYTHONPATH=src`) | `AUDIT OK: N records, chain intact` |
| Weekly | Quality gates | `make eval`, `make evaluate`, `python agent/tools/report.py` | all PASS |
| Weekly | Back up the data | section 5 | a dated `.tgz` copied off the server |
| Weekly | Model spend | drill-down "Estimated cost", operations "Model usage" | in line with the budget you set |
| Monthly | Price table | `agent/src/claimsense_agent/model_prices.json` | `as_of` date recent; every model in use is listed |

There is **no alert delivery** (no email, chat or paging). Alerts show only in Prometheus and Grafana, so someone has to look, or you add Alertmanager.

## 4. Alerts: what each one means and the first action

| Alert | Severity | Means | First action |
|---|---|---|---|
| `ClaimSenseApiDown` | critical | Prometheus cannot reach the API for 2 minutes | `docker compose ps`; `docker compose logs api`; restart with `docker compose restart api` |
| `ClaimSenseApiHighErrorRate` | critical | More than 5% of API requests are 5xx for 10 minutes | read `docker compose logs api` for the traceback; roll back if it began after an update (section 7) |
| `ClaimSenseApiSlow` | warning | p95 latency above 1 second for 10 minutes | check host CPU and memory; look at recent traffic |
| `ClaimSenseAuthFailureSpike` | warning | More than 20 refused (401) requests in 10 minutes | someone is using a wrong or revoked key, or probing. Check the API audit log for the source; rotate keys if hostile |
| `ClaimSenseAgentExporterDown` | warning | The agent metrics exporter is not answering | `docker compose restart agent-exporter`; check it can read `./audit` |
| `ClaimSenseAuditChainBroken` | critical | The agent audit log failed its hash-chain check | **Do not edit or delete the log.** Copy it aside, run `audit verify` to find the first bad record, then raise an incident ([template](04-correction-of-errors.md)) |
| `ClaimSenseGoldenGateFailing` | critical | The latest golden-gate run failed | rerun `make eval` for the failing cases; do not release until fixed |
| `ClaimSenseEvaluatorFailing` | warning | The wording evaluation failed | run `make evaluate` and read the failing checks |
| `ClaimSenseAgentOperationErrors` | warning | An agent operation ended in error in the last hour | find it in the drill-down "Failed runs" or `audit tail`; fix or void |
| `ClaimSenseAgentResultVoided` | info | A person voided an agent result in the last hour | confirm the void was intended and the reason is recorded |
| `ClaimSenseGuardrailBlocked` | info | The tripwire withheld a payment statement that had no policy citation | normal and safe (the claim went to a person), but a burst means the model wording changed: run `make evaluate` |

The SLO targets behind the availability and latency alerts (99.5% availability, 95% of requests under 500 ms, 99% of agent operations succeeding) are **proposals**. Agree them with the business and change them in `observability/prometheus/rules.yml` and `observability/build_dashboard.py`.

## 5. Routine tasks

### Run the agent on claims

```powershell
cd agent
$env:PYTHONPATH = "src"
$env:CLAIMSENSE_API_KEY = "<an agent key for that adjuster>"
python -m claimsense_agent run --claim CLM-2024-1800 --api --write
```

An agent key acts for one adjuster, so it only reaches that adjuster's claims (an out-of-scope claim ends `denied`). On AWS, `deploy/aws/triage-all.sh` triages every adjuster's claims with that adjuster's key. `--write` records the result; without it the run is read-only.

### Add a user, list users, or rotate a key

```powershell
docker compose exec api python -m claimsense_api.keys add-user --adjuster carol --role adjuster --keys-file /data/keys.json
docker compose restart api
```

On AWS use `dc exec api ...` and `dc restart api`. In Git Bash prefix the command with `MSYS_NO_PATHCONV=1`.

Roles: `adjuster` (that adjuster's claims only), `lead` (all claims, may record a decision), `agent` (the triage agent for one adjuster: reads and writes triage results, cannot record a decision) and `observer` (metrics only). A name starts with a letter or digit and may use letters, digits, `.`, `_` and `-`. The key is printed **once**; only its hash is stored. Give it to the person over a secure channel. The API reads the key file at start, so **restart it** or the new key is refused. A new name only sees claims already assigned to that name in the data.

See who has a key (names, roles and the first 8 characters of each hash, never a key):

```powershell
docker compose exec api python -m claimsense_api.keys list --keys-file /data/keys.json
```

**Rotate a key** without a gap: `add-user` the same adjuster and role again, restart, give the person the new key and wait until they have signed in with it, then run `list` and retire only the old one with `revoke --adjuster NAME --hash-prefix XXXXXXXX` (below), and restart again. Both keys work in between.

The older flag form (`--adjuster NAME --role ROLE`, `--demo`) still works and is what `make keys` uses. It does not write the audit line below.

### Revoke a user

```powershell
docker compose exec api python -m claimsense_api.keys revoke --adjuster carol --keys-file /data/keys.json                  # every key of carol
docker compose exec api python -m claimsense_api.keys revoke --adjuster alice --role agent --keys-file /data/keys.json    # only alice's agent key
docker compose exec api python -m claimsense_api.keys revoke --adjuster carol --hash-prefix 1a2b3c4d --keys-file /data/keys.json   # one key, from `list`
docker compose restart api
```

It prints what it removed (role and hash prefix). **The old key keeps working until the API restarts**, because the API reads the key file at start: restart straight away when someone leaves. Nothing else changes: the person's past results, decisions and audit lines stay on file. It refuses to remove the last `lead` key (so you cannot lock everyone out of "all claims"); add another lead first, or pass `--force`. A name with no key is an error and changes nothing. The key file is replaced in one step, so a crash cannot leave a half file.

Every `add-user` and `revoke` appends a line to `key-admin-audit.jsonl` next to the keys file (`/data/key-admin-audit.jsonl` on a server): when, the operating-system user who ran it, the action, the adjuster and role, and the short hash prefix. It never holds a key. Back it up with the data.

### Remove the demo keys before real use

On first start the API mints demo keys (`alice`, `bob`, `lead`, and agent keys for alice and bob) and prints them in its log. They are for the demo. For real use, `add-user` a key per person (including a real `lead`), then `revoke` the demo names one by one: `revoke --adjuster alice`, `--adjuster bob`, and `--adjuster lead` last (it will refuse while it is the only lead, so add your own lead first). Restart the API afterwards.

### Void a bad agent result (roll back one claim)

Voiding withdraws the agent's recommendation and returns the claim to "not triaged". Nothing is deleted: the result and the void both stay on file. Only an adjuster (on their own claim) or a lead can void. The agent cannot. A claim a person has already decided cannot be voided.

1. Find the claim and its result id: drill-down dashboard, "Failed runs", column "Command to roll back". It holds the exact command.
2. Preview (no change is made without `--yes`):
   ```powershell
   $env:CLAIMSENSE_API_KEY = "<your adjuster or lead key>"
   python labs/void_result.py --claim CLM-2024-2165 --result-id TR-ef71a1a1c10d --reason "Why it is being voided"
   ```
3. Run it for real by adding `--yes`. The reason is required, 1 to 500 characters, and is kept in the API's record.
4. Re-run the agent on the claim to write a fresh result.

The dashboard then shows the run as `voided`. A void made some other way (a direct API call) is valid and recorded by the API, but the dashboard shows `available` until the helper script is used. The API's audit log is the authority. See [api-reference.md](../api-reference.md#voiding-a-bad-agent-result-put-claimsclaim_idtriage-resultvoid).

### Back up and restore the data

Back up before every update. `/data` holds the key hashes, the API audit log and every recorded result, and on a server it exists only on that disk.

```bash
docker run --rm -v claimsense_claimsense-data:/data -v "$PWD":/backup alpine tar czf /backup/claimsense-data-$(date +%F).tgz -C /data .
```

Copy the file off the server. The volume name is `claimsense_claimsense-data` for the AWS compose project; run `docker volume ls` to confirm yours. Also copy the agent audit log (`agent-data` volume, or `./audit/agent-audit.jsonl`).

**Restore (untested, rehearse it):** stop the API, then unpack the archive into the volume:

```bash
dc stop api
docker run --rm -v claimsense_claimsense-data:/data -v "$PWD":/backup alpine sh -c "cd /data && tar xzf /backup/claimsense-data-YYYY-MM-DD.tgz"
dc start api
```

Check the health endpoint and one claim's result afterwards.

### Open Grafana and Prometheus on the AWS server

Nothing on the server is public except the console, so the dashboards are reached through a Session Manager port forward from your own computer. Tested on 2026-12-29 (Grafana answered through the forward, and an anonymous request was refused).

**One-time, on the server (AWS guide step 10):** `python3 observability/setup.py --aws`, then `dc --profile observability up -d --build`. Check with `dc --profile observability ps`: `agent-exporter`, `prometheus` and `grafana` should be running. Keep an eye on `free -m` (the `t2.medium` had about 3 GB free with everything running).

**One-time, on your computer:** install the AWS CLI and the [Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html), then open a new terminal. Your AWS user needs `ssm:StartSession` on the `AWS-StartPortForwardingSession` document (it is in `deploy/aws/iam/deployer-policy.json`).

**Each time:**

1. Open a forward and leave the window open (PowerShell; replace `INSTANCE_ID` with the server's `i-...` id from the EC2 console):

   ```powershell
   aws ssm start-session --region us-east-1 --target INSTANCE_ID --document-name AWS-StartPortForwardingSession --parameters "portNumber=3300,localPortNumber=3300"
   ```

   For Prometheus use `9090` for both ports. If a Grafana is already running on your computer and port 3300 is busy, change only the second port, for example `localPortNumber=3399`, and browse to that port instead.
2. Open <http://localhost:3300> and sign in as `admin`. Get the password from a Session Manager shell on the server: `cat ~/fde-case-study-claimsense/observability/secrets/grafana/admin-password`.
3. Press Ctrl+C in the forward window when you are done. The session ends; nothing stays open.

If the command says the plugin is not found, install it and open a new terminal. If it says access denied, your AWS user lacks the permission above. If the page does not load, check on the server that `grafana` is running and that the instance shows Online in Systems Manager.

### Verify the audit logs

```powershell
cd agent; $env:PYTHONPATH = "src"
python -m claimsense_agent audit verify      # AUDIT OK ... chain intact, or the first broken record
python -m claimsense_agent audit tail -n 20  # latest records
python -m claimsense_agent audit summary     # counts, queues and tokens by brain
```

For the API's own log: `docker compose exec api tail -n 20 /data/audit.jsonl`. Each line carries the request id, user, role, action, resource and the allow or deny decision. The response header `X-Request-Id` matches a line.

**Limit:** the hash chain detects editing, deleting or reordering a record in the middle. It cannot detect the newest records being cut off the end, and someone with write access could rebuild the whole chain. Copy the log to storage the agent cannot write to.

### Switch or change the model

The default is the offline mock brain. To use a model, set the brain and its settings, then check it before you rely on it:

| Brain | Settings | Check |
|---|---|---|
| `mock` (default) | none | `make eval` |
| `litellm` | `CLAIMSENSE_BRAIN=litellm`, `CLAIMSENSE_LITELLM_MODEL=openai/gpt-4o-mini`, plus the provider key, or `CLAIMSENSE_LITELLM_API_BASE` and `CLAIMSENSE_LITELLM_API_KEY` for a proxy (a virtual key starting `sk-`) | `python agent/tools/litellm_check.py` |
| `openai` | `OPENAI_API_KEY` | `.venv\Scripts\python.exe agent\tools\openai_check.py` |
| `bedrock` | role-based credentials, `CLAIMSENSE_BEDROCK_MODEL`, `AWS_DEFAULT_REGION` | `python agent/tools/bedrock_check.py` |

Every live check pings the model and then runs the golden gate live. It costs money, sends claim text to the provider and must end `LIVE GATE: PASS` before you switch production over. Then run `make evaluate` against the model too: the golden gate checks decisions, the evaluator checks the wording. After changing the model, add its price to `model_prices.json`, or its cost shows as unpriced.

### Change a threshold (75% total loss, 0.60 SIU, $10k, $20k)

The thresholds are in `agent/src/claimsense_agent/rules.py`, with a plain-language description in [pipeline-and-rules.md](../pipeline-and-rules.md). Change them only on a decision from the people who own those rules, and then:

1. Edit `rules.py` and the matching text in `pipeline-and-rules.md`.
2. Regenerate the golden set: `python agent/tools/golden_build.py`. It re-labels the generated cases from an independent oracle; check that the oracle in that file agrees with your change.
3. Run the whole gate (section 7).
4. Record the decision in `claimsense-engagement/DECISIONS.md`.

### Escalate a flagged claim manually

The agent routes claims it cannot or should not clear to a person: `SIU_REVIEW` (fraud score 0.60 or more), `COVERAGE_REVIEW`, `SENIOR_ADJUSTER` and `ADJUSTER_REVIEW`. It also flags claims whose text was quarantined as instruction-like, and whose draft the output guardrail withheld. **ClaimSense does not notify anyone or open a case anywhere else: it is advisory.** Escalating means a person records the referral on the claim, then hands it over through your normal channel. Who may do what: an adjuster acts on their own claims, a `lead` on all of them.

1. **Find the flagged claims.** In the console, the claims queue shows each claim's agent queue: look for `SIU_REVIEW`, `COVERAGE_REVIEW` and `SENIOR_ADJUSTER`. On the Claim drill-down dashboard, "Failed runs" and the guardrail and quarantine counts show claims where something was withheld. The alert `ClaimSenseGuardrailBlocked` tells you one happened in the last hour.
2. **Read why.** Open the claim. The agent recommendation lists its reasons and the policy ids it cited, and the claim page shows the documents. Text that was quarantined is marked and was never shown to a model. The drill-down page shows the run's steps and its trace id.
3. **If the agent's recommendation is wrong or misleading, void it first** ("Void a bad agent result" above). Do this before deciding: once a decision exists the agent can no longer write to the claim, and the decision is final.
4. **Record the referral.** In the console, Decision, choose **Referred**, and write a note naming the unit (for example SIU), the reason and the claim's trace id. Or by the API: `PUT /api/v1/claims/{id}/decision` with `{"decision": "REFERRED", "note": "..."}`. The first decision wins; a second, different one is refused with `409 DECISION_ALREADY_RECORDED`.
5. **Hand it over outside the system.** Send the claim id, the trace id and the reasons to the receiving unit by your usual route (email, case system). Nothing in ClaimSense does this for you.
6. **Check the record.** The API audit log has a `decision.write` line with who recorded it and when. The claim now shows as decided and the agent's later writes are refused with `409 HUMAN_DECISION_PRESENT`.

If the person who should escalate has no key for that claim, a `lead` records the referral. If you want the claim looked at again by the agent instead of referred, void the result, fix the cause, then run the agent again.

### Update the policy corpus

The corpus is the set of policy clauses the agent retrieves and cites: `agent/src/claimsense_agent/policy_corpus/clauses.json` (12 clauses now). Each entry has an `id` (such as `COLL-1`; ids must be unique, and a citation reads `<policy id> §<clause id>`), a `title`, the `text`, and optionally `applies_to` (`COLLISION` or `COMPREHENSIVE`, so a clause only applies to that coverage).

**What the corpus does and does not do.** It decides which clauses are retrieved, shown to a model and cited. **It does not decide amounts, verdicts or queues:** those come from the fixed rules in `rules.py` (see "Change a threshold" above). If a clause change means a coverage rule changed, change `rules.py` too, or the citations will say one thing and the payable amount another.

1. **Edit** `clauses.json` on a branch. Keep ids stable where you can: a renamed id changes the citation on every future result and the old results keep the old id.
2. **Check it loads and retrieves.** From `agent/`: `python -m unittest tests.test_retrieval` (duplicate ids fail the load), then `make test`.
3. **Run the gate.** `make eval` (the golden gate must still pass, adversarial 112 of 112 with zero tolerance) and `make evaluate` (wording). If a model is in use, run the live gate as well with the model required (`make eval-live BRAIN=bedrock`, or `make brain-check` or the model's check script, "Switch or change the model" above), because a model's cited clauses are checked against what was retrieved.
4. **Record the decision** in `claimsense-engagement/DECISIONS.md`: who approved the new wording and when. Clause text is a policy statement; it is not for the engineering team to approve alone.
5. **Deploy** like any change (section 7): commit, back up, `git pull`, then rebuild the images that carry the agent (`dc build agent`, and `dc up -d --build` for the exporter). The corpus is read once when a process starts, so a running agent keeps the old clauses until it is restarted. The roll-back is the same as for any release.
6. **Existing results keep the old citations.** To refresh a claim, void its result and run the agent again. Decided claims are never touched.

Written from the code and checked against it. The edit, the unit test and the gate were not rehearsed on a real change before handover, so do the first one on a test copy.

## 6. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Console sign-in loops back to the login page | On a server: you are on `http://` or a name with no certificate. Use the exact `https://SITE_ADDRESS`. Locally: stale browser state; clear cookies for the site |
| "That key was not recognised" | The key is wrong, expired from the file, or the API was not restarted after minting. Keys are shown once, mint a new one |
| `403 ROLE_NOT_ALLOWED` | The seat's role is not allowed that action (for example an agent key trying to record a decision). This is the designed behaviour |
| `403` or `404` on a claim | The claim is not assigned to that adjuster, or does not exist. A 403 versus a 404 reveals that an id exists (a known limit) |
| Agent run ends `denied` | The agent key belongs to a different adjuster than the claim |
| Run ends in `BLOCK model unavailable` or the model is `degraded` | The model call failed (key, quota, network). The claim still gets a safe, rule-based result routed to a person. Fix the provider setting and rerun |
| Many `blocked` tripwire results | The model started wording payments without citing a policy. Run `make evaluate`; see the [correction template](04-correction-of-errors.md) |
| Grafana dashboards empty | The exporter cannot read `./audit`, or nothing has been triaged. Run a triage and check `docker compose logs agent-exporter` |
| Drill-down panels show an error | The Infinity plugin is missing: Grafana downloads it from grafana.com on first start, which needs internet. Check `docker compose logs grafana` |
| Audit write fails (exit code 6, or the MCP tool withholds its result) | The log is on a read-only or full disk. The system fails closed on purpose: it does not act when it cannot record |
| `web` build killed on AWS | The server is too small; use 4 GB or more (`t2.medium` or `t3.medium`) |
| `AccessDenied` or `UnauthorizedOperation` on AWS | The AWS user lacks permission, or the instance type or Region is not allowed for the account. Send the AWS administrator [deploy/aws/ADMIN-REQUEST.md](../../deploy/aws/ADMIN-REQUEST.md) and apply the policies in [deploy/aws/iam/](../../deploy/aws/iam/) |

The AWS-specific table is in [deploy/aws/README.md](../../deploy/aws/README.md#if-something-fails).

## 7. Updating and rolling back the software

**Before any update, run the gate.** Nothing should be released unless all of these pass:

```powershell
make test        # 332 agent + 101 API tests
make eval        # golden gate: 214 of 214, adversarial 112 of 112
make evaluate    # narrative evaluator: PASS
python agent/tools/report.py   # OVERALL: PASS
powershell -ExecutionPolicy Bypass -File .\run-all.ps1 -OnlyE2E   # 14 browser tests
```

GitHub Actions runs the same checks on every push to `main` and builds the API and web images. Look for a green run before you pull.

**Update:**

```bash
back up the data (section 5)
git pull
dc up -d --build
dc ps
```

**Roll back the software (untested, rehearse it).** The server builds its images from the checked-out code, it does not pull them. So a rollback is checking out the previous commit and rebuilding:

```bash
git log --oneline -10          # find the last good commit
git checkout <good-commit>
dc up -d --build
```

CI also pushes the API and web images to `ghcr.io/<owner>/<repo>/api:<commit>` and `.../web:<commit>` (plus `latest`) for each commit on `main`. The production compose file does not use them, so using them for a rollback would mean editing the compose file's `image:` lines. Return to the latest code afterwards with `git checkout main`.

Rolling back code does **not** undo recorded data. Triage results and decisions stay. To undo a result, void it (section 5). To go back to an earlier data state, restore a backup.

## 8. Security

- No AWS keys on the server: Bedrock uses the instance role. Never put `aws.env` or `~/.aws` credentials on a server or in an image.
- The API and the exporter are private. Only Caddy publishes ports. Do not add `ports:` to `api`, `web` or `agent-exporter`.
- `.env`, `aws.env`, `keys.json`, `audit/` and `observability/secrets/` are git-ignored. Keep them that way.
- Keys are shown once and stored hashed. Treat any key you have pasted into a chat, ticket or log as exposed and replace it.
- The API runs as one copy because it keeps state in files.
- Claim text goes to the model provider when a model brain is on. Review retention and data terms before using real claims. Today everything is synthetic.

## 9. Who to call

Fill in before handover.

| Need | Owner | Contact |
|---|---|---|
| Service down or errors | | |
| A wrong decision or a data exposure (start an incident) | | |
| Access requests and key changes | | |
| Policy and threshold decisions (claims, SIU, compliance) | | |
| AWS account and Bedrock access | | |
| The engagement team (code questions) | Forgepoint FDE team | |
