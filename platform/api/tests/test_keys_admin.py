"""The key commands: add-user, list and revoke, and that the old flags still work.

Checked here: a new user's key works and only its hash is stored; a revoked key stops working after the API restarts and its
siblings keep working; the last lead cannot be removed by accident; every change is written to the key-admin audit file
without any key in it; a crash while writing never leaves a half file."""
import contextlib
import http.client
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claimsense_api import keys as K  # noqa: E402
from claimsense_api.server import make_server  # noqa: E402


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = K.main(list(argv))
        except SystemExit as e:  # argparse errors
            code = e.code
    return code, out.getvalue(), err.getvalue()


def key_from(output):
    return next(line.split("=", 1)[1].split()[0] for line in output.splitlines() if line.startswith("CLAIMSENSE_API_KEY_"))


def status(srv, key):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    c.request("GET", "/api/v1/me", headers={"Authorization": f"Bearer {key}"} if key else {})
    return c.getresponse().status


class Serving:
    """An API on the keys file as it is right now (the API reads the file only at start, like the real one)."""
    def __init__(self, keys, audit):
        self.srv = make_server(0, keys_path=keys, audit_path=audit)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def __enter__(self):
        return self.srv

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()


class KeyAdminTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.keys = str(self.d / "keys.json")
        self.api_audit = self.d / "audit.jsonl"
        self.admin_audit = self.d / "key-admin-audit.jsonl"
        self.lead = K.mint("lead", "lead", self.keys)

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_user_makes_a_working_key_and_stores_only_the_hash(self):
        code, out, _ = run("add-user", "--adjuster", "carol", "--role", "adjuster", "--keys-file", self.keys)
        self.assertEqual(code, 0)
        key = key_from(out)
        self.assertNotIn(key, Path(self.keys).read_text(encoding="utf-8"))
        self.assertIn(K.hash_key(key), Path(self.keys).read_text(encoding="utf-8"))
        with Serving(self.keys, self.api_audit) as srv:
            self.assertEqual(status(srv, key), 200)
            self.assertEqual(status(srv, key + "x"), 401)

    def test_add_user_refuses_a_bad_role_and_a_bad_name(self):
        self.assertNotEqual(run("add-user", "--adjuster", "carol", "--role", "root", "--keys-file", self.keys)[0], 0)
        code, _, err = run("add-user", "--adjuster", "../etc", "--keys-file", self.keys)
        self.assertEqual(code, 1)
        self.assertIn("adjuster name", err)
        self.assertEqual(len(K.load_keys(self.keys)), 1)  # only the lead

    def test_revoke_stops_the_key_after_a_restart_and_leaves_the_others(self):
        a = key_from(run("add-user", "--adjuster", "carol", "--role", "adjuster", "--keys-file", self.keys)[1])
        b = key_from(run("add-user", "--adjuster", "dave", "--role", "adjuster", "--keys-file", self.keys)[1])
        code, out, _ = run("revoke", "--adjuster", "carol", "--keys-file", self.keys)
        self.assertEqual(code, 0)
        self.assertIn("revoked 1 key", out)
        with Serving(self.keys, self.api_audit) as srv:  # a restarted API
            self.assertEqual(status(srv, a), 401)
            self.assertEqual(status(srv, b), 200)
            self.assertEqual(status(srv, self.lead), 200)

    def test_revoke_all_seats_or_one_seat(self):
        run("add-user", "--adjuster", "alice", "--role", "adjuster", "--keys-file", self.keys)
        run("add-user", "--adjuster", "alice", "--role", "agent", "--keys-file", self.keys)
        code, out, _ = run("revoke", "--adjuster", "alice", "--role", "agent", "--keys-file", self.keys)
        self.assertEqual(code, 0)
        left = [(e["adjuster"], e["role"]) for e in K.load_keys(self.keys).values()]
        self.assertIn(("alice", "adjuster"), left)
        self.assertNotIn(("alice", "agent"), left)
        run("revoke", "--adjuster", "alice", "--keys-file", self.keys)
        self.assertNotIn("alice", [e["adjuster"] for e in K.load_keys(self.keys).values()])

    def test_rotating_a_key_retires_only_the_old_one(self):
        old = key_from(run("add-user", "--adjuster", "carol", "--keys-file", self.keys)[1])
        new = key_from(run("add-user", "--adjuster", "carol", "--keys-file", self.keys)[1])
        self.assertEqual(run("revoke", "--adjuster", "carol", "--hash-prefix", "abc", "--keys-file", self.keys)[0], 1)  # too short
        self.assertEqual(run("revoke", "--adjuster", "carol", "--hash-prefix", "ffffffff", "--keys-file", self.keys)[0], 1)  # no such key
        code, out, _ = run("revoke", "--adjuster", "carol", "--hash-prefix", K.hash_key(old)[:8], "--keys-file", self.keys)
        self.assertEqual(code, 0)
        with Serving(self.keys, self.api_audit) as srv:
            self.assertEqual(status(srv, old), 401)
            self.assertEqual(status(srv, new), 200)
        last = json.loads(self.admin_audit.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(last["hash_prefix"], K.hash_key(old)[:8])

    def test_revoking_someone_who_has_no_key_is_an_error_and_changes_nothing(self):
        before = Path(self.keys).read_text(encoding="utf-8")
        code, _, err = run("revoke", "--adjuster", "nobody", "--keys-file", self.keys)
        self.assertEqual(code, 1)
        self.assertIn("no key for adjuster", err)
        self.assertEqual(Path(self.keys).read_text(encoding="utf-8"), before)
        self.assertFalse(self.admin_audit.exists())  # nothing happened, nothing recorded

    def test_the_last_lead_cannot_be_removed_by_accident(self):
        code, _, err = run("revoke", "--adjuster", "lead", "--keys-file", self.keys)
        self.assertEqual(code, 1)
        self.assertIn("last 'lead'", err)
        self.assertEqual(len(K.load_keys(self.keys)), 1)
        run("add-user", "--adjuster", "boss", "--role", "lead", "--keys-file", self.keys)
        self.assertEqual(run("revoke", "--adjuster", "lead", "--keys-file", self.keys)[0], 0)  # fine once another lead exists
        self.assertEqual(run("revoke", "--adjuster", "boss", "--keys-file", self.keys, "--force")[0], 0)

    def test_every_change_is_audited_with_the_operator_and_no_key(self):
        out = run("add-user", "--adjuster", "carol", "--keys-file", self.keys)[1]
        key = key_from(out)
        run("revoke", "--adjuster", "carol", "--keys-file", self.keys)
        text = self.admin_audit.read_text(encoding="utf-8")
        self.assertNotIn(key, text)
        self.assertNotIn(K.hash_key(key), text)  # a short prefix only
        lines = [json.loads(x) for x in text.splitlines()]
        self.assertEqual([x["action"] for x in lines], ["add-user", "revoke"])
        self.assertEqual(lines[0]["adjuster"], "carol")
        self.assertTrue(lines[0]["operator"] and lines[0]["ts"])
        self.assertEqual(lines[0]["key_hash_prefix"], K.hash_key(key)[:8])
        self.assertEqual(lines[1]["removed"][0]["key_hash_prefix"], K.hash_key(key)[:8])

    def test_list_shows_names_roles_and_a_short_prefix_never_a_key(self):
        key = key_from(run("add-user", "--adjuster", "carol", "--keys-file", self.keys)[1])
        code, out, _ = run("list", "--keys-file", self.keys)
        self.assertEqual(code, 0)
        self.assertIn("carol", out)
        self.assertIn(K.hash_key(key)[:8], out)
        self.assertNotIn(K.hash_key(key)[:20], out)
        self.assertNotIn(key, out)
        self.assertIn("2 keys", out)

    def test_a_failed_write_leaves_the_old_file_intact(self):
        before = Path(self.keys).read_text(encoding="utf-8")
        real = K.os.replace
        K.os.replace = lambda *a: (_ for _ in ()).throw(OSError("disk full"))
        try:
            with self.assertRaises(OSError):
                K.mint("carol", "adjuster", self.keys)
        finally:
            K.os.replace = real
        self.assertEqual(Path(self.keys).read_text(encoding="utf-8"), before)
        json.loads(before)

    def test_the_old_flags_still_work(self):
        code, out, _ = run("--adjuster", "erin", "--role", "agent", "--keys-file", self.keys)
        self.assertEqual(code, 0)
        self.assertIn("CLAIMSENSE_API_KEY_ERIN_AGENT=", out)
        code, out, _ = run("--demo", "--keys-file", self.keys)
        self.assertEqual(code, 0)
        self.assertEqual(out.count("CLAIMSENSE_API_KEY_"), 5)
        self.assertNotEqual(run("--keys-file", self.keys)[0], 0)  # nothing asked for


if __name__ == "__main__":
    unittest.main()
