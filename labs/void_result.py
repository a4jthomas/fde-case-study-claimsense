"""Void a bad agent triage result: the rollback for a wrong recommendation (standard library only).

A person withdraws the agent's latest result on a claim. Nothing is deleted: the result and the void both stay on
record, the claim goes back to "not triaged", and the agent may write a fresh result. Only an adjuster (on their own
claim) or a lead may do this; an agent key is refused.

    $env:CLAIMSENSE_API_KEY = "<an adjuster or lead key>"
    python labs/void_result.py --claim CLM-2024-1800 --reason "payable amount is wrong"          # shows what it would void
    python labs/void_result.py --claim CLM-2024-1800 --reason "payable amount is wrong" --yes    # does it

Settings: CLAIMSENSE_API_KEY (required) and CLAIMSENSE_BASE_URL (default http://localhost:3200/api/v1).
The key is read from the environment, never from an argument, so it does not end up in your shell history.
Each void (and each refusal) also leaves one record in the agent audit log (audit/agent-audit.jsonl), so the claim
drill-down dashboard can show the claim as rolled back. The record holds who, which claim and result, and the outcome: not
the reason text. The API's own audit log is the authoritative record; a void made some other way (curl) is in that log but
will not show as rolled back on the dashboard.

Exit code: 0 done (or shown), 1 refused or failed, 2 setup problem.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent" / "src"))


def call(method: str, url: str, key: str, body: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode("utf-8"))
    req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except ValueError:
            return e.code, {"error": e.reason}
    except urllib.error.URLError as e:
        raise SystemExit(f"cannot reach the API at {url}: {e.reason}") from e


def audit_void(claim: str, result_id: str, key: str, base: str, status: str, replayed: bool = False, code: str = "") -> None:
    """One agent-audit record for the void. Failing to write it never undoes or blocks the void: the API's log is authoritative."""
    try:
        from claimsense_agent import audit
        who = audit.actor("cli")
        code_me, me = call("GET", f"{base}/me", key)
        if code_me == 200:
            who["api_principal"] = {"adjuster": me.get("adjuster"), "role": me.get("role")}
        audit.AuditLog().record({
            "event": "void", "source": "cli", "status": status, "error": code or None, "operation": "void_triage_result",
            "args": {}, "claim_id": claim, "result_id": result_id, "backend": "api", "brain": None, "actor": who,
            "result": {"claim_id": claim, "result_id": result_id, "replayed": replayed},
            "tokens": audit.tokens_of(None),
        })
    except Exception as e:  # noqa: BLE001
        print(f"warning: the agent audit record was not written ({type(e).__name__}); the API's own audit log still has the void", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Void the agent's latest triage result on a claim.")
    ap.add_argument("--claim", required=True, help="claim id, e.g. CLM-2024-1800")
    ap.add_argument("--reason", required=True, help="why it is being voided (1 to 500 characters)")
    ap.add_argument("--result-id", help="the result to void; default is the claim's current result")
    ap.add_argument("--yes", action="store_true", help="actually void it (without this the script only shows what it would do)")
    a = ap.parse_args(argv)

    key = os.environ.get("CLAIMSENSE_API_KEY", "").strip()
    if not key:
        print("set CLAIMSENSE_API_KEY to an adjuster or lead key first", file=sys.stderr)
        return 2
    base = os.environ.get("CLAIMSENSE_BASE_URL", "http://localhost:3200/api/v1").rstrip("/")
    claim = a.claim.strip()

    status, cur = call("GET", f"{base}/claims/{claim}/triage-result", key)
    if status != 200:
        print(f"nothing to void on {claim}: {status} {cur.get('error') or cur.get('code') or cur}", file=sys.stderr)
        return 1
    rid = a.result_id or cur["result_id"]
    print(f"{claim}: current result {cur['result_id']} (queue {cur.get('queue')}, verdict {cur.get('coverage_verdict')}, "
          f"payable {cur.get('payable_usd')}, recorded {cur.get('recorded_at')})")
    if not a.yes:
        print(f"would void {rid} with the reason {a.reason!r}. Run again with --yes to do it.")
        return 0

    status, out = call("PUT", f"{base}/claims/{claim}/triage-result/void", key, {"result_id": rid, "reason": a.reason})
    if status != 200:
        print(f"refused: {status} {out.get('code') or ''} {out.get('message') or out.get('error') or out}", file=sys.stderr)
        audit_void(claim, rid, key, base, "denied" if status in (401, 403) else "refused", code=str(out.get("code") or status))
        return 1
    audit_void(claim, rid, key, base, "ok", replayed=bool(out["replayed"]))
    print(f"{'already voided' if out['replayed'] else 'voided'} {out['result_id']} by {out['voided_by']} at {out['voided_at']}; "
          f"claim is now version {out['claim_version']} and not triaged. Re-run the agent to write a fresh result.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
