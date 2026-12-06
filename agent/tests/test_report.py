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


if __name__ == "__main__":
    unittest.main()
