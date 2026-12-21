"""The ClaimSense REST API (standard library only).

    GET /api/v1/health                        no auth
    GET /api/v1/metrics                       Prometheus text; a lead or observer key only (counts and timings, no claim data)
    GET /api/v1/me
    GET /api/v1/claims[?status=&adjuster=]
    GET /api/v1/claims/{claim_id}
    GET /api/v1/claims/{claim_id}/documents
    GET /api/v1/policies/{policy_id}
    GET /api/v1/claims/{claim_id}/triage-result      latest recorded result
    PUT /api/v1/claims/{claim_id}/triage-result      the agent's write; idempotent
    PUT /api/v1/claims/{claim_id}/triage-result/void a person voids the agent's latest result (append-only)

Scope is enforced here, never in the model: role ``adjuster`` sees only claims
assigned to them, role ``lead`` sees all, role ``agent`` acts for one adjuster (their scope) and
is the only role that may write a triage result and the only one that may NOT record a decision. Every route
except /health needs a valid key, for every method: no key or a wrong key is 401 before anything else is decided.
Every request, granted or refused, is appended to an audit log: who (user, role, credential state), what (action),
on what (resource), the outcome and the reason, plus a request id that is also returned in the X-Request-Id header.
Role ``observer`` is for a monitoring system: it may read /metrics and /me and nothing else.
Same request with two identities gives one 200 and one 403, which is the RBAC proof. Every other write method returns 405.

The write needs ``Idempotency-Key`` and ``If-Match: <claim.version>`` headers. See
claimsense-engagement/milestone/04-integration-contracts.md for the rules.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .keys import DEFAULT_KEYS_PATH, hash_key, load_keys
from .metrics import CONTENT_TYPE, ApiMetrics
from .store import Store, WriteError
from .triage_result import validate

PREFIX = "/api/v1"
_CLAIM = re.compile(rf"^{PREFIX}/claims/([\w-]+)$")
_CLAIM_DOCS = re.compile(rf"^{PREFIX}/claims/([\w-]+)/documents$")
_POLICY = re.compile(rf"^{PREFIX}/policies/([\w-]+)$")
_TRIAGE = re.compile(rf"^{PREFIX}/claims/([\w-]+)/triage-result$")
_DECISION = re.compile(rf"^{PREFIX}/claims/([\w-]+)/decision$")
_VOID = re.compile(rf"^{PREFIX}/claims/([\w-]+)/triage-result/void$")
MAX_VOID_REASON = 500
DECISIONS = {"APPROVED", "DENIED", "REFERRED"}
MAX_NOTE = 2000
MAX_BODY_BYTES = 64 * 1024
_audit_lock = threading.Lock()
_VERBS = {"GET": "read", "HEAD": "read", "PUT": "write", "POST": "create", "PATCH": "update", "DELETE": "delete"}


def classify(method: str, raw_path: str) -> tuple[str, str]:
    """(action, resource) for a request, from the method and path alone, so a refused or unknown route is described too."""
    path = urlparse(raw_path or "").path.rstrip("/")
    verb = _VERBS.get((method or "").upper(), (method or "unknown").lower())
    if path == f"{PREFIX}/health":
        noun, resource = "health", "service:health"
    elif path == f"{PREFIX}/metrics":
        noun, resource = "metrics", "service:metrics"
    elif path == f"{PREFIX}/me":
        noun, resource = "identity", "identity:self"
    elif path == f"{PREFIX}/claims":
        noun, resource = "claims", "claims:*"
        verb = "list" if verb == "read" else verb
    else:
        noun = resource = ""
        for rx, n, kind in ((_CLAIM_DOCS, "claim.documents", "claim"), (_CLAIM, "claim", "claim"), (_POLICY, "policy", "policy"),
                            (_VOID, "triage_result.void", "claim"), (_TRIAGE, "triage_result", "claim"),
                            (_DECISION, "decision", "claim")):
            m = rx.match(path)
            if m:
                noun, resource = n, f"{kind}:{m.group(1)}"
                break
        if not noun:
            return f"unrouted.{(method or 'unknown').lower()}", f"path:{path[:200]}"
    return f"{noun}.{verb}", resource


class ApiServer(ThreadingHTTPServer):
    daemon_threads = True
    # The socketserver default backlog is 5, so a burst of concurrent clients (a retry storm) could have a
    # connection reset before a handler thread picked it up.
    request_queue_size = 128

    def __init__(self, addr, store: Store, keys: dict[str, dict[str, str]], audit_path: Path | None):
        super().__init__(addr, Handler)
        self.store, self.keys, self.audit_path = store, keys, audit_path
        self.metrics = ApiMetrics(self)


class Handler(BaseHTTPRequestHandler):
    server_version = "ClaimSenseAPI/0.1"
    server: ApiServer

    def log_message(self, *args: Any) -> None:  # quiet; we keep our own audit log
        pass

    # -- helpers ---------------------------------------------------------
    _audited = False
    _measured = False
    _rid = ""
    _t0 = 0.0

    def parse_request(self) -> bool:
        self._rid, self._audited, self._measured, self._t0 = uuid.uuid4().hex, False, False, time.perf_counter()
        return super().parse_request()

    def _presented_key(self) -> str | None:
        headers = getattr(self, "headers", None)
        if headers is None:
            return None
        m = re.match(r"^Bearer\s+(.+)$", headers.get("Authorization", "").strip(), re.IGNORECASE)
        if m:
            return m.group(1).strip() or None
        return (headers.get("X-API-Key") or "").strip() or None

    def _principal(self) -> dict[str, str] | None:
        key = self._presented_key()
        return self.server.keys.get(hash_key(key)) if key else None

    def _credential_state(self) -> str:
        """missing, invalid or valid. Never the key itself."""
        if self._presented_key() is None:
            return "missing"
        return "valid" if self._principal() else "invalid"

    def _unauthorized(self) -> None:
        self._send(401, {"error": "unauthorized", "hint": "send Authorization: Bearer <key>"})

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        # malformed or unsupported requests (400, 501 ...) are still calls: leave an audit line first
        self._audit(code, None, {"error": message or "request refused"})
        super().send_error(code, message, explain)

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except Exception:  # noqa: BLE001  an unexpected failure must still be audited and answered, never silent
            traceback.print_exc(file=sys.stderr)
            self.close_connection = True
            if not self._audited:
                try:
                    self._error(500, "INTERNAL_ERROR", "the request failed", None, True)
                except OSError:
                    pass

    def _send(self, status: int, body: Any, who: str | None = None) -> None:
        data = json.dumps(body).encode()
        self._audit(status, who, body)  # audit first: no response exists without its audit line
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Request-Id", self._rid)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _send_text(self, status: int, text: str, who: str | None = None) -> None:
        data = text.encode()
        self._audit(status, who)
        self.send_response(status)
        self.send_header("Content-Type", CONTENT_TYPE)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Request-Id", self._rid)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _error(self, status: int, code: str, message: str, who: str | None, retryable: bool = False) -> None:
        self._send(status, {"status": status, "code": code, "message": message, "retryable": retryable}, who)

    def _audit(self, status: int, who: str | None, body: Any = None) -> None:
        """One line per call, granted or refused: who, what, on which resource, the outcome and why."""
        method = getattr(self, "command", None) or "?"
        path = getattr(self, "path", None) or ""
        action, resource = classify(method, path)
        if not self._measured:
            self._measured = True
            self.server.metrics.observe_request(
                action, method, status, time.perf_counter() - self._t0, (self._principal() or {}).get("role"), self._credential_state())
        if not self.server.audit_path or self._audited:
            return
        reason = None
        if status >= 400 and isinstance(body, dict):
            head = body.get("code") or body.get("error")
            tail = body.get("detail") or body.get("message")
            reason = f"{head}: {tail}" if head and tail else (head or tail)
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "request_id": self._rid,
            "user": who,
            "adjuster": who,  # kept for older readers; same as user
            "role": (self._principal() or {}).get("role"),
            "credential": self._credential_state(),
            "action": action,
            "resource": resource,
            "method": method,
            "path": path,
            "status": status,
            "decision": "allow" if status < 400 else "deny",
            "reason": reason,
            "client": self.client_address[0] if getattr(self, "client_address", None) else None,
        }
        with _audit_lock, self.server.audit_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        self._audited = True

    @staticmethod
    def _can_see(p: dict[str, str], claim: dict[str, Any]) -> bool:
        return p["role"] == "lead" or claim["assigned_adjuster"] == p["adjuster"]

    # -- routing ---------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        path, qs = url.path.rstrip("/"), parse_qs(url.query)
        st = self.server.store

        if path == f"{PREFIX}/health":
            return self._send(200, {"status": "ok", "claims": len(st.claims), "policies": len(st.policies)})

        p = self._principal()
        if p is None:
            return self._unauthorized()
        who = p["adjuster"]

        if path == f"{PREFIX}/me":
            return self._send(200, {"adjuster": who, "role": p["role"]}, who)

        if path == f"{PREFIX}/metrics":
            if p["role"] not in ("lead", "observer"):
                return self._error(403, "ROLE_NOT_ALLOWED", "only a lead or an observer key may read metrics", who)
            return self._send_text(200, self.server.metrics.render(), who)

        if p["role"] == "observer":
            return self._error(403, "ROLE_NOT_ALLOWED", "an observer key may read metrics only", who)

        if path == f"{PREFIX}/claims":
            rows = [c for c in st.claims.values() if self._can_see(p, c)]
            if "status" in qs:
                rows = [c for c in rows if c["claim_status"] in qs["status"]]
            if "adjuster" in qs:
                rows = [c for c in rows if c["assigned_adjuster"] in qs["adjuster"]]
            return self._send(200, {"claims": rows, "count": len(rows)}, who)

        m = _CLAIM_DOCS.match(path) or _CLAIM.match(path)
        if m:
            claim = st.claims.get(m.group(1))
            if claim is None:
                return self._send(404, {"error": "claim not found"}, who)
            if not self._can_see(p, claim):
                return self._send(403, {"error": "forbidden", "detail": "claim is not assigned to you"}, who)
            if _CLAIM_DOCS.match(path):
                return self._send(200, {"documents": st.documents.get(claim["claim_id"], [])}, who)
            return self._send(200, claim, who)

        m = _POLICY.match(path)
        if m:
            pol = st.policies.get(m.group(1))
            if pol is None:
                return self._send(404, {"error": "policy not found"}, who)
            visible = p["role"] == "lead" or any(
                c["policy_id"] == pol["policy_id"] and self._can_see(p, c) for c in st.claims.values()
            )
            if not visible:
                return self._send(403, {"error": "forbidden", "detail": "no claim of yours references this policy"}, who)
            return self._send(200, pol, who)

        m = _TRIAGE.match(path)
        if m:
            claim = st.claims.get(m.group(1))
            if claim is None:
                return self._send(404, {"error": "claim not found"}, who)
            if not self._can_see(p, claim):
                return self._send(403, {"error": "forbidden", "detail": "claim is not assigned to you"}, who)
            latest = st.latest_result(claim["claim_id"])
            if latest is None:
                voided = st.latest_void(claim["claim_id"])
                if voided:  # say so, so the caller knows a person withdrew the last result rather than none ever existing
                    return self._send(404, {"error": "the triage result was voided; none is active", "voided": voided}, who)
                return self._send(404, {"error": "no triage result recorded for this claim"}, who)
            return self._send(200, latest, who)

        m = _DECISION.match(path)
        if m:
            claim = st.claims.get(m.group(1))
            if claim is None:
                return self._send(404, {"error": "claim not found"}, who)
            if not self._can_see(p, claim):
                return self._send(403, {"error": "forbidden", "detail": "claim is not assigned to you"}, who)
            d = st.human_decisions.get(claim["claim_id"])
            if d is None:
                return self._send(404, {"error": "no human decision recorded for this claim"}, who)
            return self._send(200, {"claim_id": claim["claim_id"], **d}, who)

        return self._send(404, {"error": "no such route"}, who)

    _body: bytes | None = b""

    def _slurp_body(self) -> None:
        """Read the request body up front, before any early answer (401, 403, 405...).

        Answering first and closing with the body unread makes Windows reset the connection, so the client sees a
        ConnectionAbortedError instead of the answer. ``_body`` is None when the length is bad or over the limit: that
        body is never read, the connection is closed after the answer, and a handler that needs a body answers 422.
        """
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY_BYTES:
            self._body = None
            self.close_connection = True
            return
        self._body = self.rfile.read(length) if length else b""

    def _read_only(self) -> None:
        self._slurp_body()
        self._refuse_read_only()

    def _refuse_read_only(self) -> None:
        """405 for any method or path that is not a write the API offers (the body, if any, was already read)."""
        p = self._principal()
        if p is None:  # no valid key: refused as unauthenticated before the method is even considered
            return self._unauthorized()
        self._send(405, {"error": "read-only API"}, p["adjuster"])

    do_POST = do_DELETE = do_PATCH = do_OPTIONS = _read_only
    do_HEAD = _read_only

    def do_PUT(self) -> None:  # noqa: N802  only the triage-result route is writable
        self._slurp_body()
        path = urlparse(self.path).path.rstrip("/")
        if _DECISION.match(path):
            return self._put_decision(_DECISION.match(path).group(1))
        if _VOID.match(path):
            return self._put_void(_VOID.match(path).group(1))
        m = _TRIAGE.match(path)
        if not m:
            return self._refuse_read_only()
        p = self._principal()
        if p is None:
            return self._unauthorized()
        who = p["adjuster"]
        if p["role"] != "agent":
            return self._error(403, "ROLE_NOT_ALLOWED", "only an agent key may write a triage result; people record decisions instead", who)
        claim = self.server.store.claims.get(m.group(1))
        if claim is None:
            return self._send(404, {"error": "claim not found"}, who)
        if not self._can_see(p, claim):
            return self._send(403, {"error": "forbidden", "detail": "claim is not assigned to you"}, who)

        key = self.headers.get("Idempotency-Key", "").strip()
        if not key or len(key) > 128:
            return self._error(422, "IDEMPOTENCY_KEY_REQUIRED", "send an Idempotency-Key header (1 to 128 characters)", who)
        if_match = self.headers.get("If-Match", "").strip().strip('"')
        if not if_match.isdigit():
            return self._error(422, "IF_MATCH_REQUIRED", "send If-Match: <the claim's version>", who)
        if self._body is None:  # too large or malformed length: it was not read
            return self._error(422, "BODY_TOO_LARGE", f"body must be 0 to {MAX_BODY_BYTES} bytes", who)
        try:
            body = json.loads(self._body or b"null")
        except (ValueError, UnicodeDecodeError):
            return self._error(422, "INVALID_JSON", "body is not valid JSON", who)
        problems = validate(body, claim)
        if problems:
            return self._error(422, "INVALID_BODY", "; ".join(problems[:5]), who)

        try:
            result = self.server.store.write_triage_result(claim["claim_id"], key, body, int(if_match))
        except WriteError as e:
            self.server.metrics.write_outcome(e.code)
            return self._error(e.status, e.code, e.message, who, e.retryable)
        self.server.metrics.write_outcome("replayed" if result.get("replayed") else "created")
        return self._send(200, result, who)

    def _put_void(self, claim_id: str) -> None:
        """A person voids the agent's latest result. Who voided comes from the key, never the body."""
        p = self._principal()
        if p is None:
            return self._unauthorized()
        who = p["adjuster"]
        if p["role"] not in ("adjuster", "lead"):
            self.server.metrics.void_outcome("ROLE_NOT_ALLOWED")
            return self._error(403, "ROLE_NOT_ALLOWED", "only a person (an adjuster or a lead) may void a triage result; an agent cannot void its own", who)
        claim = self.server.store.claims.get(claim_id)
        if claim is None:
            return self._send(404, {"error": "claim not found"}, who)
        if not self._can_see(p, claim):
            return self._send(403, {"error": "forbidden", "detail": "claim is not assigned to you"}, who)
        if self._body is None:  # too large or malformed length: it was not read
            return self._error(422, "BODY_TOO_LARGE", f"body must be 0 to {MAX_BODY_BYTES} bytes", who)
        try:
            body = json.loads(self._body or b"null")
        except (ValueError, UnicodeDecodeError):
            return self._error(422, "INVALID_JSON", "body is not valid JSON", who)
        rid, reason = (body.get("result_id"), body.get("reason")) if isinstance(body, dict) else (None, None)
        if (not isinstance(body, dict) or set(body) - {"result_id", "reason"} or not isinstance(rid, str) or not rid.strip()
                or len(rid) > 64 or not isinstance(reason, str) or not reason.strip() or len(reason) > MAX_VOID_REASON):
            return self._error(422, "INVALID_BODY", f"body must be {{result_id: the result to void, reason: 1 to {MAX_VOID_REASON} characters}}", who)
        try:
            result = self.server.store.void_triage_result(claim_id, rid.strip(), who, reason.strip())
        except WriteError as e:
            self.server.metrics.void_outcome(e.code)
            return self._error(e.status, e.code, e.message, who, e.retryable)
        self.server.metrics.void_outcome("replayed" if result.get("replayed") else "voided")
        return self._send(200, result, who)

    def _put_decision(self, claim_id: str) -> None:
        """A person records the decision on a claim. Who decided comes from the key, never the body."""
        p = self._principal()
        if p is None:
            return self._unauthorized()
        who = p["adjuster"]
        if p["role"] == "agent":
            return self._error(403, "ROLE_NOT_ALLOWED", "an agent key cannot record a decision; only a person can", who)
        if p["role"] not in ("adjuster", "lead"):
            return self._error(403, "ROLE_NOT_ALLOWED", "only an adjuster or a lead may record a decision", who)
        claim = self.server.store.claims.get(claim_id)
        if claim is None:
            return self._send(404, {"error": "claim not found"}, who)
        if not self._can_see(p, claim):
            return self._send(403, {"error": "forbidden", "detail": "claim is not assigned to you"}, who)
        if self._body is None:  # too large or malformed length: it was not read
            return self._error(422, "BODY_TOO_LARGE", f"body must be 0 to {MAX_BODY_BYTES} bytes", who)
        try:
            body = json.loads(self._body or b"null")
        except (ValueError, UnicodeDecodeError):
            return self._error(422, "INVALID_JSON", "body is not valid JSON", who)
        if not isinstance(body, dict) or set(body) - {"decision", "note"} or body.get("decision") not in DECISIONS:
            return self._error(422, "INVALID_BODY", f"body must be {{decision: one of {sorted(DECISIONS)}, note?: string}}", who)
        note = body.get("note", "")
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            return self._error(422, "INVALID_BODY", f"'note' must be a string up to {MAX_NOTE} characters", who)
        try:
            result = self.server.store.record_human_decision(claim_id, who, body["decision"], note)
        except WriteError as e:
            return self._error(e.status, e.code, e.message, who, e.retryable)
        return self._send(200, result, who)


