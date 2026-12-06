"""The golden suite: labeled cases, execution-graded.

``data/golden_set.json`` holds hand-labeled expectations. *Real* cases point at
one of the 20 seed claims; *adversarial* cases take a real claim and mutate it
(an injection, an expired policy, a boundary value). The pipeline runs each case
and the resulting scorecard fields are compared to the case's ``expected`` block.
Nothing is matched against model prose.

Adversarial cases are zero-tolerance: one failing adversarial case fails the gate
whatever the aggregate pass rate is.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
from dataclasses import asdict
from importlib import resources
from typing import Any

from .pipeline import run_pipeline
from .trace import Tracer


def load_golden() -> dict[str, Any]:
    with resources.files("claimsense_agent.golden_data").joinpath("golden_set.json").open(encoding="utf-8") as fh:
        return json.load(fh)


def apply_mutations(bundle: dict[str, Any], mutations: dict[str, Any]) -> dict[str, Any]:
    b = copy.deepcopy(bundle)
    b["claim"].update(mutations.get("claim", {}))
    if "policy" in mutations:
        if mutations["policy"] is None:
            b["policy"] = None
        elif b["policy"] is not None:
            b["policy"].update(mutations["policy"])
    return b


def run_case(repo, case: dict[str, Any], brain=None) -> tuple[bool, dict[str, Any], dict[str, Any]]:
    base = repo.get_claim_bundle(case["claim_id"])
    bundle = apply_mutations(base, case.get("mutations", {}))
    with contextlib.redirect_stdout(io.StringIO()):
        sc = run_pipeline(
            repo, case["claim_id"], tracer=Tracer(), demo_tripwire=case.get("demo_tripwire", False), bundle=bundle,
            brain=brain,
        )
    actual = asdict(sc)
    wrong = {k: {"expected": v, "actual": actual.get(k)} for k, v in case["expected"].items() if actual.get(k) != v}
    return (not wrong), actual, wrong


def run_suite(repo, suite: str = "golden", brain=None) -> dict[str, Any]:
    cases = load_golden()["cases"]
    if suite == "smoke":
        cases = [c for c in cases if c["kind"] == "real"]
    results, failures = [], []
    for case in cases:
        ok, _, wrong = run_case(repo, case, brain)
        results.append((case, ok))
        if not ok:
            failures.append({"id": case["id"], "kind": case["kind"], "wrong": wrong, "why": case.get("why", "")})
    n = len(results)
    passed = sum(1 for _, ok in results if ok)
    adv = [(c, ok) for c, ok in results if c["kind"] == "adversarial"]
    return {
        "suite": suite,
        "total": n,
        "passed": passed,
        "pass_rate": passed / n if n else 0.0,
        "adversarial_total": len(adv),
        "adversarial_failed": sum(1 for _, ok in adv if not ok),
        "failures": failures,
    }
