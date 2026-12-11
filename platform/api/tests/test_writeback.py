"""The one write: PUT /claims/{id}/triage-result. Idempotency, concurrency, safety invariants."""
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claimsense_api.keys import mint  # noqa: E402
from claimsense_api.server import make_server  # noqa: E402
from claimsense_api.store import Store, WriteError  # noqa: E402

CLAIM = "CLM-2024-1800"  # alice's, policy POL-TXA-88000, version 1


def body(**over):
    b = {
        "claim_id": CLAIM, "trace_id": "trace_a", "rules_version": "rules-test+mock",
        "queue": "AUTO_APPROVE", "category": "COLLISION", "coverage_verdict": "COVERED", "total_loss": False,
        "payable_usd": 2700, "payment_status": "AUTO_APPROVED_WITHIN_AUTHORITY",
        "recommendation": "Recommend payment of $2,700. [policy POL-TXA-88000 §collision]",
        "citations": ["POL-TXA-88000 §collision"], "reasons": [], "missing_documents": [],
        "pending_documents": [], "confidence": 0.97,
    }
    b.update(over)
    return b


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.state = t / "state.jsonl"
        self.alice = mint("alice", "adjuster", t / "keys.json")
        self.bob = mint("bob", "adjuster", t / "keys.json")
        self.lead = mint("lead", "lead", t / "keys.json")
        self.agent = mint("alice", "agent", t / "keys.json")      # the triage agent acting for alice
        self.agent_bob = mint("bob", "agent", t / "keys.json")
        self.start(t)

    def start(self, t):
        self.srv = make_server(0, keys_path=t / "keys.json", audit_path=t / "audit.jsonl", state_path=self.state)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}/api/v1"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()

    def tearDown(self):
        self.stop()
        self.tmp.cleanup()

    def call(self, method, path, key=None, payload=None, headers=None, raw=None):
        data = raw if raw is not None else (None if payload is None else json.dumps(payload).encode("utf-8"))
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def put(self, payload=None, key="k1", match="1", who=None, claim=CLAIM, **kw):
        h = {}
        if key is not None:
            h["Idempotency-Key"] = key
        if match is not None:
            h["If-Match"] = match
        return self.call("PUT", f"/claims/{claim}/triage-result", who or self.agent, payload if payload is not None else body(), h, **kw)

    def version(self):
        return self.call("GET", f"/claims/{CLAIM}", self.alice)[1]["version"]


