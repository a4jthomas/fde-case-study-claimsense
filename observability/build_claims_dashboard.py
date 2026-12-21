"""Builds observability/grafana/dashboards/claimsense-claims.json: the claim-by-claim drill-down of the agent.

The main dashboard (build_dashboard.py) shows counts from Prometheus, which by design never carry a claim id. This one
answers "what did the agent do on THIS claim, step by step?" from the JSON the agent exporter serves (/runs, /steps,
/guardrails, /failures), read through the Infinity data source. Edit here, then:

    python observability/build_claims_dashboard.py

Rolling a claim back is a person's act, so the dashboard shows the exact command to run and never holds a key.
A test (agent/tests/test_observability.py) checks that every column a panel selects is a field the exporter returns.
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "grafana" / "dashboards" / "claimsense-claims.json"
UID = "claimsense-claims"
MAIN_UID = "claimsense-ops"
DS = {"type": "yesoreyeram-infinity-datasource", "uid": "claimsense-runs"}
EXPORTER = "http://agent-exporter:9108"

_panels: list[dict] = []
_id = [0]
_y = [0]


def _next() -> int:
    _id[0] += 1
    return _id[0]


def col(selector: str, text: str, type_: str = "string") -> dict:
    return {"selector": selector, "text": text, "type": type_}


def query(path: str, columns: list[dict], params: dict[str, str] | None = None, ref: str = "A") -> dict:
    return {
        "refId": ref, "datasource": DS, "type": "json", "source": "url", "format": "table", "parser": "backend", "root_selector": "",
        "url": EXPORTER + path, "url_options": {"method": "GET", "params": [{"key": k, "value": v} for k, v in (params or {}).items()]},
        "columns": columns,
    }


def row(title: str) -> None:
    _panels.append({"id": _next(), "type": "row", "title": title, "collapsed": False, "gridPos": {"h": 1, "w": 24, "x": 0, "y": _y[0]}, "panels": []})
    _y[0] += 1


def _pos(x: int, w: int, h: int) -> dict:
    return {"h": h, "w": w, "x": x, "y": _y[0]}


def advance(h: int) -> None:
    _y[0] += h


def _map(pairs: dict[str, str]) -> list[dict]:
    return [{"type": "value", "options": {k: {"text": k, "color": c} for k, c in pairs.items()}}]


OUTCOME_COLORS = {
    "ok": "green", "passed": "green", "grounded": "green", "recorded": "green", "replayed": "green", "COVERED": "green", "AUTO_APPROVE": "green",
    "blocked": "red", "quarantined": "orange", "error": "red", "degraded": "orange", "incomplete": "orange", "empty": "orange",
    "NOT_COVERED": "orange", "BLOCKED": "red", "stale_version": "red", "unavailable": "red", "invalid": "red", "key_reused": "red",
    "human_decision_present": "orange", "denied": "orange", "not_found": "orange", "write_failed": "red", "refused": "orange",
}
ROLLBACK_COLORS = {"available": "red", "voided": "blue", "superseded": "purple", "nothing recorded": "text", "-": "text"}


def _override(field: str, **props) -> dict:
    return {"matcher": {"id": "byName", "options": field}, "properties": [{"id": k, "value": v} for k, v in props.items()]}


def table(title, targets, x, w, h, order, overrides=None, desc="", sort=None):
    """A table of Infinity rows. ``order`` is the column order (names as set in ``columns``)."""
    _panels.append({
        "id": _next(), "type": "table", "title": title, "description": desc, "datasource": DS, "gridPos": _pos(x, w, h),
        "targets": targets,
        "fieldConfig": {"defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": True, "filterable": True}}, "overrides": overrides or []},
        "options": {"showHeader": True, "cellHeight": "sm", "sortBy": [{"displayName": sort, "desc": True}] if sort else [],
                    "footer": {"show": False}},
        "transformations": [{"id": "organize", "options": {
            "indexByName": {n: i for i, n in enumerate(order)},
            "excludeByName": {c["text"]: True for t in targets for c in t["columns"] if c["text"] not in order},  # columns not listed are hidden
            "renameByName": {}}}],
    })


def stat(title, target, calc, field, x, w=4, h=4, unit="short", decimals=None, desc="", thresholds=None):
    fc = {"unit": unit, "noValue": "0", "thresholds": thresholds or {"mode": "absolute", "steps": [{"color": "green", "value": None}]}}
    if decimals is not None:
        fc["decimals"] = decimals
    _panels.append({
        "id": _next(), "type": "stat", "title": title, "description": desc, "datasource": DS, "gridPos": _pos(x, w, h), "targets": [target],
        "fieldConfig": {"defaults": fc, "overrides": []},
        "options": {"reduceOptions": {"calcs": [calc], "fields": f"/^{field}$/", "values": False}, "colorMode": "none", "graphMode": "none", "textMode": "auto", "justifyMode": "center"},
    })


def text(content, x, w, h, title=""):
    _panels.append({"id": _next(), "type": "text", "title": title, "gridPos": _pos(x, w, h), "options": {"mode": "markdown", "content": content}})


# The columns each exporter route returns, as Grafana columns.
RUN_COLS = [
    col("ts", "Time", "timestamp"), col("claim_id", "Claim"), col("trace_id", "Trace"), col("brain", "Brain"), col("status", "Status"),
    col("queue", "Queue"), col("verdict", "Verdict"), col("payable_usd", "Payable USD", "number"), col("guardrail", "Guardrail"),
    col("policy_ids", "Policy ids cited"), col("input_tokens", "Tokens in", "number"), col("output_tokens", "Tokens out", "number"),
    col("total_tokens", "Tokens", "number"), col("cost_usd", "Est. cost USD", "number"), col("duration_ms", "ms", "number"),
    col("write_status", "Write"), col("result_id", "Result id"), col("failed", "Failed", "boolean"), col("failure", "Why it failed"),
    col("rollback", "Rollback"),
]
STEP_COLS = [
    col("n", "#", "number"), col("claim_id", "Claim"), col("step", "Step"), col("kind", "Kind"), col("outcome", "Outcome"), col("reason", "Reason"),
    col("policy_ids", "Policy ids cited"), col("ms", "ms", "number"), col("calls", "Model calls", "number"), col("input_tokens", "Tokens in", "number"),
    col("output_tokens", "Tokens out", "number"), col("cost_usd", "Est. cost USD", "number"), col("result_id", "Result id"),
]
GUARD_COLS = [
    col("ts", "Time", "timestamp"), col("claim_id", "Claim"), col("guardrail", "Guardrail"), col("outcome", "Outcome"), col("reason", "Reason"),
    col("policy_ids", "Policy ids cited"), col("queue", "Queue"), col("trace_id", "Trace"),
]
FAIL_COLS = [
    col("ts", "Time", "timestamp"), col("claim_id", "Claim"), col("failure", "Why it failed"), col("write_status", "Write"), col("result_id", "Result id"),
    col("rollback", "Rollback"), col("rollback_command", "Command to roll back"), col("trace_id", "Trace"),
]

DRILL_URL = f"/d/{UID}/claimsense-claim-drill-down?orgId=1&${{__url_time_range}}&var-claim=${{__data.fields.Claim}}&var-trace=${{__data.fields.Trace}}"


def build() -> dict:
    _panels.clear()
    _id[0] = _y[0] = 0
    claim, trace = "${claim}", "${trace}"

    row("Overview (the latest 500 runs for the claim filter above; empty filter = all claims)")
    base = {"claim": claim, "limit": "500"}
    stat("Triage runs", query("/runs", RUN_COLS, base), "count", "Claim", 0, 4, desc="Runs in the audit log (newest 500), for the claim filter.")
    stat("Failed runs", query("/failures", RUN_COLS, base), "count", "Claim", 4, 4,
         thresholds={"mode": "absolute", "steps": [{"color": "green", "value": None}, {"color": "red", "value": 1}]},
         desc="Runs with a blocked guardrail, a failed check, a degraded model, a refused write or an error.")
    stat("Rollback available", query("/failures", RUN_COLS, {**base, "rollback": "available"}), "count", "Claim", 8, 4,
         thresholds={"mode": "absolute", "steps": [{"color": "green", "value": None}, {"color": "orange", "value": 1}]},
         desc="Failed runs whose recorded result is still the claim's current one, so a person can void it.")
    stat("Tokens", query("/runs", RUN_COLS, base), "sum", "Tokens", 12, 4, desc="Model tokens across those runs.")
    stat("Estimated cost", query("/runs", RUN_COLS, base), "sum", "Est. cost USD", 16, 4, unit="currencyUSD", decimals=4,
         desc="Estimated from tokens and the price table (an estimate, not an invoice). The offline mock brain costs nothing.")
    stat("Tripwire blocks", query("/guardrails", GUARD_COLS, {**base, "outcome": "blocked"}), "count", "Outcome", 20, 4,
         thresholds={"mode": "absolute", "steps": [{"color": "green", "value": None}, {"color": "red", "value": 1}]},
         desc="Times the output tripwire withheld a payment statement that had no policy citation.")
    advance(4)

    row("Triage runs: click a claim to drill into its steps")
    table("Triage runs", [query("/runs", RUN_COLS, {"claim": claim, "limit": "200"})], 0, 24, 11,
          [c["text"] for c in RUN_COLS], sort="Time",
          desc="Newest first. Click a Claim to open its steps below. Failed runs are red; the Rollback column says whether the result can still be voided.",
          overrides=[
              {"matcher": {"id": "byName", "options": "Claim"}, "properties": [
                  {"id": "links", "value": [{"title": "Drill into this run", "url": DRILL_URL, "targetBlank": False}]},
                  {"id": "custom.cellOptions", "value": {"type": "color-text"}}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "blue"}}]},
              _override("Failed", mappings=[{"type": "value", "options": {"true": {"text": "FAILED", "color": "red"}, "false": {"text": "ok", "color": "green"}}}],
                        **{"custom.cellOptions": {"type": "color-text"}}),
              _override("Status", mappings=_map(OUTCOME_COLORS), **{"custom.cellOptions": {"type": "color-text"}}),
              _override("Write", mappings=_map(OUTCOME_COLORS), **{"custom.cellOptions": {"type": "color-text"}}),
              _override("Guardrail", mappings=_map({"clean": "green", "blocked": "red", "quarantined": "orange", "blocked+quarantined": "red"}),
                        **{"custom.cellOptions": {"type": "color-text"}}),
              _override("Rollback", mappings=_map(ROLLBACK_COLORS), **{"custom.cellOptions": {"type": "color-text"}}),
              _override("Est. cost USD", unit="currencyUSD", decimals=6),
              _override("Payable USD", unit="locale", decimals=0),
              _override("Policy ids cited", **{"custom.width": 260}),
              _override("Why it failed", **{"custom.width": 260}),
          ])
    advance(11)

    row("Selected run, step by step (set by clicking a claim above, or paste a trace id into the Trace box)")
    table("Selected run", [query("/runs", RUN_COLS, {"claim": claim, "trace_id": trace, "limit": "1"})], 0, 24, 4,
          ["Claim", "Trace", "Brain", "Queue", "Verdict", "Payable USD", "Guardrail", "Policy ids cited", "Tokens in", "Tokens out", "Est. cost USD",
           "Write", "Result id", "Failed", "Rollback", "Why it failed"],
          desc="With no Trace set, the newest run for the claim filter.",
          overrides=[_override("Failed", mappings=[{"type": "value", "options": {"true": {"text": "FAILED", "color": "red"}, "false": {"text": "ok", "color": "green"}}}],
                               **{"custom.cellOptions": {"type": "color-text"}}),
                     _override("Rollback", mappings=_map(ROLLBACK_COLORS), **{"custom.cellOptions": {"type": "color-text"}}),
                     _override("Est. cost USD", unit="currencyUSD", decimals=6), _override("Payable USD", unit="locale", decimals=0)])
    advance(4)
    step_order = ["#", "Step", "Outcome", "Tokens in", "Tokens out", "Est. cost USD", "ms", "Model calls", "Reason", "Policy ids cited", "Kind", "Result id", "Claim"]
    table("Steps: what each step did, what it cost and why it decided", [query("/steps", STEP_COLS, {"trace_id": trace})], 0, 24, 11,
          step_order,
          desc="One row per pipeline step in order. Outcome and Reason show the guardrail or tripwire result; Policy ids cited are the policy clauses it relied on. "
               "Tokens and cost are per step, and the steps at depth 0 add up to the run's total.",
          overrides=[
              _override("Outcome", mappings=_map(OUTCOME_COLORS), **{"custom.cellOptions": {"type": "color-text"}}),
              _override("Reason", **{"custom.width": 420}), _override("Policy ids cited", **{"custom.width": 240}), _override("Step", **{"custom.width": 270}),
              _override("#", **{"custom.width": 44}), _override("Outcome", **{"custom.width": 110}), _override("Model calls", **{"custom.width": 90}),
              _override("Tokens in", **{"custom.cellOptions": {"type": "gauge", "mode": "gradient"}, "custom.width": 120}),
              _override("Tokens out", **{"custom.cellOptions": {"type": "gauge", "mode": "gradient"}, "custom.width": 120}),
              _override("Est. cost USD", **{"custom.width": 110}),
              _override("Est. cost USD", unit="currencyUSD", decimals=6),
              _override("ms", **{"custom.cellOptions": {"type": "gauge", "mode": "basic"}, "custom.width": 120}, unit="ms", decimals=1),
          ])
    advance(11)

    row("Guardrails and tripwires: what each decided, why, and the policy ids cited")
    table("Guardrail and tripwire results", [query("/guardrails", GUARD_COLS, {"claim": claim, "limit": "200"})], 0, 24, 9,
          [c["text"] for c in GUARD_COLS], sort="Time",
          desc="Input guardrail (quarantines instruction-like text) and output tripwire (a payment statement needs a policy citation). "
               "Sort or filter Outcome for blocked and quarantined.",
          overrides=[_override("Outcome", mappings=_map(OUTCOME_COLORS), **{"custom.cellOptions": {"type": "color-text"}}),
                     _override("Reason", **{"custom.width": 420}), _override("Policy ids cited", **{"custom.width": 260})])
    advance(9)

    row("Failed runs and rollback")
    table("Failed runs", [query("/failures", FAIL_COLS, {"claim": claim, "limit": "200"})], 0, 24, 9,
          [c["text"] for c in FAIL_COLS], sort="Time",
          desc="Rollback: available = a result was recorded and is still the claim's current one; voided = a person already rolled it back; "
               "superseded = a newer result replaced it; nothing recorded = the run failed before anything was written, so there is nothing to roll back.",
          overrides=[_override("Rollback", mappings=_map(ROLLBACK_COLORS), **{"custom.cellOptions": {"type": "color-text"}}),
                     _override("Write", mappings=_map(OUTCOME_COLORS), **{"custom.cellOptions": {"type": "color-text"}}),
                     _override("Why it failed", **{"custom.width": 300}), _override("Command to roll back", **{"custom.width": 520})])
    advance(9)
    text("**How to roll a failed claim back.** Voiding withdraws the agent's recommendation and sends the claim back to *not triaged*. Nothing is deleted. "
         "It is a person's act, so this dashboard never holds a key and has no button: copy the command for the claim from the table above (it runs `labs/void_result.py`), set your own adjuster or lead key, and run it.\n\n"
         "```powershell\n$env:CLAIMSENSE_API_KEY = \"<your adjuster or lead key>\"\n<paste the command from the table>\n```\n\n"
         "The command ends in `--yes`, so it takes effect when you run it. To preview first, delete `--yes`: without it the script only shows what it would void. Edit the `--reason` text if you want a clearer note. "
         "A claim a person has already decided cannot be voided, and a result that is no longer the claim's latest is refused. "
         "Once voided, the row turns blue (*voided*) within a minute. A void made some other way (for example with curl) is in the API's audit log but will not show here. "
         "Details: `docs/api-reference.md`.",
         0, 24, 6, title="Rolling back")
    advance(6)

    return {
        "uid": UID, "title": "ClaimSense: claim drill-down", "tags": ["claimsense"], "timezone": "browser", "schemaVersion": 39, "version": 1,
        "editable": False, "graphTooltip": 0, "refresh": "30s", "time": {"from": "now-6h", "to": "now"},
        "description": "Step-by-step agent execution per claim: tokens and cost per step, guardrail and tripwire results with the policy ids cited, and rollback of failed claims. Built by observability/build_claims_dashboard.py.",
        "templating": {"list": [
            {"name": "claim", "label": "Claim id (empty = all)", "type": "textbox", "query": "", "current": {"text": "", "value": ""},
             "options": [{"selected": True, "text": "", "value": ""}], "hide": 0},
            {"name": "trace", "label": "Trace (set by clicking a claim)", "type": "textbox", "query": "", "current": {"text": "", "value": ""},
             "options": [{"selected": True, "text": "", "value": ""}], "hide": 0},
        ]},
        "annotations": {"list": []}, "panels": _panels,
        "links": [{"title": "Operations dashboard", "type": "link", "icon": "dashboard", "url": f"/d/{MAIN_UID}", "targetBlank": False}],
    }


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8", newline="\n")
    n = sum(1 for p in _panels if p["type"] != "row")
    print(f"wrote {OUT} ({n} panels)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
