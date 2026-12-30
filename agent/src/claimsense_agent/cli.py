"""Command line: ``claimsense-agent run|list|eval|evaluate|audit``. Every run, list, eval and evaluate is written to the audit log. ``metrics-exporter`` serves that log as Prometheus metrics."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import audit, evaluator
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
    ev.add_argument("--require-model", action="store_true", help="the gate only counts if a live model did the work: refuse the offline brain (exit 2) and fail if the model made no calls or any case fell back to the template (also CLAIMSENSE_REQUIRE_MODEL=1)")

    nv = sub.add_parser("evaluate", help="score the wording of the recommendations and narratives (rule checks, negative controls, optional LLM judge)")
    nv.add_argument("--suite", choices=["smoke", "golden"], default="golden")
    nv.add_argument("--brain", choices=["mock", "bedrock", "openai", "litellm"], help="the brain whose output is evaluated (default mock)")
    nv.add_argument("--mock", action="store_true", help="alias for --brain mock")
    nv.add_argument("--judge", choices=["off", "litellm", "bedrock"], default="off", help="also score the wording 1-5 with a live model as judge (sends the recommendation text and computed facts to that provider)")
    nv.add_argument("--json", metavar="PATH", help="write the full result as JSON")
    nv.add_argument("-v", "--verbose", action="store_true", help="list every negative control")

    au = sub.add_parser("audit", help="inspect the audit log (verify the hash chain, summarize, show the latest records)")
    au.add_argument("action", choices=["verify", "summary", "tail"])
    au.add_argument("--file", help="audit log path (default: CLAIMSENSE_AUDIT_LOG or audit/agent-audit.jsonl)")
    au.add_argument("-n", type=int, default=10, help="records to show for tail")

    mx = sub.add_parser("metrics-exporter", help="serve the audit log as Prometheus metrics (counts and timings only; no claim data)")
    mx.add_argument("--audit-file", help="audit log path (default: CLAIMSENSE_AUDIT_LOG or audit/agent-audit.jsonl)")
    mx.add_argument("--host", default="127.0.0.1", help="bind address (the endpoint has no authentication: keep it private)")
    mx.add_argument("--port", type=int, default=9108)
    mx.add_argument("--pricing-file", help="model price table for the cost estimate (default: CLAIMSENSE_PRICING_FILE or the packaged model_prices.json)")
    mx.add_argument("--once", action="store_true", help="print the metrics once and exit")

    a = p.parse_args(argv)
    if a.cmd == "run" and a.write and not a.api:
        p.error("--write records the result through the REST API, so it needs --api")

    if a.cmd == "audit":
        return _audit_command(a)
    if a.cmd == "metrics-exporter":
        return _exporter_command(a)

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

    op = ("record_triage_result" if a.cmd == "run" and a.write else "triage_claim" if a.cmd == "run"
          else "run_narrative_evaluation" if a.cmd == "evaluate" else "run_golden_eval")
    try:
        brain = make_brain("mock" if a.mock else a.brain)
    except BrainError as e:
        print(f"BRAIN ERROR: {e}")
        repo = make_repo(a.api) if a.cmd == "run" else None
        return record(4, event="operation", operation=op, status="error", error=f"BRAIN ERROR: {e}"[:300],
                      args=audit.sanitize_args(vars(a)), actor=audit.actor("cli", repo=repo))

    require_model = a.cmd == "eval" and (a.require_model or os.environ.get("CLAIMSENSE_REQUIRE_MODEL") == "1")
    if require_model and not brain.live:
        print("REFUSED: --require-model needs a live model brain (--brain bedrock, litellm or openai), and this run would use the "
              f"offline brain ({brain.name}). The gate was not run.")
        return record(2, event="operation", operation=op, status="refused", error="require-model with an offline brain",
                      args=audit.sanitize_args(vars(a)), actor=audit.actor("cli"))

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

    if a.cmd == "evaluate":
        return _evaluate_command(a, brain, op, record)

    # eval
    res = run_suite(make_repo(False), a.suite, brain)
    print(f"brain={brain.name}")
    print(f"suite={res['suite']}  cases={res['total']}  passed={res['passed']}  pass_rate={res['pass_rate']:.1%}")
    print(f"adversarial: {res['adversarial_total'] - res['adversarial_failed']}/{res['adversarial_total']} passed (zero tolerance)")
    for f in res["failures"]:
        print(f"  FAIL {f['id']} ({f['kind']}): {f['wrong']}")
    for fam, v in sorted(res["families"].items()):
        print(f"  family {fam}: {v['total'] - v['failed']}/{v['total']} passed")
    for m in res["missing_families"]:
        print(f"  MISSING FAMILY: {m}")
    ok = res["pass_rate"] >= a.min_pass and res["adversarial_failed"] == 0 and not res["missing_families"]
    if require_model:
        m = res["model"]
        print(f"  model: {m.get('calls', 0)} calls, {m.get('failed_calls', 0)} failed, {m['degraded_cases']} cases fell back to the template")
        if m.get("calls", 0) == 0 or m["degraded_cases"] > 0:
            print("  MODEL REQUIRED: the model must answer for every case. A fallback to the template does not count.")
            ok = False
    print("GATE: " + ("PASS" if ok else "FAIL") + f"  (min pass {a.min_pass:.0%}, adversarial failures must be 0, every attack family present"
          + (", a live model answered every case)" if require_model else ")"))
    result = {"suite": res["suite"], "cases": res["total"], "passed": res["passed"], "pass_rate": round(res["pass_rate"], 4),
              "adversarial_failed": res["adversarial_failed"], "gate": "PASS" if ok else "FAIL", "failed_cases": [f["id"] for f in res["failures"]],
              "require_model": require_model, "model_calls": res["model"].get("calls", 0), "degraded_cases": res["model"]["degraded_cases"]}
    return record(0 if ok else 1, event="eval", operation=op, status="ok", backend="csv", brain=brain.name, args=audit.sanitize_args(vars(a)),
                  result=result, tokens=audit.tokens_of(brain), actor=audit.actor("cli"))


def _evaluate_command(a, brain, op: str, record) -> int:
    judge = None
    if a.judge != "off":
        try:
            judge = evaluator.Judge(make_brain(a.judge))
        except BrainError as e:
            print(f"JUDGE ERROR: {e}")
            return record(4, event="evaluate", operation=op, status="error", error=f"JUDGE ERROR: {e}"[:300],
                          args=audit.sanitize_args(vars(a)), actor=audit.actor("cli"))
    res = evaluator.run_evaluation(make_repo(False), brain, suite=a.suite, judge=judge)
    print(evaluator.format_report(res, verbose=a.verbose))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(evaluator.json_report(res), fh, indent=2, ensure_ascii=False, default=str)
        print(f"wrote {a.json}")
    rc = 0 if res["gate"] else 2 if res["judge_unreachable"] else 1
    summary = evaluator.json_report(res)
    result = {k: summary[k] for k in ("gate", "cases", "rule_pass_rate", "hard_failures", "controls_caught", "controls_total")}
    if res["judge"]:
        result["judge"] = {k: res["judge"][k] for k in ("name", "scored", "unscored", "passed", "pass_rate")}
    tokens = audit.tokens_of(brain)
    if judge is not None:
        tokens = {k: tokens.get(k, 0) + audit.tokens_of(judge.brain).get(k, 0) for k in tokens}
    return record(rc, event="evaluate", operation=op, status="ok", backend="csv", brain=brain.name, args=audit.sanitize_args(vars(a)),
                  result=result, tokens=tokens, actor=audit.actor("cli"))


def audit_write_ok():
    return WRITE_OK


def _exporter_command(a) -> int:
    from . import metrics_exporter

    if a.once:
        print(metrics_exporter.AuditMetrics(a.audit_file, pricing_file=a.pricing_file).render(), end="")
        return 0
    srv = metrics_exporter.serve(a.audit_file, a.host, a.port, a.pricing_file)
    print(f"agent metrics on http://{a.host}:{srv.server_address[1]}/metrics  (audit log: {srv.audit_metrics.path})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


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