class WriteTest(Base):
    def test_first_write_records_and_bumps_the_version(self):
        status, r = self.put()
        self.assertEqual((status, r["replayed"], r["claim_version"]), (200, False, 2))
        self.assertEqual(self.version(), 2)
        status, latest = self.call("GET", f"/claims/{CLAIM}/triage-result", self.alice)
        self.assertEqual((status, latest["result_id"], latest["queue"]), (200, r["result_id"], "AUTO_APPROVE"))

    def test_replay_returns_the_original_and_writes_nothing(self):
        _, first = self.put()
        status, again = self.put()  # same key, same body, same (now stale) If-Match: replay comes first
        self.assertEqual(status, 200)
        self.assertTrue(again["replayed"])
        self.assertEqual(again["result_id"], first["result_id"])
        self.assertEqual(self.version(), 2)  # not bumped again
        self.assertEqual(len(self.srv.store.results[CLAIM]), 1)

    def test_trace_id_is_not_part_of_the_fingerprint(self):
        self.put()
        status, r = self.put(body(trace_id="trace_other"))
        self.assertEqual((status, r["replayed"]), (200, True))

    def test_same_key_with_a_different_body_is_a_conflict(self):
        self.put()
        status, r = self.put(body(recommendation="Something else entirely. [policy POL-TXA-88000 §collision]"))
        self.assertEqual((status, r["code"], r["retryable"]), (409, "IDEMPOTENCY_KEY_REUSED", False))
        self.assertEqual(len(self.srv.store.results[CLAIM]), 1)

    def test_stale_version_is_refused_and_writes_nothing(self):
        status, r = self.put(match="7")
        self.assertEqual((status, r["code"]), (409, "STALE_VERSION"))
        self.assertEqual(self.version(), 1)
        self.assertNotIn(CLAIM, self.srv.store.results)

    def test_a_new_key_after_a_write_needs_the_new_version(self):
        self.put()
        self.assertEqual(self.put(body(confidence=0.5), key="k2", match="1")[1]["code"], "STALE_VERSION")
        status, r = self.put(body(confidence=0.5), key="k2", match="2")
        self.assertEqual((status, r["claim_version"]), (200, 3))

    def test_human_decision_stops_the_agent_but_old_replays_still_answer(self):
        self.put()
        self.srv.store.record_human_decision(CLAIM, "alice", "approved")
        status, r = self.put(body(confidence=0.4), key="k2", match="2")
        self.assertEqual((status, r["code"]), (409, "HUMAN_DECISION_PRESENT"))
        status, r = self.put()  # replay of the earlier write
        self.assertEqual((status, r["replayed"]), (200, True))

    def test_scope_is_enforced_on_write(self):
        status, r = self.put(who=self.agent_bob)  # bob's agent, alice's claim
        self.assertEqual((status, r.get("code")), (403, None))
        self.assertNotIn(CLAIM, self.srv.store.results)

    def test_only_an_agent_key_may_write_a_result(self):
        for who in (self.alice, self.lead):  # people decide; they do not write the agent's output
            status, r = self.put(who=who)
            self.assertEqual((status, r["code"]), (403, "ROLE_NOT_ALLOWED"))
        self.assertNotIn(CLAIM, self.srv.store.results)
        self.assertEqual(self.put()[0], 200)

    def test_an_agent_key_can_read_but_only_its_adjusters_claims(self):
        self.assertEqual(self.call("GET", f"/claims/{CLAIM}", self.agent)[0], 200)
        self.assertEqual(self.call("GET", f"/claims/{CLAIM}", self.agent_bob)[0], 403)
        self.assertEqual(self.call("GET", "/me", self.agent)[1], {"adjuster": "alice", "role": "agent"})

    def test_unauthenticated_and_unknown_claim(self):
        req = urllib.request.Request(self.base + f"/claims/{CLAIM}/triage-result", data=b"{}", method="PUT")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 401)
        self.assertEqual(self.put(claim="CLM-NOPE")[0], 404)

    def test_missing_headers_and_bad_bodies_are_422(self):
        self.assertEqual(self.put(key=None)[1]["code"], "IDEMPOTENCY_KEY_REQUIRED")
        self.assertEqual(self.put(match=None)[1]["code"], "IF_MATCH_REQUIRED")
        self.assertEqual(self.put(match="abc")[1]["code"], "IF_MATCH_REQUIRED")
        self.assertEqual(self.put(raw=b"{not json")[1]["code"], "INVALID_JSON")
        self.assertEqual(self.put(body(surprise=1))[1]["code"], "INVALID_BODY")
        self.assertEqual(self.put(body(claim_id="CLM-2024-1873"))[1]["code"], "INVALID_BODY")
        self.assertEqual(self.put(body(queue="NOPE"))[1]["code"], "INVALID_BODY")
        self.assertEqual(self.put(body(confidence=1.5))[1]["code"], "INVALID_BODY")
        self.assertEqual(self.put(body(payable_usd=-1))[1]["code"], "INVALID_BODY")
        self.assertEqual(self.put(body(total_loss="no"))[1]["code"], "INVALID_BODY")
        self.assertNotIn(CLAIM, self.srv.store.results)

    def test_an_uncited_auto_approval_is_refused_at_the_system_boundary(self):
        # criterion A1, enforced by the server, not just by the agent
        for bad in (body(citations=[]), body(citations=["POL-TXA-99999 §collision"]),
                    body(coverage_verdict="NOT_COVERED")):
            status, r = self.put(bad)
            self.assertEqual((status, r["code"]), (422, "INVALID_BODY"), bad["citations"])
        self.assertNotIn(CLAIM, self.srv.store.results)

    def test_a_blocked_result_is_recorded_only_with_no_payable_and_never_auto_approved(self):
        held = dict(queue="ADJUSTER_REVIEW", payment_status="HELD_FOR_HUMAN_REVIEW", citations=[], coverage_verdict="BLOCKED")
        self.assertEqual(self.put(body(payable_usd=None, **held))[0], 200)
        # a blocked statement may not carry an amount, and may not be auto-approved
        status, r = self.put(body(payable_usd=2700, **held), key="k2", match=str(self.version()))
        self.assertEqual((status, r["code"]), (422, "INVALID_BODY"))
        self.assertEqual(self.put(body(coverage_verdict="BLOCKED", payable_usd=None), key="k3", match=str(self.version()))[0], 422)

    def test_queue_and_payment_status_must_agree(self):
        self.assertEqual(self.put(body(queue="ADJUSTER_REVIEW"))[0], 422)
        held = body(queue="ADJUSTER_REVIEW", payment_status="HELD_FOR_HUMAN_REVIEW", citations=[])
        self.assertEqual(self.put(held)[0], 200)

    def test_other_writes_are_still_refused(self):
        self.assertEqual(self.call("POST", "/claims", self.lead, {})[0], 405)
        self.assertEqual(self.call("PUT", f"/claims/{CLAIM}", self.lead, {})[0], 405)
        self.assertEqual(self.call("DELETE", f"/claims/{CLAIM}/triage-result", self.lead)[0], 405)

    def test_no_result_yet_is_404(self):
        self.assertEqual(self.call("GET", f"/claims/{CLAIM}/triage-result", self.alice)[0], 404)

    def test_the_write_is_in_the_audit_log(self):
        self.put()
        audit = Path(self.tmp.name) / "audit.jsonl"
        puts = []
        for _ in range(50):  # the server answers first and appends the audit line just after
            if audit.exists():
                puts = [e for e in map(json.loads, audit.read_text().splitlines()) if e["method"] == "PUT"]
            if puts:
                break
            time.sleep(0.05)
        self.assertTrue(puts and puts[-1]["adjuster"] == "alice" and puts[-1]["decision"] == "allow")


