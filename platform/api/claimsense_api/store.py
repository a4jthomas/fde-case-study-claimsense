"""Store loaded from the seed CSVs, plus the one write: recorded triage results.

Reads come from the CSVs. Writes (triage results, human decisions) live in memory
and, when a state file is given, in an append-only JSON-lines log that is replayed
on start-up, so the 24-hour idempotency window survives a restart.
"""
from __future__ import annotations

import csv
import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .triage_result import fingerprint

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "db" / "seed" / "data"

_INT = {
    "claims": ["vehicle_year", "vehicle_acv_usd", "repair_estimate_usd", "prior_claims_12mo"],
    "policies": ["vehicle_year", "vehicle_acv_usd", "medpay_limit_usd"],
    "documents": ["page_count"],
}
_BOOL = {
    "claims": ["injuries_reported", "police_report_filed"],
    "policies": ["collision_coverage", "comprehensive_coverage"],
    "documents": [],
}
_MONEY_OR_NONE = {"policies": ["collision_deductible_usd", "comprehensive_deductible_usd"]}


def _typed(kind: str, row: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = dict(row)
    for k in _INT[kind]:
        out[k] = int(float(row[k]))
    for k in _BOOL[kind]:
        out[k] = row[k].strip().lower() in {"yes", "true", "1"}
    for k in _MONEY_OR_NONE.get(kind, []):
        out[k] = None if row[k].strip() in {"", "N/A"} else int(float(row[k]))
    if kind == "claims":
        out["fraud_risk_score"] = float(row["fraud_risk_score"])
        out["version"] = 1  # bumped by every recorded triage result; used for If-Match
    return out


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


IDEMPOTENCY_TTL_S = 24 * 3600  # the contract says "at least 24 hours"


class WriteError(Exception):
    """A write the store refuses. Carries the HTTP status and a stable machine code."""

    def __init__(self, status: int, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.status, self.code, self.message, self.retryable = status, code, message, retryable


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(
        self,
        data_dir: str | Path | None = None,
        state_path: str | Path | None = None,
        idempotency_ttl_s: float = IDEMPOTENCY_TTL_S,
        clock: Callable[[], float] = time.time,
    ):
        d = Path(data_dir or DEFAULT_DATA_DIR)
        self.claims = {r["claim_id"]: _typed("claims", r) for r in _read(d / "claimsense_claims.csv")}
        self.policies = {r["policy_id"]: _typed("policies", r) for r in _read(d / "claimsense_policies.csv")}
        self.documents: dict[str, list[dict[str, Any]]] = {}
        for r in _read(d / "claimsense_documents.csv"):
            self.documents.setdefault(r["claim_id"], []).append(_typed("documents", r))

        self.results: dict[str, list[dict[str, Any]]] = {}      # claim_id -> recorded triage results, oldest first
        self.human_decisions: dict[str, dict[str, Any]] = {}    # claim_id -> decision a person already made
        self._idem: dict[str, dict[str, Any]] = {}              # idempotency key -> record
        self.voids: dict[str, list[dict[str, Any]]] = {}        # claim_id -> voids a person recorded, oldest first
        self._voided_upto: dict[str, int] = {}                  # claim_id -> how many of its results (oldest first) are voided
        self._void_by_result: dict[str, dict[str, Any]] = {}    # result_id -> its void record, for an idempotent repeat
        self._lock = threading.RLock()
        self._state_path = Path(state_path) if state_path else None
        self._ttl, self._clock = idempotency_ttl_s, clock
        if self._state_path and self._state_path.exists():
            self._load()

    # -- durability ------------------------------------------------------
    def _load(self) -> None:
        for line in self._state_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                self._apply(json.loads(line))

    def _persist(self, rec: dict[str, Any]) -> None:
        if self._state_path:
            with self._state_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()

    def _apply(self, rec: dict[str, Any]) -> None:
        cid = rec["claim_id"]
        if cid not in self.claims:
            return
        if rec["type"] == "triage_result":
            self.results.setdefault(cid, []).append(rec["result"])
            self.claims[cid]["version"] = rec["claim_version"]
            self._idem[rec["key"]] = {
                "fingerprint": rec["fingerprint"], "claim_id": cid, "at": rec["at"], "response": rec["response"],
            }
        elif rec["type"] == "triage_result_void":
            void = rec["void"]
            voided_ids = {r["result_id"] for r in self.results.get(cid, [])[: rec["upto"]]}
            self._voided_upto[cid] = rec["upto"]
            self.voids.setdefault(cid, []).append(void)
            self._void_by_result[void["result_id"]] = {**void, "claim_id": cid, "claim_version": rec["claim_version"]}
            self.claims[cid]["version"] = rec["claim_version"]
            # the voided results' idempotency keys must not replay: a re-run on unchanged facts is a fresh write
            for k in [k for k, v in self._idem.items() if v["claim_id"] == cid and v["response"].get("result_id") in voided_ids]:
                del self._idem[k]
        elif rec["type"] == "human_decision":
            self.human_decisions[cid] = rec["decision"]
            if "claim_version" in rec:  # older state logs carry no version
                self.claims[cid]["version"] = rec["claim_version"]

    def _prune(self, now: float) -> None:
        for k in [k for k, v in self._idem.items() if now - v["at"] > self._ttl]:
            del self._idem[k]

    # -- human decisions (the claims system owns these; this is the hook) --
    def record_human_decision(self, claim_id: str, decided_by: str, decision: str, note: str = "") -> dict[str, Any]:
        """A person's decision. First one wins; repeating it is a replay; a different one is a conflict.

        Natural idempotency: the same decision twice changes nothing, so no key is needed.
        Persist first, apply second, like the triage write. Bumps the claim version, so an
        agent holding an older version is refused as well as by HUMAN_DECISION_PRESENT.
        """
        with self._lock:
            existing = self.human_decisions.get(claim_id)
            if existing is not None:
                if existing["decision"] == decision:
                    return {"claim_id": claim_id, **existing, "replayed": True, "claim_version": self.claims[claim_id]["version"]}
                raise WriteError(409, "DECISION_ALREADY_RECORDED",
                                 f"{existing['decided_by']} already recorded {existing['decision']} on this claim")
            version = self.claims[claim_id]["version"] + 1
            rec = {
                "type": "human_decision", "claim_id": claim_id, "claim_version": version,
                "decision": {"decided_by": decided_by, "decision": decision, "note": note, "at": _iso(self._clock())},
            }
            try:
                self._persist(rec)
            except OSError as e:
                raise WriteError(503, "STORE_UNAVAILABLE", f"could not persist the decision: {e}", retryable=True) from e
            self._apply(rec)
            return {"claim_id": claim_id, **rec["decision"], "replayed": False, "claim_version": version}

    def latest_result(self, claim_id: str) -> dict[str, Any] | None:
        """The newest result that has not been voided, or None."""
        with self._lock:
            rs = self.results.get(claim_id)
            return dict(rs[-1]) if rs and len(rs) > self._voided_upto.get(claim_id, 0) else None

    def latest_void(self, claim_id: str) -> dict[str, Any] | None:
        with self._lock:
            vs = self.voids.get(claim_id)
            return dict(vs[-1]) if vs else None

    def void_triage_result(self, claim_id: str, result_id: str, voided_by: str, reason: str) -> dict[str, Any]:
        """A person voids the agent's latest result, so the claim is 'not triaged' again and the agent may write a fresh one.

        Append-only: the result and the void both stay in the state log; nothing is deleted. The caller names the exact
        result it reviewed, so a newer result is never voided by mistake. Repeating a void for the same result is a replay.
        A claim a person has already decided is never touched. Bumps the claim version, so an agent holding an older version
        is refused until it reads the claim again. Persist first, apply second, like the other writes.
        """
        with self._lock:
            seen = self._void_by_result.get(result_id)
            if seen and seen["claim_id"] == claim_id:
                return {"claim_id": claim_id, "result_id": result_id, "voided_by": seen["voided_by"], "voided_at": seen["at"],
                        "reason": seen["reason"], "replayed": True, "claim_version": self.claims[claim_id]["version"]}
            if claim_id in self.human_decisions:
                raise WriteError(409, "HUMAN_DECISION_PRESENT", "a person has already decided this claim, so the recommendation is part of the record")
            latest = self.latest_result(claim_id)
            if latest is None:
                raise WriteError(404, "NO_RESULT_TO_VOID", "this claim has no active triage result")
            if latest["result_id"] != result_id:
                raise WriteError(409, "RESULT_NOT_LATEST", f"the latest result is {latest['result_id']}, not {result_id}; read it again before voiding")
            version = self.claims[claim_id]["version"] + 1
            void = {"result_id": result_id, "voided_by": voided_by, "reason": reason, "at": _iso(self._clock())}
            rec = {"type": "triage_result_void", "claim_id": claim_id, "claim_version": version,
                   "upto": len(self.results[claim_id]), "void": void}
            try:
                self._persist(rec)
            except OSError as e:
                raise WriteError(503, "STORE_UNAVAILABLE", f"could not persist the void: {type(e).__name__}", True) from e
            self._apply(rec)
            return {"claim_id": claim_id, "result_id": result_id, "voided_by": voided_by, "voided_at": void["at"], "reason": reason,
                    "replayed": False, "claim_version": version}

    # -- the one write ---------------------------------------------------
    def write_triage_result(self, claim_id: str, key: str, body: dict[str, Any], if_match: int) -> dict[str, Any]:
        """Record a triage result exactly once.

        Order matters. A replay is answered before the version and human-decision
        checks, so a retry whose original already landed never fails just because the
        claim moved on. Persist first, mutate memory second: a failed write changes nothing.
        """
        with self._lock:
            claim = self.claims[claim_id]
            now = self._clock()
            self._prune(now)
            fp = fingerprint(claim_id, body)

            seen = self._idem.get(key)
            if seen:
                if seen["fingerprint"] != fp or seen["claim_id"] != claim_id:
                    raise WriteError(409, "IDEMPOTENCY_KEY_REUSED", "this Idempotency-Key was used for a different result")
                return {**seen["response"], "replayed": True}

            if claim_id in self.human_decisions:
                raise WriteError(409, "HUMAN_DECISION_PRESENT", "a person has already decided this claim")
            if if_match != claim["version"]:
                raise WriteError(409, "STALE_VERSION", f"claim is at version {claim['version']}, not {if_match}")

            result = {"result_id": "TR-" + uuid.uuid4().hex[:12], "recorded_at": _iso(now), **body}
            new_version = claim["version"] + 1
            response = {
                "claim_id": claim_id, "result_id": result["result_id"], "recorded_at": result["recorded_at"],
                "replayed": False, "claim_version": new_version,
            }
            rec = {
                "type": "triage_result", "claim_id": claim_id, "key": key, "fingerprint": fp, "at": now,
                "claim_version": new_version, "result": result, "response": response,
            }
            try:
                self._persist(rec)
            except OSError as e:
                raise WriteError(503, "STORE_UNAVAILABLE", f"could not persist the result: {type(e).__name__}", True) from e
            self._apply(rec)
            return response
