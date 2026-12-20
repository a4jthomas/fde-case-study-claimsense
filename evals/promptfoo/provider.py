"""promptfoo provider: run the ClaimSense pipeline on one golden case and return what it produced.

promptfoo calls ``call_api(prompt, options, context)`` once per test. The case id comes from the test's variables.
``config.brain`` picks the brain (mock = offline); the ``CLAIMSENSE_EVAL_BRAIN`` environment variable overrides it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def call_api(prompt, options, context):
    cfg = (options or {}).get("config") or {}
    case_id = (context.get("vars") or {}).get("case_id") or str(prompt).strip()
    try:
        brain = common.brain_for(cfg.get("brain", "mock"))
        before = common.token_usage(brain)
        result = common.run_case(common.golden_case(case_id), brain)
    except Exception as e:  # reported by promptfoo as a provider error on this one test
        return {"error": f"{type(e).__name__}: {str(e)[:300]}"}
    after = common.token_usage(brain)
    used = {k: after[k] - before[k] for k in after}
    return {"output": json.dumps(result, ensure_ascii=False), "tokenUsage": used}