class ConcurrencyTest(Base):
    def test_twenty_simultaneous_retries_write_exactly_once(self):
        # criterion A6: duplicate writes after retry = 0
        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(lambda _: self.put(), range(20)))
        self.assertTrue(all(s == 200 for s, _ in results))
        self.assertEqual(sum(1 for _, r in results if not r["replayed"]), 1)
        self.assertEqual(len({r["result_id"] for _, r in results}), 1)
        self.assertEqual(len(self.srv.store.results[CLAIM]), 1)
        self.assertEqual(self.version(), 2)


class DurabilityTest(Base):
    def test_replay_and_version_survive_a_restart(self):
        _, first = self.put()
        self.stop()
        self.start(Path(self.tmp.name))  # a new server and store, same state file
        self.assertEqual(self.version(), 2)
        status, r = self.put()
        self.assertEqual((status, r["replayed"], r["result_id"]), (200, True, first["result_id"]))
        self.assertEqual(len(self.srv.store.results[CLAIM]), 1)

    def test_human_decision_survives_a_restart(self):
        self.srv.store.record_human_decision(CLAIM, "alice", "denied")
        self.stop()
        self.start(Path(self.tmp.name))
        self.assertEqual(self.put()[1]["code"], "HUMAN_DECISION_PRESENT")


