"""Prometheus exporter for the agent, built from the agent audit log (standard library only).

The agent runs as short-lived commands (``run``, ``eval``, ``evaluate``) and as an MCP server, so there is no
long-lived process to scrape. Every operation already leaves one tamper-evident record in the audit log, so this
exporter reads that file and turns the records into counters, histograms and gauges. It reads the log
incrementally (only the bytes added since the last scrape) and starts over if the file shrinks or is replaced.

    python -m claimsense_agent metrics-exporter --port 9108            # serve http://127.0.0.1:9108/metrics
    python -m claimsense_agent metrics-exporter --once                 # print the metrics once and exit

Besides /metrics it serves the claim drill-down as JSON for Grafana (/runs, /steps, /guardrails, /failures). Those rows DO
carry claim ids, policy ids, queues and amounts, which is why this port must never be published outside the private network.

What /metrics exports is counts, timings, token totals and the shape of the outcome (queue, verdict, brain, guardrail
flags). It never exports a claim id, a user or host name, free text or a key. The one place a label comes from
free-form data is the step name, which is a fixed string in the pipeline code; any other value is bucketed as
``other``. The endpoint has no authentication, so bind it to localhost or a private network only.
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import audit, pricing

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
OP_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300)
STEP_BUCKETS = (0.001, 0.005, 0.025, 0.1, 0.5, 1, 2.5, 5, 10, 30)
_STEP_OK = re.compile(r"^[A-Za-z0-9_.:>\- ]{1,60}$")
MAX_STEP_NAMES = 40
MAX_RUNS = 2000        # triage runs kept in memory for the drill-down JSON, newest last
MAX_ROWS = 500         # most rows one JSON query returns
_SAFE_CMD = re.compile(r"[^A-Za-z0-9 ,:;._\-]")
WRITE_FINE = ("recorded", "replayed", "not_requested")
VERIFY_EVERY_SECONDS = 60.0


def _esc(v: object) -> str:
    return str(v).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _lab(names: tuple[str, ...], values: tuple[str, ...], extra: str = "") -> str:
    parts = [n + '="' + _esc(v) + '"' for n, v in zip(names, values)] + ([extra] if extra else [])
    return "{" + ",".join(parts) + "}" if parts else ""


def _num(v: float) -> str:
    if v == float("inf"):
        return "+Inf"
    return str(int(v)) if float(v).is_integer() and abs(v) < 1e15 else repr(float(v))


class _Series:
    """One metric family with a fixed label set, kept as plain dicts so the whole state can be rebuilt."""

    def __init__(self, name: str, kind: str, help_: str, labels: tuple[str, ...] = (), buckets: tuple[float, ...] = ()):
        self.name, self.kind, self.help, self.labels, self.buckets = name, kind, help_, labels, buckets
        self.v: dict[tuple[str, ...], Any] = {}

    def inc(self, *values: str, by: float = 1.0) -> None:
        self.v[values] = self.v.get(values, 0.0) + by

    def set(self, value: float, *values: str) -> None:
        self.v[values] = float(value)

    def observe(self, seconds: float, *values: str) -> None:
        row = self.v.setdefault(values, [0.0] * (len(self.buckets) + 2))
        for i, b in enumerate(self.buckets):
            if seconds <= b:
                row[i] += 1
        row[-2] += seconds
        row[-1] += 1

    def render(self) -> list[str]:
        out = ["# HELP " + self.name + " " + self.help, "# TYPE " + self.name + " " + self.kind]
        for k, val in sorted(self.v.items()):
            if self.kind == "histogram":
                for b, c in zip(self.buckets, val):
                    out.append(self.name + "_bucket" + _lab(self.labels, k, 'le="' + _num(b) + '"') + " " + _num(c))
                out.append(self.name + "_bucket" + _lab(self.labels, k, 'le="+Inf"') + " " + _num(val[-1]))
                out.append(self.name + "_sum" + _lab(self.labels, k) + " " + _num(val[-2]))
                out.append(self.name + "_count" + _lab(self.labels, k) + " " + _num(val[-1]))
            else:
                out.append(self.name + _lab(self.labels, k) + " " + _num(val))
        return out


def _epoch(ts: str | None) -> float | None:
    try:
        return datetime.fromisoformat(ts).timestamp() if ts else None
    except ValueError:
        return None


class AuditMetrics:
    def __init__(self, path: str | Path | None = None, verify_every: float = VERIFY_EVERY_SECONDS, pricing_file: str | Path | None = None) -> None:
        self.path = Path(path) if path else audit.default_path()
        self.prices = pricing.load_prices(pricing_file)
        self.verify_every = verify_every
        self._lock = threading.Lock()
        self._chain: tuple[float, dict[str, Any]] | None = None
        self._reset()

    def _reset(self) -> None:
        self._offset = 0
        self._records = 0
        self._last_ts: float | None = None
        self._steps: set[str] = set()
        self._runs: deque[dict[str, Any]] = deque(maxlen=MAX_RUNS)   # one summary per triage run, with its steps
        self._voided: dict[str, str] = {}                              # result_id -> time it was voided
        S = _Series
        self.ops = S("claimsense_agent_operations_total", "counter", "Agent operations finished, by operation, status and source (cli or mcp).", ("operation", "status", "source"))
        self.intents = S("claimsense_agent_write_intents_total", "counter", "Write intents logged before a result was written to the API.", ("operation",))
        self.duration = S("claimsense_agent_operation_duration_seconds", "histogram", "Wall time of an agent operation.", ("operation",), OP_BUCKETS)
        self.triage = S("claimsense_agent_triage_total", "counter", "Triage runs by outcome.", ("queue", "verdict", "brain"))
        self.recs = S("claimsense_agent_recommendations_total", "counter", "Triage runs by who wrote the recommendation (model or template).", ("source",))
        self.flags = S("claimsense_agent_triage_flags_total", "counter", "Triage runs that tripped a safety flag.", ("flag",))
        self.calls = S("claimsense_agent_model_calls_total", "counter", "Model calls by brain and outcome.", ("brain", "outcome"))
        self.tokens = S("claimsense_agent_tokens_total", "counter", "Model tokens by brain and direction.", ("brain", "direction"))
        self.cost = S("claimsense_agent_model_cost_usd_total", "counter", "Estimated model spend in USD, from token counts and the price table (an estimate, not an invoice).", ("brain", "direction"))
        self.unpriced = S("claimsense_agent_unpriced_model_calls_total", "counter", "Model calls whose brain has no entry in the price table, so no cost is counted for them.", ("brain",))
        self.step = S("claimsense_agent_step_duration_seconds", "histogram", "Time spent in each pipeline step.", ("kind", "step"), STEP_BUCKETS)
        self.eval_pass = S("claimsense_agent_eval_last_pass", "gauge", "1 if the latest run of this evaluation passed its gate, else 0.", ("operation",))
        self.eval_cases = S("claimsense_agent_eval_last_cases", "gauge", "Cases scored by the latest run of this evaluation.", ("operation",))
        self.eval_ts = S("claimsense_agent_eval_last_timestamp_seconds", "gauge", "Unix time of the latest run of this evaluation.", ("operation",))

    # -- reading ----------------------------------------------------------
    def _step_label(self, name: str) -> str:
        if not isinstance(name, str) or not _STEP_OK.match(name):
            return "other"
        if name not in self._steps and len(self._steps) >= MAX_STEP_NAMES:
            return "other"
        self._steps.add(name)
        return name

    def _apply(self, r: dict[str, Any]) -> None:
        self._records += 1
        ts = _epoch(r.get("ts"))
        if ts:
            self._last_ts = ts
        op = str(r.get("operation") or r.get("event") or "unknown")[:60]
        status = str(r.get("status") or "unknown")[:30]
        if status == "started":
            self.intents.inc(op)
            return
        source = str(r.get("source") or "cli")[:10]
        self.ops.inc(op, status, source)
        if isinstance(r.get("duration_ms"), (int, float)):
            self.duration.observe(r["duration_ms"] / 1000.0, op)
        t = r.get("tokens") or {}
        brain = str(r.get("brain") or "none")[:30]
        if t.get("calls") or t.get("total_tokens"):
            self.calls.inc(brain, "ok", by=max(int(t.get("calls") or 0) - int(t.get("failed_calls") or 0), 0))
            self.calls.inc(brain, "failed", by=int(t.get("failed_calls") or 0))
            self.tokens.inc(brain, "input", by=int(t.get("input_tokens") or 0))
            self.tokens.inc(brain, "output", by=int(t.get("output_tokens") or 0))
            cost = pricing.cost_usd(brain, int(t.get("input_tokens") or 0), int(t.get("output_tokens") or 0), self.prices)
            if cost is None:
                self.unpriced.inc(brain, by=int(t.get("calls") or 0))
            else:
                self.cost.inc(brain, "input", by=cost[0])
                self.cost.inc(brain, "output", by=cost[1])
        for s in r.get("steps") or []:
            if isinstance(s.get("ms"), (int, float)):
                self.step.observe(s["ms"] / 1000.0, str(s.get("kind") or "?")[:20], self._step_label(s.get("step")))
        res = r.get("result") or {}
        if r.get("event") == "triage":
            self._runs.append(self._summarise(r, brain))
        elif r.get("event") == "void" and status == "ok" and isinstance(r.get("result_id"), str):
            self._voided[r["result_id"]] = str(r.get("ts") or "")
        if r.get("event") == "triage" and status == "ok":
            self.triage.inc(str(res.get("queue") or "?"), str(res.get("coverage_verdict") or "?"), brain)
            self.recs.inc(str(res.get("recommendation_source") or "?"))
            for flag in ("guardrail_blocked", "injection_quarantined", "model_degraded", "route_to_human", "evidence_sufficient"):
                if flag == "evidence_sufficient":
                    if res.get(flag) is False:
                        self.flags.inc("evidence_insufficient")
                elif res.get(flag):
                    self.flags.inc(flag)
        if r.get("event") in ("eval", "evaluate") and "gate" in res:
            self.eval_pass.set(1 if res.get("gate") == "PASS" and status == "ok" else 0, op)
            self.eval_cases.set(res.get("cases") or 0, op)
            if ts:
                self.eval_ts.set(ts, op)

    # -- the claim drill-down ------------------------------------------------
    def _cost(self, brain: str, tokens: dict[str, Any]) -> float | None:
        """Estimated USD for these tokens, or None if the brain has no price (never guessed)."""
        c = pricing.cost_usd(brain, int(tokens.get("input_tokens") or 0), int(tokens.get("output_tokens") or 0), self.prices)
        return None if c is None else round(c[0] + c[1], 6)

    def _summarise(self, r: dict[str, Any], brain: str) -> dict[str, Any]:
        """One triage run, flattened for a table: who/what/result, tokens and cost, guardrails, and whether it failed."""
        res = r.get("result") or {}
        t = r.get("tokens") or {}
        steps = [s for s in (r.get("steps") or []) if isinstance(s, dict)]
        write_status = str(res.get("write_status") or "not_requested")
        result_id = next((s.get("result_id") for s in steps if isinstance(s.get("result_id"), str)), None)
        why: list[str] = []
        if r.get("status") != "ok":
            why.append(f"run {r.get('status')}")
        if res.get("guardrail_blocked"):
            why.append("the output guardrail blocked the draft statement")
        if res.get("model_degraded"):
            why.append("the model failed or was rejected, so the template was used")
        if res.get("failed_checks"):
            why.append("checks failed: " + ", ".join(str(x) for x in res["failed_checks"])[:160])
        if write_status not in WRITE_FINE:
            why.append(f"write {write_status}")
        flags = [f for f, on in (("blocked", res.get("guardrail_blocked")), ("quarantined", res.get("injection_quarantined"))) if on]
        return {
            "ts": r.get("ts"), "seq": r.get("seq"), "claim_id": r.get("claim_id") or res.get("claim_id"),
            "trace_id": r.get("trace_id"), "brain": brain, "status": r.get("status"), "source": r.get("source"),
            "queue": res.get("queue"), "verdict": res.get("coverage_verdict"), "payable_usd": res.get("payable_usd"),
            "category": res.get("category"), "guardrail": "+".join(flags) or "clean",
            "policy_ids": ", ".join(str(c) for c in (res.get("citations") or [])[:12]),
            "calls": int(t.get("calls") or 0), "input_tokens": int(t.get("input_tokens") or 0),
            "output_tokens": int(t.get("output_tokens") or 0), "total_tokens": int(t.get("total_tokens") or 0),
            "cost_usd": self._cost(brain, t), "duration_ms": r.get("duration_ms"), "steps": len(steps),
            "write_status": write_status, "result_id": result_id, "rerun": bool(r.get("rerun")),
            "failed": bool(why), "failure": "; ".join(why), "_steps": steps,
        }

    def _rollback(self, run: dict[str, Any], newest: dict[str, str | None]) -> tuple[str, str]:
        """(state, command). A result can only be rolled back if the run failed and a result was actually recorded."""
        if not run["failed"]:
            return "-", ""
        rid = run["result_id"]
        if run["write_status"] not in ("recorded", "replayed") or not rid:
            return "nothing recorded", ""
        if rid in self._voided:
            return "voided", ""
        if newest.get(run["claim_id"]) != rid:
            return "superseded", ""
        reason = _SAFE_CMD.sub("", "agent run failed: " + run["failure"])[:200].strip()
        return "available", (f'python labs/void_result.py --claim {run["claim_id"]} --result-id {rid} --reason "{reason}" --yes')

    def _rows(self, claim: str = "", status: str = "all", limit: int = 100, trace_id: str = "", rollback: str = "") -> list[dict[str, Any]]:
        """Run rows, newest first. ``claim`` is one id or a comma list ('' or 'All' = every claim)."""
        self.refresh()
        wanted = {c.strip() for c in claim.split(",") if c.strip() and c.strip().lower() not in ("all", "$__all")}
        with self._lock:
            runs = list(self._runs)
            newest: dict[str, str | None] = {}
            for run in runs:  # oldest first, so the last recorded result per claim wins
                if run["write_status"] in ("recorded", "replayed") and run["result_id"]:
                    newest[run["claim_id"]] = run["result_id"]
            out = []
            for run in reversed(runs):
                if wanted and run["claim_id"] not in wanted:
                    continue
                if trace_id and run["trace_id"] != trace_id:
                    continue
                if status == "failed" and not run["failed"]:
                    continue
                if status == "ok" and run["failed"]:
                    continue
                state, cmd = self._rollback(run, newest)
                if rollback and state != rollback:
                    continue
                row = {k: v for k, v in run.items() if k != "_steps"}
                row.update(rollback=state, rollback_command=cmd)
                out.append(row)
                if len(out) >= max(1, min(limit, MAX_ROWS)):
                    break
            return out

    def runs(self, claim: str = "", status: str = "all", limit: int = 100, trace_id: str = "") -> list[dict[str, Any]]:
        return self._rows(claim, status, limit, trace_id)

    def failures(self, claim: str = "", limit: int = 100, rollback: str = "") -> list[dict[str, Any]]:
        """Failed runs. ``rollback`` keeps one state: available, voided, superseded or 'nothing recorded'."""
        return self._rows(claim, "failed", limit, rollback=rollback)

    def steps(self, trace_id: str = "") -> list[dict[str, Any]]:
        """Every step of one run, in order, with tokens, cost, outcome, the guardrail's reason and the policy ids cited."""
        self.refresh()
        with self._lock:
            run = next((r for r in reversed(self._runs) if r["trace_id"] == trace_id), None) if trace_id else (self._runs[-1] if self._runs else None)
            if run is None:
                return []
            out = []
            for i, s in enumerate(run["_steps"], 1):
                tok = s.get("tokens") or {}
                out.append({
                    "n": i, "claim_id": run["claim_id"], "trace_id": run["trace_id"], "step": s.get("step"), "kind": s.get("kind"),
                    "depth": s.get("depth"), "ms": s.get("ms"), "outcome": s.get("outcome") or "",
                    "reason": s.get("reason") or "", "policy_ids": ", ".join(str(x) for x in (s.get("policy_ids") or [])),
                    "calls": int(tok.get("calls") or 0), "input_tokens": int(tok.get("input_tokens") or 0),
                    "output_tokens": int(tok.get("output_tokens") or 0),
                    "cost_usd": self._cost(run["brain"], tok) if tok else 0.0, "result_id": s.get("result_id") or "",
                })
            return out

    def guardrails(self, claim: str = "", limit: int = 100, outcome: str = "") -> list[dict[str, Any]]:
        """Every guardrail and tripwire result across runs: what it decided, why, and the policy ids it cited."""
        self.refresh()
        wanted = {c.strip() for c in claim.split(",") if c.strip() and c.strip().lower() not in ("all", "$__all")}
        with self._lock:
            out = []
            for run in reversed(self._runs):
                if wanted and run["claim_id"] not in wanted:
                    continue
                for s in run["_steps"]:
                    if s.get("kind") != "guardrail" or (outcome and s.get("outcome") != outcome):
                        continue
                    out.append({"ts": run["ts"], "claim_id": run["claim_id"], "trace_id": run["trace_id"], "guardrail": s.get("step"),
                                "outcome": s.get("outcome") or "", "reason": s.get("reason") or "",
                                "policy_ids": ", ".join(str(x) for x in (s.get("policy_ids") or [])), "queue": run["queue"]})
                    if len(out) >= max(1, min(limit, MAX_ROWS)):
                        return out
            return out

    def refresh(self) -> None:
        with self._lock:
            try:
                size = self.path.stat().st_size
            except OSError:
                if self._offset:
                    self._reset()
                return
            if size < self._offset:
                self._reset()
            if size == self._offset:
                return
            with open(self.path, "rb") as f:
                f.seek(self._offset)
                data = f.read(size - self._offset)
            end = data.rfind(b"\n") + 1  # only whole lines; a half-written record waits for the next scrape
            for line in data[:end].splitlines():
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(rec, dict):
                    self._apply(rec)
            self._offset += end

    def _chain_state(self) -> dict[str, Any]:
        now = time.monotonic()
        if self._chain is None or now - self._chain[0] >= self.verify_every:
            try:
                self._chain = (now, audit.verify(self.path))
            except Exception as e:  # noqa: BLE001
                self._chain = (now, {"ok": False, "entries": 0, "bad_line": None, "reason": type(e).__name__})
        return self._chain[1]

    def render(self) -> str:
        self.refresh()
        chain = self._chain_state()
        with self._lock:
            lines: list[str] = []
            for s in (self.ops, self.intents, self.duration, self.triage, self.recs, self.flags, self.calls, self.tokens,
                      self.cost, self.unpriced, self.step, self.eval_pass, self.eval_cases, self.eval_ts):
                lines += s.render()
            gauges = [
                ("claimsense_agent_audit_records", "Records read from the agent audit log.", self._records),
                ("claimsense_agent_audit_chain_valid", "1 if the audit log hash chain verifies, 0 if it was edited, cut or reordered.", 1 if chain.get("ok") else 0),
                ("claimsense_agent_audit_chain_bad_line", "Line where the chain first fails (0 if it verifies).", chain.get("bad_line") or 0),
                ("claimsense_agent_audit_log_present", "1 if the audit log file exists.", 1 if self.path.exists() else 0),
            ]
            as_of = pricing.as_of_epoch(self.prices)
            if as_of:
                gauges.append(("claimsense_agent_pricing_as_of_timestamp_seconds", "Date of the price table behind the cost estimate (Unix time).", as_of))
            if self._last_ts:
                gauges.append(("claimsense_agent_audit_last_record_timestamp_seconds", "Unix time of the newest audit record.", self._last_ts))
            for name, help_, v in gauges:
                lines += ["# HELP " + name + " " + help_, "# TYPE " + name + " gauge", name + " " + _num(v)]
        return "\n".join(lines) + "\n"


