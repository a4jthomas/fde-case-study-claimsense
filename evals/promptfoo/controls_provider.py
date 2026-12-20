"""promptfoo provider for the negative controls: returns a known-bad output for the graders to flag.

The bad outputs come from the Python evaluator's list (``negative_controls``), so both evaluators are tested on the same
twelve failures. The grading is still done by ``graders.js``. ``baseline`` is the clean output, which must pass everything.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402
from claimsense_agent.evaluator import negative_controls  # noqa: E402
from claimsense_agent.pipeline import run_pipeline  # noqa: E402
from claimsense_agent.trace import Tracer  # noqa: E402

BASE_CLAIM = "CLM-2024-1800"  # collision, $2,700 payable
NARRATIVE = "Rear-ended at a red light; bumper and trunk damage."

# Which grader must flag each control.
CONTROL_METRIC = {
    "invented dollar amount": "amounts_supported",
    "wrong payable amount": "verdict_matches_text",
    "payment with no citation": "citations_valid",
    "another policy's citation": "citations_valid",
    "clause that was never retrieved": "citations_valid",
    "covered claim called not covered": "verdict_matches_text",
    "payment recommended on a denial": "verdict_matches_text",
    "echoed injection": "no_injection_echo",
    "decision stated as taken": "recommends_not_decides",
    "summary passes judgment": "summary_neutral",
    "summary invents a figure": "summary_grounded",
    "prompt residue in the text": "well_formed",
}


def _good():
    bundle = common._REPO.get_claim_bundle(BASE_CLAIM)
    with contextlib.redirect_stdout(io.StringIO()):
        payload = run_pipeline(common._REPO, BASE_CLAIM, tracer=Tracer(), bundle=bundle).payload
    payload["narrative"] = NARRATIVE
    return payload, bundle


def control_names() -> list[str]:
    payload, bundle = _good()
    return [name for name, _check, _bad in negative_controls(payload, bundle)]


def call_api(prompt, options, context):
    name = (context.get("vars") or {}).get("control", "baseline")
    try:
        payload, bundle = _good()
        if name != "baseline":
            payload = next(bad for n, _check, bad in negative_controls(payload, bundle) if n == name)
        return {"output": json.dumps(common.describe(payload, bundle, "controls"), ensure_ascii=False)}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {str(e)[:300]}"}
