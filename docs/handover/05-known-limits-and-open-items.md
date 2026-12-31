# Known limits and open items

What is **not** proven, not built, or not yours yet, and the decisions the client needs to make. Read this before relying on the system for anything real. It is deliberately blunt.

## 1. Decisions the client must make

| # | Decision | Why it matters | Owner (to confirm) |
|---|---|---|---|
| D1 | **Confirm or change the thresholds:** 75% total loss, 0.60 fraud (SIU), 0.25 elevated, $10,000 auto-approve, $20,000 senior | Every one is an assumption chosen by the engagement team. Wrong values misroute claims or flood SIU | Claims leadership, SIU |
| D2 | **Is any auto-approval acceptable?** Today a clean, covered, low-risk claim up to $10,000 goes to `AUTO_APPROVE` (1 of the 20 demo claims). Denials, SIU referrals and larger payments are always a person | Compliance may want every claim reviewed by a person | Compliance, legal |
| D3 | **Agree the service targets:** 99.5% availability, 95% of requests under 500 ms, 99% of agent operations succeeding | They are proposals. Nothing in the charter sets them | IT, claims leadership |
| D4 | **Choose a model provider and region**, and review its data terms | Claim text goes to the provider when a model brain is on | IT security, compliance |
| D5 | **Decide the 403 versus 404 policy.** A forbidden claim answers 403 and a missing one 404, which reveals that an id exists | A privacy decision for production | IT security |
| D6 | **How are keys issued, rotated and revoked, and is single sign-on needed?** Keys are added and revoked with `add-user` / `revoke` / `list` (audited), shown once, and take effect at the next API restart; there is no screen for it in the console | Production identity management | IT security |
| D7 | **Who reads the alerts, and how are they delivered?** Nothing sends them anywhere | An unread alert protects nothing | IT operations |
| D8 | **Retention and storage of the audit logs and results**, and where the off-server copy lives | The logs are tamper-evident, not tamper-proof | IT, compliance |
| D9 | **Provide a handling-time baseline** (minutes per claim today, rework rate, cost of a wrongly paid or denied claim) | Without it there is no baseline to show the pilot helped. The success criteria cannot include handling time yet | Claims leadership |

## 2. What has not been proven

| Limit | Detail |
|---|---|
| **The golden set is self-labelled.** | The 214 cases were labelled by the team that wrote the rules (20 real claims and 12 by hand, the rest by an independent oracle written from the same rules). A pass shows the rules run as written, not that they are correct. Your own staff must label a sample |
| **Synthetic data only.** | Everything run so far uses the 20 demo claims and generated cases. No real claimant data has been loaded, and no retention or privacy review has been done |
| **Run on AWS three times; the third is running now.** | A server is **running at https://54-210-33-139.nip.io** (launched 2026-12-30 evening US time, billed hourly, to be torn down later; [evidence/19](../../evidence/19-aws-operational-check.txt)). It holds only synthetic claims and has a public sign-in page, so share the address and keys only with people who should see it. `deploy/aws/` was first deployed on 2026-12-27 (offline brain) and on 2026-12-29 (Amazon Nova Pro on Bedrock) to one `t2.medium` in us-east-1: the images built, the HTTPS certificate was issued, all 20 demo claims were triaged with an intact audit chain, and the opt-in observability profile (Prometheus, Grafana) ran beside the app. The Grafana port forward through Session Manager worked on 2026-12-29 (it needs the plugin on the laptop). Not yet tried on a server: a restore from backup, the code rollback and a load or long-run test |
| **Bedrock tested live on Amazon Nova only.** | On 2026-12-29, with the cohort account in us-east-1, Amazon Nova Pro and Nova Lite passed the live golden gate (175 of 175, 73 of 73 adversarial, on the 175-case set of that date; on 2026-12-30 all 214 cases passed live on Nova Pro with the model required, 427 model calls and none failed, [evidence/18](../../evidence/18-live-gate-nova-pro-214.txt)), and the wording evaluator passed on Nova Pro (its judge was Nova Pro itself, which flatters the score). Claude Haiku and Sonnet are restricted for that account and Llama 3.3 70B is a legacy model, so they were not tested. The server's own IAM role was tried from a real server on 2026-12-29 and worked (live gate 175 of 175). Nova's per-token prices are not in the cost table, so its calls show as unpriced. See [deploy/aws/ADMIN-REQUEST.md](../../deploy/aws/ADMIN-REQUEST.md) |
| **Live-model results cover one model.** | The golden gate and both wording evaluators were run live against `gpt-4o-mini` (through a LiteLLM proxy for the gate and evaluators, and the OpenAI Agents SDK brain for the gate). Those runs were made on the earlier 32-case set. A live run on the full 175 cases has not been repeated |
| **Model output varies.** | A live model can reword a denial in a way that trips the tripwire or a wording check on any given run. The checks catch it and it fails safe to a person, but expect an occasional miss |
| **Restore and rollback are untested.** | The backup command and the steps for restoring data and rolling the code back are written from the code and have not been rehearsed |
| **Dashboards were not seen in your Grafana.** | They were checked on a throwaway Grafana with the same files and every query returned data. No alert has fired in a real incident |
| **Prices are third-party figures.** | Model prices come from public price lists, not the provider's own billing. Cost is an estimate, not an invoice |

