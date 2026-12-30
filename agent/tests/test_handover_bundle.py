"""The handover bundle holds the whole pack and never a secret."""
import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("build_bundle", ROOT / "docs" / "handover" / "tools" / "build_bundle.py")
bb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bb)


class BundleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "bundle.zip"
        cls.names = bb.build(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_it_holds_the_whole_pack(self):
        names = set(self.names)
        for must in ("MANIFEST.md", "01-handover/README.md", "01-handover/markdown/02-runbook.md",
                     "01-handover/markdown/09-engagement-artefacts.md", "01-handover/word/09-Engagement-Artefacts.docx",
                     "02-engagement/DECISIONS.md", "02-engagement/milestone/01-statement-of-work.md",
                     "02-engagement/charter/success-criteria.md", "03-evidence/EVIDENCE_INDEX.md",
                     "03-evidence/18-live-gate-nova-pro-214.txt", "04-demonstration/ClaimSense-Client-Demo.pptx",
                     "05-reference/README-RUN-AND-TEST.md"):
            self.assertIn(must, names)

    def test_it_holds_no_secret_by_name_or_content(self):
        with zipfile.ZipFile(self.out) as z:
            for n in z.namelist():
                if n == "MANIFEST.md":
                    continue
                self.assertFalse(bb.denied(Path(n)), n)
                data = z.read(n)
                if Path(n).suffix.lower() in bb.TEXT_SUFFIXES:
                    text = data.decode("utf-8", errors="ignore")
                    self.assertFalse(any(p.search(text) for p in bb.SECRET_PATTERNS), n)

    def test_the_manifest_matches_the_files(self):
        with zipfile.ZipFile(self.out) as z:
            lines = [l for l in z.read("MANIFEST.md").decode().splitlines() if l.startswith("| ") and "---" not in l][1:]
            listed = {l.split("|")[1].strip(): l.split("|")[3].strip() for l in lines}
            self.assertEqual(set(listed), set(z.namelist()) - {"MANIFEST.md"})
            import hashlib
            for n, digest in listed.items():
                self.assertEqual(hashlib.sha256(z.read(n)).hexdigest(), digest, n)

    def test_a_secret_would_be_refused(self):
        """Mutation check: a file that looks like a key must stop the build."""
        bad = Path(self.tmp.name) / "leak.md"
        bad.write_text("the key is clmsn_" + "A" * 24, encoding="utf-8")
        self.assertTrue(bb.leaks_secret(bad))
        self.assertTrue(bb.denied(Path("deploy/aws/agent-keys.env")))
        self.assertTrue(bb.denied(Path(".run/demo-keys.txt")))
        self.assertTrue(bb.denied(Path("observability/secrets/grafana/admin-password")))
        self.assertTrue(bb.denied(Path("audit/agent-audit.jsonl")))


if __name__ == "__main__":
    unittest.main()
