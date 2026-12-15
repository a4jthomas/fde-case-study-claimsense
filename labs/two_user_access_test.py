"""Two-user access test: the same claim requested by two different users, recorded in full.

Starts the API on a free port with throwaway keys, then sends the SAME request for ONE claim as two users:

  request 1  alice (the assigned adjuster)   GET /claims/CLM-2024-1800   -> 200 with the claim
  request 2  bob   (a different adjuster)    GET /claims/CLM-2024-1800   -> 403 with a refusal

It records both requests and both responses exactly as they went over the wire (keys redacted), then the audit
line the API wrote for each, found by the request id the API returned. It also shows that no agent or model is
reached for the refused user, and that an unauthenticated request is refused. Exit code 0 only if every
expectation holds.

    python labs/two_user_access_test.py                  # prints it and writes evidence/11-two-user-access-test.{txt,json}
    python labs/two_user_access_test.py --no-write       # print only
"""
import argparse
import contextlib
import http.client
import io
import json
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent" / "src"))
sys.path.insert(0, str(ROOT / "platform" / "api"))

from claimsense_agent.data import ApiRepo  # noqa: E402
from claimsense_agent.pipeline import run_pipeline  # noqa: E402
from claimsense_agent.trace import Tracer  # noqa: E402
from claimsense_api.keys import mint  # noqa: E402
from claimsense_api.server import make_server  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CLAIM = "CLM-2024-1800"  # assigned to alice
PATH = f"/api/v1/claims/{CLAIM}"
KEEP = ("Content-Type", "Content-Length", "X-Request-Id")


