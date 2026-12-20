"""Prometheus metrics for the API, standard library only.

A tiny registry (counters, histograms, gauges read at scrape time) that renders the Prometheus text exposition
format. It holds counts and timings only: never a claim id, a user name, a key, free text or an IP address, so the
output carries no claim data. Label values are drawn from small fixed sets (see ``bounded_action``), so a client
cannot grow the registry by sending odd methods or paths.
"""
from __future__ import annotations

import threading
from typing import Callable, Iterable

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
DEFAULT_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
_KNOWN_VERBS = {"read", "write", "create", "update", "delete", "list"}


def _esc(v: object) -> str:
    return str(v).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(names: tuple[str, ...], values: tuple[str, ...], extra: str = "") -> str:
    parts = [f'{n}="{_esc(v)}"' for n, v in zip(names, values)] + ([extra] if extra else [])
    return "{" + ",".join(parts) + "}" if parts else ""


def _num(v: float) -> str:
    if v == float("inf"):
        return "+Inf"
    return repr(int(v)) if float(v).is_integer() and abs(v) < 1e15 else repr(float(v))


class Counter:
    def __init__(self, name: str, help_: str, labels: tuple[str, ...] = ()):
        self.name, self.help, self.labels = name, help_, labels
        self._v: dict[tuple[str, ...], float] = {}
        self._lock = threading.Lock()

    def inc(self, *values: str, by: float = 1.0) -> None:
        with self._lock:
            self._v[values] = self._v.get(values, 0.0) + by

    def render(self) -> list[str]:
        out = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} counter"]
        with self._lock:
            items = sorted(self._v.items())
        out += [f"{self.name}{_labels(self.labels, k)} {_num(v)}" for k, v in items]
        return out


class Histogram:
    def __init__(self, name: str, help_: str, labels: tuple[str, ...] = (), buckets: Iterable[float] = DEFAULT_BUCKETS):
        self.name, self.help, self.labels = name, help_, labels
        self.buckets = tuple(sorted(buckets))
        self._v: dict[tuple[str, ...], list[float]] = {}  # per bucket count..., then sum, then count
        self._lock = threading.Lock()

    def observe(self, seconds: float, *values: str) -> None:
        with self._lock:
            row = self._v.setdefault(values, [0.0] * (len(self.buckets) + 2))
            for i, b in enumerate(self.buckets):
                if seconds <= b:
                    row[i] += 1
            row[-2] += seconds
            row[-1] += 1

    def render(self) -> list[str]:
        out = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} histogram"]
        with self._lock:
            items = sorted((k, list(r)) for k, r in self._v.items())
        for k, row in items:
            for b, c in zip(self.buckets, row):
                le = 'le="' + _num(b) + '"'
                out.append(self.name + "_bucket" + _labels(self.labels, k, le) + " " + _num(c))
            le = 'le="+Inf"'
            out.append(self.name + "_bucket" + _labels(self.labels, k, le) + " " + _num(row[-1]))
            out.append(self.name + "_sum" + _labels(self.labels, k) + " " + _num(row[-2]))
            out.append(self.name + "_count" + _labels(self.labels, k) + " " + _num(row[-1]))
        return out


class GaugeFunc:
    """A gauge whose samples are produced at scrape time by ``fn() -> {label values tuple: value}``."""

    def __init__(self, name: str, help_: str, fn: Callable[[], dict[tuple[str, ...], float]], labels: tuple[str, ...] = ()):
        self.name, self.help, self.labels, self.fn = name, help_, labels, fn

    def render(self) -> list[str]:
        out = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} gauge"]
        try:
            samples = self.fn()
        except Exception:  # noqa: BLE001  a broken gauge must never break the scrape
            samples = {}
        out += [f"{self.name}{_labels(self.labels, k)} {_num(v)}" for k, v in sorted(samples.items())]
        return out


class Registry:
    def __init__(self) -> None:
        self._items: list[object] = []

    def add(self, metric):
        self._items.append(metric)
        return metric

    def render(self) -> str:
        lines: list[str] = []
        for m in self._items:
            lines += m.render()
        return "\n".join(lines) + "\n"


