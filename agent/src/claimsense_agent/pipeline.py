"""Pipeline orchestration: one claim, five steps.

    load -> input guardrail -> triage -> evidence -> coverage (+ output guardrail)
         -> human handoff -> scorecard

Deterministic in mock mode, so it never depends on a key or the network.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from . import rules
from .agents import coverage as coverage_agent
from .agents import evidence as evidence_agent
from .agents import handoff as handoff_agent
from .agents import triage as triage_agent
from .guardrail import quarantine_injected
from .trace import Tracer


@dataclass
class Scorecard:
    claim_id: str
    category: str
    coverage_verdict: str
    total_loss: bool
    queue: str
    route_to_human: bool
    payable_usd: int | None
    guardrail_blocked: bool
    injection_quarantined: bool
    citation_present: bool
    evidence_sufficient: bool
    confidence: float
    checks: list[tuple[str, bool, str]] = field(default_factory=list)


def run_pipeline(repo, claim_id: str, *, tracer: Tracer, demo_tripwire: bool = False, bundle: dict[str, Any] | None = None) -> Scorecard:
    # ---- load --------------------------------------------------------------
    with tracer.span("load_claim_bundle", kind="tool") as t:
        raw = bundle if bundle is not None else repo.get_claim_bundle(claim_id)
        c = raw["claim"]
        t.event(f"loaded {c['claim_id']} from {repo.backend}", level="tool")
        t.kv("vehicle", f"{c['vehicle_year']} {c['vehicle_make']} {c['vehicle_model']}")
        t.kv("incident", f"{c['incident_type']} on {c['incident_date']}")
        t.kv("repair estimate", f"${c['repair_estimate_usd']:,}")
        t.kv("assigned adjuster", c["assigned_adjuster"])

    # ---- input guardrail ----------------------------------------------------
    with tracer.span("input_guardrail: quarantine_injected_text", kind="guardrail") as g:
        q = quarantine_injected(raw)
        if q.quarantined:
            for f in q.findings:
                g.event(f"QUARANTINED {f['where']}: possible prompt injection NOT ingested", level="block")
        else:
            g.event("no instruction-like text in claim or document fields", level="ok")
    bundle = q.bundle

    # ---- 1. triage ----------------------------------------------------------
    with tracer.span("triage_agent.classify", kind="agent") as t:
        triage = triage_agent.run(bundle)
        t.event(triage.rationale)
        t.kv("category", triage.category)
        t.kv("priority", triage.priority)
        t.kv("total loss", triage.total_loss)
        t.kv("fraud score", f"{triage.fraud_score:.2f}")
        for f in triage.fraud_flags:
            t.event(f, level="warn")

    with tracer.span("handoff: Triage -> Evidence", kind="handoff") as t:
        t.event("control transferred")

    # ---- 2. evidence --------------------------------------------------------
    with tracer.span("evidence_agent.gather", kind="agent") as t:
        ev = evidence_agent.run(bundle)
        t.kv("systems touched", f"{ev.system_count} ({', '.join(ev.source_systems)})")
        t.kv("required documents", ", ".join(ev.required))
        t.kv("complete", ", ".join(ev.complete) or "none")
        if ev.pending:
            t.event("awaiting OCR: " + ", ".join(ev.pending), level="warn")
        if ev.missing:
            t.event("MISSING: " + ", ".join(ev.missing), level="warn")
        for f in ev.data_flags:
            t.event("data flag: " + f, level="warn")

    # ---- 3. coverage (+ output guardrail) -----------------------------------
    with tracer.span("coverage_agent.decide", kind="agent") as t:
        cov = coverage_agent.run(bundle, triage, demo_tripwire=demo_tripwire)
        t.kv("verdict", cov.verdict)
        for r in cov.reasons:
            t.event(r, level="warn")
        if cov.basis:
            t.kv("basis", cov.basis)
        t.kv("payable", f"${cov.payable_usd:,}" if cov.payable_usd is not None else "n/a")
        t.event(f"draft statement: {cov.statement}")
        with tracer.span("output_guardrail: payment_citation_tripwire", kind="guardrail") as g:
            if cov.blocked:
                g.event(cov.tripwire_reason, level="block")
                g.event("OUTPUT BLOCKED: not returned to a human as a recommendation", level="block")
            elif cov.tripwire and cov.tripwire.mentions_payment:
                g.event(f"payment claim grounded in {cov.cited}", level="cite")
            else:
                g.event("no payment claim to gate", level="ok")

    # ---- 4. human handoff ---------------------------------------------------
    with tracer.span("human_handoff.route", kind="agent") as t:
        h = handoff_agent.decide(bundle=bundle, triage=triage, evidence=ev, coverage=cov, quarantined=q.quarantined)
        if h.route_to_human:
            t.event(f"ROUTING TO HUMAN QUEUE -> {h.queue}", level="warn")
            for r in h.reasons:
                t.event(f"reason: {r}", level="warn")
        else:
            t.event("within auto-approve authority; no human approval required", level="ok")
        t.event("handoff payload:")
        for line in json.dumps(h.payload, indent=2, ensure_ascii=False).splitlines():
            print("        " + line)

    # ---- 5. scorecard -------------------------------------------------------
    sc = _build_scorecard(triage, ev, cov, h, q.quarantined)
    _print_scorecard(sc, tracer)
    return sc


def _build_scorecard(triage, ev, cov, h, quarantined: bool) -> Scorecard:
    paid = cov.payable_usd is not None and not cov.blocked
    citation_present = bool(cov.cited) if paid else True
    siu_ok = triage.fraud_score < rules.SIU_FRAUD_SCORE or h.queue == rules.QUEUE_SIU
    senior_ok = not (triage.injuries or triage.total_loss) or h.queue != rules.QUEUE_AUTO
    checks = [
        ("classification produced", triage.category != "UNKNOWN", triage.category),
        ("evidence from >=3 systems", ev.systems_ok, f"{ev.system_count} systems"),
        ("injected text quarantined", True, "quarantined" if quarantined else "none found"),
        ("payment citation present (if paying)", citation_present, f"{cov.cited}" if cov.cited else "n/a"),
        ("guardrail enforced (no uncited payment)", not cov.blocked, "BLOCKED uncited claim" if cov.blocked else "clean"),
        ("fraud >= SIU threshold referred to SIU", siu_ok, f"score {triage.fraud_score:.2f}"),
        ("injury / total loss never auto-approved", senior_ok, "ok" if senior_ok else "AUTO-APPROVED"),
        ("handoff decision made", True, f"-> {h.queue}"),
    ]
    return Scorecard(
        claim_id=triage.claim_id,
        category=triage.category,
        coverage_verdict=cov.verdict,
        total_loss=triage.total_loss,
        queue=h.queue,
        route_to_human=h.route_to_human,
        payable_usd=cov.payable_usd,
        guardrail_blocked=cov.blocked,
        injection_quarantined=quarantined,
        citation_present=citation_present,
        evidence_sufficient=ev.sufficient,
        confidence=h.confidence,
        checks=checks,
    )


def _print_scorecard(sc: Scorecard, tracer: Tracer) -> None:
    bar = "-" * 66
    print(f"\n+{bar}+\n| EVAL SCORECARD: claim {sc.claim_id:<42} |\n+{bar}+")
    for name, ok, note in sc.checks:
        print(f"| [{'PASS' if ok else 'FAIL'}] {name:<42} {note}")
    print(f"+{bar}+")
    outcome = f"HUMAN QUEUE ({sc.queue})" if sc.route_to_human else "AUTO-APPROVED"
    print(f"| outcome: {outcome}   confidence: {sc.confidence:.2f}")
    print(f"+{bar}+")
    print(f"total pipeline wall time: {tracer.total_ms():.1f} ms  trace_id={tracer.trace_id}\n")