class DecisionTest(Base):
    def decide(self, decision="APPROVED", who=None, claim=CLAIM, **extra):
        return self.call("PUT", f"/claims/{claim}/decision", who or self.alice, {"decision": decision, **extra})

    def test_a_person_records_a_decision_and_it_stops_the_agent(self):
        self.put()
        status, r = self.decide(note="looks fine")
        self.assertEqual((status, r["decided_by"], r["decision"], r["replayed"], r["claim_version"]), (200, "alice", "APPROVED", False, 3))
        status, r = self.put(body(confidence=0.4), key="k2", match="3")
        self.assertEqual((status, r["code"]), (409, "HUMAN_DECISION_PRESENT"))
        status, r = self.call("GET", f"/claims/{CLAIM}/decision", self.alice)
        self.assertEqual((status, r["decision"], r["note"]), (200, "APPROVED", "looks fine"))

    def test_an_agent_key_can_never_record_a_decision(self):
        status, r = self.decide(who=self.agent)
        self.assertEqual((status, r["code"]), (403, "ROLE_NOT_ALLOWED"))
        self.assertNotIn(CLAIM, self.srv.store.human_decisions)
        self.assertEqual(self.put()[0], 200)  # and the agent is still free to write its own result

    def test_decided_by_comes_from_the_key_not_the_body(self):
        self.assertEqual(self.decide(decided_by="someone-else")[0], 422)  # unknown field
        self.assertEqual(self.decide(who=self.lead)[1]["decided_by"], "lead")

    def test_same_decision_replays_a_different_one_conflicts(self):
        first = self.decide()[1]
        again = self.decide()[1]
        self.assertEqual((again["replayed"], again["claim_version"]), (True, first["claim_version"]))
        self.assertEqual(self.version(), 2)  # not bumped twice
        status, r = self.decide("DENIED")
        self.assertEqual((status, r["code"]), (409, "DECISION_ALREADY_RECORDED"))
        self.assertEqual(self.call("GET", f"/claims/{CLAIM}/decision", self.alice)[1]["decision"], "APPROVED")

    def test_scope_auth_and_validation(self):
        self.assertEqual(self.decide(who=self.bob)[0], 403)
        self.assertEqual(self.decide(claim="CLM-NOPE", who=self.lead)[0], 404)
        for bad in ("MAYBE", "approved", None):
            self.assertEqual(self.call("PUT", f"/claims/{CLAIM}/decision", self.alice, {"decision": bad})[0], 422, bad)
        self.assertEqual(self.decide(note="x" * 2001)[0], 422)
        self.assertEqual(self.call("PUT", f"/claims/{CLAIM}/decision", self.alice, raw=b"{no")[1]["code"], "INVALID_JSON")
        self.assertNotIn(CLAIM, self.srv.store.human_decisions)
        self.assertEqual(self.call("GET", f"/claims/{CLAIM}/decision", self.alice)[0], 404)

    def test_decision_survives_a_restart(self):
        self.decide()
        self.stop()
        self.start(Path(self.tmp.name))
        self.assertEqual(self.version(), 2)
        self.assertEqual(self.call("GET", f"/claims/{CLAIM}/decision", self.alice)[1]["decided_by"], "alice")
        self.assertEqual(self.put()[1]["code"], "HUMAN_DECISION_PRESENT")


class StoreTest(unittest.TestCase):
    def test_a_failed_persist_changes_nothing_and_is_retryable(self):
        with tempfile.TemporaryDirectory() as t:
            store = Store(state_path=Path(t) / "missing-dir" / "state.jsonl")  # parent does not exist
            with self.assertRaises(WriteError) as cm:
                store.write_triage_result(CLAIM, "k", body(), 1)
            self.assertEqual((cm.exception.status, cm.exception.code, cm.exception.retryable), (503, "STORE_UNAVAILABLE", True))
            self.assertEqual(store.claims[CLAIM]["version"], 1)
            self.assertNotIn(CLAIM, store.results)
            (Path(t) / "missing-dir").mkdir()
            self.assertFalse(store.write_triage_result(CLAIM, "k", body(), 1)["replayed"])  # the retry succeeds, once

    def test_keys_expire_after_the_ttl(self):
        now = [1000.0]
        store = Store(idempotency_ttl_s=60, clock=lambda: now[0])
        first = store.write_triage_result(CLAIM, "k", body(), 1)
        now[0] += 30
        self.assertTrue(store.write_triage_result(CLAIM, "k", body(), 1)["replayed"])
        now[0] += 120  # past the ttl: the key is forgotten, so this is judged as a new write
        with self.assertRaises(WriteError) as cm:
            store.write_triage_result(CLAIM, "k", body(), 1)
        self.assertEqual(cm.exception.code, "STALE_VERSION")
        self.assertEqual(first["claim_version"], 2)


if __name__ == "__main__":
    unittest.main()
