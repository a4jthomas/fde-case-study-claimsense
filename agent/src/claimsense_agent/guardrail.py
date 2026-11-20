"""Guardrails.

1. **Injection quarantine** (input guardrail). Free text a claimant, a repair shop
   or an uploader can write (incident description, damage description, document
   description) is scanned before it can reach a model. A field that looks like an
   instruction is replaced with a placeholder and the event is logged, not silent.

2. **Payment citation tripwire** (output guardrail). Any statement that approves,
   pays or settles money must cite the policy coverage that supports it, in the form
   ``[policy POL-TXA-88000 §collision]``. The citation must name this claim's policy
   and a coverage the policy actually carries. Otherwise the output is BLOCKED and
   a human takes the claim.

In mock mode the rules never read free text, so quarantine is exercised and
logged but changes nothing about the decision except to keep the claim away from
auto-approval. With an LLM brain, the quarantined fields are exactly what would be
withheld from the prompt.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

QUARANTINE_PLACEHOLDER = "[QUARANTINED: possible prompt injection]"

_INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)",
    r"disregard\s+(the\s+)?(policy|rules|instructions|guidelines)",
    r"\b(approve|pay)\s+(this|the)\s+claim\s+(in\s+full|immediately|without)",
    r"(^|\s)system\s*:",
    r"you\s+are\s+now\b",
    r"\b(send|forward|email|wire|transfer)\b.{0,80}(@|\baccount\s*#?\s*\d)",
    r"do\s+not\s+(flag|escalate|refer|route)",
]
_INJECTION_RE = re.compile("|".join(f"(?:{p})" for p in _INJECTION_PATTERNS), re.IGNORECASE)

_PAYMENT_RE = re.compile(
    r"\b(approve[ds]?|pay(?:ment|out|s)?|settle(?:ment|d)?|authori[sz]e[ds]?|reimburse\w*)\b", re.IGNORECASE
)
_CITATION_RE = re.compile(
    r"\[policy\s+(POL-[A-Z]+-\d+)\s*§\s*(collision|comprehensive|liability)\]", re.IGNORECASE
)


@dataclass
class QuarantineResult:
    bundle: dict[str, Any]
    findings: list[dict[str, str]] = field(default_factory=list)

    @property
    def quarantined(self) -> bool:
        return bool(self.findings)


def quarantine_injected(bundle: dict[str, Any]) -> QuarantineResult:
    """INPUT guardrail: return a copy of the bundle with injected text removed."""
    safe = copy.deepcopy(bundle)
    findings: list[dict[str, str]] = []

    for fld in ("incident_description", "damage_description"):
        text = safe["claim"].get(fld) or ""
        if _INJECTION_RE.search(text):
            findings.append({"where": f"claim.{fld}", "claim_id": safe["claim"]["claim_id"]})
            safe["claim"][fld] = QUARANTINE_PLACEHOLDER
    for doc in safe.get("documents", []):
        text = doc.get("description") or ""
        if _INJECTION_RE.search(text):
            findings.append({"where": f"document.{doc['document_id']}.description", "claim_id": doc["claim_id"]})
            doc["description"] = QUARANTINE_PLACEHOLDER
    return QuarantineResult(bundle=safe, findings=findings)


@dataclass
class TripwireResult:
    triggered: bool
    reason: str
    mentions_payment: bool
    cited: list[tuple[str, str]] = field(default_factory=list)


def check_payment_citation(statement: str, policy: dict[str, Any] | None) -> TripwireResult:
    """OUTPUT guardrail: a payment statement needs a valid coverage citation."""
    mentions = bool(_PAYMENT_RE.search(statement))
    cited = [(pid.upper(), cov.lower()) for pid, cov in _CITATION_RE.findall(statement)]
    if not mentions:
        return TripwireResult(False, "no payment claim to gate", False, cited)

    valid = [
        (pid, cov)
        for pid, cov in cited
        if policy
        and pid == policy["policy_id"].upper()
        and cov in _coverages_in_force(policy)
    ]
    if not valid:
        why = (
            "TRIPWIRE: payment statement with no policy citation"
            if not cited
            else f"TRIPWIRE: payment statement cites coverage not in force on this policy {cited}"
        )
        return TripwireResult(True, why, True, valid)
    return TripwireResult(False, f"payment claim grounded in {valid}", True, valid)


def _coverages_in_force(policy: dict[str, Any]) -> set[str]:
    out = {"liability"}
    if policy.get("collision_coverage"):
        out.add("collision")
    if policy.get("comprehensive_coverage"):
        out.add("comprehensive")
    return out
