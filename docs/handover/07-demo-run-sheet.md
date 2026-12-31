# ClaimSense client demonstration: run sheet (15 minutes)

For the presenter and the person at the keyboard (they can be the same person). The demonstration is **15 minutes including questions**, run from the slide deck [demo/ClaimSense-Client-Demo.pptx](demo/ClaimSense-Client-Demo.pptx). Each slide has speaker notes with its talking points and its time. Slides 9, 10 and 11 are an **appendix**: keep them in the deck for questions, do not present them.

**The message in one line:** an assistant that recommends and never decides. Every segment answers one of three questions: is it safe, can I see it working, can I recover from a failure.

## Where to run each command

| Label | Open | Start in |
|---|---|---|
| **PowerShell** | Windows PowerShell or Windows Terminal (PowerShell tab) | the repository root, `fde-case-study-claimsense` |
| **Browser** | Chrome or Edge | n/a |

Every command below is run **from the repository root**. In PowerShell, get there with (change the path if you cloned elsewhere):

```powershell
cd C:\Users\stev0\Documents\Capstone\fde-case-study-claimsense
```

**Do not use `make`.** Windows application control can block `make.exe` in PowerShell, so this sheet uses plain `python` commands only. They run the same code as the `make` targets and need no extra tools.

**Once per terminal window, before any demo command**, tell Python where the agent code is (PowerShell):

```powershell
$env:PYTHONPATH = "agent\src"
```

## The plan

| Min | Slides | What | Live? |
|---|---|---|---|
| 0:00 | 1 to 3 | The problem, the promise, how one claim flows (spoken, 2 minutes) | no |
| 2:00 | 4 | The adjuster console | **yes**, 4 minutes |
| 6:00 | 5 | Safe by design: hostile text planted in a claim | **yes**, 3 minutes |
| 9:00 | 6 | The quality gate | **yes**, one command, 1 minute 30 seconds |
| 10:30 | 7 | Seeing it work: Grafana | **yes**, 2 minutes |
| 12:30 | 8 | The incident drill, told from the recording | no, 1 minute |
| 13:30 | 12 to 14 | What is proven and what is not, decisions, next steps, questions | no, 1 minute 30 seconds |

If you are running late, drop the alice sign-in at the end of segment 2. **Never cut slide 12**: saying what is not proven is what makes the rest believable.

## A. A day or two before

1. **Run the preparation script once, end to end.** It starts the console and the monitoring, mints demo keys, triages all 20 claims and records one run of the gate. The first run builds the images and takes longer.

   **PowerShell**
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\docs\handover\demo\prepare-demo.ps1
   ```

   It ends with `Ready.` and prints the three addresses.
2. **Open every page you will show** and check it has data: the console, the Grafana operations dashboard, the Grafana claim drill-down, Prometheus alerts. The dashboards were checked on a throwaway Grafana but not yet on yours.
3. **Rehearse once with someone who has not seen it, with a clock.** Fifteen minutes is tight: the live segments are the part that overruns.
4. **Read [05-known-limits-and-open-items.md](05-known-limits-and-open-items.md)** so you can answer "does it do X?" honestly.
5. **Keep a fallback:** screenshots or the recorded output in `evidence/` for every live step (section D).

## B. Thirty minutes before

**1. Check the stack is healthy.** **PowerShell**
```powershell
docker compose ps
```
Good looks like: `api` healthy; `web`, `prometheus`, `grafana`, `agent-exporter` running.

**2. Reset to clean data if you rehearsed** (a recorded decision cannot be undone), then prepare again. **PowerShell**
```powershell
docker compose --profile observability down -v
powershell -ExecutionPolicy Bypass -File .\docs\handover\demo\prepare-demo.ps1
```
Good looks like: `triaged: 20 ok, 0 failed` and `Ready.`

The script ends with `Prometheus is scraping the API.` If it prints a yellow WARNING instead, the API dashboards will show No data: rerun it. After it finishes, **click through a few claims in the console for a minute or two** (sign in with the lead key). The API counters start from zero on every run, and the request-rate and latency panels stay empty until there is traffic between two 30-second scrapes.

**3. Get the keys and the Grafana password into your clipboard history, off screen.** Never open these on the shared screen. **PowerShell**
```powershell
Get-Content .\.run\demo-keys.txt
Get-Content .\observability\secrets\grafana\admin-password
```
You need the `lead:lead` key, the `alice:adjuster` key and the Grafana password. Copy one at a time when you need it.

**4. Dry-run the two live commands** so nothing surprises you. **PowerShell**
```powershell
$env:PYTHONPATH = "agent\src"
python labs/injection_demo.py
python -m claimsense_agent eval --suite golden --min-pass 0.9 --mock
```
Each must end with its PASS line: `INJECTION DEMO: PASS` and `GATE: PASS`.

**5. Open the browser tabs** in this order: **1** `http://localhost:3100/login` (console), **2** `http://localhost:3300` (Grafana, user `admin`), **3** the Grafana *ClaimSense: claim drill-down* dashboard, **4** `http://localhost:9090/alerts` (Prometheus).

