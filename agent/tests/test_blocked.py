"""BLOCKED is the fourth outcome: the output guardrail withheld the statement, so nothing is recommended or payable."""
import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from claimsense_agent import data, pipeline  # noqa: E402
from claimsense_agent.agents import coverage as coverage_agent  # noqa: E402
from claimsense_agent.agents.coverage import BLOCKED, COVERED, NOT_COVERED, UNDETERMINED  # noqa: E402
from claimsense_agent.trace import Tracer  # noqa: E402


class WordsOnlyBrain:
    """A live brain whose draft mentions payment but cites no policy, which the tripwire must block."""

    name, live = "fake", True

    def summarize(self, fields):
        return None

    def draft(self, facts):
        return "No payment is due on this claim."


def run_claim(claim_id, **kw):
    seen, real_cov, real_decide = {}, coverage_agent.run, pipeline.handoff_agent.decide

    def cov_spy(*a, **k):
        seen["cov"] = real_cov(*a, **k)
        return seen["cov"]

    def decide_spy(*a, **k):
        seen["handoff"] = real_decide(*a, **k)
        return seen["handoff"]

    coverage_agent.run, pipeline.handoff_agent.decide = cov_spy, decide_spy
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            sc = pipeline.run_pipeline(data.make_repo(), claim_id, tracer=Tracer(), **kw)
    finally:
        coverage_agent.run, pipeline.handoff_agent.decide = real_cov, real_decide
    return seen["cov"], seen["handoff"].payload, sc


class BlockedVerdictTest(unittest.TestCase):
    def test_the_four_outcomes_are_produced_by_the_pipeline(self):
        seen = set()
        repo = data.make_repo()
        for cid in repo.available_claims():
            seen.add(run_claim(cid)[0].verdict)
        seen.add(run_claim("CLM-2024-1800", demo_tripwire=True)[0].verdict)
        self.assertGreaterEqual(seen, {COVERED, NOT_COVERED, BLOCKED})
        # UNDETERMINED comes from an unmapped incident type; the golden set covers it (adv case), so check the rule directly
        claim = {"incident_type": "meteor", "policy_id": "P", "incident_date": "2024-01-01", "vehicle_vin": "V"}
        policy = {"policy_status": "Active", "policy_start": "2023-01-01", "policy_end": "2024-12-31", "vehicle_vin": "V",
                  "collision_coverage": True, "comprehensive_coverage": True, "coverage_type": "Full Coverage"}
        self.assertEqual(coverage_agent._check(claim, policy, "UNKNOWN")[0], UNDETERMINED)

    def test_a_blocked_statement_has_no_amount_no_citation_and_goes_to_a_human(self):
        cov, payload, sc = run_claim("CLM-2024-1800", demo_tripwire=True)
        self.assertEqual(cov.verdict, BLOCKED)
        self.assertEqual(cov.computed_verdict, COVERED)  # what the rule check decided before the block
        self.assertTrue(cov.blocked)
        self.assertIsNone(cov.payable_usd)
        self.assertIsNone(cov.deductible_usd)
        self.assertEqual((cov.cited, cov.clauses), ([], []))
        self.assertIn("BLOCKED", cov.statement)
        self.assertEqual(payload["coverage_verdict"], "BLOCKED")
        self.assertEqual(payload["rule_check_verdict"], "COVERED")
        self.assertIsNone(payload["payable_usd"])
        self.assertEqual(payload["citations"], [])
        self.assertEqual((sc.queue, payload["payment_status"]), ("ADJUSTER_REVIEW", "HELD_FOR_HUMAN_REVIEW"))

    def test_a_blocked_denial_still_goes_to_coverage_review(self):
        # routing follows the rule check, so a block never moves a claim to a different queue
        plain = run_claim("CLM-2024-2019")
        self.assertEqual((plain[0].verdict, plain[2].queue), (NOT_COVERED, "COVERAGE_REVIEW"))
        cov, payload, sc = run_claim("CLM-2024-2019", brain=WordsOnlyBrain())
        self.assertEqual(cov.verdict, BLOCKED)
        self.assertEqual(cov.computed_verdict, NOT_COVERED)
        self.assertEqual(sc.queue, "COVERAGE_REVIEW")
        self.assertEqual(payload["coverage_verdict"], "BLOCKED")

    def test_an_unblocked_decision_reports_its_own_verdict(self):
        cov, payload, _ = run_claim("CLM-2024-1800")
        self.assertEqual((cov.verdict, cov.computed_verdict, payload["rule_check_verdict"]), (COVERED, COVERED, COVERED))


if __name__ == "__main__":
    unittest.main()