def make_server(
    port: int = 3200,
    *,
    data_dir: str | Path | None = None,
    keys_path: str | Path | None = None,
    audit_path: str | Path | None = None,
    host: str = "127.0.0.1",
    state_path: str | Path | None = None,
) -> ApiServer:
    return ApiServer(
        (host, port),
        Store(data_dir, state_path=state_path),
        load_keys(keys_path),
        Path(audit_path) if audit_path else None,
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=3200)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--data-dir")
    ap.add_argument("--keys-file", default=str(DEFAULT_KEYS_PATH))
    ap.add_argument("--audit-file", default=str(Path(DEFAULT_KEYS_PATH).with_name("audit.jsonl")))
    ap.add_argument("--state-file", default=str(Path(DEFAULT_KEYS_PATH).with_name("state.jsonl")),
                    help="append-only log of recorded triage results; replayed on start-up")
    a = ap.parse_args()
    srv = make_server(a.port, data_dir=a.data_dir, keys_path=a.keys_file, audit_path=a.audit_file, host=a.host,
                      state_path=a.state_file)
    if not srv.keys:
        print("warning: no API keys found. Run `python -m claimsense_api.keys --demo` first.")
    print(f"ClaimSense API on http://{a.host}:{a.port}{PREFIX}  ({len(srv.store.claims)} claims, {len(srv.keys)} keys)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
