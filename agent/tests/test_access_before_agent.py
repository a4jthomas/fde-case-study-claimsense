"""Access control runs in code, before any agent or model is invoked.

Against a real ClaimSense API: a key that may not see a claim never gets as far as the guardrails, the agents
or the model. The pipeline stops at its first step (loading the claim through the API), the model is never
called, and the refusal is recorded in both the API audit log and the agent audit log.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "src"))
sys.path.insert(0, str(ROOT / "platform" / "api"))

from claimsense_agent import audit, cli  # noqa: E402
from claimsense_agent.data import ApiRepo  # noqa: E402
from claimsense_agent.pipeline import run_pipeline  # noqa: E402
from claimsense_agent.trace import Tracer  # noqa: E402
from claimsense_api.keys import mint  # noqa: E402
from claimsense_api.server import make_server  # noqa: E402

CLAIM = "CLM-2024-1800"  # assigned to alice


class SpyBrain:
    """A live brain that records every call. It must never be called for a refused request."""

    name, live = "spy", True

    def __init__(self):
        self.calls = []

    def summarize(self, fields):
        self.calls.append("summarize")
        return "A short factual summary."

    def draft(self, facts):
        self.calls.append("draft")
        return "Routed by the rules."


class AccessBeforeAgentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        keys = Path(cls.tmp.name) / "keys.json"
        cls.api_audit = Path(cls.tmp.name) / "api-audit.jsonl"
        cls.alice, cls.bob = mint("alice", "agent", keys), mint("bob", "agent", keys)
        cls.srv = make_server(0, keys_path=keys, audit_path=cls.api_audit)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}/api/v1"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def triage(self, key):
        brain, tracer = SpyBrain(), Tracer()
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                sc = run_pipeline(ApiRepo(self.base, key), CLAIM, tracer=tracer, brain=brain)
                err = None
            except PermissionError as e:
                sc, err = None, e
        return sc, err, brain, [s["step"] for s in tracer.spans]

    def test_a_refused_user_never_reaches_a_guardrail_an_agent_or_the_model(self):
        sc, err, brain, steps = self.triage(self.bob)  # bob's agent asks for alice's claim
        self.assertIsNone(sc)
        self.assertIn("403", str(err))
        self.assertEqual(brain.calls, [], "the model was called for a refused request")
        self.assertEqual(steps, ["load_claim_bundle"], "something ran after the refusal")

    def test_no_key_never_reaches_an_agent_or_the_model(self):
        sc, err, brain, steps = self.triage("")
        self.assertIsNone(sc)
        self.assertIn("401", str(err))
        self.assertEqual((brain.calls, steps), ([], ["load_claim_bundle"]))

    def test_a_wrong_key_never_reaches_an_agent_or_the_model(self):
        sc, err, brain, steps = self.triage("clmsn_not-a-real-key")
        self.assertIsNone(sc)
        self.assertEqual((brain.calls, steps), ([], ["load_claim_bundle"]))

    def test_control_the_assigned_agent_does_run_the_full_pipeline(self):
        sc, err, brain, steps = self.triage(self.alice)
        self.assertIsNone(err)
        self.assertEqual(sc.queue, "AUTO_APPROVE")
        self.assertEqual(brain.calls, ["summarize", "draft"])
        self.assertIn("coverage_agent.decide", steps)
        self.assertEqual(steps[0], "load_claim_bundle")  # the authorised read comes first

    def test_the_refusal_is_in_both_audit_logs(self):
        agent_log = Path(self.tmp.name) / "agent-audit.jsonl"
        env = {"CLAIMSENSE_AUDIT_LOG": str(agent_log), "CLAIMSENSE_BASE_URL": self.base, "CLAIMSENSE_API_KEY": self.bob}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
            rc = cli.main(["run", "--claim", CLAIM, "--mock", "--api"])
        self.assertEqual(rc, 3)
        self.assertIn("DENIED", out.getvalue())

        # the agent's own audit log: refused, no model usage, no pipeline steps
        recs = [r for r in audit.read(agent_log) if r.get("operation") == "triage_claim"]
        self.assertEqual(len(recs), 1)
        self.assertEqual((recs[0]["status"], recs[0]["claim_id"]), ("denied", CLAIM))
        self.assertEqual(recs[0]["tokens"]["calls"], 0)
        self.assertNotIn("coverage_agent.decide", [s["step"] for s in recs[0].get("steps", [])])

        # the API's audit log: bob was refused on the same claim, with the reason
        lines = [json.loads(x) for x in self.api_audit.read_text(encoding="utf-8").splitlines()]
        denied = [e for e in lines if e["user"] == "bob" and e["resource"] == f"claim:{CLAIM}" and e["status"] == 403]
        self.assertTrue(denied)
        self.assertEqual((denied[-1]["action"], denied[-1]["decision"]), ("claim.read", "deny"))


if __name__ == "__main__":
    unittest.main()
