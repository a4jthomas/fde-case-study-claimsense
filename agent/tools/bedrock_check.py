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


def credential_warnings() -> list[str]:
    """Obvious mistakes in how credentials are set, found without printing any value."""
    out = []
    if os.environ.get("AWS_BEARER_TOKEN_BEDROCK"):
        if not os.environ["AWS_BEARER_TOKEN_BEDROCK"].startswith("ABSK"):
            out.append("AWS_BEARER_TOKEN_BEDROCK should be the single Bedrock API key string, which starts with ABSK.")
        return out
    kid, sec = os.environ.get("AWS_ACCESS_KEY_ID", ""), os.environ.get("AWS_SECRET_ACCESS_KEY", "")
    if kid and not (len(kid) == 20 and kid[:4] in ("AKIA", "ASIA")):
        out.append(f"AWS_ACCESS_KEY_ID is {len(kid)} characters and starts '{kid[:4]}'; an IAM access key id is 20 characters starting AKIA or ASIA."
                   " If this is a Bedrock API key, put the whole key in AWS_BEARER_TOKEN_BEDROCK instead.")
    if sec and len(sec) != 40:
        out.append(f"AWS_SECRET_ACCESS_KEY is {len(sec)} characters; an IAM secret key is 40.")
    if kid.startswith("ASIA") and not os.environ.get("AWS_SESSION_TOKEN"):
        out.append("This looks like a temporary key (ASIA...) but AWS_SESSION_TOKEN is not set.")
    return out


def main() -> int:
    load_aws_env()
    for w in credential_warnings():
        print("CHECK CREDENTIALS: " + w)
    model = os.environ.setdefault("CLAIMSENSE_BEDROCK_MODEL", DEFAULT_MODEL)
    region = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
    print(f"model={model}  region={region}")

    from claimsense_agent.brain import BedrockBrain, BrainError
    from claimsense_agent.data import CsvRepo
    from claimsense_agent.golden import load_golden, run_suite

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
        err = getattr(e, "response", {}).get("Error", {})
        name = err.get("Code") or type(e).__name__
        msg = err.get("Message", "")
        print(f"NOT REACHABLE: {name}")
        if name in ("UnrecognizedClientException", "InvalidSignatureException", "ExpiredTokenException") or "API Key" in msg or "Authentication failed" in msg:
            print("AWS rejected the credentials themselves (not a permissions problem): they are invalid, expired, revoked, or in the wrong field.\n"
                  "Fix aws.env, then rerun. Valid forms: an IAM user's AWS_ACCESS_KEY_ID + AWS_SECRET_ACCESS_KEY (+ AWS_SESSION_TOKEN if temporary),\n"
                  "or one Bedrock API key in AWS_BEARER_TOKEN_BEDROCK (the whole string, starting ABSK).")
        elif name == "AccessDeniedException":
            print("This identity may not invoke the model. Ask for this IAM permission, then rerun:\n" + POLICY)
        else:
            print("Check the region, the model id (CLAIMSENSE_BEDROCK_MODEL) and that model access is enabled in Bedrock.")
        return 2

    n_cases = len(load_golden()["cases"])
    print(f"model answered. Running the golden gate with the live brain ({n_cases} cases, up to 2 model calls each)...")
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
