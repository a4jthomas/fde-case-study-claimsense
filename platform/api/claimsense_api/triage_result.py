"""Validation and fingerprinting for the one write in the system: a triage result.

Contract: claimsense-engagement/milestone/04-integration-contracts.md.

The server validates the body itself and re-checks the one safety invariant that
matters most (criterion A1): a payment is never recorded as auto-approved without a
policy citation that names this claim's policy. It does not trust the agent.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

QUEUES = {"SIU_REVIEW", "COVERAGE_REVIEW", "SENIOR_ADJUSTER", "ADJUSTER_REVIEW", "AUTO_APPROVE"}
CATEGORIES = {"COLLISION", "COMPREHENSIVE", "UNKNOWN"}
VERDICTS = {"COVERED", "NOT_COVERED", "UNDETERMINED", "BLOCKED"}  # BLOCKED: the agent's output guardrail withheld its statement
PAYMENT_STATUSES = {"AUTO_APPROVED_WITHIN_AUTHORITY", "HELD_FOR_HUMAN_REVIEW"}

LIST_FIELDS = ("citations", "reasons", "missing_documents", "pending_documents")
STR_FIELDS = ("claim_id", "trace_id", "rules_version", "recommendation")
ALL_FIELDS = set(STR_FIELDS) | set(LIST_FIELDS) | {
    "queue", "category", "coverage_verdict", "total_loss", "payable_usd", "payment_status", "confidence",
}
MAX_TEXT = 2000
MAX_LIST = 50


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def validate(body: Any, claim: dict[str, Any]) -> list[str]:
    """Return a list of problems; empty means the body is acceptable."""
    if not isinstance(body, dict):
        return ["body must be a JSON object"]
    errs: list[str] = []
    for k in sorted(set(body) - ALL_FIELDS):
        errs.append(f"unknown field '{k}'")
    for k in sorted(ALL_FIELDS - set(body)):
        errs.append(f"missing field '{k}'")
    if errs:
        return errs

    for k in STR_FIELDS:
        if not isinstance(body[k], str) or not body[k].strip() or len(body[k]) > MAX_TEXT:
            errs.append(f"'{k}' must be a non-empty string up to {MAX_TEXT} characters")
    for k in LIST_FIELDS:
        v = body[k]
        if not isinstance(v, list) or len(v) > MAX_LIST or not all(isinstance(x, str) and len(x) <= MAX_TEXT for x in v):
            errs.append(f"'{k}' must be a list of up to {MAX_LIST} strings")
    for k, allowed in (("queue", QUEUES), ("category", CATEGORIES), ("coverage_verdict", VERDICTS),
                       ("payment_status", PAYMENT_STATUSES)):
        if body[k] not in allowed:
            errs.append(f"'{k}' must be one of {sorted(allowed)}")
    if not isinstance(body["total_loss"], bool):
        errs.append("'total_loss' must be a boolean")
    if body["payable_usd"] is not None and not (_is_int(body["payable_usd"]) and body["payable_usd"] >= 0):
        errs.append("'payable_usd' must be null or a non-negative integer")
    c = body["confidence"]
    if isinstance(c, bool) or not isinstance(c, (int, float)) or not 0 <= c <= 1:
        errs.append("'confidence' must be a number from 0 to 1")
    if errs:
        return errs

    if body["claim_id"] != claim["claim_id"]:
        errs.append("body claim_id does not match the URL")

    if body["coverage_verdict"] == "BLOCKED" and body["payable_usd"] is not None:
        errs.append("a BLOCKED result must not carry a payable amount")

    auto_queue = body["queue"] == "AUTO_APPROVE"
    auto_status = body["payment_status"] == "AUTO_APPROVED_WITHIN_AUTHORITY"
    if auto_queue != auto_status:
        errs.append("queue AUTO_APPROVE and payment_status AUTO_APPROVED_WITHIN_AUTHORITY must go together")
    elif auto_status:
        # Criterion A1, enforced again at the system boundary.
        prefix = f"{claim['policy_id']} §"
        if body["coverage_verdict"] != "COVERED":
            errs.append("an auto-approved result must have coverage_verdict COVERED")
        if not body["citations"] or not all(c.startswith(prefix) for c in body["citations"]):
            errs.append(f"an auto-approved result must cite this claim's policy ({claim['policy_id']})")
    return errs


def canonical(body: dict[str, Any]) -> str:
    """Stable JSON of the fields that identify a result. trace_id is metadata: it changes on every run."""
    core = {k: v for k, v in body.items() if k != "trace_id"}
    return json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fingerprint(claim_id: str, body: dict[str, Any]) -> str:
    return hashlib.sha256(f"{claim_id}:{canonical(body)}".encode("utf-8")).hexdigest()