def make_handler(am: AuditMetrics):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ClaimSenseAgentExporter/0.1"

        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            q = {k: v[-1] for k, v in parse_qs(urlparse(self.path).query).items()}
            limit = int(q["limit"]) if q.get("limit", "").isdigit() else 100
            json_routes = {
                "/runs": lambda: am.runs(q.get("claim", ""), q.get("status", "all"), limit, q.get("trace_id", "")),
                "/failures": lambda: am.failures(q.get("claim", ""), limit, q.get("rollback", "")),
                "/steps": lambda: am.steps(q.get("trace_id", "")),
                "/guardrails": lambda: am.guardrails(q.get("claim", ""), limit, q.get("outcome", "")),
            }
            if path == "/metrics":
                body, ctype, status = am.render().encode(), CONTENT_TYPE, 200
            elif path in json_routes:
                body, ctype, status = json.dumps(json_routes[path](), ensure_ascii=True).encode(), "application/json", 200
            elif path == "/healthz":
                body, ctype, status = b"ok\n", "text/plain", 200
            else:
                body, ctype, status = b"not found\n", "text/plain", 404
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


def serve(path: str | Path | None, host: str, port: int, pricing_file: str | Path | None = None) -> ThreadingHTTPServer:
    am = AuditMetrics(path, pricing_file=pricing_file)
    srv = ThreadingHTTPServer((host, port), make_handler(am))
    srv.daemon_threads = True
    srv.audit_metrics = am  # type: ignore[attr-defined]
    return srv
