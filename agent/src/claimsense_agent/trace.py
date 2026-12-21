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
from typing import Any, Callable, Iterator

MAX_NOTE_TEXT = 300  # a note is a short reason, never claim text
MAX_POLICY_IDS = 12


def _c(code: str) -> str:
    use = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
    return code if use else ""


class Tracer:
    def __init__(self) -> None:
        self.trace_id = "trace_" + uuid.uuid4().hex[:16]
        self._depth = 0
        self._t0 = time.perf_counter()
        self.spans: list[dict[str, Any]] = []  # finished steps, in the order they ended (for the audit log)
        self._usage: Callable[[], dict[str, int] | None] | None = None
        self._open: list[dict[str, Any]] = []  # notes of the steps still open, innermost last

    def bind_usage(self, usage: Callable[[], dict[str, int] | None]) -> None:
        """Give the tracer a way to read the model's running token counts, so each step records what it spent."""
        self._usage = usage

    def note(self, **fields: Any) -> None:
        """Attach a short, structured result to the innermost open step: outcome, reason, policy_ids, result_id.

        These go to the audit log with the step, so they hold decisions and ids only: never claim text, prompts or replies.
        """
        if not self._open:
            return
        n = self._open[-1]
        for k, v in fields.items():
            if v is None:
                continue
            if k == "policy_ids":
                n[k] = [str(x)[:60] for x in v][:MAX_POLICY_IDS]
            elif isinstance(v, str):
                n[k] = v[:MAX_NOTE_TEXT]
            else:
                n[k] = v

    def _snapshot(self) -> dict[str, int]:
        try:
            u = self._usage() if self._usage else None
        except Exception:  # noqa: BLE001  a broken meter must never break triage
            u = None
        return {k: int((u or {}).get(k) or 0) for k in ("calls", "failed_calls", "input_tokens", "output_tokens")}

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
        before = self._snapshot()
        notes: dict[str, Any] = {}
        self._open.append(notes)
        failed: BaseException | None = None
        try:
            yield self
        except BaseException as e:  # noqa: BLE001  recorded, then re-raised unchanged
            failed = e
            raise
        finally:
            self._open.pop()
            self._depth -= 1
            ms = (time.perf_counter() - start) * 1000
            rec: dict[str, Any] = {"step": name, "kind": kind, "depth": self._depth, "ms": round(ms, 1)}
            after = self._snapshot()
            spent = {k: after[k] - before[k] for k in before}
            if any(v > 0 for v in spent.values()):  # only steps that called the model carry tokens
                rec["tokens"] = {"calls": spent["calls"], "failed_calls": spent["failed_calls"],
                                 "input_tokens": spent["input_tokens"], "output_tokens": spent["output_tokens"]}
            rec.update(notes)
            if failed is not None:
                rec["outcome"] = "error"
                rec["reason"] = type(failed).__name__
            self.spans.append(rec)
            print(f"{indent}  `- {ms:6.1f} ms")

    def event(self, msg: str, *, level: str = "info") -> None:
        tag = {"ok": "OK   ", "warn": "WARN ", "block": "BLOCK", "tool": "TOOL ", "cite": "CITE "}.get(level, "     ")
        print("  " * self._depth + f"  {tag} {msg}")

    def kv(self, key: str, value: Any) -> None:
        print("  " * self._depth + f"  {key:<20} {value}")

    def total_ms(self) -> float:
        return (time.perf_counter() - self._t0) * 1000
