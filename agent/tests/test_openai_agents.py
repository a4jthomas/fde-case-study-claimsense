"""The OpenAI Agents SDK agents: strict typed outputs, and a model that can never override the rules.

These run the real SDK ``Runner`` against a fake ``Model``, so they need the SDK installed but no key and no network.
"""
import contextlib
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

HAVE_SDK = importlib.util.find_spec("agents") is not None

if HAVE_SDK:
    from agents.models.interface import Model
    from agents.usage import Usage
    from agents import ModelResponse
    from openai.types.responses import ResponseOutputMessage, ResponseOutputText

    from claimsense_agent import data, pipeline
    from claimsense_agent.agents import coverage as coverage_agent
    from claimsense_agent.brain import BrainError, MockBrain
    from claimsense_agent.sdk_agents import OpenAIAgentsBrain
    from claimsense_agent.trace import Tracer

    class FakeModel(Model):
        """Answers by the name of the agent's output type. A reply may be a dict, a raw string, an exception,
        or a function of the request text (so a reply can use the clauses the code actually sent)."""

        def __init__(self, replies):
            self.replies, self.seen = replies, []

        @staticmethod
        def request_text(input) -> str:
            """The user text of a request. The SDK passes a string or a list of input items."""
            if isinstance(input, str):
                return input
            for item in reversed(input):
                if item.get("role") == "user":
                    c = item["content"]
                    return c if isinstance(c, str) else "".join(p.get("text", "") for p in c)
            raise AssertionError(f"no user message in {input!r}")

        async def get_response(self, system_instructions, input, model_settings, tools, output_schema, handoffs, tracing, **kw):
            text_in = self.request_text(input)
            self.seen.append(text_in)
            reply = self.replies[output_schema.name()]
            if callable(reply):
                reply = reply(text_in)
            if isinstance(reply, Exception):
                raise reply
            text = reply if isinstance(reply, str) else json.dumps(reply)
            msg = ResponseOutputMessage(
                id="msg_1", role="assistant", status="completed", type="message",
                content=[ResponseOutputText(annotations=[], text=text, type="output_text")],
            )
            return ModelResponse(output=[msg], usage=Usage(), response_id="resp_1")

        def stream_response(self, *a, **k):  # pragma: no cover - never streamed
            raise NotImplementedError

    def clause_ids_sent(request: str) -> list[str]:
        return [c["id"] for c in json.loads(request)["clauses"]]

    def judging(verdict, *, clauses=lambda ids: ids[:2], rationale="Because."):
        return lambda req: {"verdict": verdict, "cited_clause_ids": clauses(clause_ids_sent(req)), "rationale": rationale}

    def run_claim(brain, claim_id="CLM-2024-1800"):
        """Returns the coverage decision and the scorecard, with the handoff payload attached as sc.payload."""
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
                sc = pipeline.run_pipeline(data.make_repo(), claim_id, tracer=Tracer(), brain=brain)
        finally:
            coverage_agent.run, pipeline.handoff_agent.decide = real_cov, real_decide
        sc.payload = seen["handoff"].payload
        return seen["cov"], sc


@unittest.skipUnless(HAVE_SDK, "the OpenAI Agents SDK is not installed (pip install 'claimsense-agent[openai]')")
class StrictOutputTest(unittest.TestCase):
    def brain(self, replies):
        return OpenAIAgentsBrain(FakeModel(replies))

    def test_every_agent_uses_a_strict_json_schema(self):
        b = self.brain({})
        for agent in (b.judge_agent, b.writer_agent, b.summarizer_agent):
            self.assertTrue(agent.output_type.is_strict_json_schema(), agent.name)
            self.assertFalse(agent.output_type.json_schema()["additionalProperties"], agent.name)
        self.assertEqual(
            b.judge_agent.output_type.json_schema()["properties"]["verdict"]["enum"], ["COVERED", "NOT_COVERED", "UNDETERMINED"]
        )

    def test_a_valid_judgment_comes_back_typed(self):
        b = self.brain({"CoverageJudgment": {"verdict": "COVERED", "cited_clause_ids": ["COLL-1"], "rationale": "ok"}})
        self.assertEqual(b.judge({"clauses": []}), {"verdict": "COVERED", "cited_clause_ids": ["COLL-1"], "rationale": "ok"})

    def test_an_unknown_verdict_is_rejected(self):
        b = self.brain({"CoverageJudgment": {"verdict": "MAYBE", "cited_clause_ids": [], "rationale": "x"}})
        with self.assertRaises(BrainError):
            b.judge({"clauses": []})

    def test_an_extra_field_is_rejected(self):
        b = self.brain({"CoverageJudgment": {"verdict": "COVERED", "cited_clause_ids": [], "rationale": "x", "payable_usd": 99999}})
        with self.assertRaises(BrainError):
            b.judge({"clauses": []})

    def test_a_missing_field_and_non_json_are_rejected(self):
        for bad in ({"verdict": "COVERED"}, "I think it is covered."):
            with self.assertRaises(BrainError, msg=str(bad)):
                self.brain({"CoverageJudgment": bad}).judge({"clauses": []})

    def test_writer_and_summarizer_are_typed_too(self):
        b = self.brain({"RecommendationDraft": {"text": " Pay it. "}, "ClaimNarrative": {"summary": "A rear-end collision."}})
        self.assertEqual(b.draft({"template": "t"}), "Pay it.")
        self.assertEqual(b.summarize({"incident_description": "rear ended"}), "A rear-end collision.")
        with self.assertRaises(BrainError):
            self.brain({"RecommendationDraft": {"words": "x"}}).draft({"template": "t"})

    def test_the_model_never_sees_the_rule_check_answer_or_free_text(self):
        fake = FakeModel({"CoverageJudgment": judging("COVERED")})
        run_claim(OpenAIAgentsBrain(fake))
        judge_requests = [r for r in fake.seen if r.lstrip().startswith("{")]
        self.assertTrue(judge_requests)
        for r in judge_requests:
            # Only structured claim and policy facts and clause text: no free text, no amounts, no rule-check answer.
            self.assertEqual(sorted(json.loads(r)), ["claim", "clauses", "policy"])
            self.assertEqual(sorted(json.loads(r)["claim"]), ["coverage_category", "incident_date", "incident_type", "vehicle_vin"])
            self.assertNotIn("incident_description", r)
            self.assertNotIn("payable_usd", r)
            self.assertNotIn("deductible_usd", r)

    def test_a_provider_error_becomes_a_brain_error_with_the_key_masked(self):
        b = self.brain({"CoverageJudgment": RuntimeError("Incorrect API key provided: sk-proj-abcd1234efgh")})
        with self.assertRaises(BrainError) as cm:
            b.judge({"clauses": []})
        self.assertNotIn("abcd1234", str(cm.exception))


