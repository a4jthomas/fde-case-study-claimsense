"""The write-back: record a triage result on the claim exactly once.

Contract: claimsense-engagement/milestone/04-integration-contracts.md.

The agent only recommends. This module is how that recommendation is recorded on the
claims system. It never releases a payment.

Idempotency key = sha256(claim_id : input_hash : rules_version : result_hash)

* ``input_hash``     the facts the decision used (claim, policy, documents), without the
                     claim ``version`` so a re-run on unchanged facts maps to the same key.
* ``rules_version``  a hash of the rules and agent code, plus the brain name, so a change
                     to a threshold or a different model is a different write.
* ``result_hash``    the result itself, without ``trace_id``. A live model can word the same
                     facts differently on a re-run; that is a different result, not a conflict.

A retry sends the identical body, so it maps to the identical key and cannot double-write.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
RULE_FILES = ["rules.py", "guardrail.py", "agents/triage.py", "agents/evidence.py", "agents/coverage.py", "agents/handoff.py"]


class WriteRejected(Exception):
    """The claims system refused the write. Do not retry unless a subclass says so."""

    def __init__(self, status: int, code: str, message: str = ""):
        super().__init__(f"{status} {code}: {message}" if message else f"{status} {code}")
        self.status, self.code, self.message = status, code, message


class StaleVersion(WriteRejected):
    """The claim changed since it was read. Re-read, re-run, write again."""


class HumanDecisionPresent(WriteRejected):
    """A person already decided this claim. The agent stops."""


class KeyReused(WriteRejected):
    """The same key was used for a different result. Never retried; escalate to a human."""


class InvalidResult(WriteRejected):
    """The server rejected the body (422). A bug or an invariant the agent broke."""


class WriteUnavailable(Exception):
    """The write could not be completed after bounded retries (network, 429 or 503)."""


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def input_hash(bundle: dict[str, Any]) -> str:
    claim = {k: v for k, v in bundle["claim"].items() if k != "version"}
    return _sha(_canon({"claim": claim, "policy": bundle.get("policy"), "documents": bundle.get("documents", [])}))


def result_hash(body: dict[str, Any]) -> str:
    return _sha(_canon({k: v for k, v in body.items() if k != "trace_id"}))


def idempotency_key(claim_id: str, in_hash: str, rules_ver: str, res_hash: str) -> str:
    return _sha(f"{claim_id}:{in_hash}:{rules_ver}:{res_hash}")


def rules_version(brain_name: str = "mock") -> str:
    """Changes whenever a threshold, rule or guardrail changes, or the brain does."""
    h = hashlib.sha256()
    for rel in RULE_FILES:
        h.update(rel.encode())
        h.update((PACKAGE_DIR / rel).read_bytes().replace(b"\r\n", b"\n"))  # same hash on Windows and Linux
    return f"rules-{h.hexdigest()[:12]}+{brain_name}"


def build_triage_result(
    payload: dict[str, Any], *, total_loss: bool, trace_id: str, rules_ver: str
) -> dict[str, Any]:
    """The request body: the handoff payload plus the fields the contract adds."""
    return {
        "claim_id": payload["claim_id"],
        "trace_id": trace_id,
        "rules_version": rules_ver,
        "queue": payload["queue"],
        "category": payload["category"],
        "coverage_verdict": payload["coverage_verdict"],
        "total_loss": total_loss,
        "payable_usd": payload["payable_usd"],
        "payment_status": payload["payment_status"],
        "recommendation": payload["recommendation"],
        "citations": list(payload["citations"]),
        "reasons": list(payload["reasons"]),
        "missing_documents": list(payload["missing_documents"]),
        "pending_documents": list(payload["pending_documents"]),
        "confidence": payload["confidence"],
    }
