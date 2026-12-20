"""Tests for the audit log: the hash chain, what is and is not recorded, token usage, and fail-closed behaviour."""
import atexit
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "src"))

_DEFAULT_DIR = tempfile.TemporaryDirectory()  # anything that forgets to set its own path still stays out of the real log
atexit.register(_DEFAULT_DIR.cleanup)
os.environ.setdefault("CLAIMSENSE_AUDIT_LOG", str(Path(_DEFAULT_DIR.name) / "default-audit.jsonl"))

from claimsense_agent import audit, cli  # noqa: E402
from claimsense_agent import mcp_server as m  # noqa: E402
from claimsense_agent.golden import load_golden  # noqa: E402
from claimsense_agent.brain import BedrockBrain, BrainError, LiteLLMBrain, MockBrain, Usage  # noqa: E402

CLEAN = "CLM-2024-1800"  # collision, $2,700 payable


class AuditCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name) / "audit.jsonl"
        env = mock.patch.dict(os.environ, {"CLAIMSENSE_AUDIT_LOG": str(self.path), "CLAIMSENSE_MCP_BACKEND": "csv"})
        env.start()
        self.addCleanup(env.stop)

    def records(self):
        return audit.read(self.path)


class ChainTest(AuditCase):
    def test_records_are_chained_and_verify(self):
        log = audit.AuditLog(self.path)
        for i in range(5):
            log.record({"event": "operation", "operation": f"op{i}", "status": "ok"})
        r = audit.verify(self.path)
        self.assertEqual((r["ok"], r["entries"]), (True, 5))
        recs = self.records()
        self.assertEqual([x["seq"] for x in recs], [1, 2, 3, 4, 5])
        self.assertEqual(recs[0]["prev_hash"], audit.GENESIS)
        self.assertEqual(recs[1]["prev_hash"], recs[0]["hash"])
        self.assertTrue(recs[0]["ts"].endswith("+00:00"))

    def test_no_log_yet_is_ok(self):
        self.assertTrue(audit.verify(self.path)["ok"])

    def _write(self, n=4):
        log = audit.AuditLog(self.path)
        for i in range(n):
            log.record({"event": "triage", "operation": "triage_claim", "status": "ok", "result": {"queue": "AUTO_APPROVE", "payable_usd": 2700}})
        return self.path.read_text(encoding="utf-8").splitlines()

    def test_editing_a_record_is_detected(self):
        lines = self._write()
        lines[1] = lines[1].replace("2700", "9999")
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        r = audit.verify(self.path)
        self.assertFalse(r["ok"])
        self.assertEqual(r["bad_line"], 2)

    def test_removing_a_record_is_detected(self):
        lines = self._write()
        del lines[1]
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        r = audit.verify(self.path)
        self.assertFalse(r["ok"])
        self.assertEqual(r["bad_line"], 2)

    def test_reordering_records_is_detected(self):
        lines = self._write()
        lines[1], lines[2] = lines[2], lines[1]
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertFalse(audit.verify(self.path)["ok"])

    def test_garbage_line_is_detected(self):
        self._write(2)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write("not json\n")
        r = audit.verify(self.path)
        self.assertEqual((r["ok"], r["bad_line"]), (False, 3))

    def test_a_damaged_log_refuses_new_records(self):
        self._write(2)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write("not json\n")
        with self.assertRaises(audit.AuditError):
            audit.AuditLog(self.path).record({"event": "operation"})

    def test_an_unwritable_location_raises_audit_error(self):
        with self.assertRaises(audit.AuditError):
            audit.AuditLog(self._dir.name).record({"event": "operation"})  # a directory, not a file

    def test_concurrent_writers_keep_one_intact_chain(self):
        code = (
            "import sys; sys.path.insert(0, r'%s'); from claimsense_agent import audit\n"
            "log = audit.AuditLog(r'%s')\n"
            "for i in range(15): log.record({'event': 'operation', 'operation': 'w', 'status': 'ok'})\n"
        ) % (ROOT / "agent" / "src", self.path)
        procs = [subprocess.Popen([sys.executable, "-c", code]) for _ in range(4)]
        for p in procs:
            self.assertEqual(p.wait(timeout=120), 0)
        r = audit.verify(self.path)
        self.assertEqual((r["ok"], r["entries"]), (True, 60), r)

    def test_stale_lock_file_does_not_block_forever(self):
        lock = Path(str(self.path) + ".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("")
        old = lock.stat().st_mtime - 120
        os.utime(lock, (old, old))
        audit.AuditLog(self.path).record({"event": "operation"})
        self.assertEqual(audit.verify(self.path)["entries"], 1)

    def test_summary(self):
        audit.AuditLog(self.path).record({"event": "triage", "operation": "triage_claim", "status": "ok", "brain": "litellm:x",
                                          "result": {"queue": "COVERAGE_REVIEW"}, "tokens": {"calls": 2, "input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
                                          "actor": {"os_user": "ann", "client": {"name": "claude-code"}, "api_principal": {"role": "agent", "adjuster": "alice"}}})
        s = audit.summary(self.path)
        self.assertEqual(s["entries"], 1)
        self.assertEqual(s["tokens_by_brain"]["litellm:x"]["total_tokens"], 120)
        self.assertEqual(s["triage_queues"], {"COVERAGE_REVIEW": 1})
        self.assertIn("ann via claude-code as agent:alice", s["actors"])

    def test_args_are_allow_listed_and_trimmed(self):
        out = audit.sanitize_args({"claim_id": "x" * 200, "brain": "mock", "api_key": "sk-secret", "note": "free text", "write": True})
        self.assertEqual(set(out), {"claim_id", "brain", "write"})
        self.assertEqual(len(out["claim_id"]), 80)


class TokenUsageTest(unittest.TestCase):
    def test_mock_spends_nothing(self):
        self.assertEqual(MockBrain().usage.as_dict()["total_tokens"], 0)

    def test_litellm_counts_tokens_and_failures(self):
        calls = {"n": 0}

        def completion(**kw):
            calls["n"] += 1
            if calls["n"] == 3:
                raise RuntimeError("boom")
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
                                   usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=120))

        b = LiteLLMBrain("m", completion=completion)
        b.summarize({"a": "b"})
        b.summarize({"a": "b"})
        with self.assertRaises(BrainError):
            b.summarize({"a": "b"})
        self.assertEqual(b.usage.as_dict(), {"calls": 2, "failed_calls": 1, "input_tokens": 200, "output_tokens": 40, "total_tokens": 240})

    def test_missing_usage_counts_the_call_with_zero_tokens(self):
        b = LiteLLMBrain("m", completion=lambda **kw: SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))]))
        b.summarize({"a": "b"})
        self.assertEqual((b.usage.calls, b.usage.total_tokens), (1, 0))

    def test_bedrock_counts_tokens(self):
        class Client:
            def converse(self, **kw):
                return {"output": {"message": {"content": [{"text": "ok"}]}}, "usage": {"inputTokens": 50, "outputTokens": 10, "totalTokens": 60}}

        b = BedrockBrain("m", client=Client())
        b.summarize({"a": "b"})
        self.assertEqual((b.usage.input_tokens, b.usage.output_tokens, b.usage.total_tokens), (50, 10, 60))

    def test_each_brain_instance_has_its_own_counter(self):
        self.assertIsNot(LiteLLMBrain("m", completion=lambda **k: None).usage, LiteLLMBrain("m", completion=lambda **k: None).usage)

    def test_bad_numbers_never_raise(self):
        u = Usage()
        u.add("x", None, -5)
        self.assertEqual(u.as_dict()["total_tokens"], 0)


