import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claimsense_api.keys import mint  # noqa: E402
from claimsense_api.server import make_server  # noqa: E402


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        keys = Path(cls.tmp.name) / "keys.json"
        cls.audit = Path(cls.tmp.name) / "audit.jsonl"
        cls.alice = mint("alice", "adjuster", keys)
        cls.bob = mint("bob", "adjuster", keys)
        cls.lead = mint("lead", "lead", keys)
        cls.srv = make_server(0, keys_path=keys, audit_path=cls.audit)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}/api/v1"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def get(self, path, key=None):
        req = urllib.request.Request(self.base + path)
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_health_needs_no_key(self):
        status, body = self.get("/health")
        self.assertEqual((status, body["claims"], body["policies"]), (200, 20, 15))

    def test_no_key_is_401(self):
        self.assertEqual(self.get("/claims")[0], 401)

    def test_bad_key_is_401(self):
        self.assertEqual(self.get("/claims", "clmsn_nope")[0], 401)

    def test_two_analyst_rbac_200_then_403(self):
        # the same request with two identities: one 200, one 403
        self.assertEqual(self.get("/claims/CLM-2024-1800", self.alice)[0], 200)
        self.assertEqual(self.get("/claims/CLM-2024-1800", self.bob)[0], 403)

    def test_list_is_scoped(self):
        self.assertEqual(self.get("/claims", self.alice)[1]["count"], 6)
        self.assertEqual(self.get("/claims", self.bob)[1]["count"], 3)
        self.assertEqual(self.get("/claims", self.lead)[1]["count"], 20)

    def test_documents_scoped(self):
        self.assertEqual(len(self.get("/claims/CLM-2024-1800/documents", self.alice)[1]["documents"]), 5)
        self.assertEqual(self.get("/claims/CLM-2024-1800/documents", self.bob)[0], 403)

    def test_policy_scoped(self):
        self.assertEqual(self.get("/policies/POL-TXA-88000", self.alice)[0], 200)
        self.assertEqual(self.get("/policies/POL-TXA-88000", self.bob)[0], 403)
        self.assertEqual(self.get("/policies/POL-TXA-88000", self.lead)[0], 200)

    def test_unknown_is_404(self):
        self.assertEqual(self.get("/claims/CLM-NOPE", self.lead)[0], 404)

    def test_types(self):
        c = self.get("/claims/CLM-2024-1800", self.alice)[1]
        self.assertIs(c["injuries_reported"], False)
        self.assertIs(c["police_report_filed"], True)
        self.assertEqual(c["repair_estimate_usd"], 3200)
        p = self.get("/policies/POL-TXA-88339", self.lead)[1]
        self.assertIsNone(p["collision_deductible_usd"])
        self.assertIs(p["collision_coverage"], False)

    def test_read_only(self):
        req = urllib.request.Request(self.base + "/claims", method="POST", headers={"Authorization": f"Bearer {self.lead}"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 405)

    def test_audit_log_records_allow_and_deny(self):
        self.get("/claims/CLM-2024-1800", self.bob)
        lines = [json.loads(x) for x in self.audit.read_text().splitlines()]
        denied = [e for e in lines if e["adjuster"] == "bob" and e["status"] == 403]
        self.assertTrue(denied and denied[-1]["decision"] == "deny")


if __name__ == "__main__":
    unittest.main()
