"""Handoff agent: pick the queue. Priority order, first match wins:

SIU_REVIEW > COVERAGE_REVIEW > SENIOR_ADJUSTER > ADJUSTER_REVIEW > AUTO_APPROVE
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .. import rules
from .coverage import COVERED, NOT_COVERED, CoverageDecision
from .evidence import EvidenceResult
from .triage import TriageResult


@dataclass
class HandoffDecision:
    queue: str
    route_to_human: bool
    reasons: list[str]
    confidence: float
    payload: dict[str, Any] = field(default_factory=dict)


def decide(
    *,
    bundle: dict[str, Any],
    triage: TriageResult,
    evidence: EvidenceResult,
    coverage: CoverageDecision,
    quarantined: bool,
    model_degraded: list[str] | None = None,
    narrative: str | None = None,
    brain: str = "mock",
) -> HandoffDecision:
    model_degraded = model_degraded or []
    claim = bundle["claim"]
    est = claim["repair_estimate_usd"]
    reasons: list[str] = []

    if triage.fraud_score >= rules.SIU_FRAUD_SCORE:
        queue = rules.QUEUE_SIU
        reasons = [f"fraud score {triage.fraud_score:.2f} >= {rules.SIU_FRAUD_SCORE:.2f}"] + [
            f for f in triage.fraud_flags if not f.startswith("fraud score")
        ]
    elif coverage.computed_verdict == NOT_COVERED:
        queue = rules.QUEUE_COVERAGE
        reasons = ["recommended denial needs adjuster confirmation"] + coverage.reasons
    elif triage.injuries or triage.total_loss or est >= rules.SENIOR_ESTIMATE_USD:
        queue = rules.QUEUE_SENIOR
        if triage.injuries:
            reasons.append("injuries reported")
        if triage.total_loss:
            reasons.append(f"total loss ({triage.loss_ratio:.0%} of ACV)")
        if est >= rules.SENIOR_ESTIMATE_USD:
            reasons.append(f"repair estimate ${est:,} >= ${rules.SENIOR_ESTIMATE_USD:,}")
    else:
        if coverage.blocked:
            reasons.append("output guardrail blocked the draft statement")
        if quarantined:
            reasons.append("free text quarantined as possible prompt injection")
        for note in model_degraded:
            reasons.append(note)
        if coverage.computed_verdict not in (COVERED, NOT_COVERED):
            reasons.append("coverage could not be determined")
        if evidence.missing:
            reasons.append("missing documents: " + ", ".join(evidence.missing))
        if evidence.pending:
            reasons.append("documents awaiting OCR: " + ", ".join(evidence.pending))
        if evidence.data_flags:
            reasons.extend(evidence.data_flags)
        if triage.fraud_score >= rules.ELEVATED_FRAUD_SCORE:
            reasons.append(f"elevated fraud score {triage.fraud_score:.2f}")
        if est > rules.AUTO_APPROVE_MAX_ESTIMATE_USD:
            reasons.append(f"repair estimate ${est:,} > ${rules.AUTO_APPROVE_MAX_ESTIMATE_USD:,} auto-approve limit")
        if coverage.computed_verdict == COVERED and coverage.payable_usd == 0:
            reasons.append("nothing payable after deductible; adjuster to confirm closure")
        queue = rules.QUEUE_ADJUSTER if reasons else rules.QUEUE_AUTO

    conf = 1.0 - 0.5 * triage.fraud_score - 0.1 * (len(evidence.missing) + len(evidence.pending))
    conf -= 0.1 * len(evidence.data_flags) + (0.3 if quarantined else 0.0) + (0.3 if coverage.blocked else 0.0)
    conf -= 0.2 if model_degraded else 0.0
    confidence = round(min(0.99, max(0.05, conf)), 2)

    route = queue != rules.QUEUE_AUTO
    payload = {
        "claim_id": claim["claim_id"],
        "policy_id": claim["policy_id"],
        "queue": queue,
        "category": triage.category,
        "coverage_verdict": coverage.verdict,
        "rule_check_verdict": coverage.computed_verdict,
        "recommendation": coverage.statement,
        "recommendation_source": coverage.recommendation_source,
        "verdict_source": coverage.verdict_source,
        "payable_usd": coverage.payable_usd,
        "payment_status": "AUTO_APPROVED_WITHIN_AUTHORITY" if not route else "HELD_FOR_HUMAN_REVIEW",
        # The coverage citation, then every policy clause that was actually retrieved and relied on.
        "citations": [f"{p} §{c}" for p, c in coverage.cited]
        + [f"{claim['policy_id']} §{cid}" for cid, _title in coverage.clauses],
        "reasons": reasons,
        "missing_documents": evidence.missing,
        "pending_documents": evidence.pending,
        "confidence": confidence,
    }
    if coverage.model_verdict:
        # What the model judged, shown beside the verdict. Kept even when the judgment was rejected.
        payload["model_judgment"] = {
            "verdict": coverage.model_verdict,
            "rationale": coverage.model_rationale,
            "cited_clause_ids": coverage.model_clause_ids,
        }
    if narrative:
        # Advisory text from a model, shown to the adjuster. Untrusted: never used in a decision.
        payload["narrative"] = narrative
    if brain != "mock":
        payload["brain"] = brain
    return HandoffDecision(queue=queue, route_to_human=route, reasons=reasons, confidence=confidence, payload=payload)