class CliAuditTest(AuditCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(list(argv))
        return rc, out.getvalue()

    def test_a_triage_is_logged_with_who_what_result_steps_and_time(self):
        rc, _ = self.run_cli("run", "--claim", CLEAN, "--mock")
        self.assertEqual(rc, 0)
        (rec,) = self.records()
        self.assertEqual((rec["event"], rec["operation"], rec["status"], rec["source"]), ("triage", "triage_claim", "ok", "cli"))
        self.assertEqual(rec["claim_id"], CLEAN)
        self.assertTrue(rec["actor"]["os_user"])
        self.assertEqual(rec["result"]["queue"], "AUTO_APPROVE")
        self.assertEqual(rec["result"]["payable_usd"], 2700)
        self.assertEqual(rec["result"]["coverage_verdict"], "COVERED")
        self.assertEqual(rec["result"]["checks_passed"], rec["result"]["checks_total"])
        self.assertTrue(rec["result"]["citations"])
        self.assertTrue(rec["trace_id"].startswith("trace_"))
        self.assertIn("coverage_agent.decide", [s["step"] for s in rec["steps"]])
        self.assertGreaterEqual(rec["duration_ms"], 0)
        self.assertEqual(rec["tokens"]["total_tokens"], 0)
        self.assertEqual(rec["brain"], "mock")

    def test_failed_operations_are_logged_too(self):
        rc, _ = self.run_cli("run", "--claim", "CLM-0000-0000", "--mock")
        self.assertEqual(rc, 2)
        self.assertEqual([(r["operation"], r["status"]) for r in self.records()], [("triage_claim", "not_found")])

    def test_list_and_eval_are_logged(self):
        self.run_cli("list")
        rc, _ = self.run_cli("eval", "--mock")
        self.assertEqual(rc, 0)
        ops = [(r["operation"], r["status"]) for r in self.records()]
        self.assertEqual(ops, [("list_claims", "ok"), ("run_golden_eval", "ok")])
        self.assertEqual(self.records()[1]["result"]["gate"], "PASS")

    def test_a_live_brain_logs_its_token_usage(self):
        def completion(**kw):
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="A car was struck."))],
                                   usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=120))

        brain = LiteLLMBrain("openai/test", completion=completion)
        with mock.patch.object(cli, "make_brain", return_value=brain):
            rc, _ = self.run_cli("run", "--claim", CLEAN, "--brain", "litellm")
        self.assertEqual(rc, 0)
        (rec,) = self.records()
        self.assertEqual(rec["brain"], "litellm:openai/test")
        self.assertGreaterEqual(rec["tokens"]["calls"], 2)
        self.assertEqual(rec["tokens"]["total_tokens"], 120 * rec["tokens"]["calls"])
        self.assertEqual(rec["tokens"]["input_tokens"], 100 * rec["tokens"]["calls"])

    def test_a_brain_that_cannot_start_is_logged(self):
        with mock.patch.dict(os.environ, {"CLAIMSENSE_LITELLM_MODEL": ""}), mock.patch("claimsense_agent.brain.load_litellm_env"):
            rc, _ = self.run_cli("run", "--claim", CLEAN, "--brain", "litellm")
        self.assertEqual(rc, 4)
        (rec,) = self.records()
        self.assertEqual(rec["status"], "error")
        self.assertIn("BRAIN ERROR", rec["error"])

    def test_an_unwritable_audit_log_fails_the_command(self):
        with mock.patch.dict(os.environ, {"CLAIMSENSE_AUDIT_LOG": self._dir.name}):  # a directory
            rc, out = self.run_cli("run", "--claim", CLEAN, "--mock")
        self.assertEqual(rc, 6)
        self.assertIn("AUDIT ERROR", out)

    def test_a_write_to_the_api_is_refused_when_its_intent_cannot_be_logged(self):
        with mock.patch.dict(os.environ, {"CLAIMSENSE_AUDIT_LOG": self._dir.name, "CLAIMSENSE_BASE_URL": "http://127.0.0.1:9/api/v1", "CLAIMSENSE_API_KEY": "k"}), \
                mock.patch.object(cli, "run_pipeline", side_effect=AssertionError("the pipeline must not run")):
            rc, out = self.run_cli("run", "--claim", CLEAN, "--mock", "--api", "--write")
        self.assertEqual(rc, 6)
        self.assertIn("Nothing was recorded", out)

    def test_audit_command_verifies_and_detects_tampering(self):
        self.run_cli("run", "--claim", CLEAN, "--mock")
        self.run_cli("run", "--claim", CLEAN, "--mock")
        rc, out = self.run_cli("audit", "verify")
        self.assertEqual(rc, 0)
        self.assertIn("2 records", out)
        text = self.path.read_text(encoding="utf-8").replace("AUTO_APPROVE", "DENY_ALL", 1)
        self.path.write_text(text, encoding="utf-8")
        rc, out = self.run_cli("audit", "verify")
        self.assertEqual(rc, 1)
        self.assertIn("AUDIT FAILED", out)

    def test_audit_tail_and_summary(self):
        self.run_cli("run", "--claim", CLEAN, "--mock")
        rc, out = self.run_cli("audit", "tail", "-n", "5")
        self.assertEqual(rc, 0)
        self.assertIn("triage_claim", out)
        rc, out = self.run_cli("audit", "summary")
        self.assertEqual(json.loads(out)["entries"], 1)


