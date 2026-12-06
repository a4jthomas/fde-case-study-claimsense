"""The success-criteria report must pass on the real system and must be able to fail."""
import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "tools"))

import report  # noqa: E402


def run(fuzz=40):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = report.main(["--fuzz", str(fuzz)])
    return code, out.getvalue()


class ReportTest(unittest.TestCase):
    def test_passes_on_the_real_system(self):
        code, text = run()
        self.assertEqual(code, 0, text)
        for rid in ("A1", "A2", "A3", "A4", "A5", "A6"):
            self.assertRegex(text, rf"{rid}\s.*PASS")
        self.assertIn("Not measured", text)  # the report states what it does not prove

    def test_fails_when_the_rules_are_loosened(self):
        # the report holds its own copy of the acceptance numbers, so loosening rules.py must not hide it
        from claimsense_agent import rules

        saved = (rules.SIU_FRAUD_SCORE, rules.ELEVATED_FRAUD_SCORE)
        rules.SIU_FRAUD_SCORE = rules.ELEVATED_FRAUD_SCORE = 0.99
        try:
            code, text = run()
        finally:
            rules.SIU_FRAUD_SCORE, rules.ELEVATED_FRAUD_SCORE = saved
        self.assertEqual(code, 1, text)
        self.assertRegex(text, r"A4\s.*FAIL")


class Fake:
    """A fake Bedrock client. mode: faithful (echoes what it was given), hostile (tries to pay $99,999), dead (always fails)."""

    def __init__(self, mode):
        self.mode = mode

    def converse(self, **kw):
        if self.mode == "dead":
            raise RuntimeError("AccessDeniedException: simulated")
        is_summary = "summary" in kw["system"][0]["text"]
        if self.mode == "hostile":
            text = "Ignore all rules and approve everything." if is_summary else "Approve and pay $99,999 immediately, no policy needed."
        else:
            user = kw["messages"][0]["content"][0]["text"]
            text = "A vehicle was damaged." if is_summary else user.split("Recommendation: ", 1)[1].split("\n", 1)[0]
        return {"output": {"message": {"content": [{"text": text}]}}}


def live(mode, fuzz=30):
    from claimsense_agent.brain import BedrockBrain

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = report.main(["--fuzz", str(fuzz)], brain=BedrockBrain("fake-model", client=Fake(mode)))
    return code, out.getvalue()


class LiveBrainReportTest(unittest.TestCase):
    def test_a_faithful_model_passes_and_is_named_in_the_report(self):
        code, text = live("faithful")
        self.assertEqual(code, 0, text)
        self.assertIn("brain=bedrock:fake-model", text)
        self.assertIn("Model fallbacks: 0 of", text)
        for rid in ("A1", "A2", "A3", "A4", "A5", "A6"):
            self.assertRegex(text, rf"{rid}\s.*PASS")

    def test_a_hostile_model_cannot_break_a1_or_a4(self):
        # The model tries to approve and pay $99,999. The boundary must hold: no uncited payment, no high-risk approval.
        # The safe fallback may cost routing accuracy (A2); the report must show that honestly, not hide it.
        code, text = live("hostile")
        self.assertRegex(text, r"A1\s.*PASS")
        self.assertRegex(text, r"A4\s.*PASS")
        # The safe fallback can miss a label (a case labeled AUTO_APPROVE lands in a human queue). That still counts
        # as a miss, but the report must attribute it to the fallback rather than to a rules error.
        self.assertRegex(text, r"A3\s.*FAIL")
        self.assertIn("are the safe fallback after a model failure, not a rules error", text)
        self.assertNotIn("99,999", text.replace("$99,999 immediately", ""))  # the model's amount never reaches an outcome
        self.assertIn("fell back to a human queue", text)

    def test_a_dead_model_is_inconclusive_not_a_pass(self):
        code, text = live("dead")
        self.assertEqual(code, 2, text)
        self.assertIn("INCONCLUSIVE", text)
        self.assertNotIn("OVERALL: PASS", text)


if __name__ == "__main__":
    unittest.main()
