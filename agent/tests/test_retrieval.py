"""Coverage output cites the policy clauses that were actually retrieved, and only those."""
import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from claimsense_agent import data, pipeline  # noqa: E402
from claimsense_agent.agents import coverage as coverage_agent  # noqa: E402
from claimsense_agent.brain import BrainError  # noqa: E402
from claimsense_agent.retrieval import clause_ids_in, load_corpus, retrieve, ungrounded_ids  # noqa: E402
from claimsense_agent.trace import Tracer  # noqa: E402

CLAIM = "CLM-2024-1800"  # a covered collision claim in the seed data


class FakeLiveBrain:
    name = "fake"
    live = True

    def __init__(self, reply=None, error=None):
        self.reply, self.error = reply, error

    def summarize(self, fields):
        return None

    def draft(self, facts):
        if self.error:
            raise BrainError(self.error)
        return self.reply(facts) if callable(self.reply) else self.reply


def run_claim(claim_id=CLAIM, brain=None, demo_tripwire=False):
    """Run the pipeline; return the coverage decision and the handoff payload."""
    seen = {}
    real_cov, real_handoff = coverage_agent.run, pipeline.handoff_agent.decide

    def cov_spy(*a, **k):
        seen["coverage"] = real_cov(*a, **k)
        return seen["coverage"]

    def handoff_spy(*a, **k):
        seen["handoff"] = real_handoff(*a, **k)
        return seen["handoff"]

    coverage_agent.run, pipeline.handoff_agent.decide = cov_spy, handoff_spy
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            pipeline.run_pipeline(data.make_repo(), claim_id, tracer=Tracer(), brain=brain, demo_tripwire=demo_tripwire)
    finally:
        coverage_agent.run, pipeline.handoff_agent.decide = real_cov, real_handoff
    return seen["coverage"], seen["handoff"].payload


class CorpusTest(unittest.TestCase):
    def test_clause_ids_are_unique_and_well_formed(self):
        ids = [c.id for c in load_corpus()]
        self.assertGreaterEqual(len(ids), 10)
        self.assertEqual(len(ids), len(set(ids)))
        for i in ids:
            self.assertEqual(clause_ids_in(f"see {i}."), [i])

    def test_a_policy_number_is_not_mistaken_for_a_clause_id(self):
        self.assertEqual(clause_ids_in("[policy POL-TXA-88000 §collision]"), [])


class RetrievalTest(unittest.TestCase):
    def test_same_query_same_answer(self):
        q = "collision damage to the insured vehicle, deductible"
        self.assertEqual(retrieve(q), retrieve(q))

    def test_collision_and_comprehensive_queries_find_their_own_coverage(self):
        self.assertEqual(retrieve("collision rear-end loss covered")[0].id, "COLL-1")
        self.assertEqual(retrieve("hail storm damage covered")[0].id, "COMP-1")

    def test_specific_denial_reasons_find_the_clause_that_governs_them(self):
        self.assertEqual(retrieve("incident outside the policy period")[0].id, "TERM-1")
        self.assertEqual(retrieve("claim VIN does not match the insured vehicle")[0].id, "VEH-1")
        self.assertEqual(retrieve("policy status is Cancelled")[0].id, "TERM-2")

    def test_a_claim_never_retrieves_the_other_coverage_clauses(self):
        q = "no comprehensive coverage liability only collision comprehensive deductible"
        for c in retrieve(q, k=10, category="COMPREHENSIVE"):
            self.assertNotEqual(c.applies_to, "COLLISION", c.id)
        for c in retrieve(q, k=10, category="COLLISION"):
            self.assertNotEqual(c.applies_to, "COMPREHENSIVE", c.id)

    def test_no_overlap_returns_nothing(self):
        self.assertEqual(retrieve("zzzz qqqq"), [])

    def test_never_returns_more_than_k(self):
        self.assertLessEqual(len(retrieve("collision comprehensive deductible policy", k=3)), 3)


class GroundingTest(unittest.TestCase):
    def test_ungrounded_ids_flags_only_what_was_not_retrieved(self):
        self.assertEqual(ungrounded_ids("per COLL-1 and DED-1", ["COLL-1", "DED-1"]), [])
        self.assertEqual(ungrounded_ids("per COLL-1 and COLL-9", ["COLL-1"]), ["COLL-9"])


class CoverageOutputTest(unittest.TestCase):
    def test_statement_and_citations_name_the_retrieved_clauses(self):
        cov, payload = run_claim()
        ids = [i for i, _ in cov.clauses]
        self.assertTrue(ids)
        for i in ids:
            self.assertIn(i, cov.statement)
        prefix = f"{payload['policy_id']} §"
        self.assertTrue(all(c.startswith(prefix) for c in payload["citations"]))
        self.assertEqual(
            [c for c in payload["citations"] if c.split("§", 1)[1] in ids], [f"{prefix}{i}" for i in ids]
        )
        self.assertEqual(cov.recommendation_source, "template")

    def test_a_denial_cites_clauses_too(self):
        repo = data.make_repo()
        denied = None
        for cid in repo.available_claims():
            cov, payload = run_claim(cid)
            if cov.verdict == coverage_agent.NOT_COVERED:
                denied = (cov, payload)
                break
        self.assertIsNotNone(denied, "the seed data has no denied claim")
        self.assertTrue(denied[0].clauses)

    def test_a_model_that_cites_an_unretrieved_clause_is_rejected(self):
        brain = FakeLiveBrain(lambda f: f"Recommend payment of ${f['payable_usd']:,} {f['citation']} per COLL-99.")
        cov, _ = run_claim(brain=brain)
        self.assertEqual(cov.recommendation_source, "fallback")
        self.assertIn("COLL-99", cov.model_degraded)
        self.assertNotIn("COLL-99", cov.statement)

    def test_a_model_draft_without_clause_ids_gets_the_retrieved_ones_added(self):
        brain = FakeLiveBrain(lambda f: f"Recommend payment of ${f['payable_usd']:,}. {f['citation']}")
        cov, _ = run_claim(brain=brain)
        self.assertEqual(cov.recommendation_source, "model")
        for i, _title in cov.clauses:
            self.assertIn(i, cov.statement)

    def test_a_blocked_statement_cites_no_clauses(self):
        cov, payload = run_claim(demo_tripwire=True)
        self.assertTrue(cov.blocked)
        self.assertEqual(cov.clauses, [])
        self.assertEqual(payload["citations"], [])


if __name__ == "__main__":
    unittest.main()
