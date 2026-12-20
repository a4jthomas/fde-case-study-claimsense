"""Audit log of what the agent was asked to do, by whom, and what came of it.

One JSON object per line (``agent-audit.jsonl``), appended for every operation run through the command line
or the MCP server: who engaged (operating-system user, MCP client, and the API principal when reading through
the REST API), what operation, which claim, when, how long it took, the result of the triage, each pipeline
step, and the model token usage.

What is deliberately NOT logged: claim free text, policy text, prompts, model replies and API keys. Those can
hold personal data or secrets. The log holds ids, verdicts, amounts, counts and token numbers only.

Tamper evidence: every record carries ``prev_hash`` and ``hash`` (SHA-256 over the previous hash and the
record), so editing, removing or reordering a line breaks the chain, and ``verify`` finds the first bad line.
It cannot detect that the newest records were cut off the end, and a person with write access to the file can
rebuild a whole chain; ship the file to storage the agent cannot write to if that matters.

Fail closed: if a record cannot be written, ``AuditError`` is raised and the caller refuses the operation
(the MCP server withholds the result; a write to the API is only attempted after its intent has been logged).

Location: ``CLAIMSENSE_AUDIT_LOG``, else ``<repo>/audit/agent-audit.jsonl`` in a checkout, else
``~/.claimsense/agent-audit.jsonl``. The platform API keeps its own request log (``platform/api/audit.jsonl``);
the two are linked by ``trace_id``, which the agent writes into the recorded triage result.
"""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import socket
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
GENESIS = "0" * 64
_LOCK_STALE_SECONDS = 30
_LOCK_WAIT_SECONDS = 5

# Arguments that may be written to the log, and how long a string may be. Anything else is dropped.
_LOGGED_ARGS = ("claim_id", "brain", "include_trace", "suite", "min_pass", "judge", "write", "api")


class AuditError(Exception):
    """The audit log could not be written or read. The operation must not go ahead (or must be reported)."""


def default_path() -> Path:
    env = os.environ.get("CLAIMSENSE_AUDIT_LOG")
    if env:
        return Path(env)
    root = Path(__file__).resolve().parents[3]
    if (root / "platform").is_dir() and (root / "agent").is_dir():
        return root / "audit" / "agent-audit.jsonl"
    return Path.home() / ".claimsense" / "agent-audit.jsonl"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _canonical(obj: dict[str, Any]) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _hash(prev: str, record: dict[str, Any]) -> str:
    return hashlib.sha256((prev + _canonical(record)).encode("utf-8")).hexdigest()


class _FileLock:
    """A cross-platform lock (an exclusive lock file) so the CLI and the MCP server can append at once."""

    def __init__(self, path: Path):
        self.path = Path(str(path) + ".lock")

    def __enter__(self):
        deadline = time.monotonic() + _LOCK_WAIT_SECONDS
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                return self
            except (FileExistsError, PermissionError):
                # Windows reports a lock file that another process is deleting right now as 'permission denied',
                # not 'exists'. Both mean someone else holds or is releasing the lock: wait and retry.
                try:
                    if time.time() - self.path.stat().st_mtime > _LOCK_STALE_SECONDS:
                        self.path.unlink(missing_ok=True)  # left behind by a crashed process
                        continue
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise AuditError(f"audit log is locked: {self.path}")
                time.sleep(0.02)

    def __exit__(self, *exc):
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass


def _last_record(path: Path) -> dict[str, Any] | None:
    """The last record in the file, read from the end."""
    if not path.exists() or path.stat().st_size == 0:
        return None
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        chunk = min(size, 65536)
        f.seek(size - chunk)
        data = f.read(chunk).rstrip(b"\r\n")
    last = data.rsplit(b"\n", 1)[-1]
    try:
        return json.loads(last)
    except json.JSONDecodeError as e:
        raise AuditError(f"the last line of {path} is not valid JSON: the audit log is damaged") from e


class AuditLog:
    def __init__(self, path: str | Path | None = None):
        self._path = Path(path) if path else None

    @property
    def path(self) -> Path:
        return self._path or default_path()

    def record(self, event: dict[str, Any]) -> dict[str, Any]:
        """Append one record and return it (with ``seq``, ``ts``, ``prev_hash`` and ``hash`` added)."""
        path = self.path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with _FileLock(path):
                last = _last_record(path)
                body = {"v": SCHEMA_VERSION, "seq": (last["seq"] + 1) if last else 1, "ts": _now(), **event}
                body.pop("hash", None)
                prev = last["hash"] if last else GENESIS
                body["prev_hash"] = prev
                body["hash"] = _hash(prev, {k: v for k, v in body.items() if k != "prev_hash"})
                line = json.dumps(body, ensure_ascii=True, separators=(",", ":")) + "\n"
                with open(path, "a", encoding="utf-8", newline="\n") as f:
                    f.write(line)
                    f.flush()
                    os.fsync(f.fileno())
            return body
        except AuditError:
            raise
        except (OSError, KeyError, TypeError, ValueError) as e:
            raise AuditError(f"cannot write the audit log {path}: {type(e).__name__}: {e}") from e


