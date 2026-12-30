# API reference

REST API, standard library only. Read-only except for one idempotent write (the triage result). Base URL `http://localhost:3200/api/v1` (`make api`).

## Auth

`Authorization: Bearer <key>` or `X-API-Key: <key>`. Mint keys with `make keys`, or manage people with `python -m claimsense_api.keys add-user | list | revoke` (audited to `key-admin-audit.jsonl`; restart the API after a change). Only sha256 hashes are stored (`platform/api/keys.json`, git-ignored).

A key is a seat with a role. The key carries the adjuster it acts for:

| Role | Sees |
|---|---|
| `adjuster` | only claims where `assigned_adjuster` is them, plus the documents and policies of those claims |
| `lead` | everything |
| `agent` | the triage agent, acting for one adjuster: the same scope as that adjuster. |
| `observer` | a monitoring system (Prometheus). It may read `GET /metrics` and `GET /me` and **nothing else**: every claim, policy, result and decision route answers `403 ROLE_NOT_ALLOWED`, and it cannot write. |

Separation of duties, enforced by the API (`403 ROLE_NOT_ALLOWED`):

| | Read (in scope) | `PUT triage-result` | `PUT decision` | `PUT triage-result/void` |
|---|---|---|---|---|
| `adjuster`, `lead` (people) | yes | **no** | yes | yes |
| `agent` | yes | yes | **no** | **no** |

So the agent can recommend but never decide, a person cannot forge the agent's output, and the agent cannot withdraw its own result. `make keys` prints an agent key for alice and one for bob; use an agent key as `CLAIMSENSE_API_KEY` for `claimsense-agent run --api --write`.

Scope is enforced in the API, not by the model.

## Endpoints

| Method and path | Auth | Returns |
|---|---|---|
| `GET /health` | none | `{status, claims, policies}` |
| `GET /me` | yes | `{adjuster, role}` |
| `GET /metrics` | yes, `lead` or `observer` only | Prometheus text: request counts by action, method and status, latency histograms, allow/deny counts by role, 401 counts, triage-write outcomes and a few state gauges. Counts and timings only; no claim id, name, key or address. Other roles get `403 ROLE_NOT_ALLOWED`. See [observability/README.md](../observability/README.md) |
| `GET /claims[?status=&adjuster=]` | yes | `{claims[], count}`, scoped to the caller |
| `GET /claims/{claim_id}` | yes | one claim, including its `version` |
| `GET /claims/{claim_id}/documents` | yes | `{documents[]}` |
| `GET /policies/{policy_id}` | yes | one policy, if a claim of yours references it |
| `GET /claims/{claim_id}/triage-result` | yes | the latest recorded result, or 404 |
| `PUT /claims/{claim_id}/triage-result` | yes | records a result; see below |
| `GET /claims/{claim_id}/decision` | yes | the human decision, or 404 |
| `PUT /claims/{claim_id}/decision` | yes | a person records a decision; see below |
| `PUT /claims/{claim_id}/triage-result/void` | yes | a person voids the agent's latest result; see below |

Any other method or path returns 405.

## The human decision: `PUT /claims/{claim_id}/decision`

Body `{"decision": "APPROVED" | "DENIED" | "REFERRED", "note": "optional text"}`. Response `{claim_id, decided_by, decision, note, at, replayed, claim_version}`.

- `decided_by` is the authenticated seat. A body field naming someone else is rejected (422).
- First decision wins. The same decision again is a replay (`replayed: true`, nothing written). A different one is `409 DECISION_ALREADY_RECORDED`.
- Once a decision exists, the agent's triage write is refused with `409 HUMAN_DECISION_PRESENT`. A decision also bumps the claim version.
- Scope applies as for reads. Persisted in `state.jsonl` like the triage result.

An `agent` key is refused here with `403 ROLE_NOT_ALLOWED`: only a person can decide.

## Voiding a bad agent result: `PUT /claims/{claim_id}/triage-result/void`

The rollback for a wrong recommendation. A person withdraws the agent's latest result, the claim is "not triaged" again, and the agent may write a fresh result.

Body `{"result_id": "TR-...", "reason": "1 to 500 characters"}`, no other fields. Response `{claim_id, result_id, voided_by, voided_at, reason, replayed, claim_version}`.

- `voided_by` is the authenticated seat, never the body. Only `adjuster` (for their own claims) and `lead` may void. An `agent` or `observer` key is `403 ROLE_NOT_ALLOWED`; another adjuster's claim is `403`.
- **Nothing is deleted.** The result and the void both stay in `state.jsonl`. `GET triage-result` then answers `404` with a `voided` object (`result_id`, `voided_by`, `reason`, `at`) so the caller can tell a withdrawn result from none at all.
- The caller names the result it reviewed. If a newer result exists, `409 RESULT_NOT_LATEST`; no active result, `404 NO_RESULT_TO_VOID`.
- A claim a person has already decided is never touched: `409 HUMAN_DECISION_PRESENT`. The recommendation a decision was made on stays on the record.
- `labs/void_result.py` also writes one agent-audit record (`operation: void_triage_result`, no reason text) so the claim drill-down dashboard can show the void. The API audit log stays the authoritative record.
- The same void again is a replay (`replayed: true`, nothing written).
- It bumps the claim `version`, so an agent holding the old version is refused with `409 STALE_VERSION` until it reads the claim again.
- It retires the voided result's idempotency key. Re-running the agent on unchanged facts therefore writes a new result instead of replaying the voided one. The cost: a client that lost the response to its *original* write and retries it after the void also gets a new result.
- Audit: action `triage_result.void.write`, resource `claim:<id>`. Metrics: `claimsense_api_triage_voids_total{outcome}` and `claimsense_api_voided_results`.

