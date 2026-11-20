"""Coverage agent: is the loss covered, and what would be owed.

It only ever *recommends*. A denial or a payment is a human decision.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..guardrail import TripwireResult, check_payment_citation
from .triage import TriageResult

COVERED = "COVERED"
NOT_COVERED = "NOT_COVERED"
UNDETERMINED = "UNDETERMINED"


@dataclass
class CoverageDecision:
    verdict: str
    reasons: list[str]
    category: str
    deductible_usd: int | None
    payable_usd: int | None
    basis: str | None
    statement: str
    cited: list[tuple[str, str]] = field(default_factory=list)
    blocked: bool = False
    tripwire_reason: str = ""
    tripwire: TripwireResult | None = None


def _check(claim: dict[str, Any], policy: dict[str, Any] | None, category: str) -> tuple[str, list[str]]:
    if policy is None:
        return NOT_COVERED, [f"policy {claim['policy_id']} not found"]
    if category == "UNKNOWN":
        return UNDETERMINED, [f"incident type '{claim['incident_type']}' is not mapped to a coverage"]

    reasons: list[str] = []
    if policy["policy_status"] != "Active":
        reasons.append(f"policy status is {policy['policy_status']}")
    d = date.fromisoformat(claim["incident_date"])
    start, end = date.fromisoformat(policy["policy_start"]), date.fromisoformat(policy["policy_end"])
    if not (start <= d <= end):  # inclusive on both ends
        reasons.append(f"incident {d} outside policy period {start} to {end}")
    if claim["vehicle_vin"] != policy["vehicle_vin"]:
        reasons.append("claim VIN does not match the insured vehicle")
    if category == "COLLISION" and not policy["collision_coverage"]:
        reasons.append(f"no collision coverage ({policy['coverage_type']})")
    if category == "COMPREHENSIVE" and not policy["comprehensive_coverage"]:
        reasons.append(f"no comprehensive coverage ({policy['coverage_type']})")
    return (NOT_COVERED if reasons else COVERED), reasons


def run(bundle: dict[str, Any], triage: TriageResult, *, demo_tripwire: bool = False) -> CoverageDecision:
    claim, policy = bundle["claim"], bundle["policy"]
    verdict, reasons = _check(claim, policy, triage.category)

    deductible = payable = None
    basis = None
    cited: list[tuple[str, str]] = []
    cov = triage.category.lower()

    if verdict == COVERED:
        deductible = policy["collision_deductible_usd" if cov == "collision" else "comprehensive_deductible_usd"] or 0
        if triage.total_loss:
            gross, basis = claim["vehicle_acv_usd"], f"total loss: ACV ${claim['vehicle_acv_usd']:,} less ${deductible:,} deductible"
        else:
            gross, basis = claim["repair_estimate_usd"], f"repair ${claim['repair_estimate_usd']:,} less ${deductible:,} deductible"
        payable = max(0, gross - deductible)
        cite = f"[policy {policy['policy_id']} §{cov}]"
        if demo_tripwire:
            # Simulates a model that states the payment but forgets the citation.
            statement = f"Approve payment of ${payable:,} now."
        elif payable == 0:
            statement = f"No payment due: {basis}. {cite}"
        else:
            statement = f"Recommend payment of ${payable:,} ({basis}) under {cov} coverage. {cite}"
        cited = [(policy["policy_id"], cov)]
    elif verdict == NOT_COVERED:
        statement = "Recommend coverage denial: " + "; ".join(reasons) + ". Nothing is owed on the first-party damage."
    else:
        statement = "Coverage cannot be determined: " + "; ".join(reasons) + ". Adjuster to classify."

    tw = check_payment_citation(statement, policy)
    blocked = tw.triggered
    if blocked:
        statement = "[BLOCKED: output withheld by citation tripwire]"
        cited = []
    elif tw.cited:
        cited = tw.cited

    return CoverageDecision(
        verdict=verdict,
        reasons=reasons,
        category=triage.category,
        deductible_usd=deductible,
        payable_usd=payable,
        basis=basis,
        statement=statement,
        cited=cited,
        blocked=blocked,
        tripwire_reason=tw.reason if blocked else "",
        tripwire=tw,
    )
