# Audit log

Everything the agent is asked to do through the command line or the MCP server is written to an append-only audit log: who engaged it, what it was asked, what came of it, when, how long it took and how many model tokens it used.

- File: `audit/agent-audit.jsonl` in the repository (git-ignored; set `CLAIMSENSE_AUDIT_LOG` to put it elsewhere). One JSON object per line.
- Code: [agent/src/claimsense_agent/audit.py](../agent/src/claimsense_agent/audit.py)
- The platform API keeps its own request log (`platform/api/audit.jsonl`: every request, the caller and the allow or deny decision). The two are linked by `trace_id`, which the agent writes into the triage result it records through the API.

## What each record holds

| Field | Meaning |
|---|---|
| `seq`, `ts` | position in the log (1, 2, 3, ...) and the UTC time with milliseconds |
| `source` | `cli` or `mcp` |
| `event` | `triage`, `triage_intent`, `eval`, `evaluate`, `session` or `operation` |
| `operation` | `triage_claim`, `record_triage_result`, `list_claims`, `get_claim`, `get_triage_result`, `get_decision`, `run_golden_eval`, `run_narrative_evaluation`, `run_promptfoo_evaluation`, `initialize` |
| `actor` | **who engaged**: `os_user` and `host`; for MCP the `client` (name, version, protocol); when reading through the REST API, the `api_principal` (adjuster and role of the key, never the key) |
| `claim_id`, `args` | the claim and the allow-listed arguments (`brain`, `suite`, flags) |
| `status` | `ok`, `not_found`, `denied`, `invalid`, `refused`, `write_failed`, `error` (or `started` for an intent) |
| `result` | the triage outcome: coverage verdict, rule check verdict, queue, route to human, payment status, payable, confidence, whether the guardrail blocked, injection quarantined, citations, evidence sufficiency, how many checks passed and which failed, write status |
| `steps` | every pipeline step with its kind, nesting depth and milliseconds (load, input guardrail, triage, evidence, coverage, output guardrail, handoff, write-back) |
| `tokens` | model `calls`, `failed_calls`, `input_tokens`, `output_tokens`, `total_tokens` (all zero for the offline mock brain) |
| `brain`, `backend` | which brain (for example `litellm:openai/gpt-4o-mini`) and which data source |
| step fields | each step in `steps` also carries `outcome` (for example passed, quarantined, blocked, grounded, error), a short `reason` (at most 300 characters, never claim text), `policy_ids` cited (at most 12), `result_id` for the write step, and `tokens` (calls, failed calls, input and output) for steps that called the model. Top-level steps add up to the run's totals |
| `duration_ms`, `trace_id`, `error` | elapsed time, the trace id, and a short error message when the operation failed |
| `prev_hash`, `hash` | the hash chain (below) |

Not logged, on purpose: claim free text, policy text, prompts, model replies and API keys. They can hold personal data or secrets. The log holds ids, verdicts, amounts, counts and token numbers.

An example record (shortened):

```json
{"v":1,"seq":7,"ts":"2026-12-13T19:56:39.959+00:00","source":"cli","event":"triage","operation":"triage_claim",
 "status":"ok","claim_id":"CLM-2024-1800","brain":"litellm:openai/gpt-4o-mini","backend":"csv",
 "actor":{"source":"cli","os_user":"stev0","host":"Steven_Work"},
 "result":{"coverage_verdict":"COVERED","queue":"AUTO_APPROVE","payable_usd":2700,"guardrail_blocked":false,"checks_passed":5,"checks_total":5},
 "tokens":{"calls":2,"failed_calls":0,"input_tokens":499,"output_tokens":78,"total_tokens":577},
 "trace_id":"trace_...","duration_ms":4120.3,"prev_hash":"...","hash":"..."}
```

## What is logged, and when

- **CLI** (`run`, `list`, `eval`): one record per command, including failures (unknown claim, denied key, brain that cannot start).
- **MCP server**: one `session` record when a client connects (with its name and version), then one record per tool call, including invalid calls, unknown tools and denials.
- **Writes to the API** (`run --write`, `record_triage_result`): a `triage_intent` record is written first, then the `triage` record with the outcome. The write only happens if the intent was logged.
- **Fail closed**: if the log cannot be written, the MCP server does not return the result (`AUDIT UNAVAILABLE`), a write to the API is not attempted, and the command line exits with code 6.

## Integrity

Each record carries `prev_hash` and `hash` (SHA-256 over the previous hash and the record). Editing, removing or reordering a record breaks the chain.

```powershell
cd agent
$env:PYTHONPATH = "src"
python -m claimsense_agent audit verify
```

`AUDIT OK: 42 records, chain intact` means nothing in the middle was changed. Limits: this cannot tell that the newest records were cut off the end, and someone with write access to the file could rebuild the whole chain. For a real deployment, copy the file to storage the agent cannot write to (append-only or write-once).

## Reading it

From the `agent` folder (as above):

```powershell
python -m claimsense_agent audit tail -n 10
python -m claimsense_agent audit summary
```

`tail` shows time, operation, status, claim, queue and tokens per record. `summary` counts operations by status, triages by queue, tokens by brain and who engaged. For anything else, the file is plain JSON lines:

```powershell
Get-Content audit\agent-audit.jsonl | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { $_.tokens.total_tokens -gt 0 } | Select-Object ts, operation, claim_id, brain, @{n="tokens";e={$_.tokens.total_tokens}}
```

## Notes

- The log is shared by the CLI and the MCP server and is written under a lock, so concurrent writers keep one chain.
- Browser tests and unit tests write to throwaway logs, never to this one.
- Tokens come from the provider's own response (LiteLLM, Bedrock and the OpenAI Agents SDK). If a provider omits usage, the call is counted with zero tokens.
- `run-all.ps1` triages all 20 claims with the agent, so a launch adds those records, then verifies the chain.
