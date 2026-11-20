# API reference

Read-only REST API, standard library only. Base URL `http://localhost:3200/api/v1` (`make api`).

## Auth

`Authorization: Bearer <key>` or `X-API-Key: <key>`. Mint keys with `make keys`. Only sha256 hashes are stored (`platform/api/keys.json`, git-ignored).

A key is an adjuster seat with a role:

| Role | Sees |
|---|---|
| `adjuster` | only claims where `assigned_adjuster` is them, plus the documents and policies of those claims |
| `lead` | everything |

Scope is enforced in the API, not by the model.

## Endpoints

| Method and path | Auth | Returns |
|---|---|---|
| `GET /health` | none | `{status, claims, policies}` |
| `GET /me` | yes | `{adjuster, role}` |
| `GET /claims[?status=&adjuster=]` | yes | `{claims[], count}`, scoped to the caller |
| `GET /claims/{claim_id}` | yes | one claim |
| `GET /claims/{claim_id}/documents` | yes | `{documents[]}` |
| `GET /policies/{policy_id}` | yes | one policy, if a claim of yours references it |

Any non-GET method returns 405.

## Status codes

| Code | Meaning |
|---|---|
| 200 | ok |
| 401 | missing or unknown key |
| 403 | the claim or policy exists but is not yours |
| 404 | does not exist |
| 405 | write attempted |

A 403 versus 404 does reveal that a claim id exists. For a real deployment decide whether that is acceptable or whether to return 404 for both.

## Types

Booleans (`injuries_reported`, `police_report_filed`, `collision_coverage`, `comprehensive_coverage`) are JSON booleans, money and counts are integers, `fraud_risk_score` is a float, and a deductible of `N/A` is `null`.

## Audit log

Every request appends one JSON line to `platform/api/audit.jsonl`: `ts, adjuster, method, path, status, decision` (`allow` below 400, `deny` otherwise). Run `make rbac` to see it.
