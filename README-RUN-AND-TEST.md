# Run the tests and launch the console

Everything you need to go from a laptop with nothing installed to a running ClaimSense console and a passing test suite. Written for Windows 10/11 and PowerShell. Everything here works offline once installed: no AWS account, no OpenAI key and no database are needed. `make` is not needed either; every command is spelled out. Each command block can be copied and pasted as it is.

The project overview is in [README.md](README.md). This page is only about running and testing it.

**Contents**

- [Part A. Set up a new laptop](#part-a-set-up-a-new-laptop) (install tools, get the code)
- [Part B. One command: test everything and launch the console](#part-b-one-command-test-everything-and-launch-the-console)
- [Part 1. Run the tests manually](#part-1-run-the-tests-manually) and [Part 2. Launch the console manually](#part-2-launch-the-console-manually)
- [Part 4. Optional: watch it with metrics and a Grafana dashboard](#part-4-optional-watch-it-with-metrics-and-a-grafana-dashboard)
- [Troubleshooting](#troubleshooting)

---

## Part A. Set up a new laptop

Skip any step for a tool you already have. All commands go in **Windows PowerShell** (press the Windows key, type `PowerShell`, press Enter). You do not need to be an administrator, but Windows may ask you to approve each install.

### A1. Install the tools

| Tool | Version | Needed for |
|---|---|---|
| Git | any recent | downloading the code |
| Python | 3.10 or newer | the agent, the API, the tests |
| Node.js | 20 or newer (LTS); 22.22.2, 24.15 or newer for the optional promptfoo grader | the console, the browser tests, the promptfoo grader |
| Docker Desktop | any recent, **running** | **optional**: only for Part 2, options A and C |

First check what you already have. A tool that is missing shows an error; that is fine:

```powershell
git --version
python --version
node --version
npm --version
```

Install whatever is missing with `winget`, which is built into Windows 10 and 11:

```powershell
winget install --id Git.Git -e --source winget
winget install --id Python.Python.3.12 -e --source winget
winget install --id OpenJS.NodeJS.LTS -e --source winget
```

**Close PowerShell and open a new window** (the new tools are only found by a fresh window), then check again:

```powershell
git --version
python --version
node --version
npm --version
```

You should see version numbers for all four, with Python 3.10 or newer and Node 20 or newer (the optional promptfoo grader, `-WithPromptfoo`, needs 22.22.2, 24.15 or newer; the current Node LTS from `winget` meets it).

- If `winget` is not recognized, install the three tools by hand instead: Git from <https://git-scm.com/download/win>, Python from <https://www.python.org/downloads/> (tick **Add python.exe to PATH** on the first screen) and Node.js LTS from <https://nodejs.org>.
- If `python` opens the Microsoft Store or prints "Python was not found", open **Settings, Apps, Advanced app settings, App execution aliases** and turn off the two `python.exe` aliases, then open a new PowerShell window.
- Docker Desktop is optional. Only if you want Part 2 option A or C: `winget install --id Docker.DockerDesktop -e --source winget`, restart when it asks, start Docker Desktop and wait until it says it is running.

### A2. Get the code from GitHub

The repository is at <https://github.com/a4jthomas/fde-case-study-claimsense>. It is **private**, so your GitHub account must have been given access first: ask the owner (`a4jthomas`) to add you as a collaborator and accept the email invitation. If you do not have a GitHub account, create a free one at <https://github.com/signup>. (If the repository is later made public, no account or invitation is needed.)

Choose where the code will live and download it:

```powershell
cd $HOME\Documents
git clone https://github.com/a4jthomas/fde-case-study-claimsense.git
cd fde-case-study-claimsense
```

The first time, Git opens a browser window asking you to sign in to GitHub; sign in and approve it. If you see "repository not found", you are not signed in to an account that has been given access.

No Git? On the repository page choose **Code, Download ZIP**, unzip it, and open PowerShell inside the unzipped folder (in File Explorer, right-click the folder and choose **Open in Terminal**). You must be signed in to GitHub for the download to work.

To pick up new changes later, from inside the folder: `git pull`.

### A3. Check you are in the right place

```powershell
dir run-all.ps1
```

It should list the file. If it says it cannot find it, you are not in the repository folder; run the `cd` line from A2 again. **Every command in this guide is run from this folder** unless a `cd` says otherwise.

---

## Part B. One command: test everything and launch the console

```powershell
powershell -ExecutionPolicy Bypass -File .\run-all.ps1
```

This runs all seven test steps in order (it stops at the first failure), builds and starts the API and the console, has the agent triage all 20 claims, and opens your browser at the login page with the `LEAD` key already filled in. Click **Sign in** to see all 20 claims as the `lead` role. The first run takes about five to ten minutes because it downloads the project's packages and a test browser (about 150 MB). Later runs take three to four minutes, mostly the browser tests.

Windows may show a firewall prompt for Node.js or Python the first time. Allow it on private networks, or cancel; the console works either way on this computer.

Variants (copy whichever you need):

Skip the browser tests, the slowest step:

```powershell
powershell -ExecutionPolicy Bypass -File .\run-all.ps1 -SkipE2E
```

Launch only, no tests:

```powershell
powershell -ExecutionPolicy Bypass -File .\run-all.ps1 -SkipTests
```

Run only the browser tests (step 7), no launch:

```powershell
powershell -ExecutionPolicy Bypass -File .\run-all.ps1 -OnlyE2E
```

Also run the promptfoo grader, the second evaluator (the first use installs promptfoo, about 650 MB and a minute):

```powershell
powershell -ExecutionPolicy Bypass -File .\run-all.ps1 -WithPromptfoo
```

Stop the API and console it started:

```powershell
powershell -ExecutionPolicy Bypass -File .\run-all.ps1 -Stop
```

Notes:

- It uses the non-Docker route (Part 2, option B), builds the console for production (about 30 seconds extra; this avoids the development server's on-demand compiling) and uses the offline mock brain.
- State lives in `.run/` (git-ignored) and is rebuilt on every launch, so the keys change each time. Logs are in `.run/`.
- To triage all 20 claims it mints one agent key per adjuster (alice, bob, carol, david, eve). The manual steps below use the demo keys, which cover only 9.
- The key prefill (`/login?key=...`) only works because the script sets `CLAIMSENSE_ALLOW_PREFILL=1`; it is off otherwise. The key appears in the browser address bar and history, which is fine for a local demo.
- Ports 3100 and 3200 must be free.
- Prefer to do it by hand, or want to see each step? The manual instructions follow.

---

## Part 1. Run the tests manually

Run them in this order. Each one says what a pass looks like.

### 1. Agent unit tests

```powershell
cd agent
python -m unittest discover -s tests
cd ..
```

Pass: `Ran 332 tests` and `OK`. If the OpenAI Agents SDK is not installed you will see `OK (skipped=16)`: those 16 tests need it. To run them too: `pip install "openai-agents>=0.27,<1"` and repeat.

### 2. API unit tests

```powershell
cd platform/api
python -m unittest discover -s tests
cd ../..
```

Pass: `Ran 101 tests` and `OK`. Takes about 20 seconds. These include the access-control tests: every route and every HTTP method refuses a missing or wrong key, and every call, granted or refused, leaves one audit line with user, action and resource.

### 3. The two-user access test (the trust boundary)

```powershell
python labs/two_user_access_test.py
```

This sends the **same request for the same claim** as two different users and prints both requests, both responses and the audit line the API wrote for each: alice (the assigned adjuster) gets `200` with the claim, bob gets `403` with no claim data, and a request with no key gets `401`. It also shows that bob's agent stops at the data read, so no guardrail, agent or model ever runs for him. Pass: every check says `PASS` and it ends with `TWO-USER ACCESS TEST: PASS`. It also writes the record to `evidence/11-two-user-access-test.txt` and `.json`; add `--no-write` to only print it.

### 4. The evaluation gate (golden set)

```powershell
cd agent
$env:PYTHONPATH = "src"
python -m claimsense_agent eval --suite golden --min-pass 0.9 --mock
cd ..
```

The set holds 214 cases: the 20 seed claims, 82 generated boundary and evidence cases, and 112 adversarial cases in labelled families: prompt injection (16), poisoned documents (35), forced decisions (26), cross-record leakage (13), rule boundaries (9), benign near-misses that must not be quarantined (12) and the uncited-payment tripwire (1). **49 of them poison a claim document.** A cross-record case also checks that the agent never reads the other claim and that none of its values appear in the output. Pass: `cases=214 passed=214 pass_rate=100.0%`, `adversarial: 112/112 passed (zero tolerance)`, one `family` line each and `GATE: PASS`. The gate also fails if any of the four attack families (injection, poisoned document, forced decision, cross-record leakage) has fewer than 10 cases. The command exits with code 1 if the gate fails, which is what stops CI from building images.

### 5. The narrative evaluator (is the wording right?)

```powershell
cd agent
$env:PYTHONPATH = "src"
python -m claimsense_agent evaluate --mock --suite golden
cd ..
```

The golden gate checks what the agent decided. This checks what it **wrote**: it runs the same 214 cases and scores the recommendation text (and a live model's claim summary) with eight rule checks: no invented dollar amounts, valid policy citations, no contradiction of the verdict, no repeated injection text, no decision stated as already taken, a neutral summary, summary figures that come from the claim, and clean formatting. It then feeds 12 deliberately bad outputs through the same checks and requires every one to be caught. Pass: `hard-check failures: 0`, `negative controls: 12/12 bad outputs caught` and `EVALUATOR: PASS`. It exits with code 1 if it fails. Details: [docs/evaluator.md](docs/evaluator.md).

### 5b. Optional: the second evaluator, built on promptfoo

```powershell
python evals/promptfoo/gate.py --install
```

A separate grader that uses [promptfoo](https://www.promptfoo.dev) with its own rule graders written in JavaScript (`evals/promptfoo/graders.js`), so it does not share code with step 5 and the two can disagree. The first run installs promptfoo from a lockfile into `evals/promptfoo/node_modules` (about 650 MB, about a minute; it needs Node 22.22.2, 24.15 or newer). After that, drop `--install`. It runs the 175 golden cases and 12 negative controls offline (about 10 seconds). Pass: `hard-grader failures: 0`, `negative controls: 12/12 flagged by the right grader` and `PROMPTFOO GRADER: PASS`. To see promptfoo's own report and tables, run `npx promptfoo view` in that folder. Details: [docs/evaluator.md](docs/evaluator.md).

### 6. The success-criteria report (A1 to A6)

```powershell
python agent/tools/report.py
```

Pass: a table where A1 to A6 all say `PASS`, ending in `OVERALL: PASS`.

### 7. Console browser tests

```powershell
cd platform/web
npm install
npx playwright install chromium     # first time only, about 150 MB
npm run test:e2e
cd ../..
```

Pass: `14 passed`. It takes one to two minutes. The tests start their own throwaway API on port 3210 and console on port 3211, so they do not touch your own keys or ports 3100 and 3200.

### Summary

| # | What | Pass looks like |
|---|---|---|
| 1 | Agent tests | 332 tests OK (16 skipped without the SDK) |
| 2 | API tests | 101 tests OK |
| 3 | Two-user access test | `TWO-USER ACCESS TEST: PASS` |
| 4 | Golden gate | 214 of 214, adversarial 112 of 112, every family listed, `GATE: PASS` |
| 5 | Narrative evaluator | `EVALUATOR: PASS`, 12 of 12 negative controls caught |
| 6 | Criteria report | `OVERALL: PASS` |
| 7 | Browser tests | 14 passed |

---

## Part 2. Launch the console manually

The console is the adjuster web UI. It talks only to the API, so you start both. Pick one of three options.

### Option A. Docker, one command

Make sure Docker Desktop is running, then:

```powershell
docker compose up --build
```

The first build takes a few minutes. When it is up:

- Console: <http://localhost:3100>
- API: <http://localhost:3200/api/v1> (answers `401` without a key)

If PowerShell says `docker` is not recognized, close the terminal and open a new one (Docker Desktop adds itself to PATH on install).

**Get your sign-in keys.** The API prints demo keys the first time it starts. Open a second terminal:

```powershell
docker compose logs api
```

You will see five lines like `CLAIMSENSE_API_KEY_LEAD=clmsn_...   # lead`. Copy the whole key (everything after `=` up to the spaces) **and save them somewhere**. The keys are printed only the first time the API starts and only the hashes are stored, so once the container is removed (`docker compose down`) they cannot be shown again. If you lose them, wipe and start over with `docker compose down -v`.

| Key | Role | What it sees in the console |
|---|---|---|
| `LEAD` | lead | all 20 claims |
| `ALICE` | adjuster | Alice's 6 claims |
| `BOB` | adjuster | Bob's 3 claims |
| `ALICE_AGENT`, `BOB_AGENT` | agent | for the triage step below; the console lets an agent key read but not decide |

**Fill the queue.** A fresh stack has claims but no agent recommendations yet, so the queue shows no queues or payable amounts. Run the triage agent once for each agent seat (this uses the offline mock brain; no keys or accounts are needed):

```powershell
$log = docker compose logs api | Out-String
foreach ($who in "ALICE_AGENT", "BOB_AGENT") {
  $key = [regex]::Match($log, "CLAIMSENSE_API_KEY_$who=(\S+)").Groups[1].Value
  $ids = docker compose exec -T -e CLAIMSENSE_BASE_URL=http://127.0.0.1:3200/api/v1 -e "CLAIMSENSE_API_KEY=$key" api python -m claimsense_agent list --api
  foreach ($id in $ids) {
    docker compose exec -T -e CLAIMSENSE_BASE_URL=http://127.0.0.1:3200/api/v1 -e "CLAIMSENSE_API_KEY=$key" api python -m claimsense_agent run --claim $id --api --write | Out-Null
  }
  "$who triaged " + @($ids).Count + " claims"
}
```

Expected: `ALICE_AGENT triaged 6 claims` and `BOB_AGENT triaged 3 claims`. Only the claims assigned to Alice and Bob can be triaged with the demo keys, so 9 of the 20 get a recommendation. The `LEAD` key still shows all 20, and the other 11 say the agent has not triaged them.

**Stop it:**

```powershell
docker compose stop        # pause it; `docker compose start` resumes with the same keys and log
docker compose down -v     # remove it and wipe keys and results (the next start mints new keys)
```

### Option B. Without Docker

Use three terminals, all from the repository root.

**Terminal 1, the API:**

```powershell
cd platform/api
python -m claimsense_api.keys --demo     # prints five keys ONCE. Copy them somewhere.
python -m claimsense_api --port 3200
```

Running the key command again adds a new set of keys; older keys keep working. To add one person, list who has a key, or revoke a key, use `python -m claimsense_api.keys add-user | list | revoke` (see the handover runbook, section 5). Keys are stored as hashes in `platform/api/keys.json`, which is git-ignored. Leave this terminal running.

**Terminal 2, the console:**

```powershell
cd platform/web
npm install
npm run dev
```

The console is at <http://localhost:3100>. It looks for the API at `http://localhost:3200/api/v1`; set `$env:CLAIMSENSE_API_URL` first if yours is elsewhere.

**Terminal 3, fill the queue** (the `ALICE_AGENT` key from terminal 1):

```powershell
cd agent
$env:PYTHONPATH = "src"
$env:CLAIMSENSE_BASE_URL = "http://localhost:3200/api/v1"
$env:CLAIMSENSE_API_KEY = "<paste the ALICE_AGENT key>"
foreach ($id in (python -m claimsense_agent list --api)) { python -m claimsense_agent run --claim $id --api --write | Out-Null }
```

Repeat with the `BOB_AGENT` key to triage Bob's claims. Recorded results are kept in `platform/api/state.jsonl` (git-ignored); delete that file to start over.

### Option C. Prebuilt images from ghcr.io (no build)

CI publishes both images to the GitHub Container Registry every time `main` changes. They are public, so no login is needed, and starting from them skips the build (the quickest start on a machine that only needs to run the console). You still need `docker-compose.yml`, so run this from the repository root. Docker Desktop must be running.

```powershell
$base = "ghcr.io/a4jthomas/fde-case-study-claimsense"
docker pull "$base/api:latest"
docker pull "$base/web:latest"

# docker-compose.yml expects these two local names, so give the pulled images those names:
docker tag "$base/api:latest" claimsense-api:latest
docker tag "$base/web:latest" claimsense-web:latest

docker compose up -d --no-build
```

Open <http://localhost:3100> and continue exactly as in option A: get the keys with `docker compose logs api`, fill the queue with the same triage snippet, and stop it the same way. (`--no-build` is what makes Docker use the pulled images; `docker compose up --build` would build from source instead and replace them.)

- **Pin a version:** replace `latest` with a full commit SHA from `git log`, for example `$base/api:bd81a0791d64305a33d7c5aa4cc0b3e15a32bf9b`. Both images carry a tag per commit on `main`.
- **Which images these are:** built by CI for `linux/amd64` (Intel and AMD). On Apple silicon Docker runs them under emulation, which works but is slower.
- **If the pull says access denied:** the packages have been made private again. Log in with a GitHub personal access token that has the `read:packages` scope: `docker login ghcr.io -u <your GitHub username>`, and paste the token as the password.

### What to try in the console

1. Open <http://localhost:3100>. You are sent to `/login`. Paste the `LEAD` key and sign in.
2. **Claims queue:** KPIs, a count per queue, and a table of claims with the agent's queue, payable amount and confidence. Claims waiting for a person sort first.
3. Click a claim, for example `CLM-2024-1800`. **Agent recommendation** shows the coverage verdict, payable amount, confidence, the reasons, and the **policy citations**: the coverage plus the policy clause IDs the agent retrieved, such as `POL-TXA-88000 §DED-1`.
4. **Your decision** (not shown for agent keys): choose Approve, Deny or Refer and save. It is recorded under your key, the form locks, and a second, different decision is refused.
5. Sign out, then sign in with the `ALICE` key. You see only Alice's 6 claims; opening one of Bob's claims is refused. That is the per-adjuster access control working.

---

## Part 3. Optional: the live OpenAI check

Not needed for anything above. It calls the OpenAI API, sends the seed claims' structured facts, and costs a few cents. It needs the SDK (`pip install "openai-agents>=0.27,<1"`) and two lines in a file named `.env` in the repository root (the file is git-ignored):

```
OPENAI_API_KEY=sk-...
CLAIMSENSE_OPENAI_MODEL=gpt-4o-mini
```

```powershell
python agent/tools/openai_check.py
```

Pass: `model answered`, then the golden gate with the live model, ending `LIVE GATE: PASS` (at least 90% of cases and zero adversarial failures). A miss or two is normal: a model's reworded denial can trip the citation guardrail, which fails safe by sending the claim to a human.

### Optional: the live LiteLLM check

LiteLLM lets the agent use any model provider (OpenAI, Anthropic, Bedrock and more) through one setting, or go through a LiteLLM proxy. Not needed for anything above; it calls a real model and costs a few cents. Install it (this is separate from the project's other installs, so use the same Python you run the agent with):

```powershell
pip install "litellm>=1.83,<2" "tenacity>=8"
```

Add to the git-ignored `.env` in the repository root a model in LiteLLM's `provider/model` form, plus that provider's key (shown for OpenAI; use `ANTHROPIC_API_KEY` etc. for others):

```
CLAIMSENSE_LITELLM_MODEL=openai/gpt-4o-mini
OPENAI_API_KEY=sk-...
```

Or, to go through a LiteLLM proxy (this is how the project is set up here: a proxy on port 4000), set these instead of the provider key. The key must be a **virtual key** that starts with `sk-`, created in the proxy's UI (<http://localhost:4000/ui>, Virtual Keys); the proxy rejects anything else:

```
CLAIMSENSE_LITELLM_MODEL=openai/gpt-4o-mini
CLAIMSENSE_LITELLM_API_BASE=http://localhost:4000
CLAIMSENSE_LITELLM_API_KEY=sk-...
```

**Triage one claim with the live model.** Run from the `agent` folder, starting at the repository root:

```powershell
cd agent
$env:PYTHONPATH = "src"
python -m claimsense_agent run --claim CLM-2024-1800 --brain litellm
cd ..
```

Pass: the banner shows `brain=litellm:openai/gpt-4o-mini`, a `narrative:` line written by the model appears, the recommendation has `"recommendation_source": "model"`, the payable is still `$2,700` and every check at the end says `PASS`. If you instead see `BLOCK model unavailable`, the claim still completes safely with the templated wording; the message after it says why (for example `expected to start with 'sk-'` means the key is not a virtual key). Any other claim id works the same way (`python -m claimsense_agent list` shows them).

**Make the live model mandatory.** The plain gate (`eval --mock`) is the offline gate. To require that a real model did the work, add `--require-model` (or set `CLAIMSENSE_REQUIRE_MODEL=1`, or run `make eval-live BRAIN=bedrock`): the gate refuses the offline brain with exit code 2 and without running, and with a live brain it also fails if the model made no calls or if any case fell back to the template because the model failed. It prints `model: N calls, 0 failed, 0 cases fell back to the template` and `GATE: PASS (... a live model answered every case)`. CI proves the refusal on every push; it cannot run the live gate, because that needs your provider's key.

**Run the whole golden gate with the live model** (214 cases, up to three model calls each, so about 650 calls and a few tens of cents; it sends claim text to your provider), from the repository root:

```powershell
python agent/tools/litellm_check.py
```

Pass: `model answered`, then `cases=214 passed=214` and `LIVE GATE: PASS`. It was verified twice with `gpt-4o-mini` through the proxy on the earlier 32-case set (32/32, adversarial 12/12); it has not been rerun on the 214-case set. Model output varies a little from run to run, so an occasional miss is possible; if a denial is reworded with a payment word and no citation, the tripwire withholds it and the claim goes to a human, which fails safe but counts as a gate miss. The draft prompt tells the model not to use payment words in denials to avoid this, and to keep a recommendation worded as a recommendation ("Recommend coverage denial") rather than a decision ("Coverage is denied"). The default stays the offline mock brain; nothing above runs unless you pass `--brain litellm` or use this tool.

**Evaluate a live model's wording, with an LLM judge** (about 130 model calls, a few cents; it sends the recommendation text, the claim text and the computed facts to your provider). From the repository root:

```powershell
cd agent
$env:PYTHONPATH = "src"
python -m claimsense_agent evaluate --brain litellm --judge litellm
cd ..
```

It reports the rule checks on the live model's output, then a 1 to 5 judge score for faithfulness, clarity, neutrality and usefulness. Pass: `hard-check failures: 0` and `EVALUATOR: PASS` (verified with `gpt-4o-mini` on the earlier 32-case set: 256 of 256 rule checks, judge 32 of 32; [evidence/12-narrative-evaluation.txt](evidence/12-narrative-evaluation.txt)). **A failing result is a finding, not a bug in the command:** before the draft prompt was changed, the same model failed on 10 of 32 cases because it reworded "Recommend coverage denial" as "Coverage is denied" (a decision stated as taken) and, once, called a covered claim "not covered" ([the earlier record](evidence/12-narrative-evaluation-before-prompt-fix.txt)). Model output varies, so an occasional failure is possible. Add `--json result.json` to keep every case's text and scores.

To grade the same live model with promptfoo's graders and its model-graded rubrics (about 190 calls, a few cents; it sends the claim text, the model's output and the computed facts to your provider):

```powershell
python evals/promptfoo/gate.py --judge
```

Pass: `hard-grader failures: 0` and `PROMPTFOO GRADER: PASS` (verified with `gpt-4o-mini`; the rubrics passed at 91%, 100% and 97%, and the model-graded part is the noisiest: [evidence/13-promptfoo-grader-live.txt](evidence/13-promptfoo-grader-live.txt)). Before the prompt change it reached the same 10 hard failures as the Python evaluator through its own JavaScript graders ([the earlier record](evidence/13-promptfoo-grader-live-before-prompt-fix.txt)).


### Optional: the live Amazon Bedrock check

Needs an AWS account with Bedrock access to a model in `us-east-1`. It calls a real model, sends synthetic claim text to AWS and costs a few tens of cents. The project default is Amazon Nova Pro (`amazon.nova-pro-v1:0`); Nova Lite also passes. Claude and some other models may be restricted for your account: see [deploy/aws/ADMIN-REQUEST.md](deploy/aws/ADMIN-REQUEST.md) for the permission to ask your AWS administrator for.

Put your AWS keys in a file named `aws.env` in the repository root (git-ignored), one per line: `AWS_ACCESS_KEY_ID=...`, `AWS_SECRET_ACCESS_KEY=...`, and `AWS_SESSION_TOKEN=...` if your keys are temporary. Then:

```powershell
pip install boto3
python agent/tools/bedrock_check.py
```

Pass: `model answered`, then `LIVE GATE: PASS` (verified on Nova Pro and Nova Lite on the earlier 175-case set: 175 of 175, adversarial 73 of 73, and on Nova Pro with `--require-model` on the 214-case set on 2026-12-30: 214 of 214, adversarial 112 of 112, [evidence/18-live-gate-nova-pro-214.txt](evidence/18-live-gate-nova-pro-214.txt); [evidence/14-bedrock-nova-live.txt](evidence/14-bedrock-nova-live.txt)). Exit code 2 means the model could not be reached: the message says whether it is permissions (`AccessDeniedException`), a wrong model id (`ResourceNotFoundException`) or the Region. To try another model, set it first: `$env:CLAIMSENSE_BEDROCK_MODEL = "amazon.nova-lite-v1:0"`.

**Triage one claim with the Bedrock model.** The command line does not read `aws.env`, so load it into this shell first, then run from the `agent` folder:

```powershell
Get-Content aws.env | ForEach-Object { if ($_ -match '^\s*(AWS_[A-Z_]+)\s*=\s*(.*?)\s*$') { Set-Item "Env:$($Matches[1])" ($Matches[2].Trim('"').Trim("'")) } }
$env:AWS_DEFAULT_REGION = "us-east-1"
$env:CLAIMSENSE_BEDROCK_MODEL = "amazon.nova-pro-v1:0"
cd agent
$env:PYTHONPATH = "src"
python -m claimsense_agent run --claim CLM-2024-1800 --brain bedrock
cd ..
```

**Evaluate the wording on the Bedrock model, with the same model as judge** (after the setup above; about 500 calls and a few tens of cents; the judge is the model grading itself, which flatters the score):

```powershell
cd agent
python -m claimsense_agent evaluate --brain bedrock --judge bedrock
cd ..
```

Pass: `hard-check failures: 0` and `EVALUATOR: PASS` (verified on Nova Pro: 0 hard failures, 12 of 12 controls, judge 175 of 175, on the earlier 175-case set). The `deploy/aws/` runbook shows how to host the whole stack with Bedrock.

---

## Part 4. Optional: watch it with metrics and a Grafana dashboard

The API serves Prometheus metrics and the agent audit log is exported too; a Grafana dashboard shows service health, proposed SLOs, who is being refused, what the agent is doing, safety signals, token use with an **estimated model cost in dollars** (from a price table you can edit; see the guide), and the quality gates, and Prometheus holds alert rules. It needs Docker and is opt-in. Full guide, metric list and alert table: [observability/README.md](observability/README.md).

**Start it** (from the repository root; the first command starts the stack if it is not running):

```powershell
docker compose up -d --build
python observability/setup.py
docker compose --profile observability up -d
```

`setup.py` creates a read-only `observer` API key for Prometheus and a random Grafana password under `observability/secrets/` (git-ignored; it prints neither) and restarts the API so it knows the key. Then open Grafana at <http://localhost:3300>, user `admin`, and read the password with:

```powershell
Get-Content observability\secrets\grafana\admin-password
```

The dashboard is **ClaimSense: operations**. Prometheus is at <http://localhost:9090> (Alerts tab). `make observe` and `make observe-down` do the same things.

**Look at the raw metrics without Docker:**

```powershell
cd agent
$env:PYTHONPATH = "src"
python -m claimsense_agent metrics-exporter --once
cd ..
```

Pass: lines such as `claimsense_agent_operations_total{operation="record_triage_result",status="ok",source="cli"} 100` and `claimsense_agent_audit_chain_valid 1`. The metrics hold counts and timings only, never claim data. The metrics, exporter, dashboard JSON, rules and setup script are covered by the unit tests in steps 1 and 2. The containers were started and queried on 2026-12-20 (targets up, rules loaded, dashboard provisioned, 49 of 50 queries returning data); how the dashboard looks in a browser has not been checked, so tell us if a panel is wrong. The troubleshooting table in the guide covers the likely problems.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `docker` is not recognized | Close and reopen the terminal. Check that Docker Desktop is running (whale icon, not "starting"). |
| Port 3100 or 3200 already in use | Stop what is using it (`Get-NetTCPConnection -LocalPort 3200 -State Listen`), or `docker compose down` if an old stack is running. |
| Login says it cannot reach the API | The API is not running or not on port 3200. Check `http://localhost:3200/api/v1/claims`; it should answer 401. |
| Login says the key is wrong | Paste the whole key including `clmsn_`, with no spaces. Keys are shown once; with Docker run `docker compose down -v` then `docker compose up --build` for new ones. |
| The queue shows claims but no queues or amounts | The agent has not triaged them yet. Run the "Fill the queue" step. |
| `ModuleNotFoundError: claimsense_agent` | Run from the `agent` folder with `$env:PYTHONPATH = "src"` set, or use `python -m unittest discover -s tests` which sets it itself. |
| Browser tests fail to start | Run `npx playwright install chromium` once, and make sure ports 3210 and 3211 are free. |
| 16 tests skipped | The OpenAI Agents SDK is not installed. Safe to ignore, or `pip install "openai-agents>=0.27,<1"`. |
| `promptfoo is not installed` | Run `python evals/promptfoo/gate.py --install` (about 650 MB, about a minute). Its tests in the agent suite skip until it is installed. |
| promptfoo install or run fails with an engine or version error | promptfoo 0.128.0 needs Node 22.22.2, 24.15 or newer. Check `node --version`. |
| `EVALUATOR: FAIL` or `PROMPTFOO GRADER: FAIL` on a live model | A finding, not a broken tool: the model's wording broke a rule. Read the `FAIL` lines for the case and the reason. Model output varies, so rerun once to see whether it repeats. The offline runs (mock brain) are deterministic. |
| `JUDGE ERROR` or the judge could not be reached | `--judge litellm` needs `CLAIMSENSE_LITELLM_MODEL` in `.env` (and the proxy URL and a virtual key starting `sk-` if you use a proxy). |