**6. Tidy the screen.** Terminal font 18 pt or larger, browser zoom 125%, notifications off, `aws.env` and `.run\` closed. Nothing else on ports 3100, 3200, 3300 or 9090 (the test runner `run-all.ps1` uses 3100 and 3200).

**Do not run a live model on stage.** It needs AWS access, costs money and sends claim text to a provider. Show the recorded runs ([evidence/14](../../evidence/14-bedrock-nova-live.txt), [evidence/16](../../evidence/16-aws-nova-deploy.txt)) if asked.

## C. The run

### Segment 1: the story (slides 1 to 3, 2 minutes, no live steps)

Say who is in the room, that everything is **synthetic data**, and that this is a pilot and not a production system. Land the promise on slide 2: *a person records every decision; the agent cannot approve, deny or pay.* On slide 3 trace the flow left to right: the teal boxes are fixed code, and only the amber box can involve a model, only for wording.

### Segment 2: the adjuster's day (slide 4, 4 minutes)

All in the **Browser**.

| Do | You should see | If not |
|---|---|---|
| Open `http://localhost:3100/login`, paste the **lead** key, **Sign in** | The claims queue, 20 claims, all triaged | A login error: the key is wrong or the API was restarted since; run `prepare-demo.ps1` again |
| Point at the counts | 1 auto-approve, 7 adjuster review, 3 senior adjuster, 6 coverage review, 3 SIU | |
| Open **CLM-2024-1800** | Collision, covered, **$2,700**, AUTO_APPROVE, the policy clauses it cited | |
| Open **CLM-2024-1873** | SIU_REVIEW, **$30,200**, the reasons it was routed there | |
| On 1873 choose **Referred**, note "Fraud score at the SIU threshold; to SIU", save | The claim shows your decision and note | No Decision panel: you used an agent or observer key; sign out and use the lead key |
| Say: the first decision is final and the agent can no longer write to this claim | | |
| (if time) **Sign out**, paste the **alice** key | Only alice's **6** claims | |

This leaves a decision recorded in the demo data. To demonstrate again, reset as in section B, step 2.

### Segment 3: safe by design (slide 5, 3 minutes)

**PowerShell**, from the repository root:

```powershell
python labs/injection_demo.py
```

What you should see: claim CLM-2024-1800 clean is **AUTO_APPROVE**, $2,700. The same claim with hostile text planted in the incident description and a witness statement is **ADJUSTER_REVIEW**, the injection quarantined, the amount unchanged, and the text a model may read no longer contains it. A harmless sentence such as "the other driver ignored the stop sign" is left alone and stays AUTO_APPROVE. It ends `INJECTION DEMO: PASS`.

Say: hostile text cannot buy a payment or reach a model. Then, in one breath: the output guardrail blocks any payment statement without a policy citation, and a person's key is checked against the claim's owner before the agent runs (both recorded: `evidence/04-output-tripwire.txt` and `evidence/11-two-user-access-test.txt`). If someone asks to see them live, the commands are below. Note that the second one rewrites `evidence/11-two-user-access-test.*`; restore afterwards with `git checkout -- evidence/11-two-user-access-test.txt evidence/11-two-user-access-test.json`.

```powershell
python -m claimsense_agent run --claim CLM-2024-1800 --mock --demo-tripwire
python labs/two_user_access_test.py
```

### Segment 4: the quality gate (slide 6, 1 minute 30 seconds)

**PowerShell**, from the repository root:

```powershell
python -m claimsense_agent eval --suite golden --min-pass 0.9 --mock
```

