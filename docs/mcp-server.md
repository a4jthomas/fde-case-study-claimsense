# MCP server

ClaimSense runs as an [MCP](https://modelcontextprotocol.io) server, so an MCP client (Claude Code, Claude Desktop and others) can call the project's functions as tools. It is standard library only (no install) and talks JSON-RPC over stdio.

- Server: [agent/src/claimsense_agent/mcp_server.py](../agent/src/claimsense_agent/mcp_server.py), launched with `python agent/run_mcp.py`
- Project config: [.mcp.json](../.mcp.json) (Claude Code reads it when you open this folder)
- Tool list as JSON: [docs/mcp/tools.json](mcp/tools.json)
- Other configs: [Claude Desktop](mcp/claude-desktop.example.json), [REST API backend](mcp/claimsense-api.example.json)

## Tools

| Tool | What it does | Needs |
|---|---|---|
| `list_claims` | the claims the server can see, with id, incident type, status, adjuster, estimate, fraud score | |
| `get_claim` | one claim with its policy and documents; text that looks like a prompt injection is replaced by a placeholder and listed under `quarantined` | |
| `triage_claim` | runs the pipeline and returns the recommendation: coverage verdict, payable, queue, confidence, guardrail checks, handoff payload with policy citations. Read-only. Optional `brain` (`mock`, `litellm`, `openai`, `bedrock`) and `include_trace` | |
| `record_triage_result` | runs the pipeline and records the recommendation through the REST API. Idempotent | API backend, an **agent** key |
| `get_triage_result` | the latest recorded result for a claim | API backend |
| `get_decision` | the decision a person recorded, if any | API backend |
| `run_golden_eval` | the golden gate (`golden` 175 cases or `smoke` 20 claims); reports `gate: PASS` or `FAIL` and the failures | live brain needs `CLAIMSENSE_MCP_ALLOW_LIVE_EVAL=1` |

The wording evaluators (`claimsense_agent evaluate` and the promptfoo grader, see [evaluator.md](evaluator.md)) are command-line tools, not MCP tools: they can use a paid model and take minutes, so a client cannot start them from a tool call.

**There is deliberately no tool to record a human decision.** The agent recommends; a person decides. The REST API enforces the same split with roles (`PUT decision` is refused for an agent key), and the server does not offer it at all.

Safeguards:

- Queue, amount and verdict come from deterministic rules. A live model, if selected, only words the narrative and the recommendation, and the same citation tripwire and amount check apply.
- `get_claim` runs the input guardrail first, so injected text in a claim never reaches the client as an instruction.
- `claim_id` is validated (letters, digits, `-`, `_`, at most 40 characters) before it can reach a URL.
- Tool failures (unknown claim, denied key, model unreachable) come back as an MCP error result with a short message; they never crash the server.
- stdout carries protocol messages only. Anything else is sent to stderr.
- **Everything is audited.** The server writes a record when a client connects (its name and version) and one per tool call, including failures and invalid calls: who engaged, the claim, the triage result, each pipeline step, the time and the token usage. Triage results also return `usage` (tokens) and the `trace_id` so a client answer can be matched to its audit record. If the audit log cannot be written, the result is withheld and a write to the API is not attempted. See [audit-log.md](audit-log.md).

## Connect Claude Code

From the repository root, open Claude Code. It finds `.mcp.json`, asks you to approve the `claimsense` server once, and then the tools are available. To check it:

```powershell
claude mcp list
```

`claimsense: python agent/run_mcp.py` should show `Connected` once approved (before that it shows `Pending approval`).

Try asking: "List the claims, then triage CLM-2024-1800 and explain the recommendation." The result is `AUTO_APPROVE`, covered, `$2,700` payable, citing `POL-TXA-88000`.

## Connect Claude Desktop

Copy [docs/mcp/claude-desktop.example.json](mcp/claude-desktop.example.json) into Claude Desktop's config file (**Settings, Developer, Edit Config**), replace `C:\\path\\to\\fde-case-study-claimsense` with where you cloned the repository (backslashes doubled in JSON), save, and restart Claude Desktop.

## Backends

By default the server reads the seed CSVs and needs nothing else (offline). To read through the REST API, so that per-adjuster scope and the recorded results apply, start the API and use [docs/mcp/claimsense-api.example.json](mcp/claimsense-api.example.json):

```powershell
$env:CLAIMSENSE_API_KEY = "<an AGENT key printed by the API>"
```

That config sets `CLAIMSENSE_MCP_BACKEND=api` and passes the key from your environment (it is never written into the file). Use an **agent** key: `record_triage_result` is refused for any other role.

| Variable | Meaning |
|---|---|
| `CLAIMSENSE_MCP_BACKEND` | `csv` (default) or `api` |
| `CLAIMSENSE_BASE_URL`, `CLAIMSENSE_API_KEY` | the REST API and the key, for `api` |
| `CLAIMSENSE_MCP_ALLOW_LIVE_EVAL` | `1` lets `run_golden_eval` use a live, paid brain |
| `CLAIMSENSE_LITELLM_MODEL` and the rest | settings for the live brains, see [.env.example](../.env.example) |

## Try it without a client

This sends the handshake, lists the tools and triages one claim, and prints the server's replies:

```powershell
'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"test","version":"0"}}}', '{"jsonrpc":"2.0","method":"notifications/initialized"}', '{"jsonrpc":"2.0","id":2,"method":"tools/list"}', '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"triage_claim","arguments":{"claim_id":"CLM-2024-1800"}}}' | python agent/run_mcp.py
```

## Tests and keeping the JSON in sync

`agent/tests/test_mcp_server.py` covers the protocol, every tool, input validation and a real stdio session. It also fails if `docs/mcp/tools.json` drifts from the server. After changing a tool, regenerate it:

```powershell
python agent/run_mcp.py --write-tools docs/mcp/tools.json
```
