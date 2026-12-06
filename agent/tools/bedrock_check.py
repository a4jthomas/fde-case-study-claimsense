"""Preflight and live check for the Bedrock brain.

    python agent/tools/bedrock_check.py            # ping the model; if it answers, run the golden gate live

Reads AWS credentials from aws.env (git-ignored) if present, else from the environment. Never prints
credentials. Model id: CLAIMSENSE_BEDROCK_MODEL (default: Claude Haiku 4.5 in the US inference profile).

Exit codes: 0 gate passed live, 1 gate failed live, 2 cannot reach the model (permissions, region, model id).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "src"))

DEFAULT_MODEL = "us.anthropic.claude-haiku-4-5-20251001-v1:0"

POLICY = """{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["bedrock:InvokeModel"],
    "Resource": [
      "arn:aws:bedrock:*::foundation-model/anthropic.claude-haiku-4-5-*",
      "arn:aws:bedrock:*:<account-id>:inference-profile/us.anthropic.claude-haiku-4-5-*"
    ]
  }]
}"""


def load_aws_env() -> None:
    f = ROOT / "aws.env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main() -> int:
    load_aws_env()
    model = os.environ.setdefault("CLAIMSENSE_BEDROCK_MODEL", DEFAULT_MODEL)
    region = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
    print(f"model={model}  region={region}")

    from claimsense_agent.brain import BedrockBrain, BrainError
    from claimsense_agent.data import CsvRepo
    from claimsense_agent.golden import run_suite

    try:
        brain = BedrockBrain(model)
    except BrainError as e:
        print(f"CANNOT START: {e}")
        return 2
    try:  # one tiny call, straight to the client, so the real AWS error is visible and not swallowed
        brain._client.converse(
            modelId=model, messages=[{"role": "user", "content": [{"text": "Reply with the word: ready"}]}],
            inferenceConfig={"maxTokens": 10},
        )
    except Exception as e:  # noqa: BLE001
        name = type(e).__name__
        print(f"NOT REACHABLE: {name}")
        if name == "AccessDeniedException":
            print("This identity may not invoke the model. Ask for this IAM permission, then rerun:\n" + POLICY)
        else:
            print("Check the region, the model id (CLAIMSENSE_BEDROCK_MODEL) and that model access is enabled in Bedrock.")
        return 2

    print("model answered. Running the golden gate with the live brain (32 cases, up to 2 model calls each)...")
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
