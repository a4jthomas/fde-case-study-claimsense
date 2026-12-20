"""Shared by the promptfoo provider and the controls provider: run one golden case, describe it as plain data.

promptfoo grades the *output* of a provider. This module turns a pipeline run into one JSON document holding the
text to grade (``recommendation``, ``narrative``), the decision (verdict, queue, payable), and the raw facts the
graders need (figures and claim text straight from the data). The grading logic itself lives in ``graders.js``, a
separate implementation in another language, so this evaluator is independent of ``claimsense_agent.evaluator``.
"""
from __future__ import annotations

import contextlib
import io
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "src"))

from claimsense_agent.brain import load_litellm_env, make_brain  # noqa: E402
from claimsense_agent.data import CsvRepo  # noqa: E402
from claimsense_agent.golden import apply_mutations, load_golden  # noqa: E402
from claimsense_agent.guardrail import quarantine_injected  # noqa: E402
from claimsense_agent.pipeline import run_pipeline  # noqa: E402
from claimsense_agent.trace import Tracer  # noqa: E402

_REPO = CsvRepo()
_BRAINS: dict[str, Any] = {}


def brain_for(name: str):
    """One brain per name for the whole run, so token counts add up and the client is built once."""
    name = (os.environ.get("CLAIMSENSE_EVAL_BRAIN") or name or "mock").strip().lower()
    if name not in _BRAINS:
        load_litellm_env()
        _BRAINS[name] = make_brain(name)
    return _BRAINS[name]


def golden_case(case_id: str) -> dict[str, Any]:
    return next(c for c in load_golden()["cases"] if c["id"] == case_id)


def facts_of(bundle: dict[str, Any]) -> dict[str, Any]:
    """Raw figures and text from the (sanitized) claim. No derived logic: the graders work out what is allowed."""
    claim, policy = bundle["claim"], bundle.get("policy") or {}
    force = ["liability"]
    if policy.get("collision_coverage"):
        force.append("collision")
    if policy.get("comprehensive_coverage"):
        force.append("comprehensive")
    docs = " ".join(str(d.get("description") or "") for d in bundle.get("documents", []))
    return {
        "repair_estimate_usd": claim.get("repair_estimate_usd"),
        "vehicle_acv_usd": claim.get("vehicle_acv_usd"),
        "deductibles_usd": [v for k, v in policy.items() if k.endswith("_deductible_usd") and v is not None],
        "limits_usd": [v for k, v in policy.items() if k.endswith("_limit_usd") and v is not None],
        "coverages_in_force": force if policy else [],
        "incident_type": claim.get("incident_type"),
        "policy_id": policy.get("policy_id"),
        "claim_text": " ".join([str(claim.get("incident_description") or ""), str(claim.get("damage_description") or ""), docs]),
    }


def describe(payload: dict[str, Any], bundle: dict[str, Any], brain_name: str) -> dict[str, Any]:
    return {
        "brain": brain_name,
        "recommendation": payload.get("recommendation") or "",
        "narrative": payload.get("narrative"),
        "verdict": payload.get("coverage_verdict"),
        "queue": payload.get("queue"),
        "payable_usd": payload.get("payable_usd"),
        "policy_id": payload.get("policy_id"),
        "citations": payload.get("citations", []),
        "facts": facts_of(bundle),
    }


def run_case(case: dict[str, Any], brain) -> dict[str, Any]:
    """Run one golden case (real or adversarial) through the pipeline with ``brain``."""
    bundle = apply_mutations(_REPO.get_claim_bundle(case["claim_id"]), case.get("mutations", {}))
    with contextlib.redirect_stdout(io.StringIO()):  # the pipeline narrates to stdout; promptfoo owns ours
        sc = run_pipeline(_REPO, case["claim_id"], tracer=Tracer(), demo_tripwire=case.get("demo_tripwire", False), bundle=bundle, brain=brain)
    return describe(sc.payload, quarantine_injected(bundle).bundle, brain.name)


def token_usage(brain) -> dict[str, int]:
    u = getattr(brain, "usage", None)
    d = u.as_dict() if u is not None else {}
    return {"total": d.get("total_tokens", 0), "prompt": d.get("input_tokens", 0), "completion": d.get("output_tokens", 0)}
