"""Tests for the agent metrics exporter: audit records in, Prometheus metrics out, no claim data leaked."""
import atexit
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "src"))

_DEFAULT_DIR = tempfile.TemporaryDirectory()
atexit.register(_DEFAULT_DIR.cleanup)
os.environ.setdefault("CLAIMSENSE_AUDIT_LOG", str(Path(_DEFAULT_DIR.name) / "default-audit.jsonl"))

from claimsense_agent import audit  # noqa: E402
from claimsense_agent import metrics_exporter as mx  # noqa: E402

TOKENS = {"calls": 3, "failed_calls": 1, "input_tokens": 500, "output_tokens": 80, "total_tokens": 580}


def triage(log, queue="ADJUSTER_REVIEW", verdict="COVERED", brain="mock", ms=1200.0, **result):
    res = {"queue": queue, "coverage_verdict": verdict, "recommendation_source": "template", "route_to_human": True,
           "guardrail_blocked": False, "injection_quarantined": False, "model_degraded": False, "evidence_sufficient": True}
    res.update(result)
    return log.record({"event": "triage", "source": "cli", "status": "ok", "operation": "record_triage_result", "duration_ms": ms,
                       "claim_id": "CLM-2024-1800", "brain": brain, "tokens": TOKENS if brain != "mock" else {},
                       "actor": {"os_user": "stev0", "host": "Steven_Work"}, "result": res,
                       "steps": [{"step": "load_claim_bundle", "kind": "tool", "depth": 0, "ms": 40.0},
                                 {"step": "claim CLM-2024-1800 <script>", "kind": "tool", "depth": 0, "ms": 1.0}]})


def sample(text, name, **labels):
    for line in text.splitlines():
        if (line.startswith(name + "{") or line.startswith(name + " ")) and all(f'{k}="{v}"' in line for k, v in labels.items()):
            return float(line.rsplit(" ", 1)[1])
    return None


class ExporterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "audit.jsonl"
        self.log = audit.AuditLog(self.path)

    def render(self, am=None):
        return (am or mx.AuditMetrics(self.path)).render()

    def test_no_log_yet_still_renders(self):
        text = self.render()
        self.assertEqual(sample(text, "claimsense_agent_audit_log_present"), 0)
        self.assertEqual(sample(text, "claimsense_agent_audit_records"), 0)

    def test_operations_triage_outcomes_and_durations(self):
        triage(self.log)
        triage(self.log, queue="SIU_REVIEW", ms=300.0)
        self.log.record({"event": "operation", "source": "cli", "status": "denied", "operation": "list_claims", "duration_ms": 5.0})
        text = self.render()
        self.assertEqual(sample(text, "claimsense_agent_operations_total", operation="record_triage_result", status="ok", source="cli"), 2)
        self.assertEqual(sample(text, "claimsense_agent_operations_total", operation="list_claims", status="denied"), 1)
        self.assertEqual(sample(text, "claimsense_agent_triage_total", queue="SIU_REVIEW", verdict="COVERED", brain="mock"), 1)
        self.assertEqual(sample(text, "claimsense_agent_operation_duration_seconds_count", operation="record_triage_result"), 2)
        self.assertEqual(sample(text, "claimsense_agent_operation_duration_seconds_bucket", operation="record_triage_result", le="0.5"), 1)
        self.assertEqual(sample(text, "claimsense_agent_recommendations_total", source="template"), 2)

    def test_write_intents_are_not_counted_as_operations(self):
        self.log.record({"event": "triage_intent", "source": "cli", "status": "started", "operation": "record_triage_result"})
        text = self.render()
        self.assertEqual(sample(text, "claimsense_agent_write_intents_total", operation="record_triage_result"), 1)
        self.assertIsNone(sample(text, "claimsense_agent_operations_total"))

    def test_tokens_and_model_calls(self):
        triage(self.log, brain="litellm:openai/gpt-4o-mini")
        text = self.render()
        b = "litellm:openai/gpt-4o-mini"
        self.assertEqual(sample(text, "claimsense_agent_tokens_total", brain=b, direction="input"), 500)
        self.assertEqual(sample(text, "claimsense_agent_tokens_total", brain=b, direction="output"), 80)
        self.assertEqual(sample(text, "claimsense_agent_model_calls_total", brain=b, outcome="ok"), 2)
        self.assertEqual(sample(text, "claimsense_agent_model_calls_total", brain=b, outcome="failed"), 1)

    def test_estimated_cost_in_dollars(self):
        triage(self.log, brain="litellm:openai/gpt-4o-mini")
        triage(self.log, brain="litellm:openai/gpt-4o-mini")
        text = self.render()
        b = "litellm:openai/gpt-4o-mini"
        self.assertAlmostEqual(sample(text, "claimsense_agent_model_cost_usd_total", brain=b, direction="input"), 2 * 500 * 0.15 / 1e6)
        self.assertAlmostEqual(sample(text, "claimsense_agent_model_cost_usd_total", brain=b, direction="output"), 2 * 80 * 0.60 / 1e6)
        self.assertIsNone(sample(text, "claimsense_agent_unpriced_model_calls_total"))
        self.assertGreater(sample(text, "claimsense_agent_pricing_as_of_timestamp_seconds"), 1.7e9)

    def test_a_model_with_no_price_is_counted_as_unpriced_and_adds_no_cost(self):
        triage(self.log, brain="litellm:openai/some-new-model")
        text = self.render()
        self.assertEqual(sample(text, "claimsense_agent_unpriced_model_calls_total", brain="litellm:openai/some-new-model"), 3)
        self.assertIsNone(sample(text, "claimsense_agent_model_cost_usd_total", brain="litellm:openai/some-new-model"))
        self.assertEqual(sample(text, "claimsense_agent_tokens_total", brain="litellm:openai/some-new-model", direction="input"), 500)

    def test_the_mock_brain_costs_nothing(self):
        triage(self.log)
        self.assertIsNone(sample(self.render(), "claimsense_agent_model_cost_usd_total", brain="mock"))

    def test_a_custom_price_table_changes_the_estimate(self):
        pf = Path(self.tmp.name) / "prices.json"
        pf.write_text(json.dumps({"per_tokens": 1000, "as_of": "2026-01-01", "models": {"gpt-4o-mini": {"input": 2, "output": 4}}}), encoding="utf-8")
        triage(self.log, brain="litellm:openai/gpt-4o-mini")
        text = mx.AuditMetrics(self.path, pricing_file=pf).render()
        self.assertAlmostEqual(sample(text, "claimsense_agent_model_cost_usd_total", direction="input"), 500 * 2 / 1000)
        self.assertAlmostEqual(sample(text, "claimsense_agent_model_cost_usd_total", direction="output"), 80 * 4 / 1000)

    def test_safety_flags(self):
        triage(self.log, guardrail_blocked=True, injection_quarantined=True, model_degraded=True, evidence_sufficient=False)
        triage(self.log)
        text = self.render()
        for flag in ("guardrail_blocked", "injection_quarantined", "model_degraded", "evidence_insufficient"):
            self.assertEqual(sample(text, "claimsense_agent_triage_flags_total", flag=flag), 1, flag)
        self.assertEqual(sample(text, "claimsense_agent_triage_flags_total", flag="route_to_human"), 2)

    def test_latest_evaluation_result_is_a_gauge(self):
        self.log.record({"event": "eval", "source": "cli", "status": "ok", "operation": "run_golden_eval", "duration_ms": 20.0,
                         "result": {"gate": "PASS", "cases": 175}})
        self.log.record({"event": "eval", "source": "cli", "status": "ok", "operation": "run_golden_eval", "duration_ms": 20.0,
                         "result": {"gate": "FAIL", "cases": 175}})
        text = self.render()
        self.assertEqual(sample(text, "claimsense_agent_eval_last_pass", operation="run_golden_eval"), 0)
        self.assertEqual(sample(text, "claimsense_agent_eval_last_cases", operation="run_golden_eval"), 175)
        self.assertGreater(sample(text, "claimsense_agent_eval_last_timestamp_seconds", operation="run_golden_eval"), 1.7e9)

    def test_step_names_are_bounded(self):
        triage(self.log)
        text = self.render()
        self.assertEqual(sample(text, "claimsense_agent_step_duration_seconds_count", kind="tool", step="load_claim_bundle"), 1)
        self.assertEqual(sample(text, "claimsense_agent_step_duration_seconds_count", kind="tool", step="other"), 1)
        self.assertNotIn("<script>", text)

    def test_it_reads_incrementally_and_ignores_a_half_written_line(self):
        am = mx.AuditMetrics(self.path)
        triage(self.log)
        self.assertEqual(sample(am.render(), "claimsense_agent_audit_records"), 1)
        triage(self.log)
        with open(self.path, "ab") as f:
            f.write(b'{"event": "triage", "status": "ok"')  # a record still being written: no newline yet
        text = am.render()
        self.assertEqual(sample(text, "claimsense_agent_audit_records"), 2)
        self.assertEqual(sample(text, "claimsense_agent_triage_total", queue="ADJUSTER_REVIEW", verdict="COVERED", brain="mock"), 2)

    def test_a_replaced_log_starts_the_counts_over(self):
        am = mx.AuditMetrics(self.path)
        triage(self.log)
        triage(self.log)
        am.render()
        self.path.unlink()
        triage(self.log)
        self.assertEqual(sample(am.render(), "claimsense_agent_audit_records"), 1)

    def test_chain_validity_is_exported_and_a_tampered_log_is_flagged(self):
        triage(self.log)
        triage(self.log)
        self.assertEqual(sample(self.render(), "claimsense_agent_audit_chain_valid"), 1)
        text = self.path.read_text(encoding="utf-8").replace('"ADJUSTER_REVIEW"', '"AUTO_APPROVE"', 1)
        self.path.write_text(text, encoding="utf-8", newline="\n")
        out = self.render()  # a fresh exporter: it verifies on its first scrape
        self.assertEqual(sample(out, "claimsense_agent_audit_chain_valid"), 0)
        self.assertEqual(sample(out, "claimsense_agent_audit_chain_bad_line"), 1)

    def test_no_claim_data_user_or_host_names_in_the_output(self):
        triage(self.log, brain="litellm:openai/gpt-4o-mini")
        text = self.render()
        for secret in ("CLM-2024", "stev0", "Steven_Work", "POL-"):
            self.assertNotIn(secret, text, secret)

    def test_malformed_lines_are_skipped(self):
        rec = triage(self.log)  # the audit log itself refuses to append after a damaged line, so add the next one by hand
        with open(self.path, "ab") as f:
            f.write(b"not json\n\n")
            f.write((json.dumps(rec) + "\n").encode())
        self.assertEqual(sample(self.render(), "claimsense_agent_triage_total", queue="ADJUSTER_REVIEW", verdict="COVERED", brain="mock"), 2)


class ServeTest(unittest.TestCase):
    def test_metrics_and_health_over_http(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "audit.jsonl"
            triage(audit.AuditLog(path))
            srv = mx.serve(path, "127.0.0.1", 0)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                base = f"http://127.0.0.1:{srv.server_address[1]}"
                r = urllib.request.urlopen(base + "/metrics")
                self.assertTrue(r.headers["Content-Type"].startswith("text/plain"))
                self.assertIn("claimsense_agent_operations_total", r.read().decode())
                self.assertEqual(urllib.request.urlopen(base + "/healthz").read(), b"ok\n")
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(base + "/nope")
                self.assertEqual(cm.exception.code, 404)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_cli_once_prints_metrics(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "audit.jsonl"
            triage(audit.AuditLog(path))
            r = subprocess.run([sys.executable, "-m", "claimsense_agent", "metrics-exporter", "--once", "--audit-file", str(path)],
                               capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT / "agent" / "src")}, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('claimsense_agent_triage_total{queue="ADJUSTER_REVIEW"', r.stdout)


if __name__ == "__main__":
    unittest.main()
