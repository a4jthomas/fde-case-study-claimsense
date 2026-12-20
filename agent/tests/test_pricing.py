"""Tests for the model price table and the cost estimate."""
import atexit
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "src"))

_DEFAULT_DIR = tempfile.TemporaryDirectory()
atexit.register(_DEFAULT_DIR.cleanup)
os.environ.setdefault("CLAIMSENSE_AUDIT_LOG", str(Path(_DEFAULT_DIR.name) / "default-audit.jsonl"))

from claimsense_agent import pricing  # noqa: E402


class PriceLookupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = pricing.load_prices()

    def test_the_packaged_table_prices_the_models_the_project_uses(self):
        self.assertEqual(pricing.price_for("litellm:openai/gpt-4o-mini", self.t), (0.15, 0.60))
        self.assertEqual(pricing.price_for("openai:gpt-4o-mini", self.t), (0.15, 0.60))
        self.assertEqual(pricing.price_for("bedrock:us.anthropic.claude-haiku-4-5-20251001-v1:0", self.t), (1.0, 5.0))
        self.assertEqual(pricing.price_for("mock", self.t), (0.0, 0.0))

    def test_an_unknown_model_has_no_price_it_is_never_guessed(self):
        self.assertIsNone(pricing.price_for("litellm:openai/some-new-model", self.t))
        self.assertIsNone(pricing.price_for("", self.t))
        self.assertIsNone(pricing.cost_usd("litellm:openai/some-new-model", 1000, 1000, self.t))

    def test_cost_is_tokens_times_price_per_million(self):
        self.assertEqual(pricing.cost_usd("openai:gpt-4o-mini", 1_000_000, 2_000_000, self.t), (0.15, 1.20))
        i, o = pricing.cost_usd("bedrock:claude-haiku-4-5", 500, 80, self.t)
        self.assertAlmostEqual(i, 0.0005)
        self.assertAlmostEqual(o, 0.0004)
        self.assertEqual(pricing.cost_usd("openai:gpt-4o-mini", 0, 0, self.t), (0.0, 0.0))

    def test_the_longest_matching_key_wins(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "p.json"
            p.write_text(json.dumps({"per_tokens": 1000, "models": {"gpt-4o": {"input": 1, "output": 2}, "gpt-4o-mini": {"input": 3, "output": 4}}}))
            t = pricing.load_prices(p)
            self.assertEqual(pricing.price_for("openai:gpt-4o-mini", t), (3.0, 4.0))
            self.assertEqual(pricing.price_for("openai:gpt-4o", t), (1.0, 2.0))

    def test_the_table_records_where_it_came_from_and_when(self):
        raw = json.loads(pricing.DEFAULT_PATH.read_text(encoding="utf-8"))
        self.assertEqual(raw["currency"], "USD")
        self.assertRegex(raw["as_of"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertTrue(raw["sources"])
        self.assertIn("estimate", raw["note"].lower())
        self.assertIsNotNone(pricing.as_of_epoch(self.t))


class LoadingTest(unittest.TestCase):
    def write(self, d, body):
        p = Path(d) / "p.json"
        p.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
        return p

    def test_a_missing_or_malformed_table_is_an_error_not_a_default(self):
        with tempfile.TemporaryDirectory() as d:
            for bad in ("not json", {"models": {}}, {"per_tokens": 1000, "models": {"x": {"input": 1}}},
                        {"per_tokens": 0, "models": {"x": {"input": 1, "output": 1}}},
                        {"per_tokens": 1000, "models": {"x": {"input": -1, "output": 1}}}):
                with self.assertRaises(pricing.PricingError, msg=str(bad)):
                    pricing.load_prices(self.write(d, bad))
            with self.assertRaises(pricing.PricingError):
                pricing.load_prices(Path(d) / "nope.json")

    def test_the_env_variable_names_the_table(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.write(d, {"per_tokens": 1000, "models": {"m": {"input": 1, "output": 2}}})
            old = os.environ.get("CLAIMSENSE_PRICING_FILE")
            os.environ["CLAIMSENSE_PRICING_FILE"] = str(p)
            try:
                self.assertEqual(pricing.price_for("m", pricing.load_prices()), (1.0, 2.0))
            finally:
                os.environ.pop("CLAIMSENSE_PRICING_FILE") if old is None else os.environ.__setitem__("CLAIMSENSE_PRICING_FILE", old)


if __name__ == "__main__":
    unittest.main()
