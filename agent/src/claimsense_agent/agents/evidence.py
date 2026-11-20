"""Evidence agent: what is on file, what is missing, what contradicts."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class EvidenceResult:
    source_systems: list[str]
    required: list[str]
    complete: list[str]
    pending: list[str]  # on file, OCR not finished
    missing: list[str]  # nothing on file
    data_flags: list[str] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)

    @property
    def system_count(self) -> int:
        return len(self.source_systems)

    @property
    def sufficient(self) -> bool:
        return not self.pending and not self.missing

    @property
    def systems_ok(self) -> bool:
        return self.system_count >= 3


def required_documents(claim: dict[str, Any]) -> list[str]:
    req = ["FNOL_FORM", "DAMAGE_PHOTOS"]
    if claim["police_report_filed"]:
        req.append("POLICE_REPORT")
    if claim["injuries_reported"]:
        req.append("MEDICAL_REPORT")
    if claim["repair_estimate_usd"] > 0:
        req.append("REPAIR_ESTIMATE")
    return req


def run(bundle: dict[str, Any]) -> EvidenceResult:
    claim, policy, docs = bundle["claim"], bundle["policy"], bundle["documents"]

    systems = ["claims"]
    if policy is not None:
        systems.append("policies")
    systems.append("documents")  # queried even when it returns nothing

    by_type: dict[str, list[dict[str, Any]]] = {}
    for d in docs:
        by_type.setdefault(d["document_type"], []).append(d)

    required = required_documents(claim)
    complete, pending, missing = [], [], []
    for t in required:
        got = by_type.get(t, [])
        if any(d["ocr_status"] == "Completed" for d in got):
            complete.append(t)
        elif got:
            pending.append(t)
        else:
            missing.append(t)

    flags: list[str] = []
    if not claim["injuries_reported"] and "MEDICAL_REPORT" in by_type:
        flags.append("medical report on file but injuries_reported = No")
    if not claim["police_report_filed"] and "POLICE_REPORT" in by_type:
        flags.append("police report on file but police_report_filed = No")

    facts = [f"{len(docs)} documents on file for {claim['claim_id']}"]
    if policy is not None:
        facts.append(f"policy {policy['policy_id']} ({policy['coverage_type']}, {policy['policy_status']})")
    else:
        facts.append(f"policy {claim['policy_id']} NOT FOUND")

    return EvidenceResult(
        source_systems=systems,
        required=required,
        complete=complete,
        pending=pending,
        missing=missing,
        data_flags=flags,
        facts=facts,
    )
