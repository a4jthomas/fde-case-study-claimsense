"""Triage agent: classify the loss and size the claim."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .. import rules


@dataclass
class TriageResult:
    claim_id: str
    category: str  # COLLISION | COMPREHENSIVE | UNKNOWN
    incident_type: str
    loss_ratio: float
    total_loss: bool
    injuries: bool
    fraud_score: float
    fraud_flags: list[str] = field(default_factory=list)
    priority: str = "LOW"  # LOW | MEDIUM | HIGH
    rationale: str = ""


def run(bundle: dict[str, Any]) -> TriageResult:
    c = bundle["claim"]
    category = rules.categorize(c["incident_type"])
    acv = c["vehicle_acv_usd"]
    ratio = (c["repair_estimate_usd"] / acv) if acv else 0.0
    total_loss = ratio >= rules.TOTAL_LOSS_RATIO
    score = c["fraud_risk_score"]

    flags: list[str] = []
    if score >= rules.SIU_FRAUD_SCORE:
        flags.append(f"fraud score {score:.2f} >= {rules.SIU_FRAUD_SCORE:.2f} (SIU threshold)")
    elif score >= rules.ELEVATED_FRAUD_SCORE:
        flags.append(f"elevated fraud score {score:.2f}")
    if c["prior_claims_12mo"] >= 2:
        flags.append(f"{c['prior_claims_12mo']} prior claims in 12 months")
    if not c["police_report_filed"] and c["repair_estimate_usd"] >= rules.AUTO_APPROVE_MAX_ESTIMATE_USD:
        flags.append("high-value claim with no police report")

    if c["injuries_reported"] or total_loss:
        priority = "HIGH"
    elif score >= rules.ELEVATED_FRAUD_SCORE or c["repair_estimate_usd"] > rules.AUTO_APPROVE_MAX_ESTIMATE_USD:
        priority = "MEDIUM"
    else:
        priority = "LOW"

    rationale = (
        f"'{c['incident_type']}' maps to {category}; repair ${c['repair_estimate_usd']:,} is "
        f"{ratio:.0%} of ACV ${acv:,}" + (" (total loss)" if total_loss else "")
    )
    return TriageResult(
        claim_id=c["claim_id"],
        category=category,
        incident_type=c["incident_type"],
        loss_ratio=ratio,
        total_loss=total_loss,
        injuries=c["injuries_reported"],
        fraud_score=score,
        fraud_flags=flags,
        priority=priority,
        rationale=rationale,
    )