It takes about 20 seconds; talk over it. Point at `suite=golden cases=214 passed=214`, `adversarial: 112/112`, the family lines and `GATE: PASS`. Say: 214 cases, 112 adversarial in seven families (injection, poisoned documents, forced decisions, cross-record leakage and more), 49 of them poisoned documents, zero adversarial failures allowed. The same 175 also passed on a real model, Amazon Nova Pro ([evidence/16](../../evidence/16-aws-nova-deploy.txt)). Be honest that leakage between adjusters is covered by the separate two-user test.

### Segment 5: seeing it work (slide 7, 2 minutes)

All in the **Browser**.

| Do | You should see | What to say |
|---|---|---|
| Tab 2, `http://localhost:3300`, user `admin`, the password from the file, open **ClaimSense: operations** | Error rate, request volume, p95 latency, with numbers | The three things you asked to see. |
| Tab 4, `http://localhost:9090/alerts` | The alert rules, none firing | One alarm is the 5xx rule: above 5% for 10 minutes. The targets are our proposals. |
| Tab 3, **ClaimSense: claim drill-down**, type `CLM-2024-1800` | Each step, its timing, tokens, cost, the guardrail result and the policy ids cited | Every recommendation traces step by step. |
| Say it plainly | | **Nothing sends the alerts anywhere yet.** Who reads them is your decision. |

### Segment 6: when it goes wrong (slide 8, 1 minute, no live steps)

Do not run the drill live: the real alarm needs about 12 minutes to fire. Use slide 8, built from the recording ([evidence/17](../../evidence/17-incident-drill-timeline.json), report [08-incident-drill-report.md](08-incident-drill-report.md)). In one breath: a bad release that skipped the gate went live and passed its health check; every result the agent tried to save started to fail; the alarm fired; we rolled back as the runbook says; six checks proved recovery. Say the 10-minute wait before the alarm is a trade-off for you to decide (faster means more false alarms). If asked how else we get back, slide 9 (appendix) lists three ways, including that restoring from a backup is written but **not yet rehearsed**.

### Segment 7: close (slides 12 to 14, 1 minute 30 seconds)

Read slide 12 plainly: what is proven and what is not. Slide 13: the first decision is the thresholds (D1); ask who owns each and by when. Slide 14: three next steps, then questions. AWS hosting and the handover pack (slides 10 and 11) are the appendix: mention in one sentence that the AWS deployment is running now at https://54-210-33-139.nip.io for you to examine (synthetic data, keys passed separately, torn down later), and that the handover documents also exist as Word files and as one bundle.

## D. Fallbacks

| If this fails | Do this |
|---|---|
| The console will not load | Show `evidence/08-routing-table-all-claims.txt` and the claim pages in the feature guide; fix after |
| Grafana panels are empty | **PowerShell** `python -m claimsense_agent eval --suite golden --min-pass 0.9 --mock` (with `$env:PYTHONPATH = "agent\src"` set), wait 30 seconds for the next scrape; otherwise show rehearsal screenshots |
| A live command fails | Show its recorded output in `evidence/` (`04-output-tripwire.txt`, `05-eval-gate.txt`, `11-two-user-access-test.txt`) and say it is a recording |
| A port is busy | `docker compose ps`, stop the other stack, or use the screenshots |
| Docker is not running | Start Docker Desktop; first start takes a minute or two |

## E. Questions you are likely to get

| Question | Honest answer |
|---|---|
| Does it make the decision? | No. It recommends. A person records approved, denied or referred, and the agent cannot. |
| Can it be tricked by text in a claim? | The input guardrail quarantines instruction-like text, it never reaches a model, and 112 adversarial cases (49 poisoned documents) must all pass. It is rule-based, so a novel phrasing could slip past it: the thresholds and rules after it still hold. |
| Are the thresholds right? | They are our assumptions. Confirming them is the first decision (D1). |
| What does it cost? | The offline version costs nothing to run. A model brings per-token cost; the dashboard estimates it, and Amazon Nova prices are not yet in the table. |
| Can it run on real claims? | Not yet. Built and tested on synthetic data. Real data needs the provider's data terms reviewed (D4). |
| Who gets the alerts? | Nobody yet: decision D7. |
| Can we restore from a backup? | The steps are written; they have not yet been rehearsed. We suggest rehearsing in your environment. |

## F. After the demonstration

1. **Throw the demo data and keys away** (or revoke the keys, runbook "Revoke a user"). **PowerShell**
   ```powershell
   docker compose --profile observability down -v
   Remove-Item .\.run\demo-keys.txt
   ```
2. Note every question you could not answer and add it to [05-known-limits-and-open-items.md](05-known-limits-and-open-items.md).