## 3. What is not built

| Gap | Detail |
|---|---|
| **No alert delivery** | Alerts show in Prometheus and Grafana only. No email, chat, paging or Alertmanager |
| **No automated rollback** | A person can void an agent result. Rolling back a deployment is manual (check out the earlier commit and rebuild). There is no one-command deployment rollback |
| **No console button to void or to see guardrail results** | Voiding is a command or an API call. The console shows the recommendation, reasons and citations, not tripwire results. The drill-down dashboard has those |
| **No single sign-on, and user management is a command line** | `add-user`, `list` and `revoke` change the key file and are audited, but a restart is needed for a change to apply, there is no console screen for them, and the demo keys exist until you revoke them |
| **No high availability** | The API keeps state in files, so it runs as exactly one copy on one server |
| **No trace viewer or log search** | Step timings are in the drill-down and the audit log. There is no OpenTelemetry or log tool |
| **No database in the default setup** | The API reads CSV files. A Postgres loader exists but the API does not use it |
| **No handling-time metric** | See D9 |

## 4. Behaviours to know about

- **Offline mock mode bypasses access control.** `--mock` without `--api`, and the MCP server's default `csv` backend, read the CSV files directly with no identity. Access control applies only to requests that go through the API (`--api`, or `CLAIMSENSE_MCP_BACKEND=api`). Do not use the offline modes with real data.
- **A 403 versus a 404 reveals that a claim id exists** (D5).
- **The audit hash chain** detects editing, deleting and reordering in the middle of the log. It cannot detect the newest records being removed from the end, and someone with write access could rebuild the whole chain. Copy the log off the machine.
- **The drill-down shows the newest 500 runs** and is fed by the audit log on the exporter's machine.
- **A void made outside the helper script** (for example a direct API call) is valid and recorded by the API, but the dashboard shows the run as `available` until the helper is used. The API's audit log is the authority.
- **The exporter's JSON routes carry claim ids with no sign-in.** The port must stay unpublished.
- **A re-run after a void writes a new result** rather than replaying the old one. A client that lost the response to an earlier write and retries it after a void also gets a new result.
- **The model sees claim text** when a model brain is on. The default brain is the offline mock.
- **First start downloads things.** The Grafana Infinity plugin comes from grafana.com. Docker images, npm and Python packages come from their registries. A locked-down network needs those allowed or mirrored.
- **Ports on a laptop.** The demo stack uses 3100, 3200, 3300 and 9090. The full test runner `run-all.ps1` uses 3100 and 3200 too, so stop the Docker stack before running it. `run-all.ps1 -OnlyE2E` uses 3210 and 3211 and is safe alongside it.

## 5. Risks carried over from the engagement

The engagement risk register ([05-risk-register.md](../../claimsense-engagement/milestone/05-risk-register.md)) stays the master list. The ones most relevant at handover are R1 (unvalidated thresholds), R2 (access to real systems and data, which IT and security can veto), R3 (prompt injection through free text, mitigated by the input guardrail and 41 poisoned-document test cases), R4 (false confidence from a self-labelled test set) and R5 (compliance objecting to automated adverse decisions, and adjusters rejecting a tool that adds steps).

## 6. What "done" does and does not mean

The system does what the [feature guide](01-feature-guide.md) describes, and the tests and checks in the [acceptance checklist](06-acceptance-checklist.md) pass on the engagement team's build. It is a working, tested pilot on synthetic data. It is **not** a production system: it has not been run on your infrastructure, with your data, with your people, or against your policies. Moving there is the next piece of work, and sections 1 to 3 above are its starting list.