def bounded_action(action: str) -> str:
    """Keep the ``action`` label to a fixed set: ``noun.verb`` for known routes and verbs, else a generic bucket."""
    if action.startswith("unrouted."):
        return "unrouted"
    noun, _, verb = action.rpartition(".")
    return f"{noun}.{verb}" if noun and verb in _KNOWN_VERBS else f"{noun or action}.other"


class ApiMetrics:
    """The API's metric set. ``observe_request`` is called once per response, whatever its status."""

    def __init__(self, server) -> None:
        import time

        self._started = time.time()
        self.registry = r = Registry()
        self.requests = r.add(Counter("claimsense_api_http_requests_total", "HTTP requests by action, method and status.", ("action", "method", "status")))
        self.duration = r.add(Histogram("claimsense_api_request_duration_seconds", "Time to answer a request.", ("action",)))
        self.access = r.add(Counter("claimsense_api_access_decisions_total", "Requests allowed or denied, by the caller's role (none = no valid key).", ("decision", "role")))
        self.auth_failures = r.add(Counter("claimsense_api_auth_failures_total", "Requests refused with 401, by credential state.", ("credential",)))
        self.writes = r.add(Counter("claimsense_api_triage_writes_total", "Triage-result writes by outcome (created, replayed or the refusal code).", ("outcome",)))
        self.voids = r.add(Counter("claimsense_api_triage_voids_total", "Requests to void an agent's triage result, by outcome (voided, replayed or the refusal code).", ("outcome",)))
        store = server.store
        r.add(GaugeFunc("claimsense_api_voided_results", "Triage results a person has voided (still on record, no longer active).", lambda: {(): sum(len(v) for v in list(store.voids.values()))}))
        r.add(GaugeFunc("claimsense_api_up", "1 while the API is serving.", lambda: {(): 1}))
        r.add(GaugeFunc("claimsense_api_start_time_seconds", "Unix time the API started.", lambda: {(): self._started}))
        r.add(GaugeFunc("claimsense_api_claims", "Claims loaded.", lambda: {(): len(store.claims)}))
        r.add(GaugeFunc("claimsense_api_policies", "Policies loaded.", lambda: {(): len(store.policies)}))
        r.add(GaugeFunc("claimsense_api_keys", "API keys by role (counts only).", lambda: self._keys(server), ("role",)))
        r.add(GaugeFunc("claimsense_api_latest_results_by_queue", "Claims whose latest recorded triage result is in each queue.", lambda: self._queues(store), ("queue",)))
        r.add(GaugeFunc("claimsense_api_human_decisions", "Decisions a person has recorded, by decision.", lambda: self._decisions(store), ("decision",)))

    @staticmethod
    def _keys(server) -> dict[tuple[str, ...], float]:
        out: dict[tuple[str, ...], float] = {}
        for k in list(server.keys.values()):
            out[(k.get("role", "?"),)] = out.get((k.get("role", "?"),), 0) + 1
        return out

    @staticmethod
    def _queues(store) -> dict[tuple[str, ...], float]:
        out: dict[tuple[str, ...], float] = {}
        for cid in list(store.results):
            latest = store.latest_result(cid)  # a voided result is not the claim's current recommendation
            if latest:
                q = str(latest.get("queue") or "?")
                out[(q,)] = out.get((q,), 0) + 1
        return out

    @staticmethod
    def _decisions(store) -> dict[tuple[str, ...], float]:
        out: dict[tuple[str, ...], float] = {}
        for d in list(store.human_decisions.values()):
            k = (str(d.get("decision") or "?"),)
            out[k] = out.get(k, 0) + 1
        return out

    def observe_request(self, action: str, method: str, status: int, seconds: float, role: str | None, credential: str) -> None:
        action = bounded_action(action)
        method = method if method in ("GET", "PUT", "POST", "DELETE", "PATCH", "HEAD", "OPTIONS") else "OTHER"
        self.requests.inc(action, method, str(status))
        self.duration.observe(seconds, action)
        self.access.inc("allow" if status < 400 else "deny", role or "none")
        if status == 401:
            self.auth_failures.inc(credential)

    def write_outcome(self, outcome: str) -> None:
        self.writes.inc(outcome)

    def void_outcome(self, outcome: str) -> None:
        self.voids.inc(outcome)

    def render(self) -> str:
        return self.registry.render()