def verify(path: str | Path | None = None) -> dict[str, Any]:
    """Check the hash chain. Returns ``{ok, entries, bad_line, reason}``."""
    p = Path(path) if path else default_path()
    if not p.exists():
        return {"ok": True, "entries": 0, "bad_line": None, "reason": "no audit log yet"}
    prev, n, last_seq = GENESIS, 0, 0
    with open(p, "r", encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                return {"ok": False, "entries": n, "bad_line": i, "reason": "blank line"}
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                return {"ok": False, "entries": n, "bad_line": i, "reason": "not valid JSON"}
            if rec.get("prev_hash") != prev:
                return {"ok": False, "entries": n, "bad_line": i, "reason": "chain broken: a record was changed, removed or reordered before this line"}
            if rec.get("seq") != last_seq + 1:
                return {"ok": False, "entries": n, "bad_line": i, "reason": f"sequence jumps from {last_seq} to {rec.get('seq')}"}
            body = {k: v for k, v in rec.items() if k not in ("hash", "prev_hash")}
            if rec.get("hash") != _hash(prev, body):
                return {"ok": False, "entries": n, "bad_line": i, "reason": "this record was edited (hash mismatch)"}
            prev, n, last_seq = rec["hash"], n + 1, rec["seq"]
    return {"ok": True, "entries": n, "bad_line": None, "reason": "chain intact"}


def read(path: str | Path | None = None) -> list[dict[str, Any]]:
    p = Path(path) if path else default_path()
    if not p.exists():
        return []
    with open(p, "r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def summary(path: str | Path | None = None) -> dict[str, Any]:
    recs = read(path)
    by_op = Counter((r.get("operation"), r.get("status")) for r in recs)
    tokens: dict[str, Counter] = {}
    queues: Counter = Counter()
    actors: Counter = Counter()
    for r in recs:
        t = r.get("tokens") or {}
        if t.get("total_tokens") or t.get("calls"):
            c = tokens.setdefault(r.get("brain") or "?", Counter())
            for k in ("calls", "input_tokens", "output_tokens", "total_tokens"):
                c[k] += int(t.get(k) or 0)
        if r.get("event") == "triage" and r.get("status") == "ok":
            queues[(r.get("result") or {}).get("queue")] += 1
        a = r.get("actor") or {}
        who = a.get("os_user") or "?"
        if a.get("client"):
            who += f" via {a['client'].get('name')}"
        if a.get("api_principal"):
            who += f" as {a['api_principal'].get('role')}:{a['api_principal'].get('adjuster')}"
        actors[who] += 1
    return {
        "entries": len(recs),
        "first": recs[0]["ts"] if recs else None,
        "last": recs[-1]["ts"] if recs else None,
        "operations": {f"{op} [{st}]": n for (op, st), n in sorted(by_op.items(), key=lambda x: str(x[0]))},
        "triage_queues": dict(queues),
        "tokens_by_brain": {b: dict(c) for b, c in tokens.items()},
        "actors": dict(actors),
    }


# --------------------------------------------------------------------------- building records


def sanitize_args(args: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in _LOGGED_ARGS:
        if args and k in args:
            v = args[k]
            out[k] = v[:80] if isinstance(v, str) else v if isinstance(v, (bool, int, float)) or v is None else str(v)[:80]
    return out


def api_principal(repo: Any) -> dict[str, Any] | None:
    """Who the REST API says the key is (adjuster and role). Never the key. None for the CSV backend."""
    if repo is None or getattr(repo, "backend", "") != "api":
        return None
    cached = getattr(repo, "_audit_principal", None)
    if cached is not None:
        return cached
    failed = getattr(repo, "_audit_principal_failed", None)
    if failed and time.monotonic() - failed[0] < 30:
        return failed[1]  # the API was just unreachable: do not make every record wait for it again
    try:
        me = repo._get("/me")
        principal = {"adjuster": me.get("adjuster"), "role": me.get("role")}
    except Exception as e:  # the audit must still be written when the API is down or the key is wrong
        principal = {"error": type(e).__name__}
        try:
            repo._audit_principal_failed = (time.monotonic(), principal)
        except AttributeError:
            pass
        return principal  # not kept for good, so a later call can resolve it
    try:
        repo._audit_principal = principal
    except AttributeError:
        pass
    return principal


def actor(source: str, *, client: dict[str, Any] | None = None, repo: Any = None) -> dict[str, Any]:
    try:
        user = getpass.getuser()
    except Exception:
        user = os.environ.get("USERNAME") or os.environ.get("USER") or "unknown"
    out: dict[str, Any] = {"source": source, "os_user": user, "host": socket.gethostname()}
    if client:
        out["client"] = {k: client.get(k) for k in ("name", "version", "protocol") if client.get(k)}
    principal = api_principal(repo)
    if principal:
        out["api_principal"] = principal
    return out


def tokens_of(brain: Any) -> dict[str, int]:
    u = getattr(brain, "usage", None)
    if u is None:
        return {"calls": 0, "failed_calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    return u.as_dict()


def triage_result(sc: Any) -> dict[str, Any]:
    """The decision-relevant outcome of one triage, from the scorecard. No claim text."""
    payload = getattr(sc, "payload", None) or {}
    return {
        "claim_id": sc.claim_id,
        "category": sc.category,
        "coverage_verdict": sc.coverage_verdict,
        "rule_check_verdict": payload.get("rule_check_verdict"),
        "verdict_source": payload.get("verdict_source"),
        "recommendation_source": payload.get("recommendation_source"),
        "queue": sc.queue,
        "route_to_human": sc.route_to_human,
        "payment_status": payload.get("payment_status"),
        "payable_usd": sc.payable_usd,
        "confidence": sc.confidence,
        "total_loss": sc.total_loss,
        "guardrail_blocked": sc.guardrail_blocked,
        "injection_quarantined": sc.injection_quarantined,
        "citation_present": sc.citation_present,
        "citations": [list(c) if isinstance(c, (list, tuple)) else c for c in (payload.get("citations") or [])],
        "evidence_sufficient": sc.evidence_sufficient,
        "model_degraded": sc.model_degraded,
        "write_status": sc.write_status,
        "checks_passed": sum(1 for _, ok, _ in sc.checks if ok),
        "checks_total": len(sc.checks),
        "failed_checks": [n for n, ok, _ in sc.checks if not ok],
    }
