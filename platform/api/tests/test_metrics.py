import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claimsense_api import metrics as mx  # noqa: E402
from claimsense_api.keys import mint  # noqa: E402
from claimsense_api.server import make_server  # noqa: E402


class RegistryTest(unittest.TestCase):
    def test_counter_histogram_gauge_render_in_prometheus_text(self):
        r = mx.Registry()
        c = r.add(mx.Counter("t_total", "a counter", ("a",)))
        c.inc("x")
        c.inc("x", by=2)
        h = r.add(mx.Histogram("d_seconds", "a histogram", ("op",), (0.1, 1)))
        h.observe(0.05, "o")
        h.observe(2, "o")
        r.add(mx.GaugeFunc("g", "a gauge", lambda: {("q",): 3}, ("queue",)))
        text = r.render()
        self.assertIn('t_total{a="x"} 3', text)
        self.assertIn('d_seconds_bucket{op="o",le="0.1"} 1', text)
        self.assertIn('d_seconds_bucket{op="o",le="1"} 1', text)
        self.assertIn('d_seconds_bucket{op="o",le="+Inf"} 2', text)
        self.assertIn('d_seconds_count{op="o"} 2', text)
        self.assertIn('g{queue="q"} 3', text)
        self.assertIn("# TYPE d_seconds histogram", text)

    def test_label_values_are_escaped(self):
        c = mx.Counter("t_total", "h", ("a",))
        c.inc('x"y\\z\nw')
        self.assertIn('t_total{a="x\\"y\\\\z\\nw"} 1', "\n".join(c.render()))

    def test_a_failing_gauge_does_not_break_the_scrape(self):
        def boom():
            raise RuntimeError("x")

        self.assertIn("# TYPE g gauge", "\n".join(mx.GaugeFunc("g", "h", boom).render()))

    def test_action_label_is_bounded(self):
        self.assertEqual(mx.bounded_action("claim.read"), "claim.read")
        self.assertEqual(mx.bounded_action("unrouted.propfind"), "unrouted")
        self.assertEqual(mx.bounded_action("claim.propfind"), "claim.other")


class MetricsEndpointTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        keys = Path(cls.tmp.name) / "keys.json"
        cls.audit = Path(cls.tmp.name) / "audit.jsonl"
        cls.alice = mint("alice", "adjuster", keys)
        cls.agent = mint("alice", "agent", keys)
        cls.lead = mint("lead", "lead", keys)
        cls.observer = mint("prometheus", "observer", keys)
        cls.srv = make_server(0, keys_path=keys, audit_path=cls.audit, state_path=Path(cls.tmp.name) / "state.jsonl")
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}/api/v1"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def call(self, path, key=None, method="GET", headers=None, body=None):
        req = urllib.request.Request(self.base + path, method=method, data=body)
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read().decode(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), e.headers

    def metrics(self):
        status, text, _ = self.call("/metrics", self.observer)
        self.assertEqual(status, 200)
        return text

    def sample(self, text, name, **labels):
        for line in text.splitlines():
            if line.startswith(name + "{") or line.startswith(name + " "):
                if all(f'{k}="{v}"' in line for k, v in labels.items()):
                    return float(line.rsplit(" ", 1)[1])
        return None

    # -- who may read it --------------------------------------------------
    def test_no_key_and_wrong_key_are_401(self):
        self.assertEqual(self.call("/metrics")[0], 401)
        self.assertEqual(self.call("/metrics", "clmsn_nope")[0], 401)

    def test_adjuster_and_agent_are_refused(self):
        for key in (self.alice, self.agent):
            status, body, _ = self.call("/metrics", key)
            self.assertEqual(status, 403)
            self.assertIn("ROLE_NOT_ALLOWED", body)

    def test_lead_and_observer_may_read(self):
        for key in (self.lead, self.observer):
            status, text, headers = self.call("/metrics", key)
            self.assertEqual(status, 200)
            self.assertTrue(headers["Content-Type"].startswith("text/plain"))
            self.assertIn("claimsense_api_http_requests_total", text)

    # -- what an observer may NOT do --------------------------------------
    def test_observer_sees_no_claim_data_and_writes_nothing(self):
        for path in ("/claims", "/claims/CLM-2024-1800", "/claims/CLM-2024-1800/documents", "/policies/POL-TXA-88000",
                     "/claims/CLM-2024-1800/triage-result", "/claims/CLM-2024-1800/decision"):
            self.assertEqual(self.call(path, self.observer)[0], 403, path)
        self.assertEqual(self.call("/me", self.observer)[0], 200)
        status, body, _ = self.call("/claims/CLM-2024-1800/decision", self.observer, "PUT", {"Content-Type": "application/json"},
                                    json.dumps({"decision": "APPROVED"}).encode())
        self.assertEqual(status, 403)
        status, body, _ = self.call("/claims/CLM-2024-1800/triage-result", self.observer, "PUT",
                                    {"Idempotency-Key": "k", "If-Match": "1", "Content-Type": "application/json"}, b"{}")
        self.assertEqual(status, 403)

    # -- what it contains -------------------------------------------------
    def test_requests_are_counted_by_action_method_and_status(self):
        before = self.sample(self.metrics(), "claimsense_api_http_requests_total", action="claim.read", method="GET", status="200") or 0
        self.call("/claims/CLM-2024-1800", self.lead)
        after = self.sample(self.metrics(), "claimsense_api_http_requests_total", action="claim.read", method="GET", status="200")
        self.assertEqual(after, before + 1)

    def test_denials_and_auth_failures_are_counted(self):
        claims = json.loads(self.call("/claims", self.lead)[1])["claims"]
        not_alices = next(c["claim_id"] for c in claims if c["assigned_adjuster"] != "alice")
        text = self.metrics()
        denied = self.sample(text, "claimsense_api_access_decisions_total", decision="deny", role="adjuster") or 0
        missing = self.sample(text, "claimsense_api_auth_failures_total", credential="missing") or 0
        self.assertEqual(self.call(f"/claims/{not_alices}", self.alice)[0], 403)
        self.assertEqual(self.call("/claims")[0], 401)
        text = self.metrics()
        self.assertEqual(self.sample(text, "claimsense_api_access_decisions_total", decision="deny", role="adjuster"), denied + 1)
        self.assertEqual(self.sample(text, "claimsense_api_auth_failures_total", credential="missing"), missing + 1)

    def test_request_duration_histogram_is_recorded(self):
        self.call("/health")
        text = self.metrics()
        self.assertIsNotNone(self.sample(text, "claimsense_api_request_duration_seconds_count", action="health.read"))
        self.assertIsNotNone(self.sample(text, "claimsense_api_request_duration_seconds_bucket", action="health.read", le="+Inf"))

    def test_state_gauges(self):
        text = self.metrics()
        self.assertEqual(self.sample(text, "claimsense_api_claims"), 20)
        self.assertEqual(self.sample(text, "claimsense_api_policies"), 15)
        self.assertEqual(self.sample(text, "claimsense_api_keys", role="observer"), 1)
        self.assertEqual(self.sample(text, "claimsense_api_up"), 1)

    def test_unknown_methods_and_paths_do_not_grow_the_label_set(self):
        for i in range(5):
            self.call(f"/no/such/route/{i}", self.lead)
            self.call(f"/claims/CLM-2024-1800", self.lead, "PROPFIND")
        text = self.metrics()
        actions = set(re.findall(r'claimsense_api_http_requests_total\{action="([^"]+)"', text))
        self.assertTrue(all("no/such" not in a and "CLM-" not in a for a in actions), actions)
        self.assertIn("unrouted", actions)

    def test_the_output_carries_no_claim_data_names_or_keys(self):
        self.call("/claims/CLM-2024-1800", self.lead)
        text = self.metrics()
        for secret in ("CLM-2024", "POL-", "alice", "Morrison", self.lead, self.observer, "127.0.0.1"):
            self.assertNotIn(secret, text, secret)

    # -- it is audited like any other call --------------------------------
    def test_a_scrape_is_audited_with_user_action_and_resource(self):
        status, _, headers = self.call("/metrics", self.observer)
        rid = headers["X-Request-Id"]
        lines = [json.loads(x) for x in self.audit.read_text(encoding="utf-8").splitlines()]
        (rec,) = [x for x in lines if x["request_id"] == rid]
        self.assertEqual((rec["user"], rec["role"], rec["action"], rec["resource"], rec["decision"]),
                         ("prometheus", "observer", "metrics.read", "service:metrics", "allow"))

    def test_a_refused_scrape_is_audited_too(self):
        status, _, headers = self.call("/metrics", self.alice)
        rec = [json.loads(x) for x in self.audit.read_text(encoding="utf-8").splitlines() if headers["X-Request-Id"] in x][0]
        self.assertEqual((status, rec["decision"], rec["action"]), (403, "deny", "metrics.read"))


class TripwireOnWritesTest(unittest.TestCase):
    """Triage-write outcomes are counted (created, replayed, refusal codes)."""

    def test_writes_are_counted_by_outcome(self):
        with tempfile.TemporaryDirectory() as d:
            keys = Path(d) / "keys.json"
            agent, obs = mint("alice", "agent", keys), mint("prom", "observer", keys)
            srv = make_server(0, keys_path=keys, audit_path=Path(d) / "a.jsonl", state_path=Path(d) / "s.jsonl")
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{srv.server_address[1]}/api/v1"
            try:
                req = urllib.request.Request(base + "/claims/CLM-2024-1800/triage-result", method="PUT", data=b"{}")
                for k, v in {"Authorization": f"Bearer {agent}", "Idempotency-Key": "k1", "If-Match": "1", "Content-Type": "application/json"}.items():
                    req.add_header(k, v)
                try:
                    urllib.request.urlopen(req)
                except urllib.error.HTTPError as e:
                    self.assertEqual(e.code, 422)  # empty body is invalid; the request is still counted
                req = urllib.request.Request(base + "/metrics", headers={"Authorization": f"Bearer {obs}"})
                text = urllib.request.urlopen(req).read().decode()
                self.assertIn('claimsense_api_http_requests_total{action="triage_result.write",method="PUT",status="422"} 1', text)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
