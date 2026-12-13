"""Tiny zero-dependency tracing and console rendering.

Same shape as OpenTelemetry (a trace id, nested spans, attributes) so it can be
swapped for the real thing later without changing the pipeline.
"""
from __future__ import annotations

import os
import sys
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator


def _c(code: str) -> str:
    use = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
    return code if use else ""


class Tracer:
    def __init__(self) -> None:
        self.trace_id = "trace_" + uuid.uuid4().hex[:16]
        self._depth = 0
        self._t0 = time.perf_counter()
        self.spans: list[dict[str, Any]] = []  # finished steps, in the order they ended (for the audit log)

    def banner(self, title: str, subtitle: str = "") -> None:
        print(f"\n{_c(chr(27) + '[1m')}{title}{_c(chr(27) + '[0m')}")
        if subtitle:
            print(subtitle)
        print(f"trace_id={self.trace_id}")

    @contextmanager
    def span(self, name: str, kind: str = "agent") -> Iterator["Tracer"]:
        indent = "  " * self._depth
        print(f"\n{indent}* {name} [{kind}] span_{uuid.uuid4().hex[:8]}")
        self._depth += 1
        start = time.perf_counter()
        try:
            yield self
        finally:
            self._depth -= 1
            ms = (time.perf_counter() - start) * 1000
            self.spans.append({"step": name, "kind": kind, "depth": self._depth, "ms": round(ms, 1)})
            print(f"{indent}  `- {ms:6.1f} ms")

    def event(self, msg: str, *, level: str = "info") -> None:
        tag = {"ok": "OK   ", "warn": "WARN ", "block": "BLOCK", "tool": "TOOL ", "cite": "CITE "}.get(level, "     ")
        print("  " * self._depth + f"  {tag} {msg}")

    def kv(self, key: str, value: Any) -> None:
        print("  " * self._depth + f"  {key:<20} {value}")

    def total_ms(self) -> float:
        return (time.perf_counter() - self._t0) * 1000
