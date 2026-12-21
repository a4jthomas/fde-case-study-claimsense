"""The trust boundary: every route refuses a request without a valid key, and every call is audited.

Milestone checks covered here:
  * authorisation on every route and every method: no key or a wrong key is 401, before anything else is decided
  * an audit line for every call, granted or denied, carrying user, action and resource (and the reason)
  * the request id returned to the caller is the one written to the audit log
  * no key material ever reaches the audit log
"""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claimsense_api.keys import mint  # noqa: E402
from claimsense_api.server import classify, make_server  # noqa: E402

CLAIM = "CLM-2024-1800"  # assigned to alice
ROUTES = [  # every route the API has, plus ones it does not have
    "/api/v1/me",
    "/api/v1/claims",
    f"/api/v1/claims/{CLAIM}",
    f"/api/v1/claims/{CLAIM}/documents",
    f"/api/v1/claims/{CLAIM}/triage-result",
    f"/api/v1/claims/{CLAIM}/triage-result/void",
    f"/api/v1/claims/{CLAIM}/decision",
    "/api/v1/policies/POL-TXA-88000",
    "/api/v1/no-such-route",
    "/elsewhere",
]
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


class AccessControlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        keys = Path(cls.tmp.name) / "keys.json"
        cls.audit = Path(cls.tmp.name) / "audit.jsonl"
        cls.alice = mint("alice", "adjuster", keys)
        cls.bob = mint("bob", "adjuster", keys)
        cls.lead = mint("lead", "lead", keys)
        cls.alice_agent = mint("alice", "agent", keys)
        cls.srv = make_server(0, keys_path=keys, audit_path=cls.audit)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def call(self, method, path, key=None, headers=None, body=None):
        h = dict(headers or {})
        if key:
            h["Authorization"] = f"Bearer {key}"
        if body is not None:
            h["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
            r = conn.getresponse()
            raw = r.read()
            try:
                parsed = json.loads(raw) if raw else None
            except ValueError:  # the server's own error pages (501 ...) are HTML
                parsed = raw.decode("utf-8", "replace")
            return r.status, dict(r.getheaders()), parsed
        finally:
            conn.close()

    def lines(self):
        return [json.loads(x) for x in self.audit.read_text(encoding="utf-8").splitlines()]

    def entry_for(self, headers):
        rid = headers["X-Request-Id"]
        hits = [e for e in self.lines() if e["request_id"] == rid]
        self.assertEqual(len(hits), 1, f"expected exactly one audit line for request {rid}")
        return hits[0]

    # -- every route, every method, no valid key -> 401 -----------------------
    def test_no_key_is_401_on_every_route_and_method(self):
        for path in ROUTES:
            for method in METHODS:
                with self.subTest(method=method, path=path):
                    status, _, _ = self.call(method, path)
                    self.assertEqual(status, 401)

    def test_wrong_key_is_401_on_every_route_and_method(self):
        for path in ROUTES:
            for method in METHODS:
                with self.subTest(method=method, path=path):
                    status, _, _ = self.call(method, path, "clmsn_not-a-real-key")
                    self.assertEqual(status, 401)

    def test_x_api_key_header_is_checked_too(self):
        self.assertEqual(self.call("GET", "/api/v1/claims", headers={"X-API-Key": "clmsn_wrong"})[0], 401)
        self.assertEqual(self.call("GET", "/api/v1/claims", headers={"X-API-Key": self.lead})[0], 200)

    def test_health_is_the_only_route_without_a_key(self):
        status, _, body = self.call("GET", "/api/v1/health")
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"status", "claims", "policies"})  # counts only, no claim data

    def test_a_valid_key_on_an_unsupported_method_is_405_not_401(self):
        self.assertEqual(self.call("POST", "/api/v1/claims", self.lead)[0], 405)
        self.assertEqual(self.call("DELETE", f"/api/v1/claims/{CLAIM}", self.lead)[0], 405)

    # -- the audit line for every call ----------------------------------------
    def test_granted_call_is_audited_with_user_action_resource(self):
        _, headers, _ = self.call("GET", f"/api/v1/claims/{CLAIM}", self.alice)
        e = self.entry_for(headers)
        self.assertEqual((e["user"], e["role"], e["credential"]), ("alice", "adjuster", "valid"))
        self.assertEqual((e["action"], e["resource"]), ("claim.read", f"claim:{CLAIM}"))
        self.assertEqual((e["status"], e["decision"], e["reason"]), (200, "allow", None))

    def test_refused_call_is_audited_with_user_action_resource_and_reason(self):
        status, headers, _ = self.call("GET", f"/api/v1/claims/{CLAIM}", self.bob)
        self.assertEqual(status, 403)
        e = self.entry_for(headers)
        self.assertEqual((e["user"], e["role"], e["credential"]), ("bob", "adjuster", "valid"))
        self.assertEqual((e["action"], e["resource"]), ("claim.read", f"claim:{CLAIM}"))
        self.assertEqual((e["status"], e["decision"]), (403, "deny"))
        self.assertIn("not assigned", e["reason"])

    def test_missing_and_invalid_credentials_are_audited_without_the_key(self):
        _, h1, _ = self.call("GET", f"/api/v1/claims/{CLAIM}")
        _, h2, _ = self.call("GET", f"/api/v1/claims/{CLAIM}", "clmsn_SECRET-VALUE-THAT-MUST-NOT-BE-LOGGED")
        e1, e2 = self.entry_for(h1), self.entry_for(h2)
        self.assertEqual((e1["user"], e1["credential"], e1["status"], e1["decision"]), (None, "missing", 401, "deny"))
        self.assertEqual((e2["user"], e2["credential"], e2["status"], e2["decision"]), (None, "invalid", 401, "deny"))
        for e in (e1, e2):
            self.assertEqual((e["action"], e["resource"]), ("claim.read", f"claim:{CLAIM}"))
            self.assertIn("unauthorized", e["reason"])
        self.assertNotIn("SECRET-VALUE", self.audit.read_text(encoding="utf-8"))

    def test_no_key_material_in_the_audit_log(self):
        for key in (self.alice, self.bob, self.lead, self.alice_agent):
            self.call("GET", "/api/v1/claims", key)
        text = self.audit.read_text(encoding="utf-8")
        for key in (self.alice, self.bob, self.lead, self.alice_agent):
            self.assertNotIn(key, text)

    def test_write_actions_are_audited_as_writes(self):
        # an agent key may not record a decision; a person may not write a triage result
        s1, h1, _ = self.call("PUT", f"/api/v1/claims/{CLAIM}/decision", self.alice_agent, body={"decision": "APPROVED"})
        s2, h2, _ = self.call("PUT", f"/api/v1/claims/{CLAIM}/triage-result", self.alice, body={})
        self.assertEqual((s1, s2), (403, 403))
        e1, e2 = self.entry_for(h1), self.entry_for(h2)
        self.assertEqual((e1["action"], e1["user"], e1["role"], e1["decision"]), ("decision.write", "alice", "agent", "deny"))
        self.assertIn("ROLE_NOT_ALLOWED", e1["reason"])
        self.assertEqual((e2["action"], e2["user"], e2["role"], e2["decision"]), ("triage_result.write", "alice", "adjuster", "deny"))

    def test_unknown_route_and_unknown_claim_are_audited(self):
        _, h1, _ = self.call("GET", "/api/v1/no-such-route", self.lead)
        s, h2, _ = self.call("GET", "/api/v1/claims/CLM-NOPE", self.lead)
        self.assertEqual(s, 404)
        e1, e2 = self.entry_for(h1), self.entry_for(h2)
        self.assertEqual((e1["action"], e1["status"]), ("unrouted.get", 404))
        self.assertEqual((e2["action"], e2["resource"], e2["status"]), ("claim.read", "claim:CLM-NOPE", 404))

    def test_unsupported_http_methods_are_audited_too(self):
        # TRACE has no handler at all: the server's own 501 must still leave an audit line
        before = len(self.lines())
        status, headers, _ = self.call("TRACE", "/api/v1/claims", self.lead)
        self.assertEqual(status, 501)
        new = self.lines()[before:]
        self.assertEqual(len(new), 1)
        self.assertEqual((new[0]["method"], new[0]["status"], new[0]["decision"]), ("TRACE", 501, "deny"))

    def test_every_call_leaves_exactly_one_line(self):
        before = len(self.lines())
        calls = 0
        for path in ROUTES:
            for method in METHODS:
                for key in (None, self.bob, self.lead):
                    self.call(method, path, key)
                    calls += 1
        self.assertEqual(len(self.lines()) - before, calls)

    def test_request_ids_are_unique_and_returned(self):
        ids = {self.call("GET", "/api/v1/health")[1]["X-Request-Id"] for _ in range(20)}
        self.assertEqual(len(ids), 20)

    def test_an_early_refusal_still_reaches_a_client_that_sent_a_body(self):
        # 401, 403 and 405 are decided before the body matters. If the server answered and closed with the body unread,
        # Windows resets the connection and the client sees ConnectionAbortedError instead of the answer.
        big = {"decision": "APPROVED", "note": "x" * 60000}  # under the 64 KiB limit, so a closed-early connection leaves it unread
        wrong_claim = "CLM-2024-2092"  # alice's, so bob is out of scope
        expected = []
        for _ in range(120):
            expected.append((self.call("PUT", f"/api/v1/claims/{wrong_claim}/decision", self.bob, body=big)[0], 403))
            expected.append((self.call("PUT", f"/api/v1/claims/{wrong_claim}/triage-result/void", self.bob, body=big)[0], 403))
            expected.append((self.call("PUT", f"/api/v1/claims/{wrong_claim}/decision", None, body=big)[0], 401))
            expected.append((self.call("POST", "/api/v1/claims", self.lead, body=big)[0], 405))
            expected.append((self.call("PUT", "/api/v1/nowhere", self.lead, body=big)[0], 405))
        self.assertTrue(all(got == want for got, want in expected), [e for e in expected if e[0] != e[1]][:3])

    def test_a_client_still_sending_its_body_gets_the_answer_not_a_reset(self):
        # Deterministic version of the above: the client sends the head and the first part of the body, pauses, then sends
        # the rest (a slow or large upload). A server that answers 403 and closes without reading the body has closed with
        # data unread, so the rest of the upload hits a reset connection and the client never sees the answer.
        import socket
        import time
        body = json.dumps({"decision": "APPROVED", "note": "x" * 60000}).encode()
        head = (f"PUT /api/v1/claims/CLM-2024-2092/decision HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {self.bob}\r\n"
                f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()
        for _ in range(5):
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
                sock.sendall(head + body[:1000])
                time.sleep(0.25)  # an early-answering server has answered and closed by now
                sock.sendall(body[1000:])
                data = b""
                while chunk := sock.recv(65536):
                    data += chunk
            self.assertTrue(data.startswith(b"HTTP/1."), data[:60])
            self.assertIn(b" 403 ", data.split(b"\r\n", 1)[0])

    def test_an_oversized_body_is_refused_without_being_read(self):
        status, _, parsed = self.call("PUT", f"/api/v1/claims/{CLAIM}/decision", self.alice, body={"decision": "APPROVED", "note": "x" * 70000})
        self.assertEqual((status, parsed["code"]), (422, "BODY_TOO_LARGE"))

    def test_classify(self):
        cases = {
            ("GET", "/api/v1/claims"): ("claims.list", "claims:*"),
            ("GET", f"/api/v1/claims/{CLAIM}?x=1"): ("claim.read", f"claim:{CLAIM}"),
            ("GET", f"/api/v1/claims/{CLAIM}/documents"): ("claim.documents.read", f"claim:{CLAIM}"),
            ("PUT", f"/api/v1/claims/{CLAIM}/triage-result"): ("triage_result.write", f"claim:{CLAIM}"),
            ("PUT", f"/api/v1/claims/{CLAIM}/triage-result/void"): ("triage_result.void.write", f"claim:{CLAIM}"),
            ("GET", "/api/v1/policies/POL-TXA-88000"): ("policy.read", "policy:POL-TXA-88000"),
            ("POST", "/api/v1/claims"): ("claims.create", "claims:*"),
            ("GET", "/api/v1/health"): ("health.read", "service:health"),
            ("GET", "/api/v1/me"): ("identity.read", "identity:self"),
            ("GET", "/etc/passwd"): ("unrouted.get", "path:/etc/passwd"),
        }
        for (method, path), expected in cases.items():
            with self.subTest(method=method, path=path):
                self.assertEqual(classify(method, path), expected)


if __name__ == "__main__":
    unittest.main()
