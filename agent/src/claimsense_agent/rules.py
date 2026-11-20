"""Business rules and thresholds, in one place so they are reviewable.

These are the rules the deterministic ("mock") brain applies. Every threshold
here is an assumption to be confirmed with the client; see
claimsense-engagement/DECISIONS.md.
"""
from __future__ import annotations

# Incident type (lower-cased) -> coverage the loss falls under.
# Anything not listed is UNKNOWN and goes to a human.
CATEGORY_BY_INCIDENT: dict[str, str] = {
    "parking lot collision": "COLLISION",
    "single-vehicle accident": "COLLISION",
    "t-bone collision": "COLLISION",
    "rear-end on highway": "COLLISION",
    "hit and run": "COLLISION",
    "rollover": "COLLISION",
    "backing accident": "COLLISION",
    "multi-vehicle pileup": "COLLISION",
    "side-swipe": "COLLISION",
    "pothole damage": "COLLISION",
    "low-speed collision": "COLLISION",
    "underride accident": "COLLISION",
    "hail damage": "COMPREHENSIVE",
    "animal strike": "COMPREHENSIVE",
    "flood damage": "COMPREHENSIVE",
    "vandalism": "COMPREHENSIVE",
    "theft recovery": "COMPREHENSIVE",
    "storm damage": "COMPREHENSIVE",
    "carjacking": "COMPREHENSIVE",
    "garage fire": "COMPREHENSIVE",
}

# repair estimate / actual cash value at or above this is a total loss
TOTAL_LOSS_RATIO = 0.75
# fraud_risk_score at or above this is referred to the special investigations unit
SIU_FRAUD_SCORE = 0.60
# fraud_risk_score at or above this is never auto-approved
ELEVATED_FRAUD_SCORE = 0.25
# repair estimate above this needs more than the lowest tier
AUTO_APPROVE_MAX_ESTIMATE_USD = 10_000
# repair estimate at or above this goes to a senior adjuster
SENIOR_ESTIMATE_USD = 20_000

# Queues the handoff step can route to.
QUEUE_AUTO = "AUTO_APPROVE"
QUEUE_SIU = "SIU_REVIEW"
QUEUE_COVERAGE = "COVERAGE_REVIEW"
QUEUE_SENIOR = "SENIOR_ADJUSTER"
QUEUE_ADJUSTER = "ADJUSTER_REVIEW"


def categorize(incident_type: str) -> str:
    return CATEGORY_BY_INCIDENT.get((incident_type or "").strip().lower(), "UNKNOWN")
