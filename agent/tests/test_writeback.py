"""The agent's write-back: deterministic keys, retry rules, and the pipeline over a live API."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "src"))
sys.path.insert(0, str(ROOT / "platform" / "api"))

from claimsense_agent import writeback as wb  # noqa: E402
from claimsense_agent.data import ApiRepo, CsvRepo  # noqa: E402
from claimsense_agent.pipeline import run_pipeline  # noqa: E402
from claimsense_agent.trace import Tracer  # noqa: E402
from claimsense_api.keys import mint  # noqa: E402
from claimsense_api.server import make_server  # noqa: E402

CLAIM = "CLM-2024-1800"


def quiet(repo, claim=CLAIM, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        return run_pipeline(repo, claim, tracer=Tracer(), write_back=True, **kw)


class KeyTest(unittest.TestCase):
    def setUp(self):
        self.bundle = CsvRepo().get_claim_bundle(CLAIM)
        self.body = {"claim_id": CLAIM, "trace_id": "t1", "queue": "AUTO_APPROVE", "recommendation": "x"}

    def key(self, bundle=None, body=None, rules="r1"):
        bundle, body = bundle or self.bundle, body or self.body
        return wb.idempotency_key(CLAIM, wb.input_hash(bundle), rules, wb.result_hash(body))

    def test_same_facts_same_key(self):
        self.assertEqual(self.key(), self.key())

    def test_claim_version_does_not_change_the_key(self):
        moved = {**self.bundle, "claim": {**self.bundle["claim"], "version": 9}}
        self.assertEqual(self.key(), self.key(bundle=moved))

    def test_trace_id_does_not_change_the_key(self):
        self.assertEqual(self.key(), self.key(body={**self.body, "trace_id": "t2"}))

    def test_changed_facts_rules_or_result_change_the_key(self):
        other = {**self.bundle, "claim": {**self.bundle["claim"], "estimate_usd": 1}}
        self.assertNotEqual(self.key(), self.key(bundle=other))
        self.assertNotEqual(self.key(), self.key(rules="r2"))
        self.assertNotEqual(self.key(), self.key(body={**self.body, "recommendation": "y"}))

    def test_rules_version_names_the_brain(self):
        self.assertTrue(wb.rules_version("mock").endswith("+mock"))
        self.assertNotEqual(wb.rules_version("mock"), wb.rules_version("bedrock:x"))


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, body):
    return urllib.error.HTTPError("http://x", code, "err", {}, io.BytesIO(json.dumps(body).encode()))


class RetryTest(unittest.TestCase):
    def repo(self):
        r = ApiRepo("http://x/api/v1", "key")
        self.sleeps = []
        r._sleep = self.sleeps.append
        return r

    def call(self, repo, *effects):
        body = {"claim_id": CLAIM}
        with mock.patch("urllib.request.urlopen", side_effect=list(effects)) as m:
            try:
                return repo.write_triage_result(body, claim_version=1, key="K"), m
            except Exception as e:  # noqa: BLE001
                return e, m

    def test_503_then_success_retries_with_the_same_key(self):
        ok = FakeResponse(json.dumps({"replayed": False, "result_id": "TR-1", "claim_version": 2}).encode())
        res, m = self.call(self.repo(), http_error(503, {"code": "STORE_UNAVAILABLE"}), ok)
        self.assertEqual(res["result_id"], "TR-1")
        self.assertEqual(m.call_count, 2)
        keys = {c.args[0].get_header("Idempotency-key") for c in m.call_args_list}
        self.assertEqual(keys, {"K"})
        self.assertEqual(len(self.sleeps), 1)

    def test_gives_up_after_three_attempts(self):
        res, m = self.call(self.repo(), *[http_error(429, {}) for _ in range(3)])
        self.assertIsInstance(res, wb.WriteUnavailable)
        self.assertEqual(m.call_count, 3)

    def test_network_errors_are_retried(self):
        res, m = self.call(self.repo(), *[urllib.error.URLError("down") for _ in range(3)])
        self.assertIsInstance(res, wb.WriteUnavailable)
        self.assertEqual(m.call_count, 3)

    def test_definite_refusals_are_never_retried(self):
        cases = [
            (409, "STALE_VERSION", wb.StaleVersion),
            (409, "HUMAN_DECISION_PRESENT", wb.HumanDecisionPresent),
            (409, "IDEMPOTENCY_KEY_REUSED", wb.KeyReused),
            (422, "INVALID_BODY", wb.InvalidResult),
            (403, "FORBIDDEN", PermissionError),
            (404, "NOT_FOUND", KeyError),
        ]
        for status, code, exc in cases:
            res, m = self.call(self.repo(), http_error(status, {"code": code, "message": "m"}))
            self.assertIsInstance(res, exc, code)
            self.assertEqual(m.call_count, 1, code)
        self.assertEqual(self.sleeps, [])


class PipelineWriteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        keys = t / "keys.json"
        self.alice = mint("alice", "adjuster", keys)       # a person: may decide, may not write results
        self.agent = mint("alice", "agent", keys)          # the agent acting for alice
        self.srv = make_server(0, keys_path=keys, state_path=t / "state.jsonl")
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}/api/v1"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def repo(self):
        return ApiRepo(self.base, self.agent)

    def test_first_run_records_second_run_replays(self):
        self.assertEqual(quiet(self.repo()).write_status, "recorded")
        self.assertEqual(quiet(self.repo()).write_status, "replayed")  # new trace_id, same facts: same key
        self.assertEqual(len(self.srv.store.results[CLAIM]), 1)

    def test_the_stored_result_matches_the_decision(self):
        sc = quiet(self.repo())
        stored = self.srv.store.latest_result(CLAIM)
        self.assertEqual(stored["queue"], sc.queue)
        self.assertEqual(stored["payment_status"], "AUTO_APPROVED_WITHIN_AUTHORITY")

    def test_every_queue_is_accepted_by_the_server(self):
        # one claim per route through the handoff, written for real
        for cid in self.repo().available_claims():
            sc = quiet(self.repo(), cid)
            self.assertIn(sc.write_status, ("recorded", "replayed"), f"{cid} -> {sc.queue}")

    def test_a_human_decision_stops_the_agent(self):
        import json as _json
        import urllib.request as _rq
        req = _rq.Request(f"{self.base}/claims/{CLAIM}/decision", data=_json.dumps({"decision": "DENIED"}).encode(),
                          method="PUT", headers={"Authorization": f"Bearer {self.alice}", "Content-Type": "application/json"})
        with _rq.urlopen(req) as r:  # a person decides through the real endpoint
            self.assertEqual(r.status, 200)
        self.assertEqual(quiet(self.repo()).write_status, "human_decision_present")
        self.assertNotIn(CLAIM, self.srv.store.results)

    def test_a_claim_that_moved_is_reported_stale(self):
        self.srv.store.claims[CLAIM]["version"] += 1
        repo = self.repo()
        real = repo.get_claim_bundle

        def old_read(cid):
            b = real(cid)
            b["claim"]["version"] -= 1  # the agent read before the claim moved
            return b

        repo.get_claim_bundle = old_read
        self.assertEqual(quiet(repo).write_status, "stale_version")

    def test_a_persons_key_cannot_write_a_result_and_says_why(self):
        with self.assertRaises(PermissionError) as cm:
            ApiRepo(self.base, self.alice).write_triage_result({"claim_id": CLAIM}, claim_version=1, key="K")
        self.assertIn("agent key", str(cm.exception))

    def test_csv_backend_cannot_write(self):
        self.assertEqual(quiet(CsvRepo()).write_status, "unsupported")

    def test_a_500_from_the_server_is_a_status_not_a_crash(self):
        # Found by the incident drill: a broken release answered 500, which escaped as a traceback,
        # so no audit record was written and the agent-side alert never fired.
        repo = self.repo()
        repo.write_triage_result = mock.Mock(side_effect=wb.WriteRejected(500, "ERROR", "boom"))
        self.assertEqual(quiet(repo).write_status, "unavailable")
        repo.write_triage_result = mock.Mock(side_effect=wb.WriteRejected(400, "BAD", "no"))
        self.assertEqual(quiet(repo).write_status, "rejected")

    def test_a_500_is_mapped_to_a_rejection_by_the_client(self):
        res, m = RetryTest().call(RetryTest().repo(), http_error(500, {"code": "INTERNAL"}))
        self.assertIsInstance(res, wb.WriteRejected)
        self.assertEqual(res.status, 500)
        self.assertEqual(m.call_count, 1)


class CliTest(unittest.TestCase):
    def test_write_without_api_is_refused(self):
        env_cli = [sys.executable, "-m", "claimsense_agent", "run", "--claim", CLAIM, "--write"]
        r = subprocess.run(env_cli, cwd=ROOT / "agent", capture_output=True, text=True,
                           env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "agent" / "src")})
        self.assertEqual(r.returncode, 2)
        self.assertIn("needs --api", r.stderr)


if __name__ == "__main__":
    unittest.main()