The MCP server has no void tool, for the same reason it has no decision tool: withdrawing a recommendation is a person's act. Use `python labs/void_result.py` (below) or the API directly.

## The write: `PUT /claims/{claim_id}/triage-result`

Records the agent's recommendation. It never releases a payment. Full contract: [04-integration-contracts.md](../claimsense-engagement/milestone/04-integration-contracts.md).

Headers: `Idempotency-Key: <string>` and `If-Match: <claim.version>`. Body: the fields of `TriageResultInput` (all required, no extras). Response: `{claim_id, result_id, recorded_at, replayed, claim_version}`.

- Same key and same body: the original response again with `replayed: true`, nothing written. Checked before the version.
- Same key, different body: `409 IDEMPOTENCY_KEY_REUSED`.
- `If-Match` older than the claim: `409 STALE_VERSION`. A human decision already on the claim: `409 HUMAN_DECISION_PRESENT`.
- An auto-approved result without a citation to the claim's own policy: `422 INVALID_BODY`.
- Scope applies as for reads: another adjuster's claim is `403`.

State (claim versions, results, idempotency keys, human decisions) is appended to `platform/api/state.jsonl` and replayed on start, so a restart keeps replays working. Keys expire after 24 hours.

Run it with `claimsense-agent run --claim CLM-2024-1800 --api --write`; run it twice to see `recorded` then `replayed`.

## Status codes

| Code | Meaning |
|---|---|
| 200 | ok |
| 401 | missing or unknown key |
| 403 | the claim or policy exists but is not yours, or the key's role may not do this (`ROLE_NOT_ALLOWED`) |
| 404 | does not exist |
| 405 | method not supported on that path |
| 409 | `STALE_VERSION`, `HUMAN_DECISION_PRESENT`, `IDEMPOTENCY_KEY_REUSED`, `DECISION_ALREADY_RECORDED` |
| 422 | invalid headers or body (`IDEMPOTENCY_KEY_REQUIRED`, `IF_MATCH_REQUIRED`, `INVALID_JSON`, `INVALID_BODY`) |
| 503 | `STORE_UNAVAILABLE`, retryable |

Errors are `{status, code, message, retryable}`.

A 403 versus 404 does reveal that a claim id exists. For a real deployment decide whether that is acceptable or whether to return 404 for both.

## Types

Booleans (`injuries_reported`, `police_report_filed`, `collision_coverage`, `comprehensive_coverage`) are JSON booleans, money and counts are integers, `fraud_risk_score` is a float, and a deductible of `N/A` is `null`.

## Audit log

Every call appends exactly one JSON line to `platform/api/audit.jsonl`, whether it was granted or refused, and whether or not it carried a valid key. That includes `401`s, `403`s, `404`s, `405`s, `HEAD` and `OPTIONS`, methods the server does not implement (`501`) and unexpected failures (`500`). The line is written before the response is sent, so no response exists without its audit line.

| Field | Meaning |
|---|---|
| `ts` | UTC time, to the millisecond |
| `request_id` | the id returned to the caller in the `X-Request-Id` response header, so a caller can quote it and find the exact line |
| `user` | who the key belongs to (`adjuster` is the same value, kept for older readers); `null` when there was no valid key |
| `role` | `adjuster`, `lead`, `agent`, `observer`, or `null` |
| `credential` | `valid`, `invalid` or `missing`. The key itself is never logged |
| `action` | what was attempted, e.g. `claim.read`, `claim.documents.read`, `claims.list`, `metrics.read`, `policy.read`, `triage_result.write`, `triage_result.void.write`, `decision.write`; `unrouted.<method>` for a route that does not exist |
| `resource` | what it was attempted on, e.g. `claim:CLM-2024-1800`, `policy:POL-TXA-88000`, `claims:*` |
| `method`, `path`, `status` | the request and the HTTP status |
| `decision` | `allow` below 400, `deny` otherwise |
| `reason` | why it was refused, e.g. `forbidden: claim is not assigned to you`, `ROLE_NOT_ALLOWED: ...`, `unauthorized`; `null` when allowed |
| `client` | the caller's address |

Authorisation is deterministic code in this server (`_principal`, `_can_see` and the role checks), run before any handler reads claim data and before any agent is involved. Every route except `GET /health` needs a valid key, for every method: a request with no key or a wrong key is `401` before the method or route is considered. `/health` returns only two counts and no claim data. Run `make rbac` for the short demo or `make two-user` for the full recorded two-user test (`evidence/11-two-user-access-test.txt`).
