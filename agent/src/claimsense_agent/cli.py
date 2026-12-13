"""Command line: ``claimsense-agent run|list|eval|audit``. Every run, list and eval is written to the audit log."""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import audit
from .brain import BrainError, make_brain
from .data import make_repo
from .golden import run_suite
from .pipeline import WRITE_OK, run_pipeline
from .trace import Tracer


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    p = argparse.ArgumentParser(prog="claimsense-agent", description="ClaimSense claims triage agent")
    sub = p.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="triage one claim")
    run.add_argument("--claim", required=True, help="claim id, e.g. CLM-2024-1800")
    run.add_argument("--brain", choices=["mock", "bedrock", "openai", "litellm"], help="mock (default, offline), bedrock (needs boto3, AWS credentials and CLAIMSENSE_BEDROCK_MODEL), openai (needs the Agents SDK, OPENAI_API_KEY and CLAIMSENSE_OPENAI_MODEL) or litellm (needs litellm and CLAIMSENSE_LITELLM_MODEL, plus that provider's key or a LiteLLM proxy)")
    run.add_argument("--mock", action="store_true", help="alias for --brain mock")
    run.add_argument("--api", action="store_true", help="read through the REST API (CLAIMSENSE_BASE_URL / CLAIMSENSE_API_KEY)")
    run.add_argument("--demo-tripwire", action="store_true", help="simulate an uncited payment statement")
    run.add_argument("--write", action="store_true", help="record the recommendation on the claim, idempotently (needs --api)")

    ls = sub.add_parser("list", help="list claim ids")
    ls.add_argument("--api", action="store_true")

    ev = sub.add_parser("eval", help="run the golden eval gate")
    ev.add_argument("--suite", choices=["smoke", "golden"], default="golden")
    ev.add_argument("--min-pass", type=float, default=0.9)
    ev.add_argument("--brain", choices=["mock", "bedrock", "openai", "litellm"])
    ev.add_argument("--mock", action="store_true", help="alias for --brain mock")

    au = sub.add_parser("audit", help="inspect the audit log (verify the hash chain, summarize, show the latest records)")
    au.add_argument("action", choices=["verify", "summary", "tail"])
    au.add_argument("--file", help="audit log path (default: CLAIMSENSE_AUDIT_LOG or audit/agent-audit.jsonl)")
    au.add_argument("-n", type=int, default=10, help="records to show for tail")

    a = p.parse_args(argv)
    if a.cmd == "run" and a.write and not a.api:
        p.error("--write records the result through the REST API, so it needs --api")

    if a.cmd == "audit":
        return _audit_command(a)

    log = audit.AuditLog()
    t0 = time.perf_counter()

    def ms() -> float:
        return round((time.perf_counter() - t0) * 1000, 1)

    def record(rc: int, **event) -> int:
        """Write the audit record. If it cannot be written the operation is reported as failed (exit 6)."""
        try:
            log.record({"source": "cli", "duration_ms": ms(), **event})
        except audit.AuditError as e:
            print(f"\nAUDIT ERROR: {e}\nThe operation ran but could not be logged. Fix the audit log location (CLAIMSENSE_AUDIT_LOG).")
            return 6
        return rc

    if a.cmd == "list":
        repo = make_repo(a.api)
        try:
            ids = repo.available_claims()
        except PermissionError as e:
            print(f"DENIED: {e}")
            return record(3, event="operation", operation="list_claims", status="denied", error=str(e)[:200], backend=repo.backend, actor=audit.actor("cli", repo=repo))
        for cid in ids:
            print(cid)
        return record(0, event="operation", operation="list_claims", status="ok", backend=repo.backend, result={"count": len(ids)}, actor=audit.actor("cli", repo=repo))

    op = "record_triage_result" if a.cmd == "run" and a.write else "triage_claim" if a.cmd == "run" else "run_golden_eval"
    try:
        brain = make_brain("mock" if a.mock else a.brain)
    except BrainError as e:
        print(f"BRAIN ERROR: {e}")
        repo = make_repo(a.api) if a.cmd == "run" else None
        return record(4, event="operation", operation=op, status="error", error=f"BRAIN ERROR: {e}"[:300],
                      args=audit.sanitize_args(vars(a)), actor=audit.actor("cli", repo=repo))

    if a.cmd == "run":
        repo = make_repo(a.api)
        who = audit.actor("cli", repo=repo)
        base = {"operation": op, "args": audit.sanitize_args(vars(a)), "claim_id": a.claim, "backend": repo.backend, "brain": brain.name, "actor": who}
        if a.write:
            # Log the intent first: if the log cannot be written, nothing is recorded on the claim.
            try:
                log.record({"event": "triage_intent", "source": "cli", "status": "started", **base})
            except audit.AuditError as e:
                print(f"AUDIT ERROR: {e}\nNothing was recorded on the claim.")
                return 6
        tracer = Tracer()
        tracer.banner(f"ClaimSense triage: {a.claim}", f"backend={repo.backend}  brain={brain.name}")
        status, error, rc, sc, rerun = "ok", None, 0, None, False
        try:
            sc = run_pipeline(repo, a.claim, tracer=tracer, demo_tripwire=a.demo_tripwire, brain=brain, write_back=a.write)
            if a.write and sc.write_status == "stale_version":
                # The claim moved between read and write. Re-read, re-run, write once more.
                print("\nThe claim changed after it was read. Re-running once on the fresh claim.")
                tracer = Tracer()
                tracer.banner(f"ClaimSense triage (re-run): {a.claim}", f"backend={repo.backend}  brain={brain.name}")
                sc = run_pipeline(repo, a.claim, tracer=tracer, demo_tripwire=a.demo_tripwire, brain=brain, write_back=True)
                rerun = True
        except PermissionError as e:
            print(f"\nDENIED: {e}")
            status, error, rc = "denied", str(e)[:200], 3
        except KeyError as e:
            print(f"\nNOT FOUND: {e}")
            status, error, rc = "not_found", str(e)[:200], 2
        if sc is not None and a.write and sc.write_status not in audit_write_ok():
            print(f"\nWRITE NOT RECORDED: {sc.write_status}")
            status, error, rc = "write_failed", f"write status {sc.write_status}", 5
        extra = {}
        if sc is not None:
            extra = {"result": audit.triage_result(sc), "trace_id": tracer.trace_id, "steps": tracer.spans, "rerun": rerun}
        return record(rc, event="triage", status=status, error=error, tokens=audit.tokens_of(brain), **base, **extra)

    # eval
    res = run_suite(make_repo(False), a.suite, brain)
    print(f"brain={brain.name}")
    print(f"suite={res['suite']}  cases={res['total']}  passed={res['passed']}  pass_rate={res['pass_rate']:.1%}")
    print(f"adversarial: {res['adversarial_total'] - res['adversarial_failed']}/{res['adversarial_total']} passed (zero tolerance)")
    for f in res["failures"]:
        print(f"  FAIL {f['id']} ({f['kind']}): {f['wrong']}")
    ok = res["pass_rate"] >= a.min_pass and res["adversarial_failed"] == 0
    print("GATE: " + ("PASS" if ok else "FAIL") + f"  (min pass {a.min_pass:.0%}, adversarial failures must be 0)")
    result = {"suite": res["suite"], "cases": res["total"], "passed": res["passed"], "pass_rate": round(res["pass_rate"], 4),
              "adversarial_failed": res["adversarial_failed"], "gate": "PASS" if ok else "FAIL", "failed_cases": [f["id"] for f in res["failures"]]}
    return record(0 if ok else 1, event="eval", operation=op, status="ok", backend="csv", brain=brain.name, args=audit.sanitize_args(vars(a)),
                  result=result, tokens=audit.tokens_of(brain), actor=audit.actor("cli"))


def audit_write_ok():
    return WRITE_OK


def _audit_command(a) -> int:
    path = a.file or None
    if a.action == "verify":
        r = audit.verify(path)
        where = path or audit.default_path()
        if r["ok"]:
            print(f"AUDIT OK: {r['entries']} records, {r['reason']} ({where})")
            return 0
        print(f"AUDIT FAILED at line {r['bad_line']}: {r['reason']} ({where})")
        return 1
    if a.action == "summary":
        print(json.dumps(audit.summary(path), indent=2))
        return 0
    for rec in audit.read(path)[-max(a.n, 1):]:
        r = rec.get("result") or {}
        t = rec.get("tokens") or {}
        who = (rec.get("actor") or {}).get("os_user", "?")
        print(f"{rec['seq']:>5} {rec['ts']} {rec.get('operation', rec.get('event')):<22} {rec.get('status', ''):<10} "
              f"{rec.get('claim_id') or '-':<14} {r.get('queue') or r.get('gate') or '-':<16} tokens={t.get('total_tokens', 0)} by {who}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