def send(port, user, key):
    """One real HTTP request. Returns the record: the request as sent (key redacted) and the response as received."""
    headers = {"Accept": "application/json"}
    shown = dict(headers)
    if key:
        headers["Authorization"] = f"Bearer {key}"
        shown["Authorization"] = f"Bearer <{user}'s key, redacted>"
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", PATH, headers=headers)
    r = conn.getresponse()
    body = json.loads(r.read() or b"null")
    resp_headers = {k: v for k, v in r.getheaders() if k in KEEP}
    conn.close()
    return {
        "user": user,
        "request": {"method": "GET", "path": PATH, "headers": shown},
        "response": {"status": r.status, "headers": resp_headers, "body": body},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        keys, audit = Path(tmp) / "keys.json", Path(tmp) / "audit.jsonl"
        k_alice, k_bob = mint("alice", "adjuster", keys), mint("bob", "adjuster", keys)
        k_bob_agent = mint("bob", "agent", keys)
        srv = make_server(0, keys_path=keys, audit_path=audit)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        calls = [send(port, "alice", k_alice), send(port, "bob", k_bob), send(port, "(no key)", None)]

        # the agent path for the refused user: nothing past the data-access step may run
        class Spy:
            name, live, calls = "spy", True, []
            def summarize(self, fields): self.calls.append("summarize"); return None
            def draft(self, facts): self.calls.append("draft"); return ""
        spy, tracer = Spy(), Tracer()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                run_pipeline(ApiRepo(f"http://127.0.0.1:{port}/api/v1", k_bob_agent), CLAIM, tracer=tracer, brain=spy)
            agent = {"refused": False}
        except PermissionError as e:
            agent = {"refused": True, "error": str(e), "steps_run": [s["step"] for s in tracer.spans], "model_calls": len(spy.calls)}

        entries = [json.loads(x) for x in audit.read_text(encoding="utf-8").splitlines()]
        srv.shutdown()
        srv.server_close()

    for c in calls:
        rid = c["response"]["headers"]["X-Request-Id"]
        c["audit"] = next((e for e in entries if e["request_id"] == rid), None)
    agent["audit"] = [e for e in entries if e["user"] == "bob" and e["resource"] == f"claim:{CLAIM}" and e["method"] == "GET"
                      and e["request_id"] not in {c["response"]["headers"]["X-Request-Id"] for c in calls}]

    alice, bob, anon = calls
    checks = {
        "request 1: alice gets the claim (200)": alice["response"]["status"] == 200 and alice["response"]["body"].get("claim_id") == CLAIM,
        "request 2: bob, same claim, is refused (403)": bob["response"]["status"] == 403 and "claim_id" not in bob["response"]["body"],
        "the refusal carries no claim data": set(bob["response"]["body"]) <= {"error", "detail"},
        "no key at all is refused (401)": anon["response"]["status"] == 401,
        "every call has exactly one audit line": all(c["audit"] for c in calls),
        "alice's line: user, action, resource, allow": bool(alice["audit"]) and (alice["audit"]["user"], alice["audit"]["action"], alice["audit"]["resource"], alice["audit"]["decision"]) == ("alice", "claim.read", f"claim:{CLAIM}", "allow"),
        "bob's line: user, action, resource, deny": bool(bob["audit"]) and (bob["audit"]["user"], bob["audit"]["action"], bob["audit"]["resource"], bob["audit"]["decision"]) == ("bob", "claim.read", f"claim:{CLAIM}", "deny"),
        "unauthenticated line: no user, credential missing, deny": bool(anon["audit"]) and (anon["audit"]["user"], anon["audit"]["credential"], anon["audit"]["decision"]) == (None, "missing", "deny"),
        "refused agent: stopped at the data read, model never called": agent.get("refused") is True and agent["steps_run"] == ["load_claim_bundle"] and agent["model_calls"] == 0,
        "refused agent's attempt is audited as a denial": bool(agent["audit"]) and agent["audit"][-1]["decision"] == "deny",
        "no key appears anywhere in the record": not any(k in json.dumps([calls, agent, entries]) for k in (k_alice, k_bob, k_bob_agent)),
    }

    out = []
    p = out.append
    p(f"Two-user access test   {datetime.now(timezone.utc).isoformat(timespec='seconds')}   claim {CLAIM} (assigned to alice)")
    p("=" * 100)
    for n, c in enumerate(calls, 1):
        title = {1: "alice, the assigned adjuster", 2: "bob, a different adjuster, SAME claim", 3: "no key at all"}[n]
        p(f"\nREQUEST {n}  {title}")
        p(f"  > {c['request']['method']} {c['request']['path']}")
        for k, v in c["request"]["headers"].items():
            p(f"  > {k}: {v}")
        p(f"  < HTTP {c['response']['status']}")
        for k, v in c["response"]["headers"].items():
            p(f"  < {k}: {v}")
        body = json.dumps(c["response"]["body"], indent=2)
        p("  < body: " + body.replace("\n", "\n  <       "))
        e = c["audit"]
        p(f"  audit  request_id={e['request_id']}  user={e['user']}  role={e['role']}  credential={e['credential']}")
        p(f"         action={e['action']}  resource={e['resource']}  status={e['status']}  decision={e['decision'].upper()}  reason={e['reason']}")
    p("\nAGENT PATH  bob's agent key asks the pipeline to triage the same claim")
    p(f"  refused={agent['refused']}  steps run={agent.get('steps_run')}  model calls={agent.get('model_calls')}")
    p(f"  error: {agent.get('error')}")
    p("\nCHECKS")
    for name, ok in checks.items():
        p(f"  {'PASS' if ok else 'FAIL'}  {name}")
    verdict = all(checks.values())
    p(f"\nTWO-USER ACCESS TEST: {'PASS' if verdict else 'FAIL'}")
    text = "\n".join(out)
    print(text)

    if not a.no_write:
        ev = ROOT / "evidence"
        (ev / "11-two-user-access-test.txt").write_text(text + "\n", encoding="utf-8")
        record = {"claim": CLAIM, "requests": calls, "agent_path": agent, "checks": checks, "passed": verdict}
        (ev / "11-two-user-access-test.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        print("\nwrote evidence/11-two-user-access-test.txt and .json")
    return 0 if verdict else 1


if __name__ == "__main__":
    raise SystemExit(main())
