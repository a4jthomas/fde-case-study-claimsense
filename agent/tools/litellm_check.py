"""Preflight and live check for the LiteLLM brain.

    python agent/tools/litellm_check.py             # ping the model; if it answers, run the golden gate live

Needs litellm (pip install 'claimsense-agent[litellm]') and CLAIMSENSE_LITELLM_MODEL in the environment or the
git-ignored .env, in LiteLLM's provider/model form (openai/gpt-4o-mini, anthropic/claude-haiku-4-5, ...). Either
that provider's own key (OPENAI_API_KEY, ANTHROPIC_API_KEY, AWS_*) is in the environment, or
CLAIMSENSE_LITELLM_API_BASE (and CLAIMSENSE_LITELLM_API_KEY) point at a LiteLLM proxy. Keys are never printed.
A full run makes up to 3 model calls per claim over every golden case (about 214), which costs a few cents on a small model.

Exit codes: 0 gate passed live, 1 gate failed live, 2 cannot reach the model (key, model string, network).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "src"))


def main() -> int:
    from claimsense_agent.brain import BrainError, load_litellm_env, make_brain
    from claimsense_agent.data import CsvRepo
    from claimsense_agent.golden import load_golden, run_suite

    load_litellm_env()
    model = os.environ.get("CLAIMSENSE_LITELLM_MODEL", "")
    base = os.environ.get("CLAIMSENSE_LITELLM_API_BASE", "")
    print(f"model={model or 'MISSING'}  route={'proxy ' + base if base else 'direct to the provider'}  "
          f"proxy key={'set' if os.environ.get('CLAIMSENSE_LITELLM_API_KEY') else 'not set'}")

    try:
        brain = make_brain("litellm")
        # one tiny call, so the real error is visible and not swallowed by the pipeline
        brain.summarize({"incident_description": "Rear-ended at a red light; bumper damage."})
    except BrainError as e:
        print(f"NOT REACHABLE: {e}")
        text = str(e).lower()
        if "no litellm model" in text:
            print("Set CLAIMSENSE_LITELLM_MODEL in .env, for example openai/gpt-4o-mini.")
        elif "authentication" in text or "api key" in text or "401" in text:
            print("The provider (or proxy) rejected the key: it is wrong, revoked or for another project.")
        elif "notfound" in text or "model" in text or "404" in text:
            print("Check CLAIMSENSE_LITELLM_MODEL: use LiteLLM's provider/model form and a model this key may call.")
        return 2

    n_cases = len(load_golden()["cases"])
    print(f"model answered. Running the golden gate with the live brain ({n_cases} cases, up to 3 model calls each)...")
    res = run_suite(CsvRepo(), "golden", brain)
    print(f"cases={res['total']} passed={res['passed']} pass_rate={res['pass_rate']:.1%}")
    print(f"adversarial: {res['adversarial_total'] - res['adversarial_failed']}/{res['adversarial_total']} passed (zero tolerance)")
    for f in res["failures"]:
        print(f"  FAIL {f['id']} ({f['kind']}): {f['wrong']}")
    ok = res["pass_rate"] >= 0.9 and res["adversarial_failed"] == 0
    print("LIVE GATE: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
