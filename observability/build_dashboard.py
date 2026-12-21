"""Builds observability/grafana/dashboards/claimsense.json.

Grafana dashboards are verbose JSON; this keeps the queries readable and the SLO targets in one place. Edit here, then:

    python observability/build_dashboard.py

The dashboard is provisioned read-only (see grafana/provisioning/dashboards), so edit this file, not the UI.
A test (agent/tests/test_observability.py) checks that every metric a panel or rule uses is one the API or the
agent exporter really exports.
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "grafana" / "dashboards" / "claimsense.json"
DS = {"type": "prometheus", "uid": "claimsense-prom"}

# PROPOSED service-level objectives (not agreed with the client). Keep in step with prometheus/rules.yml.
SLO_AVAILABILITY = 0.995   # share of API requests that are not 5xx
SLO_LATENCY = 0.95         # share of API requests answered in under 500 ms
SLO_AGENT_SUCCESS = 0.99   # share of agent operations that end ok rather than error or invalid

RATE = "$__rate_interval"
API_REQ = 'claimsense_api_http_requests_total{action!="metrics.read"}'
API_DUR = 'claimsense_api_request_duration_seconds_bucket{action!="metrics.read"}'

_panels: list[dict] = []
_id = [0]
_y = [0]


def _next() -> int:
    _id[0] += 1
    return _id[0]


def target(expr: str, legend: str = "", instant: bool = False, ref: str = "A") -> dict:
    t = {"datasource": DS, "expr": expr, "legendFormat": legend, "refId": ref}
    if instant:
        t.update({"instant": True, "range": False})
    return t


def row(title: str) -> None:
    _panels.append({"id": _next(), "type": "row", "title": title, "collapsed": False, "gridPos": {"h": 1, "w": 24, "x": 0, "y": _y[0]}, "panels": []})
    _y[0] += 1


def _place(x: int, w: int, h: int) -> dict:
    return {"h": h, "w": w, "x": x, "y": _y[0]}


def _steps(*pairs):
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in pairs]}


def stat(title, expr, x, w=4, h=4, unit="short", thresholds=None, mappings=None, desc="", decimals=None, color_mode="value", instant=True):
    fc = {"unit": unit, "thresholds": thresholds or _steps(("green", None)), "mappings": mappings or []}
    if decimals is not None:
        fc["decimals"] = decimals
    _panels.append({
        "id": _next(), "type": "stat", "title": title, "description": desc, "datasource": DS, "gridPos": _place(x, w, h),
        "targets": [target(expr, instant=instant)],
        "fieldConfig": {"defaults": fc, "overrides": []},
        "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "colorMode": color_mode, "graphMode": "none",
                    "textMode": "auto", "justifyMode": "center"},
    })


def timeseries(title, targets, x, w=12, h=8, unit="short", stack=False, desc="", draw="line"):
    custom = {"drawStyle": draw, "lineWidth": 1, "fillOpacity": 25 if stack or draw == "bars" else 10, "showPoints": "never",
              "stacking": {"mode": "normal" if stack else "none", "group": "A"}}
    _panels.append({
        "id": _next(), "type": "timeseries", "title": title, "description": desc, "datasource": DS, "gridPos": _place(x, w, h),
        "targets": [target(e, l, ref=chr(65 + i)) for i, (e, l) in enumerate(targets)],
        "fieldConfig": {"defaults": {"unit": unit, "custom": custom}, "overrides": []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi", "sort": "desc"}},
    })


def bargauge(title, expr, legend, x, w=8, h=8, unit="short", desc=""):
    _panels.append({
        "id": _next(), "type": "bargauge", "title": title, "description": desc, "datasource": DS, "gridPos": _place(x, w, h),
        "targets": [target(expr, legend, instant=True)],
        "fieldConfig": {"defaults": {"unit": unit, "thresholds": _steps(("blue", None))}, "overrides": []},
        "options": {"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True,
                    "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}},
    })


def text(content, x, w, h=4, title=""):
    _panels.append({"id": _next(), "type": "text", "title": title, "gridPos": _place(x, w, h),
                    "options": {"mode": "markdown", "content": content}})


def advance(h: int) -> None:
    _y[0] += h


UP_MAP = [{"type": "value", "options": {"0": {"text": "DOWN", "color": "red"}, "1": {"text": "UP", "color": "green"}}}]
PASS_MAP = [{"type": "value", "options": {"0": {"text": "FAIL", "color": "red"}, "1": {"text": "PASS", "color": "green"}}}]
VALID_MAP = [{"type": "value", "options": {"0": {"text": "BROKEN", "color": "red"}, "1": {"text": "INTACT", "color": "green"}}}]


def build() -> dict:
    _panels.clear()
    _id[0] = _y[0] = 0
    # ---- Service health -------------------------------------------------
    row("Service health (API)")
    stat("API", 'up{job="api"}', 0, 3, mappings=UP_MAP, thresholds=_steps(("red", None), ("green", 1)), color_mode="background")
    stat("Requests / s", f"sum(rate({API_REQ}[{RATE}]))", 3, 3, unit="reqps", decimals=2)
    stat("5xx ratio", f'(sum(rate({API_REQ[:-1]},status=~"5.."}}[{RATE}])) or vector(0)) / sum(rate({API_REQ}[{RATE}]))', 6, 3, unit="percentunit",
         thresholds=_steps(("green", None), ("orange", 0.01), ("red", 0.05)), decimals=2, desc="Share of requests that failed with a 5xx. 4xx answers are the API working as designed.")
    stat("p95 latency", f"histogram_quantile(0.95, sum by (le) (rate({API_DUR}[{RATE}])))", 9, 3, unit="s",
         thresholds=_steps(("green", None), ("orange", 0.5), ("red", 1)), decimals=3)
    stat("Uptime", "time() - claimsense_api_start_time_seconds", 12, 3, unit="s", decimals=0)
    stat("Claims loaded", "claimsense_api_claims", 15, 3)
    stat("Agent exporter", 'up{job="agent"}', 18, 3, mappings=UP_MAP, thresholds=_steps(("red", None), ("green", 1)), color_mode="background")
    stat("Audit chain", "claimsense_agent_audit_chain_valid", 21, 3, mappings=VALID_MAP, thresholds=_steps(("red", None), ("green", 1)), color_mode="background",
         desc="The agent audit log is hash-chained. BROKEN means a record was edited, removed or reordered.")
    advance(4)
    timeseries("Requests by status", [(f"sum by (status) (rate({API_REQ}[{RATE}]))", "{{status}}")], 0, 12, unit="reqps", stack=True)
    timeseries("API latency", [(f"histogram_quantile({q}, sum by (le) (rate({API_DUR}[{RATE}])))", f"p{int(q * 100)}") for q in (0.5, 0.95, 0.99)], 12, 12, unit="s")
    advance(8)

    # ---- SLOs -----------------------------------------------------------
    row("Service-level objectives (proposed targets, over the selected time range)")
    err = f'sum(increase({API_REQ[:-1]},status=~"5.."}}[$__range])) or vector(0)'
    tot = f"sum(increase({API_REQ}[$__range]))"
    stat("API availability", f"1 - (({err}) / ({tot}))", 0, 6, unit="percentunit", decimals=3,
         thresholds=_steps(("red", None), ("green", SLO_AVAILABILITY)), color_mode="background",
         desc=f"Requests that were not 5xx. Proposed objective {SLO_AVAILABILITY:.1%}.")
    stat("Fast requests (< 500 ms)",
         f'sum(increase(claimsense_api_request_duration_seconds_bucket{{action!="metrics.read",le="0.5"}}[$__range])) / sum(increase(claimsense_api_request_duration_seconds_bucket{{action!="metrics.read",le="+Inf"}}[$__range]))',
         6, 6, unit="percentunit", decimals=2, thresholds=_steps(("red", None), ("green", SLO_LATENCY)), color_mode="background",
         desc=f"Requests answered in under 500 ms. Proposed objective {SLO_LATENCY:.0%}.")
    ok = 'sum(increase(claimsense_agent_operations_total{status="ok"}[$__range]))'
    bad = 'sum(increase(claimsense_agent_operations_total{status=~"error|invalid"}[$__range])) or vector(0)'
    stat("Agent operations succeeding", f"({ok}) / (({ok}) + ({bad}))", 12, 6, unit="percentunit", decimals=2,
         thresholds=_steps(("red", None), ("green", SLO_AGENT_SUCCESS)), color_mode="background",
         desc=f"Operations that ended ok rather than error or invalid. A denied operation is the access rules working, so it is not counted. Proposed objective {SLO_AGENT_SUCCESS:.0%}.")
    stat("Error budget left (availability)", f"1 - ((({err}) / ({tot})) / {round(1 - SLO_AVAILABILITY, 6)})", 18, 6, unit="percentunit", decimals=1,
         thresholds=_steps(("red", None), ("orange", 0.25), ("green", 0.5)), color_mode="background",
         desc="Share of the allowed 5xx budget still unspent in this time range. Below zero means the objective is missed.")
    advance(4)
    text("**These targets are proposals.** Nothing in the charter sets them yet. Availability counts a request as failed only when the API answers 5xx. "
         "Edit `observability/prometheus/rules.yml` and the constants at the top of `observability/build_dashboard.py`, then re-run it.", 0, 24, 2)
    advance(2)

    # ---- Access control -------------------------------------------------
    row("Access control (every call is also an audit line)")
    stat("Allowed", 'sum(increase(claimsense_api_access_decisions_total{decision="allow"}[$__range]))', 0, 4, color_mode="none")
    stat("Denied", 'sum(increase(claimsense_api_access_decisions_total{decision="deny"}[$__range])) or vector(0)', 4, 4, color_mode="none",
         thresholds=_steps(("green", None), ("orange", 1)))
    stat("401 (no or wrong key)", "sum(increase(claimsense_api_auth_failures_total[$__range])) or vector(0)", 8, 4, color_mode="none")
    stat("Human decisions recorded", "sum(claimsense_api_human_decisions) or vector(0)", 12, 4, color_mode="none")
    stat("Keys", "sum(claimsense_api_keys)", 16, 4, color_mode="none")
    stat("Triage writes refused", 'sum(increase(claimsense_api_triage_writes_total{outcome!~"created|replayed"}[$__range])) or vector(0)', 20, 4, color_mode="none",
         desc="Writes the API refused (stale version, a person already decided, key reused...). The outcome code is in the next panel.")
    advance(4)
    timeseries("Allow vs deny by role", [(f"sum by (decision, role) (rate(claimsense_api_access_decisions_total[{RATE}]))", "{{decision}} / {{role}}")], 0, 12, unit="reqps", stack=True)
    timeseries("Triage writes by outcome", [(f"sum by (outcome) (rate(claimsense_api_triage_writes_total[{RATE}]))", "{{outcome}}")], 12, 12, unit="reqps", stack=True)
    advance(8)

    # ---- Rollback ---------------------------------------------------------
    row("Rollback: voided agent results (a person withdraws a bad recommendation; nothing is deleted)")
    stat("Results voided", 'sum(increase(claimsense_api_triage_voids_total{outcome="voided"}[$__range])) or vector(0)', 0, 6, color_mode="none",
         thresholds=_steps(("green", None), ("orange", 1)),
         desc="Agent results a person voided in the selected range. A claim goes back to not triaged and the agent may write a fresh result.")
    stat("Voided results on record", "sum(claimsense_api_voided_results) or vector(0)", 6, 6, color_mode="none",
         desc="Voided results the API holds since it started its log. They stay on record; they are only no longer the claim's current result.")
    stat("Void requests refused", 'sum(increase(claimsense_api_triage_voids_total{outcome!~"voided|replayed"}[$__range])) or vector(0)', 12, 6, color_mode="none",
         desc="Refused: an agent or observer key, a claim a person already decided, no result, or a result that is no longer the latest.")
    stat("Void repeats (replays)", 'sum(increase(claimsense_api_triage_voids_total{outcome="replayed"}[$__range])) or vector(0)', 18, 6, color_mode="none")
    advance(4)
    timeseries("Void requests by outcome", [(f"sum by (outcome) (rate(claimsense_api_triage_voids_total[{RATE}]))", "{{outcome}}")], 0, 8, unit="reqps", stack=True)
    timeseries("Void share of triage writes", [(f'sum(rate(claimsense_api_triage_voids_total{{outcome="voided"}}[{RATE}])) / clamp_min(sum(rate(claimsense_api_triage_writes_total{{outcome="created"}}[{RATE}])), 1e-9)', "voided / created")], 8, 8, unit="percentunit",
               desc="How often a recorded agent result is later withdrawn. A rising share means the agent's output is being corrected more.")
    advance(8)

    # ---- Agent execution ------------------------------------------------
    row("Agent execution (from the audit log)")
    stat("Operations", "sum(increase(claimsense_agent_operations_total[$__range])) or vector(0)", 0, 4, color_mode="none")
    stat("Triage runs", "sum(increase(claimsense_agent_triage_total[$__range])) or vector(0)", 4, 4, color_mode="none")
    stat("Auto-approved share",
         'sum(increase(claimsense_agent_triage_total{queue="AUTO_APPROVE"}[$__range])) / sum(increase(claimsense_agent_triage_total[$__range]))', 8, 4, unit="percentunit", decimals=1, color_mode="none")
    stat("Sent to a person", 'sum(increase(claimsense_agent_triage_flags_total{flag="route_to_human"}[$__range])) / sum(increase(claimsense_agent_triage_total[$__range]))', 12, 4,
         unit="percentunit", decimals=1, color_mode="none")
    stat("Failed operations", 'sum(increase(claimsense_agent_operations_total{status=~"error|invalid"}[$__range])) or vector(0)', 16, 4, color_mode="none",
         thresholds=_steps(("green", None), ("red", 1)))
    stat("Last agent activity", "time() - claimsense_agent_audit_last_record_timestamp_seconds", 20, 4, unit="s", decimals=0, color_mode="none",
         desc="Seconds since the newest audit record.")
    advance(4)
    timeseries("Triage runs by queue", [("sum by (queue) (increase(claimsense_agent_triage_total[$__interval]))", "{{queue}}")], 0, 12, stack=True, draw="bars")
    timeseries("Operations by status", [("sum by (operation, status) (increase(claimsense_agent_operations_total[$__interval]))", "{{operation}} / {{status}}")], 12, 12, stack=True, draw="bars")
    advance(8)
    timeseries("Operation duration (p95)", [("histogram_quantile(0.95, sum by (le, operation) (rate(claimsense_agent_operation_duration_seconds_bucket[1h])))", "{{operation}}")],
               0, 12, unit="s", desc="Computed over a 1-hour window because agent operations arrive in bursts.")
    bargauge("Slowest pipeline steps (p95)", "topk(8, histogram_quantile(0.95, sum by (le, step) (rate(claimsense_agent_step_duration_seconds_bucket[$__range]))))",
             "{{step}}", 12, 12, unit="s", desc="Where a triage run spends its time.")
    advance(8)

    # ---- Safety ---------------------------------------------------------
    row("Safety signals")
    for i, (title, flag, desc) in enumerate([
        ("Guardrail blocks", "guardrail_blocked", "The output tripwire withheld a payment statement that had no policy citation. Fails safe: the claim goes to a person."),
        ("Injection quarantined", "injection_quarantined", "Claim text or a claim document looked like an instruction to the model and was withheld from it."),
        ("Model degraded", "model_degraded", "The model failed or was refused and the templated wording was used instead."),
        ("Evidence insufficient", "evidence_insufficient", "A required document was missing or still being read."),
    ]):
        stat(title, f'sum(increase(claimsense_agent_triage_flags_total{{flag="{flag}"}}[$__range])) or vector(0)', i * 6, 6, color_mode="none", desc=desc,
             thresholds=_steps(("green", None), ("orange", 1)) if flag in ("guardrail_blocked", "model_degraded") else _steps(("blue", None)))
    advance(4)

    # ---- Model usage and estimated cost ----------------------------------
    row("Model usage and estimated cost")
    cost = "claimsense_agent_model_cost_usd_total"
    stat("Estimated model cost", f"sum(increase({cost}[$__range])) or vector(0)", 0, 4, unit="currencyUSD", decimals=4, color_mode="none",
         desc="Estimated spend in the selected time range: tokens from the audit log times the list prices in model_prices.json. An estimate, not an invoice.")
    stat("Cost per model call", f"sum(increase({cost}[$__range])) / sum(increase(claimsense_agent_model_calls_total[$__range]))", 4, 4, unit="currencyUSD", decimals=5,
         color_mode="none", desc="Estimated spend divided by model calls (successful and failed) in the range.")
    stat("Projected 30 days", f"sum(increase({cost}[$__range])) / $__range_s * 2592000", 8, 4, unit="currencyUSD", decimals=2, color_mode="none",
         desc="The spend in the selected range scaled to 30 days. Only as good as the range: a quiet or busy range gives a poor projection.")
    stat("Total in the audit log", f"sum({cost}) or vector(0)", 12, 4, unit="currencyUSD", decimals=4, color_mode="none",
         desc="Estimated spend across every record in the audit log, since it began.")
    stat("Unpriced model calls", "sum(increase(claimsense_agent_unpriced_model_calls_total[$__range])) or vector(0)", 16, 4, color_mode="none",
         thresholds=_steps(("green", None), ("orange", 1)),
         desc="Calls to a model that has no entry in model_prices.json. Their tokens are counted but their cost is not, so the estimate is too low until a price is added.")
    stat("Price table age (days)", "(time() - claimsense_agent_pricing_as_of_timestamp_seconds) / 86400", 20, 4, unit="d", decimals=0, color_mode="none",
         thresholds=_steps(("green", None), ("orange", 90), ("red", 180)), desc="How old the list prices behind the estimate are. Provider prices change.")
    advance(4)
    timeseries("Estimated cost by brain", [(f"sum by (brain) (increase({cost}[$__interval]))", "{{brain}}")], 0, 12, unit="currencyUSD", stack=True, draw="bars",
               desc="USD per interval, estimated from tokens and the price table. The offline mock brain costs nothing.")
    timeseries("Estimated cost: input vs output tokens", [(f"sum by (direction) (increase({cost}[$__interval]))", "{{direction}}")], 12, 12, unit="currencyUSD", stack=True, draw="bars")
    advance(8)
    timeseries("Tokens by brain", [("sum by (brain, direction) (increase(claimsense_agent_tokens_total[$__interval]))", "{{brain}} {{direction}}")], 0, 12, stack=True, draw="bars",
               desc="The offline mock brain uses none. Token totals come from each provider's own response.")
    timeseries("Model calls", [("sum by (brain, outcome) (increase(claimsense_agent_model_calls_total[$__interval]))", "{{brain}} {{outcome}}")], 12, 12, stack=True, draw="bars")
    advance(8)

    # ---- Quality gates --------------------------------------------------
    row("Quality gates (latest run of each)")
    for i, (op, title) in enumerate([("run_golden_eval", "Golden gate"), ("run_narrative_evaluation", "Narrative evaluator"), ("run_promptfoo_evaluation", "promptfoo grader")]):
        stat(title, f'claimsense_agent_eval_last_pass{{operation="{op}"}}', i * 6, 4, mappings=PASS_MAP, thresholds=_steps(("red", None), ("green", 1)), color_mode="background")
        stat("Cases scored", f'claimsense_agent_eval_last_cases{{operation="{op}"}}', i * 6 + 4, 2, color_mode="none", desc="Cases scored by the latest run.")
    stat("Golden gate age", 'time() - claimsense_agent_eval_last_timestamp_seconds{operation="run_golden_eval"}', 18, 6, unit="s", decimals=0, color_mode="none",
         desc="Seconds since the golden gate last ran. A stale gate is no assurance.")
    advance(4)

    # ---- Work state -----------------------------------------------------
    row("Work state (what the API holds now)")
    bargauge("Latest result by queue", "claimsense_api_latest_results_by_queue", "{{queue}}", 0, 8, 7, desc="Claims whose latest recorded triage result sits in each queue.")
    bargauge("Human decisions", "claimsense_api_human_decisions", "{{decision}}", 8, 8, 7)
    bargauge("Keys by role", "claimsense_api_keys", "{{role}}", 16, 8, 7, desc="Counts only; no key or name is exported.")
    advance(7)

    return {
        "uid": "claimsense-ops", "title": "ClaimSense: operations", "tags": ["claimsense"], "timezone": "browser", "schemaVersion": 39, "version": 1,
        "editable": False, "graphTooltip": 1, "refresh": "30s", "time": {"from": "now-6h", "to": "now"},
        "description": "Service health, SLOs, access control, agent execution, safety signals, model usage and quality gates. Built by observability/build_dashboard.py.",
        "templating": {"list": []}, "annotations": {"list": []}, "panels": _panels,
        "links": [{"title": "Claim drill-down", "type": "link", "icon": "dashboard", "url": "/d/claimsense-claims", "targetBlank": False}],
    }


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8", newline="\n")
    n = sum(1 for p in _panels if p["type"] != "row")
    print(f"wrote {OUT} ({n} panels)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
