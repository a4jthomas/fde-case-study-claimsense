"""Data access for the agent: the repo contract the pipeline depends on.

Two backends share one contract:

* ``CsvRepo``  reads the three seed CSVs directly. Offline, no keys, the default.
* ``ApiRepo``  reads through the ClaimSense REST API as one adjuster. Scope is
  enforced server-side, so a claim the key's owner can't see raises
  ``PermissionError``.

Contract: ``available_claims()`` and ``get_claim_bundle(claim_id)`` which returns
``{"claim": {...}, "policy": {...} | None, "documents": [...]}``.
"""
from __future__ import annotations

import csv
import json
import os
import random
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .writeback import (
    HumanDecisionPresent,
    InvalidResult,
    KeyReused,
    StaleVersion,
    WriteRejected,
    WriteUnavailable,
)

# agent/src/claimsense_agent/data.py -> repo root is parents[3]
REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATA_DIR = REPO_ROOT / "platform" / "db" / "seed" / "data"


def _yes(v: str) -> bool:
    return str(v).strip().lower() in {"yes", "true", "1"}


def _money(v: str) -> int | None:
    v = str(v).strip()
    return None if v in {"", "N/A"} else int(float(v))


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _claim(r: dict[str, str]) -> dict[str, Any]:
    return {
        "claim_id": r["claim_id"],
        "policy_id": r["policy_id"],
        "vehicle_vin": r["vehicle_vin"],
        "vehicle_year": int(r["vehicle_year"]),
        "vehicle_make": r["vehicle_make"],
        "vehicle_model": r["vehicle_model"],
        "vehicle_acv_usd": int(float(r["vehicle_acv_usd"])),
        "incident_date": r["incident_date"],
        "incident_type": r["incident_type"],
        "incident_description": r["incident_description"],
        "damage_description": r["damage_description"],
        "repair_estimate_usd": int(float(r["repair_estimate_usd"])),
        "injuries_reported": _yes(r["injuries_reported"]),
        "police_report_filed": _yes(r["police_report_filed"]),
        "assigned_adjuster": r["assigned_adjuster"],
        "prior_claims_12mo": int(r["prior_claims_12mo"]),
        "fraud_risk_score": float(r["fraud_risk_score"]),
        "claim_status": r["claim_status"],
        "created_at": r["created_at"],
        "version": 1,  # the API bumps this on every recorded triage result
    }


def _policy(r: dict[str, str]) -> dict[str, Any]:
    return {
        "policy_id": r["policy_id"],
        "holder_first": r["holder_first"],
        "holder_last": r["holder_last"],
        "vehicle_vin": r["vehicle_vin"],
        "vehicle_year": int(r["vehicle_year"]),
        "vehicle_make": r["vehicle_make"],
        "vehicle_model": r["vehicle_model"],
        "vehicle_acv_usd": int(float(r["vehicle_acv_usd"])),
        "coverage_type": r["coverage_type"],
        "collision_coverage": _yes(r["collision_coverage"]),
        "comprehensive_coverage": _yes(r["comprehensive_coverage"]),
        "collision_deductible_usd": _money(r["collision_deductible_usd"]),
        "comprehensive_deductible_usd": _money(r["comprehensive_deductible_usd"]),
        "liability_limit": r["liability_limit"],
        "medpay_limit_usd": int(float(r["medpay_limit_usd"])),
        "policy_status": r["policy_status"],
        "policy_start": r["policy_start"],
        "policy_end": r["policy_end"],
    }


def _document(r: dict[str, str]) -> dict[str, Any]:
    return {
        "document_id": r["document_id"],
        "claim_id": r["claim_id"],
        "document_type": r["document_type"],
        "description": r["description"],
        "upload_date": r["upload_date"],
        "page_count": int(r["page_count"]),
        "ocr_status": r["ocr_status"],
        "uploaded_by": r["uploaded_by"],
    }


class CsvRepo:
    backend = "csv"

    def __init__(self, data_dir: str | Path | None = None):
        d = Path(data_dir or os.environ.get("CLAIMSENSE_DATA_DIR") or DEFAULT_DATA_DIR)
        self._claims = {r["claim_id"]: _claim(r) for r in _read(d / "claimsense_claims.csv")}
        self._policies = {r["policy_id"]: _policy(r) for r in _read(d / "claimsense_policies.csv")}
        self._docs: dict[str, list[dict[str, Any]]] = {}
        for r in _read(d / "claimsense_documents.csv"):
            self._docs.setdefault(r["claim_id"], []).append(_document(r))

    def available_claims(self) -> list[str]:
        return sorted(self._claims)

    def get_claim_bundle(self, claim_id: str) -> dict[str, Any]:
        if claim_id not in self._claims:
            raise KeyError(f"unknown claim {claim_id}")
        claim = self._claims[claim_id]
        return {
            "claim": dict(claim),
            "policy": dict(self._policies[claim["policy_id"]]) if claim["policy_id"] in self._policies else None,
            "documents": [dict(d) for d in self._docs.get(claim_id, [])],
        }


