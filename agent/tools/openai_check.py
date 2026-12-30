"""Preflight and live check for the OpenAI Agents SDK brain.

    python agent/tools/openai_check.py             # ping the model; if it answers, run the golden gate live

Needs the SDK (pip install 'claimsense-agent[openai]'), OPENAI_API_KEY and, optionally, CLAIMSENSE_OPENAI_MODEL
(default gpt-4o-mini). Both settings are read from the environment or from the git-ignored .env. The key is never
printed. A full run makes up to 3 model calls per claim over every golden case (about 214), which costs a few cents on a small model.

Exit codes: 0 gate passed live, 1 gate failed live, 2 cannot reach the model (key, model id, network).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "src"))

DEFAULT_MODEL = "gpt-4o-mini"


def main() -> int:
    from claimsense_agent.brain import BrainError

    try:
        from claimsense_agent.sdk_agents import OpenAIAgentsBrain, load_env_settings
    except BrainError as e:
        print(f"CANNOT START: {e}")
        return 2
    load_env_settings()
    model = os.environ.setdefault("CLAIMSENSE_OPENAI_MODEL", DEFAULT_MODEL)
    print(f"model={model}  key={'set' if os.environ.get('OPENAI_API_KEY') else 'MISSING'}")

    from claimsense_agent.data import CsvRepo
    from claimsense_agent.golden import load_golden, run_suite

    try:
        brain = OpenAIAgentsBrain()
        # one tiny typed call through the SDK, so the real error is visible and not swallowed by the pipeline
        brain.summarize({"incident_description": "Rear-ended at a red light; bumper damage."})
    except BrainError as e:
        print(f"NOT REACHABLE: {e}")
        if "API key" in str(e) or "Authentication" in str(e) or "401" in str(e):
            print("OpenAI rejected the key: it is wrong, revoked or from another project. Fix OPENAI_API_KEY in .env, then rerun.")
        elif "NotFound" in str(e) or "model" in str(e).lower():
            print("Check CLAIMSENSE_OPENAI_MODEL: this key may not have access to that model.")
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