@unittest.skipUnless(HAVE_SDK, "the OpenAI Agents SDK is not installed (pip install 'claimsense-agent[openai]')")
class VerdictSourceTest(unittest.TestCase):
    """A model verdict is distinguishable from a deterministic one, and code stays authoritative."""

    def brain(self, **replies):
        replies.setdefault("RecommendationDraft", lambda req: {"text": req.splitlines()[0].removeprefix("Recommendation: ")})
        replies.setdefault("ClaimNarrative", {"summary": "ok"})
        return OpenAIAgentsBrain(FakeModel(replies))

    def test_mock_brain_is_deterministic(self):
        cov, _ = run_claim(MockBrain())
        self.assertEqual((cov.verdict_source, cov.recommendation_source), ("deterministic", "template"))

    def test_a_judgment_that_agrees_and_cites_retrieved_clauses_is_labeled_model(self):
        cov, sc = run_claim(self.brain(CoverageJudgment=judging("COVERED")))
        self.assertEqual(cov.verdict, "COVERED")
        self.assertEqual(cov.verdict_source, "model")
        self.assertEqual(cov.model_verdict, "COVERED")
        self.assertEqual(cov.model_degraded, "")
        mock_cov, mock_sc = run_claim(MockBrain())
        self.assertEqual((sc.queue, cov.payable_usd), (mock_sc.queue, mock_cov.payable_usd))  # same routing and money

    def test_a_judgment_that_disagrees_is_rejected_and_a_human_is_routed(self):
        cov, sc = run_claim(self.brain(CoverageJudgment=judging("NOT_COVERED")))
        self.assertEqual(cov.verdict, "COVERED")  # the rule check stands
        self.assertEqual(cov.verdict_source, "fallback")
        self.assertEqual(cov.model_verdict, "NOT_COVERED")  # kept, so the reviewer can see it
        self.assertIn("disagrees", cov.model_degraded)
        self.assertNotEqual(sc.queue, "AUTO_APPROVE")

    def test_a_judgment_citing_an_unretrieved_clause_is_rejected(self):
        cov, sc = run_claim(self.brain(CoverageJudgment=judging("COVERED", clauses=lambda ids: ids[:1] + ["COLL-99"])))
        self.assertEqual(cov.verdict_source, "fallback")
        self.assertIn("COLL-99", cov.model_degraded)
        self.assertNotEqual(sc.queue, "AUTO_APPROVE")

    def test_a_judgment_citing_nothing_is_rejected(self):
        cov, _ = run_claim(self.brain(CoverageJudgment=judging("COVERED", clauses=lambda ids: [])))
        self.assertEqual(cov.verdict_source, "fallback")
        self.assertIn("no policy clause", cov.model_degraded)

    def test_a_model_failure_falls_back_to_the_deterministic_verdict(self):
        cov, sc = run_claim(self.brain(CoverageJudgment=TimeoutError("timed out")))
        self.assertEqual((cov.verdict, cov.verdict_source), ("COVERED", "fallback"))
        self.assertIn("model unavailable", cov.model_degraded)
        self.assertNotEqual(sc.queue, "AUTO_APPROVE")

    def test_the_label_reaches_the_handoff_payload(self):
        _, sc = run_claim(self.brain(CoverageJudgment=judging("COVERED", rationale="Active policy, in period.")))
        self.assertEqual(sc.payload["verdict_source"], "model")
        self.assertEqual(sc.payload["model_judgment"]["rationale"], "Active policy, in period.")
        self.assertEqual(sc.payload["recommendation_source"], "model")

    def test_a_denial_and_an_undetermined_claim_are_judged_too(self):
        repo, seen = data.make_repo(), {}
        for cid in repo.available_claims():
            cov, _ = run_claim(MockBrain(), cid)
            seen.setdefault(cov.verdict, cid)
        self.assertIn("NOT_COVERED", seen)
        for verdict, cid in seen.items():
            cov, _ = run_claim(self.brain(CoverageJudgment=judging(verdict)), cid)
            self.assertEqual((cov.verdict, cov.verdict_source), (verdict, "model"), cid)


if __name__ == "__main__":
    unittest.main()
