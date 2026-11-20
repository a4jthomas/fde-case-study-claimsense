"""The agent reading through the REST API as one adjuster (the RBAC door)."""
import contextlib
import io
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent" / "src"))
sys.path.insert(0, str(ROOT / "platform" / "api"))

from claimsense_agent.data import ApiRepo, CsvRepo  # noqa: E402
from claimsense_agent.pipeline import run_pipeline  # noqa: E402
from claimsense_agent.trace import Tracer  # noqa: E402
from claimsense_api.keys import mint  # noqa: E402
from claimsense_api.server import make_server  # noqa: E402


class ApiRepoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        keys = Path(cls.tmp.name) / "keys.json"
        cls.alice, cls.bob = mint("alice", "adjuster", keys), mint("bob", "adjuster", keys)
        cls.srv = make_server(0, keys_path=keys)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}/api/v1"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def test_api_bundle_equals_csv_bundle(self):
        api = ApiRepo(self.base, self.alice).get_claim_bundle("CLM-2024-1800")
        csv_ = CsvRepo().get_claim_bundle("CLM-2024-1800")
        self.assertEqual(api["claim"], csv_["claim"])
        self.assertEqual(api["policy"], csv_["policy"])
        self.assertEqual(api["documents"], csv_["documents"])

    def test_same_decision_over_api(self):
        repo = ApiRepo(self.base, self.alice)
        with contextlib.redirect_stdout(io.StringIO()):
            sc = run_pipeline(repo, "CLM-2024-1800", tracer=Tracer())
        self.assertEqual(sc.queue, "AUTO_APPROVE")

    def test_other_adjusters_claim_is_denied(self):
        with self.assertRaises(PermissionError):
            ApiRepo(self.base, self.bob).get_claim_bundle("CLM-2024-1800")

    def test_available_claims_is_scoped(self):
        self.assertEqual(len(ApiRepo(self.base, self.alice).available_claims()), 6)


if __name__ == "__main__":
    unittest.main()
