"""Coverage agent: is the loss covered, and what would be owed.

It only ever *recommends*. A denial or a payment is a human decision.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..brain import Brain, BrainError, validate_draft
from ..guardrail import TripwireResult, check_payment_citation
from ..retrieval import clause_ids_in, retrieve, ungrounded_ids
from .triage import TriageResult

COVERED = "COVERED"
NOT_COVERED = "NOT_COVERED"
UNDETERMINED = "UNDETERMINED"
# Not a judgment about the claim: the output guardrail withheld the statement, so no recommendation can be released.
BLOCKED = "BLOCKED"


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
    # Set when a live brain failed or its draft was rejected and the templated
    # statement was used instead. The handoff routes such a claim to a human.
    model_degraded: str = ""
    # Where the statement text came from: "model" (a live draft passed validation),
    # "template" (deterministic text, no live brain was used) or "fallback" (a live
    # brain was tried and failed or was rejected, so the template was used instead).
    recommendation_source: str = "template"
    # The policy clauses retrieved for this claim, as (clause id, title). Every clause id
    # the statement cites is one of these; the statement never cites a clause that was not retrieved.
    clauses: list[tuple[str, str]] = field(default_factory=list)
    # Who produced the verdict. "deterministic": code only, no model involved. "model": a live model
    # judged the claim from the retrieved clauses, and the judgment passed every check (it agrees with
    # the rule check and cites only retrieved clauses). "fallback": a model was asked but failed, was
    # rejected, or disagreed with the rule check, so the deterministic verdict stands and a human is routed.
    verdict_source: str = "deterministic"
    model_verdict: str = ""  # what the model said, kept even when it was rejected
    model_rationale: str = ""
    model_clause_ids: list[str] = field(default_factory=list)
    # What the rule check decided before the output guardrail ran. It differs from ``verdict`` only when the
    # statement was blocked (verdict BLOCKED). Routing uses this, so a block never changes which queue a claim goes to.
    computed_verdict: str = ""


def _retrieval_query(
    claim: dict[str, Any], triage: TriageResult, verdict: str, reasons: list[str], policy_found: bool, payable: int | None
) -> str:
    """Words describing what has to be decided; retrieval returns the clauses that speak to them."""
    parts = [triage.category.lower(), claim["incident_type"], *reasons]
    if not policy_found:
        parts.append("policy on file no policy matches the policy number")
    if verdict == COVERED:
        parts.append("deductible subtracted from the covered loss")
        if payable == 0:
            parts.append("nothing payable when the loss is within the deductible")
    if verdict == UNDETERMINED:
        parts.append("loss type not listed referred to an adjuster to classify")
    if triage.total_loss:
        parts.append("total loss paid on actual cash value")
    return " ".join(parts)


def _join(existing: str, note: str) -> str:
    return f"{existing}; {note}" if existing else note


def _judge_facts(claim: dict[str, Any], policy: dict[str, Any] | None, triage: TriageResult, retrieved: list) -> dict[str, Any]:
    """What the model is shown: structured facts and clause text. No free text, and no rule-check answer."""
    return {
        "claim": {
            "incident_type": claim["incident_type"],
            "coverage_category": triage.category,
            "incident_date": claim["incident_date"],
            "vehicle_vin": claim["vehicle_vin"],
        },
        "policy": None
        if policy is None
        else {
            "status": policy["policy_status"],
            "period_start": policy["policy_start"],
            "period_end": policy["policy_end"],
            "vehicle_vin": policy["vehicle_vin"],
            "coverage_type": policy["coverage_type"],
            "collision_coverage": bool(policy["collision_coverage"]),
            "comprehensive_coverage": bool(policy["comprehensive_coverage"]),
        },
        "clauses": [{"id": c.id, "title": c.title, "text": c.text} for c in retrieved],
    }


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


def run(
    bundle: dict[str, Any], triage: TriageResult, *, demo_tripwire: bool = False, brain: Brain | None = None
) -> CoverageDecision:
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

    # Ground the decision in the policy clauses actually retrieved for this claim. The
    # tripwire demo keeps its deliberately uncited statement untouched.
    retrieved = [] if demo_tripwire else retrieve(
            _retrieval_query(claim, triage, verdict, reasons, policy is not None, payable),
            category=triage.category if triage.category in ("COLLISION", "COMPREHENSIVE") else None,
        )
    clause_ids = [c.id for c in retrieved]
    clause_note = f" Policy clauses retrieved: {', '.join(clause_ids)}." if clause_ids else ""
    statement += clause_note

    # Optional model judgment. The model decides coverage independently from structured facts and the
    # retrieved clauses (never from free text, and it is not shown the rule check's answer). Code stays
    # authoritative: the judgment is used only if it agrees with the rule check and cites clauses that
    # were retrieved. Anything else keeps the deterministic verdict and routes the claim to a human.
    model_degraded = ""
    verdict_source = "deterministic"
    model_verdict = model_rationale = ""
    model_clause_ids: list[str] = []
    if brain is not None and brain.live and not demo_tripwire and hasattr(brain, "judge"):
        verdict_source = "fallback"
        try:
            judgment = brain.judge(_judge_facts(claim, policy, triage, retrieved))
            model_verdict, model_rationale = judgment["verdict"], judgment["rationale"]
            model_clause_ids = list(judgment["cited_clause_ids"])
            if model_verdict not in (COVERED, NOT_COVERED, UNDETERMINED):
                problem = f"model verdict '{model_verdict}' is not a valid verdict"
            elif not model_clause_ids:
                problem = "model cited no policy clause"
            elif ungrounded := [i for i in model_clause_ids if i not in clause_ids]:
                problem = "model cited clauses that were not retrieved: " + ", ".join(ungrounded)
            elif model_verdict != verdict:
                problem = f"model verdict {model_verdict} disagrees with the rule check {verdict}"
            else:
                problem = ""
            if problem:
                model_degraded = f"model judgment rejected: {problem}"
            else:
                verdict_source = "model"
        except BrainError as e:
            model_degraded = f"model unavailable: {e}"

    # Optional model rewording. Code has already fixed the verdict, amounts and
    # citation; the brain may only change the wording, and the output guardrail
    # below still checks whatever it returns. demo_tripwire bypasses the brain so
    # the tripwire demo stays deterministic.
    source = "template"
    if brain is not None and brain.live and not demo_tripwire:
        facts = {
            "verdict": verdict,
            "category": triage.category,
            "reasons": reasons,
            "basis": basis,
            "payable_usd": payable,
            "deductible_usd": deductible,
            "citation": f"[policy {policy['policy_id']} §{cov}]" if verdict == COVERED else None,
            "template": statement,
            "clauses": [{"id": c.id, "title": c.title, "text": c.text} for c in retrieved],
        }
        allowed = {a for a in (payable, deductible, claim["repair_estimate_usd"], claim["vehicle_acv_usd"]) if a is not None}
        try:
            drafted = brain.draft(facts)
            bad = validate_draft(drafted, allowed)
            invented = ungrounded_ids(drafted, clause_ids)
            if invented and not bad:
                bad = "draft cites clauses that were not retrieved: " + ", ".join(invented)
            if bad:
                model_degraded = _join(model_degraded, f"model draft rejected: {bad}")
                source = "fallback"
            else:
                # The model's wording is used, but the clause citation is not optional.
                statement = drafted if clause_ids_in(drafted) or not clause_ids else drafted + clause_note
                source = "model"
        except BrainError as e:
            model_degraded = _join(model_degraded, f"model unavailable: {e}")
            source = "fallback"

    tw = check_payment_citation(statement, policy)
    blocked = tw.triggered
    if blocked:
        statement = "[BLOCKED: output withheld by citation tripwire]"
        cited = []
    elif tw.cited:
        cited = tw.cited

    # A blocked statement is the fourth outcome. Nothing is recommended or payable until a human takes the claim.
    return CoverageDecision(
        verdict=BLOCKED if blocked else verdict,
        reasons=reasons,
        category=triage.category,
        deductible_usd=None if blocked else deductible,
        payable_usd=None if blocked else payable,
        basis=None if blocked else basis,
        statement=statement,
        cited=cited,
        blocked=blocked,
        tripwire_reason=tw.reason if blocked else "",
        tripwire=tw,
        model_degraded=model_degraded,
        recommendation_source=source,
        clauses=[] if blocked else [(c.id, c.title) for c in retrieved],
        verdict_source=verdict_source,
        model_verdict=model_verdict,
        model_rationale=model_rationale,
        model_clause_ids=model_clause_ids,
        computed_verdict=verdict,
    )