class ApiRepo:
    backend = "api"

    def __init__(self, base_url: str | None = None, api_key: str | None = None):
        self.base = (base_url or os.environ.get("CLAIMSENSE_BASE_URL", "http://localhost:3200/api/v1")).rstrip("/")
        self.key = api_key or os.environ.get("CLAIMSENSE_API_KEY", "")
        self._sleep = time.sleep  # injectable so retry tests do not wait

    def _get(self, path: str) -> Any:
        req = urllib.request.Request(self.base + path, headers={"Authorization": f"Bearer {self.key}"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 403:
                raise PermissionError(f"403 forbidden: {path}") from e
            if e.code == 404:
                raise KeyError(f"404 not found: {path}") from e
            if e.code == 401:
                raise PermissionError("401 unauthorized: check CLAIMSENSE_API_KEY") from e
            raise

    # Retry only what is safe to retry: 429, 503 and network errors, at most 3 attempts,
    # with exponential backoff and jitter, always with the same Idempotency-Key.
    RETRYABLE_STATUS = (429, 503)
    MAX_ATTEMPTS = 3

    def write_triage_result(self, body: dict[str, Any], *, claim_version: int, key: str) -> dict[str, Any]:
        """PUT the result. Returns the server's response, or raises a typed error."""
        path = f"/claims/{body['claim_id']}/triage-result"
        data = json.dumps(body).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
            "Idempotency-Key": key,
            "If-Match": str(claim_version),
        }
        last = "no response"
        for attempt in range(self.MAX_ATTEMPTS):
            req = urllib.request.Request(self.base + path, data=data, headers=headers, method="PUT")
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    return json.load(resp)
            except urllib.error.HTTPError as e:  # must precede URLError: HTTPError is a subclass of it
                err = _error_body(e)
                e.close()
                if e.code in self.RETRYABLE_STATUS:
                    last = f"{e.code} {err.get('code', '')}".strip()
                else:
                    raise _map_write_error(e.code, err) from e
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                last = type(e).__name__
            if attempt < self.MAX_ATTEMPTS - 1:
                self._sleep(min(2.0, 0.25 * 2**attempt) * (0.5 + random.random()))
        raise WriteUnavailable(f"gave up after {self.MAX_ATTEMPTS} attempts ({last})")

    def available_claims(self) -> list[str]:
        return sorted(c["claim_id"] for c in self._get("/claims")["claims"])

    def get_claim_bundle(self, claim_id: str) -> dict[str, Any]:
        claim = self._get(f"/claims/{claim_id}")
        try:
            policy = self._get(f"/policies/{claim['policy_id']}")
        except KeyError:
            policy = None
        docs = self._get(f"/claims/{claim_id}/documents")["documents"]
        return {"claim": claim, "policy": policy, "documents": docs}


def _error_body(e: urllib.error.HTTPError) -> dict[str, Any]:
    try:
        body = json.load(e)
        return body if isinstance(body, dict) else {}
    except (ValueError, OSError):
        return {}


def _map_write_error(status: int, err: dict[str, Any]) -> Exception:
    code, msg = err.get("code", ""), err.get("message", "") or err.get("detail", "") or err.get("error", "")
    if status == 401:
        return PermissionError("401 unauthorized: check CLAIMSENSE_API_KEY")
    if status == 403 and code == "ROLE_NOT_ALLOWED":
        return PermissionError(f"403 {msg or 'this key may not write results'}. Use an agent key (make keys prints one)")
    if status == 403:
        return PermissionError("403 forbidden: that claim is not assigned to this key")
    if status == 404:
        return KeyError("404 not found: claim")
    if status == 409 and code == "STALE_VERSION":
        return StaleVersion(status, code, msg)
    if status == 409 and code == "HUMAN_DECISION_PRESENT":
        return HumanDecisionPresent(status, code, msg)
    if status == 409 and code == "IDEMPOTENCY_KEY_REUSED":
        return KeyReused(status, code, msg)
    if status == 422:
        return InvalidResult(status, code, msg)
    return WriteRejected(status, code or "ERROR", msg)


def make_repo(use_api: bool = False):
    return ApiRepo() if use_api else CsvRepo()
