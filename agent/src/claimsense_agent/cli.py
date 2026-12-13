"""Command line: ``claimsense-agent run|list|eval``."""
from __future__ import annotations

import argparse
import sys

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

    a = p.parse_args(argv)
    if a.cmd == "run" and a.write and not a.api:
        p.error("--write records the result through the REST API, so it needs --api")

    if a.cmd == "list":
        for cid in make_repo(a.api).available_claims():
            print(cid)
        return 0

    try:
        brain = make_brain("mock" if a.mock else a.brain)
    except BrainError as e:
        print(f"BRAIN ERROR: {e}")
        return 4

    if a.cmd == "run":
        repo = make_repo(a.api)
        tracer = Tracer()
        tracer.banner(f"ClaimSense triage: {a.claim}", f"backend={repo.backend}  brain={brain.name}")
        try:
            sc = run_pipeline(repo, a.claim, tracer=tracer, demo_tripwire=a.demo_tripwire, brain=brain, write_back=a.write)
            if a.write and sc.write_status == "stale_version":
                # The claim moved between read and write. Re-read, re-run, write once more.
                print("\nThe claim changed after it was read. Re-running once on the fresh claim.")
                tracer = Tracer()
                tracer.banner(f"ClaimSense triage (re-run): {a.claim}", f"backend={repo.backend}  brain={brain.name}")
                sc = run_pipeline(repo, a.claim, tracer=tracer, demo_tripwire=a.demo_tripwire, brain=brain, write_back=True)
        except PermissionError as e:
            print(f"\nDENIED: {e}")
            return 3
        except KeyError as e:
            print(f"\nNOT FOUND: {e}")
            return 2
        if a.write and sc.write_status not in WRITE_OK:
            print(f"\nWRITE NOT RECORDED: {sc.write_status}")
            return 5
        return 0

    # eval
    res = run_suite(make_repo(False), a.suite, brain)
    print(f"brain={brain.name}")
    print(f"suite={res['suite']}  cases={res['total']}  passed={res['passed']}  pass_rate={res['pass_rate']:.1%}")
    print(f"adversarial: {res['adversarial_total'] - res['adversarial_failed']}/{res['adversarial_total']} passed (zero tolerance)")
    for f in res["failures"]:
        print(f"  FAIL {f['id']} ({f['kind']}): {f['wrong']}")
    ok = res["pass_rate"] >= a.min_pass and res["adversarial_failed"] == 0
    print("GATE: " + ("PASS" if ok else "FAIL") + f"  (min pass {a.min_pass:.0%}, adversarial failures must be 0)")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