class McpAuditTest(AuditCase):
    def call(self, name, arguments=None):
        return m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}})

    def init(self):
        return m.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                         "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "claude-code", "version": "9.9"}}})

    def test_the_session_records_who_connected(self):
        self.assertIn("result", self.init())
        (rec,) = self.records()
        self.assertEqual((rec["event"], rec["operation"], rec["source"]), ("session", "initialize", "mcp"))
        self.assertEqual(rec["actor"]["client"], {"name": "claude-code", "version": "9.9", "protocol": "2025-06-18"})
        self.assertTrue(rec["actor"]["os_user"])

    def test_every_tool_call_is_logged_with_the_client_identity(self):
        self.init()
        self.call("list_claims")
        self.call("get_claim", {"claim_id": CLEAN})
        r = self.call("triage_claim", {"claim_id": CLEAN})
        self.assertFalse(r["result"]["isError"])
        recs = self.records()
        self.assertEqual([x["operation"] for x in recs], ["initialize", "list_claims", "get_claim", "triage_claim"])
        triage = recs[-1]
        self.assertEqual(triage["actor"]["client"]["name"], "claude-code")
        self.assertEqual((triage["status"], triage["result"]["queue"], triage["result"]["payable_usd"]), ("ok", "AUTO_APPROVE", 2700))
        self.assertTrue(triage["steps"])
        self.assertEqual(triage["trace_id"], r["result"]["structuredContent"]["trace_id"])  # the client and the log can be matched
        self.assertEqual(recs[1]["result"], {"count": 20})
        self.assertEqual(recs[2]["claim_id"], CLEAN)
        self.assertTrue(audit.verify(self.path)["ok"])

    def test_token_usage_is_logged_and_returned(self):
        def completion(**kw):
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="A car was struck."))],
                                   usage=SimpleNamespace(prompt_tokens=80, completion_tokens=10, total_tokens=90))

        with mock.patch.object(m, "make_brain", return_value=LiteLLMBrain("openai/test", completion=completion)):
            r = self.call("triage_claim", {"claim_id": CLEAN, "brain": "litellm"})["result"]
        (rec,) = self.records()
        calls = rec["tokens"]["calls"]
        self.assertGreaterEqual(calls, 2)
        self.assertEqual(rec["tokens"]["total_tokens"], 90 * calls)
        self.assertEqual(r["structuredContent"]["usage"]["total_tokens"], 90 * calls)
        self.assertEqual(rec["brain"], "litellm:openai/test")

    def test_failures_denials_and_bad_input_are_logged(self):
        self.call("triage_claim", {"claim_id": "CLM-0000-0000"})
        self.call("get_claim", {"claim_id": "../../etc/passwd"})
        self.call("get_claim", {"claim_id": CLEAN, "admin": True})
        self.call("get_decision", {"claim_id": CLEAN})  # csv backend: needs the API
        self.call("run_golden_eval", {"brain": "litellm"})  # live eval not allowed
        with self.assertRaises(ValueError):
            self.call_raw("nope")
        statuses = [(r["operation"], r["status"]) for r in self.records()]
        self.assertEqual(statuses, [("triage_claim", "not_found"), ("get_claim", "invalid"), ("get_claim", "invalid"),
                                    ("get_decision", "invalid"), ("run_golden_eval", "refused"), ("nope", "invalid")])

    def call_raw(self, name):
        return m._call_tool({"name": name, "arguments": {}})

    def test_golden_eval_is_logged_with_its_result(self):
        self.call("run_golden_eval")
        (rec,) = self.records()
        self.assertEqual((rec["event"], rec["result"]["gate"], rec["result"]["cases"]), ("eval", "PASS", len(load_golden()["cases"])))

    def test_the_log_holds_no_claim_text_prompts_or_keys(self):
        marker = "ZEBRA-MARKER-9137 the other driver admitted fault"
        bundle = m._repo().get_claim_bundle(CLEAN)
        bundle["claim"]["incident_description"] = marker
        with mock.patch.dict(os.environ, {"CLAIMSENSE_API_KEY": "sk-super-secret-key-123456"}), \
                mock.patch.object(type(m._repo()), "get_claim_bundle", return_value=bundle):
            self.call("get_claim", {"claim_id": CLEAN})
            self.call("triage_claim", {"claim_id": CLEAN, "include_trace": True})
        text = self.path.read_text(encoding="utf-8")
        for secret in ("ZEBRA-MARKER", "super-secret", "admitted fault", "incident_description", "recommendation\":"):
            self.assertNotIn(secret, text)

    def test_a_result_is_withheld_when_it_cannot_be_logged(self):
        with mock.patch.dict(os.environ, {"CLAIMSENSE_AUDIT_LOG": self._dir.name}):
            r = self.call("triage_claim", {"claim_id": CLEAN})["result"]
        self.assertTrue(r["isError"])
        self.assertIn("AUDIT UNAVAILABLE", r["content"][0]["text"])
        self.assertNotIn("structuredContent", r)  # nothing leaked

    def test_a_session_is_refused_when_the_log_is_unwritable(self):
        with mock.patch.dict(os.environ, {"CLAIMSENSE_AUDIT_LOG": self._dir.name}):
            r = self.init()
        self.assertEqual(r["error"]["code"], -32603)

    def test_recording_to_the_api_does_not_run_if_its_intent_cannot_be_logged(self):
        class Fake:
            backend = "api"
            writes = 0

            def _get(self, path):
                return {"adjuster": "alice", "role": "agent"}

            def write_triage_result(self, *a, **k):
                Fake.writes += 1

        with mock.patch.dict(os.environ, {"CLAIMSENSE_MCP_BACKEND": "api", "CLAIMSENSE_AUDIT_LOG": self._dir.name}), \
                mock.patch.dict(m._repo_cache, {"api": Fake()}), \
                mock.patch.object(m, "run_pipeline", side_effect=AssertionError("must not run")):
            r = self.call("record_triage_result", {"claim_id": CLEAN})["result"]
        self.assertTrue(r["isError"])
        self.assertIn("The operation was not run", r["content"][0]["text"])
        self.assertEqual(Fake.writes, 0)

    def test_api_calls_record_the_principal_behind_the_key(self):
        class Fake:
            backend = "api"

            def _get(self, path):
                if path == "/me":
                    return {"adjuster": "alice", "role": "agent"}
                return {"claim_id": CLEAN, "queue": "SIU_REVIEW", "payable_usd": None, "trace_id": "trace_abc"}

        with mock.patch.dict(os.environ, {"CLAIMSENSE_MCP_BACKEND": "api"}), mock.patch.dict(m._repo_cache, {"api": Fake()}):
            self.call("get_triage_result", {"claim_id": CLEAN})
        (rec,) = self.records()
        self.assertEqual(rec["actor"]["api_principal"], {"adjuster": "alice", "role": "agent"})
        self.assertEqual((rec["backend"], rec["result"]["queue"], rec["result"]["trace_id"]), ("api", "SIU_REVIEW", "trace_abc"))

    def test_an_unreachable_api_still_gets_audited(self):
        class Fake:
            backend = "api"

            def _get(self, path):
                if path == "/me":
                    raise ConnectionError("down")
                raise PermissionError("403 forbidden")

        with mock.patch.dict(os.environ, {"CLAIMSENSE_MCP_BACKEND": "api"}), mock.patch.dict(m._repo_cache, {"api": Fake()}):
            self.call("get_triage_result", {"claim_id": CLEAN})
        (rec,) = self.records()
        self.assertEqual(rec["status"], "denied")
        self.assertEqual(rec["actor"]["api_principal"], {"error": "ConnectionError"})


class StdioAuditTest(AuditCase):
    def test_a_real_session_leaves_a_verifiable_log(self):
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "stdio-test", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "triage_claim", "arguments": {"claim_id": CLEAN}}},
        ]
        p = subprocess.run([sys.executable, str(ROOT / "agent" / "run_mcp.py")], input="".join(json.dumps(x) + "\n" for x in msgs),
                           capture_output=True, text=True, env={**os.environ}, timeout=120, cwd=str(ROOT))
        self.assertEqual(p.returncode, 0, p.stderr)
        [json.loads(line) for line in p.stdout.splitlines() if line.strip()]
        self.assertEqual([r["operation"] for r in self.records()], ["initialize", "triage_claim"])
        self.assertEqual(self.records()[1]["actor"]["client"]["name"], "stdio-test")
        self.assertTrue(audit.verify(self.path)["ok"])


if __name__ == "__main__":
    unittest.main()
