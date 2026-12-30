"""Pipeline orchestration: one claim, five steps.

    load -> input guardrail -> triage -> evidence -> coverage (+ output guardrail)
         -> human handoff -> scorecard

Deterministic in mock mode, so it never depends on a key or the network.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from . import rules, writeback
from .agents import coverage as coverage_agent
from .agents import evidence as evidence_agent
from .agents import handoff as handoff_agent
from .agents import triage as triage_agent
from .brain import Brain, BrainError, MockBrain
from .guardrail import QUARANTINE_PLACEHOLDER, quarantine_injected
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
    brain: str = "mock"
    model_degraded: bool = False
    write_status: str = "not_requested"


def _model_visible_text(bundle: dict[str, Any]) -> dict[str, str]:
    """Free text a model may read: sanitized fields only, quarantined ones withheld."""
    out: dict[str, str] = {}
    for k in ("incident_description", "damage_description"):
        v = bundle["claim"].get(k) or ""
        if v and v != QUARANTINE_PLACEHOLDER:
            out[k] = v
    for d in bundle.get("documents", []):
        v = d.get("description") or ""
        if v and v != QUARANTINE_PLACEHOLDER:
            out[f"{d['document_type']} {d['document_id']}"] = v
    return out


def run_pipeline(
    repo,
    claim_id: str,
    *,
    tracer: Tracer,
    demo_tripwire: bool = False,
    bundle: dict[str, Any] | None = None,
    brain: Brain | None = None,
    write_back: bool = False,
) -> Scorecard:
    brain = brain or MockBrain()
    tracer.bind_usage(lambda: u.as_dict() if (u := getattr(brain, "usage", None)) is not None else None)
    model_degraded: list[str] = []
    narrative: str | None = None
    # ---- load --------------------------------------------------------------
    with tracer.span("load_claim_bundle", kind="tool") as t:
        raw = bundle if bundle is not None else repo.get_claim_bundle(claim_id)
        c = raw["claim"]
        t.event(f"loaded {c['claim_id']} from {repo.backend}", level="tool")
        t.kv("vehicle", f"{c['vehicle_year']} {c['vehicle_make']} {c['vehicle_model']}")
        t.kv("incident", f"{c['incident_type']} on {c['incident_date']}")
        t.kv("repair estimate", f"${c['repair_estimate_usd']:,}")
        t.kv("assigned adjuster", c["assigned_adjuster"])
        t.note(outcome="ok")

    # ---- input guardrail ----------------------------------------------------
    with tracer.span("input_guardrail: quarantine_injected_text", kind="guardrail") as g:
        q = quarantine_injected(raw)
        if q.quarantined:
            for f in q.findings:
                g.event(f"QUARANTINED {f['where']}: possible prompt injection NOT ingested", level="block")
            g.note(outcome="quarantined", reason="possible prompt injection withheld from the model: " + ", ".join(f["where"] for f in q.findings))
        else:
            g.event("no instruction-like text in claim or document fields", level="ok")
            g.note(outcome="passed", reason="no instruction-like text in claim or document fields")
    bundle = q.bundle

    # ---- model narrative (advisory only; live brains only) ------------------
    if brain.live:
        with tracer.span("summarizer.narrative", kind="model") as m:
            fields = _model_visible_text(bundle)
            m.kv("brain", brain.name)
            m.kv("fields sent", ", ".join(fields) or "none")
            if q.quarantined:
                m.event("quarantined fields withheld from the model", level="warn")
            try:
                narrative = brain.summarize(fields)
                m.event(f"narrative: {narrative}" if narrative else "no narrative produced")
                m.note(outcome="ok" if narrative else "empty", reason="advisory narrative; never decides the verdict, queue or amount")
            except BrainError as e:
                model_degraded.append(f"model unavailable: {e}")
                m.event(f"model unavailable: {e}", level="block")
                m.note(outcome="degraded", reason="model unavailable; the templated statement is used")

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
        t.note(outcome="ok", reason=f"category {triage.category}, priority {triage.priority}, fraud score {triage.fraud_score:.2f}")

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
        if ev.missing or ev.pending:
            t.note(outcome="incomplete", reason="; ".join(x for x in (
                ("missing documents: " + ", ".join(ev.missing)) if ev.missing else "",
                ("awaiting OCR: " + ", ".join(ev.pending)) if ev.pending else "") if x))
        else:
            t.note(outcome="ok", reason=f"evidence from {ev.system_count} systems")

    # ---- 3. coverage (+ output guardrail) -----------------------------------
    with tracer.span("coverage_agent.decide", kind="agent") as t:
        cov = coverage_agent.run(bundle, triage, demo_tripwire=demo_tripwire, brain=brain)
        t.kv("verdict", cov.verdict)
        if cov.model_degraded:
            model_degraded.append(cov.model_degraded)
            t.event(cov.model_degraded + "; templated statement used", level="block")
        for r in cov.reasons:
            t.event(r, level="warn")
        if cov.basis:
            t.kv("basis", cov.basis)
        t.kv("payable", f"${cov.payable_usd:,}" if cov.payable_usd is not None else "n/a")
        t.event(f"draft statement: {cov.statement}")
        cited_ids = [f"{pid} §{cv}" for pid, cv in cov.cited]
        t.note(outcome="degraded" if cov.model_degraded else cov.verdict, policy_ids=cited_ids,
               reason=(cov.model_degraded or "; ".join(cov.reasons) or cov.basis or ""))
        with tracer.span("output_guardrail: payment_citation_tripwire", kind="guardrail") as g:
            if cov.blocked:
                g.event(cov.tripwire_reason, level="block")
                g.event("OUTPUT BLOCKED: not returned to a human as a recommendation", level="block")
                g.note(outcome="blocked", reason=cov.tripwire_reason)
            elif cov.tripwire and cov.tripwire.mentions_payment:
                g.event(f"payment claim grounded in {cov.cited}", level="cite")
                g.note(outcome="grounded", reason="payment claim cites a coverage in force on this policy", policy_ids=cited_ids)
            else:
                g.event("no payment claim to gate", level="ok")
                g.note(outcome="passed", reason="no payment claim to gate")

    # ---- 4. human handoff ---------------------------------------------------
    with tracer.span("human_handoff.route", kind="agent") as t:
        h = handoff_agent.decide(
            bundle=bundle, triage=triage, evidence=ev, coverage=cov, quarantined=q.quarantined,
            model_degraded=model_degraded, narrative=narrative, brain=brain.name,
        )
        if h.route_to_human:
            t.event(f"ROUTING TO HUMAN QUEUE -> {h.queue}", level="warn")
            for r in h.reasons:
                t.event(f"reason: {r}", level="warn")
        else:
            t.event("within auto-approve authority; no human approval required", level="ok")
        t.note(outcome=h.queue, reason="; ".join(h.reasons) or "within auto-approve authority",
               policy_ids=[c if isinstance(c, str) else " §".join(map(str, c)) for c in (h.payload.get("citations") or [])])
        t.event("handoff payload:")
        for line in json.dumps(h.payload, indent=2, ensure_ascii=False).splitlines():
            print("        " + line)

    # ---- 5. write-back (optional): record the recommendation, exactly once ---
    write_status = "not_requested"
    if write_back:
        with tracer.span("write_back.idempotent", kind="tool") as w:
            write_status = _write_back(w, repo, raw, triage, h, brain, tracer.trace_id)
            w.note(outcome=write_status)

    # ---- 6. scorecard -------------------------------------------------------
    sc = _build_scorecard(triage, ev, cov, h, q.quarantined, brain.name, bool(model_degraded), write_status)
    _print_scorecard(sc, tracer)
    sc.payload = h.payload  # the full handoff payload, for callers such as the MCP server (not a dataclass field)
    return sc


WRITE_OK = ("recorded", "replayed")


def _write_back(w: Tracer, repo, raw: dict[str, Any], triage, h, brain: Brain, trace_id: str) -> str:
    """Record the handoff on the claim. Returns a short status; never raises for an expected refusal."""
    if not hasattr(repo, "write_triage_result"):
        w.event(f"the {repo.backend} backend cannot record results; use --api", level="warn")
        return "unsupported"
    rules_ver = writeback.rules_version(brain.name)
    body = writeback.build_triage_result(h.payload, total_loss=triage.total_loss, trace_id=trace_id, rules_ver=rules_ver)
    key = writeback.idempotency_key(
        body["claim_id"], writeback.input_hash(raw), rules_ver, writeback.result_hash(body)
    )
    version = raw["claim"].get("version")
    w.kv("claim version read", version)
    w.kv("idempotency key", key[:16] + "...")
    try:
        res = repo.write_triage_result(body, claim_version=version, key=key)
    except writeback.StaleVersion as e:
        w.event(f"STALE: {e.message}. Re-read and re-run before writing again", level="block")
        return "stale_version"
    except writeback.HumanDecisionPresent as e:
        w.event(f"a person already decided this claim ({e.message}); the agent stops", level="block")
        return "human_decision_present"
    except writeback.KeyReused as e:
        w.event(f"idempotency key conflict ({e.message}); not retried; ESCALATE to ADJUSTER_REVIEW", level="block")
        return "key_reused"
    except writeback.InvalidResult as e:
        w.event(f"server rejected the result: {e.message}", level="block")
        return "invalid"
    except writeback.WriteUnavailable as e:
        w.event(f"write not completed: {e}", level="block")
        return "unavailable"
    except writeback.WriteRejected as e:
        # Any other refusal, such as a 500 from a broken release. It must come back as a status so the
        # run is audited as write_failed (and the agent-side alert can fire) instead of ending in a traceback.
        w.event(f"write refused by the claims system: {e}", level="block")
        return "unavailable" if e.status >= 500 else "rejected"
    w.note(result_id=res.get("result_id"))  # so a bad result can be named exactly when it is voided
    if res.get("replayed"):
        w.event(f"already recorded as {res['result_id']}; nothing written (safe replay)", level="ok")
        return "replayed"
    w.event(f"recorded {res['result_id']}; claim is now at version {res['claim_version']}", level="ok")
    return "recorded"


def _build_scorecard(
    triage, ev, cov, h, quarantined: bool, brain: str = "mock", model_degraded: bool = False,
    write_status: str = "not_requested",
) -> Scorecard:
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
    if write_status != "not_requested":
        checks.append(("result recorded once (idempotent)", write_status in WRITE_OK, write_status))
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
        brain=brain,
        model_degraded=model_degraded,
        write_status=write_status,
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
